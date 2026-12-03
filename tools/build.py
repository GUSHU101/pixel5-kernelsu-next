"""Build stock baseline, then KernelSU Next, and compare exported symbol CRCs."""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

from artifact import check_kernel_config, stock_config, verify_release
from common import (ARTIFACT_SCHEMA_VERSION, BUILD_IDENTITY, KERNEL_MANAGER_CERTIFICATE,
                    KERNEL_UAPI, ROOT, PROFILE_ID, artifact_file_names, compare_abi, digest,
                    manager_metadata, profile, symvers)
from sync_sources import verify_sources


def run(args, cwd=None, env=None, log=None):
    if log is None:
        subprocess.run(args, cwd=cwd, env=env, check=True)
        return
    with log.open("w") as stream:
        proc = subprocess.Popen(args, cwd=cwd, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, bufsize=1)
        for line in proc.stdout:
            print(line, end="", flush=True)
            stream.write(line)
        if proc.wait():
            raise subprocess.CalledProcessError(proc.returncode, args)


def check_manager_contract(kbuild: str, uapi_header: str) -> None:
    certificate = KERNEL_MANAGER_CERTIFICATE
    sizes = re.findall(r"(?m)^KSU_NEXT_MANAGER_SIZE\s*:=\s*(0x[0-9a-fA-F]+)[ \t]*$", kbuild)
    hashes = re.findall(r"(?m)^KSU_NEXT_MANAGER_HASH\s*:=\s*([0-9a-f]{64})[ \t]*$", kbuild)
    versions = re.findall(r"(?m)^#define[ \t]+KERNEL_SU_UAPI_VERSION[ \t]+([0-9]+)[ \t]*$",
                          uapi_header)
    if len(sizes) != 1 or int(sizes[0], 16) != certificate["size"] or hashes != [certificate["sha256"]]:
        raise ValueError("KernelSU Next Kbuild certificate differs from the Manager lock")
    if versions != [str(KERNEL_UAPI)]:
        raise ValueError("KernelSU Next source UAPI differs from the Manager lock")


def build_environment(sources: Path, jobs: int) -> dict:
    clang = sources / "prebuilts-master/clang/host/linux-x86/clang-r416183b/bin/clang"
    compiler = subprocess.check_output([str(clang), "--version"], encoding="utf-8").splitlines()[0]
    packages = os.environ.get("PIXEL5_BUILD_PACKAGES", "").split()
    versions = subprocess.check_output(
        ["dpkg-query", "-W", "-f=${Package}=${Version}\\n", *packages],
        encoding="utf-8").splitlines() if packages else []
    return {"clang": compiler, "system": platform.freedesktop_os_release()["PRETTY_NAME"],
            "runner_image": os.environ.get("ImageOS"), "runner_version": os.environ.get("ImageVersion"),
            "python": platform.python_version(), "jobs": jobs,
            "dependencies": dict(item.split("=", 1) for item in sorted(versions))}


