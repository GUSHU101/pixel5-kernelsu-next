"""Compare the pinned KernelSU and Manager source headers for ARM64 wire ABI."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path

from common import KERNEL_UAPI, PROFILE_ID, manager_catalog, profile

UPSTREAM = "https://github.com/KernelSU-Next/KernelSU-Next.git"
HEADERS = ("app_profile.h", "feature.h", "ksu.h", "selinux.h", "sulog.h", "supercall.h")
IOCTL = re.compile(r"(?m)^\s*(?:#define\s+|static const \w+\s+)(KSU_IOCTL_\w+)\b")
FEATURE = re.compile(r"(?m)^\s*(KSU_FEATURE_\w+)\s*=")
STRUCT = re.compile(r"(?m)^struct (\w+)\s*\{")


def stage_headers(repository: Path, revision: str, destination: Path) -> None:
    git = ["git", "-C", str(repository)]
    tree = destination / "uapi"
    tree.mkdir(parents=True)
    if subprocess.run(git + ["cat-file", "-e", f"{revision}^{{commit}}"],
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        subprocess.run(git + ["-c", "maintenance.auto=false", "-c", "gc.auto=0", "fetch",
                              "--quiet", "--depth=1", "--no-tags", UPSTREAM, revision],
                       check=True)
    for name in HEADERS:
        (tree / name).write_bytes(subprocess.check_output(git + ["show", f"{revision}:uapi/{name}"]))


def snapshot(destination: Path, compiler: list[str]) -> dict:
    headers = {name: (destination / "uapi" / name).read_text(encoding="utf-8") for name in HEADERS}
    ioctls = sorted(set(IOCTL.findall(headers["supercall.h"])))
    features = sorted(set(FEATURE.findall(headers["feature.h"])))
    structs = {name for header in headers.values() for name in STRUCT.findall(header)}
    if not ioctls or not features or not structs:
        raise ValueError("Incomplete KernelSU UAPI headers")
    probe = destination / "probe.c"
    names = ioctls + features + ["KERNEL_SU_UAPI_VERSION"]
    probe.write_text(
        '#include <stdbool.h>\n#ifndef __packed\n#define __packed __attribute__((packed))\n#endif\n'
        '#include "uapi/ksu.h"\n' +
        "".join(f"const unsigned long long probe_{name} = (unsigned long long) {name};\n"
                for name in names), encoding="ascii")
    command = compiler + ["--target=aarch64-linux-gnu", "-std=gnu11", "-I", str(destination), str(probe)]
    ir = subprocess.check_output(command + ["-S", "-emit-llvm", "-o", "-"], encoding="utf-8")
    constants = {name: int(value) for name, value in re.findall(
        r"(?m)^@probe_(\w+)\s*=.*?\bconstant i64 (-?\d+)\b", ir)}
    if constants.keys() != set(names):
        raise ValueError("Clang did not emit the complete UAPI constants snapshot")
    if constants["KERNEL_SU_UAPI_VERSION"] != KERNEL_UAPI:
        raise ValueError("KernelSU source UAPI version differs from the lock")
    records = subprocess.check_output(
        command + ["-Xclang", "-fdump-record-layouts-complete", "-fsyntax-only"], encoding="utf-8")
    layouts = {}
    for record in records.split("*** Dumping AST Record Layout"):
        name = re.search(r"(?m)^\s*\d+\s+\| struct (\w+)\s*$", record)
        if name is not None and name[1] in structs:
            # Clang includes paths and line numbers in anonymous member types.
            layouts[name[1]] = re.sub(r" at [^)\r\n]*:\d+:\d+", "", record.strip())
    if layouts.keys() != structs:
        raise ValueError("Clang did not emit the complete UAPI struct layout snapshot")
    return {"ioctls": {name: constants[name] for name in ioctls},
            "features": {name: constants[name] for name in features},
            "structs": layouts}


def compare(kernel: dict, manager: dict) -> dict:
    differences = {}
    for group in ("ioctls", "structs", "features"):
        base, candidate = kernel[group], manager[group]
        # Optional Feature IDs can be added or omitted. Numeric values of shared
        # IDs still form part of the interface.
        required = candidate.keys() if group != "features" else base.keys() & candidate.keys()
        differences[group] = sorted(name for name in required if base.get(name) != candidate[name])
    return {
        "wire_abi_matches": not any(differences.values()),
        "compared_manager_ioctls": len(manager["ioctls"]),
        "compared_manager_structs": len(manager["structs"]),
        "differences": differences,
        "manager_only_features": sorted(set(manager["features"]) - set(kernel["features"])),
        "kernel_only_features": sorted(set(kernel["features"]) - set(manager["features"])),
        "runtime_compatible": None,
    }


def verify(settings: dict, compiler: list[str], local_repository: Path | None) -> dict:
    _, releases = manager_catalog(settings)
    with tempfile.TemporaryDirectory(prefix="pixel5-uapi-") as directory:
        root = Path(directory)
        repository = local_repository or root / "git"
        if local_repository is None:
            subprocess.run(["git", "init", "--quiet", str(repository)], check=True)
        stage_headers(repository, settings["next_revision"], root / "kernel")
        kernel = snapshot(root / "kernel", compiler)
        results = []
        for code, release in releases.items():
            staged = root / str(code)
            stage_headers(repository, release["commit"], staged)
            result = compare(kernel, snapshot(staged, compiler))
            results.append({"manager_version_code": code, "manager_source_revision": release["commit"],
                            **result})
    return {"profile": settings["id"], "kernel_source_revision": settings["next_revision"],
            "kernel_version": settings["next_version"], "uapi_version": KERNEL_UAPI,
            "target": "aarch64-linux-gnu", "releases": results}


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default=PROFILE_ID)
    parser.add_argument("--clang", default="clang")
    parser.add_argument("--sysroot", type=Path)
    parser.add_argument("--system-include", type=Path)
    parser.add_argument("--repository", type=Path, help="reuse a local upstream Git object store")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)
    compiler = [args.clang]
    if args.sysroot:
        compiler.append(f"--sysroot={args.sysroot}")
    if args.system_include:
        compiler.extend(["-isystem", str(args.system_include)])
    try:
        report = verify(profile(args.profile), compiler, args.repository)
        payload = json.dumps(report, indent=2) + "\n"
        if args.report:
            args.report.write_text(payload, encoding="utf-8")
        print(payload, end="")
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"UAPI verification failed: {error}\n")
    if not all(release["wire_abi_matches"] for release in report["releases"]):
        parser.exit(1, "Manager source ABI differs from the kernel.\n")


if __name__ == "__main__":
    main()
