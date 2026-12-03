"""Reuse a checksum-verified stock baseline only for identical pinned sources."""
import argparse
import json
from pathlib import Path

from artifact import artifact_file, verify_release
from common import COMMIT_RE, PROFILE_ID, digest, profile


def validate(directory: Path, target: dict, expected_builder: str | None = None) -> dict:
    base = profile()
    for key in ("kernel_revision", "kernel_release", "config", "source_lock", "scmversion"):
        if target[key] != base[key]:
            raise ValueError(f"Cached stock baseline differs: {key}")

    # The stock build precedes Next integration. Reuse it after a Next-only
    # update while keeping all stock fields tied to the current profile.
    info = json.loads(artifact_file(directory, "build-info.json").read_text(encoding="utf-8"))
    previous = info.get("profile") if isinstance(info, dict) else None
    if not isinstance(previous, dict):
        raise ValueError("Cached baseline has no profile metadata")
    revision = previous.get("next_revision")
    version = previous.get("next_version")
    tag = previous.get("next_version_tag")
    if (not isinstance(revision, str) or not COMMIT_RE.fullmatch(revision)
            or type(version) is not int or version <= 0
            or not isinstance(tag, str) or not tag or "\0" in tag):
        raise ValueError("Cached baseline has invalid KernelSU Next metadata")
    base.update(next_revision=revision, next_version=version, next_version_tag=tag)
    verify_release(directory, base, expected_builder)
    return {"kind": "validated-artifact", "profile": base["id"],
            "kernel_revision": base["kernel_revision"],
            "files": {name: digest(directory / name) for name in
                      ("baseline.config", "baseline.Module.symvers", "source-lock.json", "build-info.json")}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default=PROFILE_ID)
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument("--expected-builder", required=True)
    args = parser.parse_args()
    try:
        receipt = validate(args.artifact_dir, profile(args.profile), args.expected_builder)
    except (ValueError, OSError) as error:
        parser.exit(1, f"Baseline verification failed: {error}\n")
    print(json.dumps(receipt, indent=2))