def integrate(kernel: Path, p: dict):
    next_root = kernel / "KernelSU-Next"
    next_root.mkdir()
    run(["git", "init", "--quiet", str(next_root)])
    run(["git", "-C", str(next_root), "remote", "add", "origin",
         "https://github.com/KernelSU-Next/KernelSU-Next.git"])
    run(["git", "-C", str(next_root), "fetch", "--depth=1", "--no-tags",
         "origin", p["next_revision"]])
    run(["git", "-C", str(next_root), "checkout", "--quiet", "--detach", "FETCH_HEAD"])
    actual = subprocess.check_output(
        ["git", "-C", str(next_root), "rev-parse", "HEAD"], text=True).strip()
    if actual != p["next_revision"]:
        raise ValueError("Fetched KernelSU Next revision does not match the profile")
    # Pin version metadata rather than allowing upstream Kbuild to fetch history.
    kbuild = next_root / "kernel/Kbuild"
    text = kbuild.read_text(encoding="utf-8")
    check_manager_contract(text, (next_root / "uapi/supercall.h").read_text(encoding="utf-8"))
    old = "$(shell cd $(GIT_ROOT) && [ -f .git/shallow ] && $(LPATH) git fetch --unshallow 2>/dev/null || true)"
    if text.count(old) != 1:
        raise ValueError("Unexpected Next Kbuild; version hook needs review")
    kbuild.write_text(text.replace(old, "# History fetch disabled: version is pinned by the build profile."))
    for repository, patch in ((kernel, "0001-redfin-manual-hooks.patch"),
                              (next_root, "0002-next-preserve-stock-seccomp-abi.patch")):
        location = str(ROOT / "patches" / patch)
        run(["git", "-C", str(repository), "apply", "--check", location])
        run(["git", "-C", str(repository), "apply", location])
    (kernel / "drivers/kernelsu").symlink_to("../KernelSU-Next/kernel")
    with (kernel / "drivers/Makefile").open("a") as stream:
        stream.write("\nobj-$(CONFIG_KSU) += kernelsu/\n")
    with (kernel / "drivers/Kconfig").open("a") as stream:
        stream.write('\nsource "drivers/kernelsu/Kconfig"\n')
    if "susfs" in p:
        from susfs import integrate as integrate_susfs
        integrate_susfs(kernel, next_root, p, run)


