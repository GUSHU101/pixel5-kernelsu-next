"""Reuse a checksum-verified stock baseline only for identical pinned sources."""
from pathlib import Path

from artifact import verify_release
from common import digest, profile


def validate(directory: Path, target: dict) -> dict:
    base = profile()
    for key in ("kernel_revision", "kernel_release", "config", "source_lock", "scmversion"):
        if target[key] != base[key]:
            raise ValueError(f"Cached stock baseline differs: {key}")
    verify_release(directory, base)
    return {"kind": "validated-artifact", "profile": base["id"],
            "kernel_revision": base["kernel_revision"],
            "files": {name: digest(directory / name) for name in
                      ("baseline.config", "baseline.Module.symvers", "source-lock.json", "build-info.json")}}
