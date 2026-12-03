"""Verify the pinned official KernelSU Next Manager APK without installing it."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path

from common import PROFILE_ID, manager_catalog, manager_lock, profile

APK_SIG_MAGIC = b"APK Sig Block 42"
APK_SIGNATURE_SCHEME_V2 = 0x7109871A


def length_prefixed(data: bytes, offset: int, limit: int) -> tuple[bytes, int]:
    if offset < 0 or limit > len(data) or offset + 4 > limit:
        raise ValueError("Truncated APK signing structure")
    length = struct.unpack_from("<I", data, offset)[0]
    start, end = offset + 4, offset + 4 + length
    if end > limit:
        raise ValueError("APK signing structure exceeds its container")
    return data[start:end], end


def signing_certificates(data: bytes) -> list[dict]:
    search_start = max(0, len(data) - 65557)
    eocd = data.rfind(b"PK\x05\x06", search_start)
    if eocd < 0 or eocd + 22 > len(data):
        raise ValueError("APK ZIP end record was not found")
    comment_length = struct.unpack_from("<H", data, eocd + 20)[0]
    if eocd + 22 + comment_length != len(data):
        raise ValueError("APK ZIP end record is not at end of file")
    central = struct.unpack_from("<I", data, eocd + 16)[0]
    if central < 32 or central > eocd or data[central - 16:central] != APK_SIG_MAGIC:
        raise ValueError("APK v2 signing block was not found")
    size = struct.unpack_from("<Q", data, central - 24)[0]
    start = central - size - 8
    if start < 0 or struct.unpack_from("<Q", data, start)[0] != size:
        raise ValueError("APK signing block size is inconsistent")

    certificates: list[dict] = []
    position, end = start + 8, central - 24
    while position < end:
        if position + 12 > end:
            raise ValueError("Truncated APK signing pair")
        pair_length = struct.unpack_from("<Q", data, position)[0]
        pair_end = position + 8 + pair_length
        if pair_length < 4 or pair_end > end:
            raise ValueError("Invalid APK signing pair length")
        block_id = struct.unpack_from("<I", data, position + 8)[0]
        value = data[position + 12:pair_end]
        if block_id == APK_SIGNATURE_SCHEME_V2:
            signers, consumed = length_prefixed(value, 0, len(value))
            if consumed != len(value):
                raise ValueError("Unexpected data after APK v2 signers")
            signer_offset = 0
            while signer_offset < len(signers):
                signer, signer_offset = length_prefixed(signers, signer_offset, len(signers))
                signed, signed_end = length_prefixed(signer, 0, len(signer))
                _, signed_offset = length_prefixed(signed, 0, len(signed))  # digests
                certs, signed_offset = length_prefixed(signed, signed_offset, len(signed))
                _, signed_offset = length_prefixed(signed, signed_offset, len(signed))  # attributes
                # Some Android signing implementations append a zero-length
                # reserved field. The whole-file digest pins it; accept only
                # aligned zero padding, never unparsed non-zero data.
                remainder = signed[signed_offset:]
                if len(remainder) % 4 or any(remainder):
                    raise ValueError("Unexpected data in APK v2 signed data")
                # The signer also contains signatures and the public key. Parse
                # them to reject a truncated container even though the pinned
                # whole-file digest already authenticates their exact bytes.
                _, signer_tail = length_prefixed(signer, signed_end, len(signer))
                _, signer_tail = length_prefixed(signer, signer_tail, len(signer))
                if signer_tail != len(signer):
                    raise ValueError("Unexpected data after APK v2 signer")
                cert_offset = 0
                while cert_offset < len(certs):
                    certificate, cert_offset = length_prefixed(certs, cert_offset, len(certs))
                    certificates.append({
                        "size": len(certificate),
                        "sha256": hashlib.sha256(certificate).hexdigest(),
                    })
        position = pair_end
    if position != end or not certificates:
        raise ValueError("APK has no v2 signing certificate")
    return certificates


def verify_android_tools(apk: Path, lock: dict, build_tools: Path, java: str) -> None:
    signer = build_tools / "lib" / "apksigner.jar"
    aapt2 = build_tools / ("aapt2.exe" if os.name == "nt" else "aapt2")
    if not signer.is_file() or not aapt2.is_file():
        raise ValueError("Android SDK Build Tools must include apksigner.jar and aapt2")
    signature = subprocess.check_output(
        [java, "-jar", str(signer), "verify", "--verbose", "--print-certs", str(apk)],
        encoding="utf-8", timeout=60)
    signers = re.findall(r"(?m)^Signer #\d+ certificate SHA-256 digest: ([0-9a-f]{64})$", signature)
    if (signers != [lock["certificate_sha256"]]
            or "Verified using v2 scheme (APK Signature Scheme v2): true" not in signature.splitlines()):
        raise ValueError("apksigner did not verify the expected APK v2 signer")

    badging = subprocess.check_output(
        [str(aapt2), "dump", "badging", str(apk)], encoding="utf-8", timeout=60)
    packages = [line for line in badging.splitlines() if line.startswith("package: ")]
    if len(packages) != 1:
        raise ValueError("aapt2 did not report a unique APK Manifest package")
    manifest = dict(re.findall(r"(?:^|\s)(name|versionCode|versionName)='([^']*)'",
                               packages[0].removeprefix("package: ")))
    if manifest.get("name") != lock["package"]:
        raise ValueError("APK Manifest package differs from the selected release")
    if (manifest.get("versionCode") != str(lock["version_code"])
            or manifest.get("versionName") != lock["version_name"]):
        raise ValueError("APK Manifest version differs from the selected release")


def verify_apk(path: Path, profile_name: str, version_code: int | None = None,
               build_tools: Path | None = None, java: str = "java") -> dict:
    settings = profile(profile_name)
    lock = manager_lock(settings, version_code)
    if path.name != lock["asset_name"]:
        raise ValueError(f"Expected Manager file name {lock['asset_name']}")
    with path.open("rb") as apk:
        data = apk.read(lock["asset_size"] + 1)
    if len(data) != lock["asset_size"]:
        raise ValueError("Manager APK size does not match the release lock")
    if hashlib.sha256(data).hexdigest() != lock["apk_sha256"]:
        raise ValueError("Manager APK SHA-256 does not match the release lock")
    if signing_certificates(data) != lock["certificates"]:
        raise ValueError("Manager APK signing certificate does not match the kernel")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        try:
            ksud = archive.read("lib/arm64-v8a/libksud.so")
        except KeyError as error:
            raise ValueError("Manager APK has no arm64 ksud payload") from error
    if hashlib.sha256(ksud).hexdigest() != lock["embedded_ksud_arm64_sha256"]:
        raise ValueError("Manager APK arm64 ksud payload does not match the release lock")
    if build_tools is not None:
        with tempfile.TemporaryDirectory(prefix="pixel5-apk-") as temporary:
            snapshot = Path(temporary) / lock["asset_name"]
            snapshot.write_bytes(data)
            verify_android_tools(snapshot, lock, build_tools, java)
    return {
        "metadata_verified": True,
        "apk_integrity_verified": True,
        "apk_certificate_matched": True,
        "apk_signature_verified": True if build_tools is not None else None,
        "apk_manifest_verified": True if build_tools is not None else None,
        "uapi_static_compatible": True,
        "runtime_compatible": None,
        "hardware_tested": False,
        "profile": settings["id"],
        "package": lock["package"],
        "version_name": lock["version_name"],
        "version_code": lock["version_code"],
        "uapi_version": lock["uapi_version"],
        "kernel_version": settings["next_version"],
        "minimum_kernel_version": lock["minimum_kernel_version"],
        "apk_sha256": lock["apk_sha256"],
        "certificate_sha256": lock["certificate_sha256"],
        "official_apk_url": lock["asset_url"],
        "release_commit": lock["commit"],
    }


def download_and_verify(profile_name: str, version_code: int | None,
                        all_versions: bool, build_tools: Path, java: str) -> dict:
    settings = profile(profile_name)
    default, releases = manager_catalog(settings)
    selected = list(releases.values()) if all_versions else [manager_lock(settings, version_code)]
    reports = []
    with tempfile.TemporaryDirectory(prefix="pixel5-manager-") as temporary:
        for lock in selected:
            apk = Path(temporary) / lock["asset_name"]
            subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location",
                            "--proto", "=https", "--proto-redir", "=https", "--retry", "3",
                            "--max-time", "90", "--max-filesize", str(lock["asset_size"]),
                            "--output", str(apk), lock["asset_url"]], check=True, timeout=300)
            reports.append(verify_apk(apk, profile_name, lock["version_code"], build_tools, java))
    if all_versions:
        return {"default_version_code": default,
                "verified_manager_versions": [report["version_code"] for report in reports],
                "releases": reports}
    return reports[0]


def parse_version_code(value: str) -> int | None:
    if value == "":
        return None
    if not re.fullmatch(r"[1-9][0-9]{0,8}", value):
        raise argparse.ArgumentTypeError("Manager version code must be a positive decimal integer")
    return int(value)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--apk", type=Path)
    mode.add_argument("--download", action="store_true")
    mode.add_argument("--selection", action="store_true", help="validate the catalog selection offline")
    parser.add_argument("--profile", default=PROFILE_ID)
    parser.add_argument("--version-code", type=parse_version_code)
    parser.add_argument("--all-versions", action="store_true")
    parser.add_argument("--build-tools", type=Path, help="Android SDK Build Tools directory")
    parser.add_argument("--java", default="java", help="Java executable for apksigner")
    parser.add_argument("--report", type=Path, help="write the JSON report to this path")
    args = parser.parse_args(argv)
    if args.download and args.build_tools is None:
        parser.error("--download requires --build-tools for full APK verification")
    if args.all_versions and (not args.download or args.version_code is not None):
        parser.error("--all-versions requires --download without --version-code")
    try:
        if args.selection:
            lock = manager_lock(profile(args.profile), args.version_code)
            report = {key: lock[key] for key in ("version_code", "version_name", "uapi_version")}
        elif args.download:
            report = download_and_verify(args.profile, args.version_code, args.all_versions,
                                         args.build_tools, args.java)
        else:
            report = verify_apk(args.apk, args.profile, args.version_code, args.build_tools, args.java)
        payload = json.dumps(report, indent=2) + "\n"
        if args.report:
            with args.report.open("x", encoding="utf-8") as stream:
                stream.write(payload)
        print(payload, end="")
    except (ValueError, OSError, zipfile.BadZipFile, subprocess.SubprocessError) as error:
        parser.exit(1, f"Manager verification failed: {error}\n")


if __name__ == "__main__":
    main()
