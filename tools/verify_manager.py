"""Verify the pinned official KernelSU Next Manager APK without installing it."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import struct
import zipfile
from pathlib import Path

from common import PROFILE_ID, manager_lock, profile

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


def verify_apk(path: Path, profile_name: str) -> dict:
    settings = profile(profile_name)
    lock = manager_lock(settings)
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
    return {
        "compatible": True,
        "profile": settings["id"],
        "version_name": lock["version_name"],
        "version_code": lock["version_code"],
        "uapi_version": lock["uapi_version"],
        "kernel_version": settings["next_version"],
        "minimum_kernel_version": lock["minimum_kernel_version"],
        "apk_sha256": lock["apk_sha256"],
        "certificate_sha256": lock["certificates"][0]["sha256"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk", type=Path, required=True)
    parser.add_argument("--profile", default=PROFILE_ID)
    args = parser.parse_args()
    try:
        print(json.dumps(verify_apk(args.apk.resolve(), args.profile), indent=2))
    except (ValueError, OSError, zipfile.BadZipFile) as error:
        parser.exit(1, f"Manager verification failed: {error}\n")