def build(workspace: Path, output: Path, p: dict, jobs: int, baseline_artifact: Path | None = None):
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise ValueError("Kernel compilation requires Linux x86_64; use GitHub Actions")
    env = os.environ.copy()
    for name in ("KSU_NEXT_MANAGER_SIZE", "KSU_NEXT_MANAGER_HASH"):
        if name in env:
            raise ValueError(f"{name} overrides the pinned official Manager certificate")
    baseline_source = {"kind": "fresh-build"}
    if baseline_artifact is not None:
        from baseline import validate
        baseline_source = validate(baseline_artifact, p)
    sources = workspace / "sources"
    kernel = sources / "private/msm-google"
    if sources.is_symlink() or output.resolve().is_relative_to(sources.resolve()):
        raise ValueError("Keep the source checkout separate from the artifact output")
    for path in (workspace / "out", workspace / "dist"):
        if path.exists() or path.is_symlink():
            raise ValueError(f"Build workspace already contains {path.name}; use a fresh workspace")
    verify_sources(sources, p)
    environment = build_environment(sources, jobs)
    git = ["git", "-C", str(ROOT)]
    builder_revision = subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip()
    builder_dirty = bool(subprocess.check_output(
        git + ["status", "--porcelain", "--untracked-files=normal"]).strip())
    output.mkdir(parents=True, exist_ok=False)
    if "susfs" in p:
        from susfs import build_tool
        build_tool(p, output, run)
    shutil.copyfile(ROOT / p["config"], kernel / "arch/arm64/configs/pixel5_ci_defconfig")
    (kernel / ".scmversion").write_text(p["scmversion"] + "\n")
    (sources / "pixel5-ci.config").write_text('''KERNEL_DIR=private/msm-google
BUILD_BOOT_IMG=""
. ${ROOT_DIR}/${KERNEL_DIR}/build.config.redbull.common.clang
DEFCONFIG=pixel5_ci_defconfig
POST_DEFCONFIG_CMDS=""
KMI_SYMBOL_LIST=android/abi_gki_aarch64_redbull
TRIM_NONLISTED_KMI=1
BUILD_BOOT_IMG=""
BUILD_VENDOR_BOOT_IMG=""
BUILD_INITRAMFS=1
LZ4_RAMDISK=1
COMPRESS_UNSTRIPPED_MODULES=0
UNSTRIPPED_MODULES=""
MAKE_GOALS="Image.lz4 modules"
FILES="arch/arm64/boot/Image.lz4 vmlinux System.map .config Module.symvers"
''')
    env.update(BUILD_CONFIG="pixel5-ci.config", OUT_DIR=str(workspace / "out"),
               DIST_DIR=str(workspace / "dist"), SKIP_MRPROPER="1",
               SOURCE_DATE_EPOCH=str(BUILD_IDENTITY["source_date_epoch"]),
               KBUILD_BUILD_TIMESTAMP=BUILD_IDENTITY["timestamp"],
               KBUILD_BUILD_USER=BUILD_IDENTITY["user"],
               KBUILD_BUILD_HOST=BUILD_IDENTITY["host"],
               KBUILD_BUILD_VERSION=str(BUILD_IDENTITY["version"]))
    command = ["bash", "build/build.sh", f"-j{jobs}"]
    dist = workspace / "dist"
    baseline = output / "baseline.Module.symvers"
    if baseline_artifact is None:
        run(command, sources, env, output / "baseline-build.log")
        shutil.copyfile(dist / "Module.symvers", baseline)
        shutil.copyfile(dist / ".config", output / "baseline.config")
    else:
        print("Using checksum-verified stock baseline with identical sources and config", flush=True)
        shutil.copyfile(baseline_artifact / "baseline.Module.symvers", baseline)
        shutil.copyfile(baseline_artifact / "baseline.config", output / "baseline.config")
        (output / "baseline-source.json").write_text(json.dumps(baseline_source, indent=2) + "\n")
    stock = stock_config(output / "baseline.config", p)
    integrate(kernel, p)
    with (kernel / "arch/arm64/configs/pixel5_ci_defconfig").open("a") as stream:
        stream.write("\nCONFIG_KSU=y\nCONFIG_KSU_MANUAL_HOOK=y\n# CONFIG_KSU_KPROBES_HOOK is not set\n# CONFIG_KSU_SYSCALL_TABLE_HOOK is not set\n")
        if "susfs" in p:
            from susfs import config
            stream.write(config(p))
    run(command + [f"KSU_VERSION_OVERRIDE={p['next_version']}",
                   f"KSU_VERSION_TAG_OVERRIDE={p['next_version_tag']}"],
        sources, env, output / "next-build.log")
    check_kernel_config(dist / ".config", stock, p)
    shutil.copyfile(dist / "Image.lz4", output / "Image.lz4")
    shutil.copyfile(dist / "Module.symvers", output / "Module.symvers")
    shutil.copyfile(dist / ".config", output / "kernel.config")
    shutil.copyfile(dist / "System.map", output / "System.map")
    # All baseline exported symbols must retain their CRCs. New KSU exports are OK.
    abi = compare_abi(symvers(baseline), symvers(output / "Module.symvers"))
    (output / "abi-report.json").write_text(json.dumps(abi, indent=2) + "\n")
    release = (workspace / "out/private/msm-google/include/config/kernel.release").read_text().strip()
    if release != p["kernel_release"]:
        raise ValueError(f"Kernel release differs from stock modules: {release}")
    shutil.copyfile(ROOT / p["source_lock"], output / "source-lock.json")
    metadata = {"schema_version": ARTIFACT_SCHEMA_VERSION, "profile": p,
                "kernel_release": release,
                "baseline_source": baseline_source,
                "builder_revision": builder_revision, "builder_dirty": builder_dirty,
                "abi_compatible": abi["compatible"], "hardware_tested": False,
                "reproducible_build": BUILD_IDENTITY,
                "build_environment": environment,
                "kernel_build_manager_reference": manager_metadata(p),
                "files": {name: digest(output / name) for name in artifact_file_names(p)}}
    (output / "build-info.json").write_text(json.dumps(metadata, indent=2) + "\n")
    checksum = "".join(f"{digest(f)}  {f.name}\n" for f in sorted(output.iterdir()) if f.is_file())
    (output / "SHA256SUMS.txt").write_text(checksum)
    if not abi["compatible"]:
        raise ValueError("Module ABI changed. Artifacts are diagnostic only; local boot packing is blocked.")
    verify_release(output, p, require_module=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default=PROFILE_ID)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline-artifact", type=Path)
    parser.add_argument("--jobs", type=int, choices=range(1, 9), default=2)
    args = parser.parse_args()
    try:
        build(args.workspace.resolve(), args.output.resolve(), profile(args.profile), args.jobs,
              args.baseline_artifact.resolve() if args.baseline_artifact else None)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Build stopped: {error}\n")
