"""Download an expected artifact from a successful Pixel 5 Actions run."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from common import COMMIT_RE, SHA256_RE, digest, profile

WORKFLOW = ".github/workflows/pixel5.yml"
LEGACY_BUILD = ".github/workflows/build.yml"
LEGACY_PACK = ".github/workflows/pack.yml"
LEGACY_COMPARE = ".github/workflows/reproducibility.yml"
LEGACY_RELEASE = ".github/workflows/release-candidate.yml"
COMBINED_JOB = "Build and pack Pixel 5 boot"
KERNEL_UPLOAD_STEP = "Upload verified build artifacts"
MEMBER_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
WINDOWS_DEVICE_NAME = re.compile(r"CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]", re.IGNORECASE)
# Two boot images and their reports are the largest supported Actions bundle.
MAX_ARTIFACT_BYTES = 256 * 1024 * 1024

ARTIFACTS = {
    "kernel": ("pixel5-{profile}-{number}", "build", {LEGACY_BUILD}),
    "packed": ("pixel5-packed-{profile}-{number}", "pack", {LEGACY_BUILD, LEGACY_PACK}),
    "comparison": ("reproducibility-report", "compare", {LEGACY_COMPARE}),
}


def origin(repository: str, workflow: str, revision: str, run_id: int, attempt: int, operation: str) -> dict:
    record = {"repository": repository, "workflow": workflow, "revision": revision,
              "run_id": run_id, "run_attempt": attempt}
    if workflow == WORKFLOW:
        record["operation"] = operation
    return record


def matches_workflow(record: dict, operation: str, *legacy_paths: str) -> bool:
    if record["workflow"] == WORKFLOW:
        return record.get("operation") == operation
    return record["workflow"] in legacy_paths and "operation" not in record


def select_artifact(artifacts: list[dict], name: str, run: dict) -> dict:
    attempt = run["run_attempt"]
    current_name = f"{name}-attempt-{attempt}" if attempt > 1 else name
    matches = [item for item in artifacts if item["name"] == current_name]
    if not matches and attempt > 1:
        # Earlier workflows used one name. Keep outputs actually created during this retry.
        matches = [item for item in artifacts if item["name"] == name]
    if len(matches) != 1 or matches[0]["expired"] is not False:
        raise ValueError(f"Run {run['id']} must contain one available artifact named {current_name}")
    artifact = matches[0]
    source = artifact["workflow_run"]
    if (source["id"] != run["id"] or source["head_sha"] != run["head_sha"]
            or source["repository_id"] != run["repository"]["id"]
            or source["head_repository_id"] != run["head_repository"]["id"]
            or source["head_branch"] != run["head_branch"]):
        raise ValueError(f"Artifact {artifact['name']} does not belong to the requested workflow run")
    created = datetime.fromisoformat(artifact["created_at"])
    if not datetime.fromisoformat(run["run_started_at"]) <= created <= datetime.fromisoformat(run["updated_at"]):
        raise ValueError(f"Artifact {artifact['name']} was not created in run attempt {attempt}")
    if (type(artifact["id"]) is not int or artifact["id"] <= 0
            or type(artifact["size_in_bytes"]) is not int or not 0 < artifact["size_in_bytes"] <= MAX_ARTIFACT_BYTES
            or not isinstance(artifact.get("digest"), str) or not artifact["digest"].startswith("sha256:")
            or not SHA256_RE.fullmatch(artifact["digest"][7:])):
        raise ValueError(f"Artifact {artifact['name']} has invalid size, ID or SHA-256 metadata")
    return artifact


def unpack(archive: Path, output: Path) -> None:
    with zipfile.ZipFile(archive) as bundle:
        members = bundle.infolist()
        if not members or sum(member.file_size for member in members) > MAX_ARTIFACT_BYTES:
            raise ValueError("Invalid uncompressed Actions artifact size")
        names = set()
        for member in members:
            name = member.orig_filename
            if (not MEMBER_NAME.fullmatch(name) or name.endswith(".")
                    or WINDOWS_DEVICE_NAME.fullmatch(name.partition(".")[0])
                    or name.casefold() in names or member.is_dir()
                    or stat.S_IFMT(member.external_attr >> 16) not in (0, stat.S_IFREG)):
                raise ValueError(f"Invalid or duplicate Actions artifact file: {name!r}")
            names.add(name.casefold())
        for member in members:
            with bundle.open(member) as source, (output / member.filename).open("xb") as target:
                shutil.copyfileobj(source, target)


def download_zip(repository: str, artifact: dict, output: Path) -> None:
    if output.exists() or output.is_symlink():
        raise ValueError(f"Actions artifact output already exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".pixel5-artifact-", dir=output.parent) as directory:
        staging = Path(directory)
        archive = staging / "artifact.zip"
        with archive.open("wb") as stream:
            subprocess.run(["gh", "api", f"repos/{repository}/actions/artifacts/{artifact['id']}/zip"],
                           check=True, stdout=stream)
        if archive.stat().st_size != artifact["size_in_bytes"] or f"sha256:{digest(archive)}" != artifact["digest"]:
            raise ValueError(f"Artifact {artifact['id']} ZIP size or SHA-256 differs from GitHub metadata")
        files = staging / "files"
        files.mkdir()
        unpack(archive, files)
        files.rename(output)


def download(repository: str, run_id: int, kind: str, profile_id: str, output: Path,
             *, main_only: bool = False, reuse_after_pack_failure: bool = False) -> dict:
    name, operation, legacy = ARTIFACTS[kind]
    api = f"repos/{repository}/actions/runs/{run_id}"
    run = json.loads(subprocess.check_output(["gh", "api", api], encoding="utf-8"))
    if (run["event"] != "workflow_dispatch" or run["status"] != "completed"
            or run["id"] != run_id or run["repository"]["full_name"] != repository
            or type(run["run_attempt"]) is not int or run["run_attempt"] <= 0
            or not COMMIT_RE.fullmatch(run["head_sha"]) or run["path"] not in (legacy | {WORKFLOW})
            or (main_only and run["head_branch"] != "main")):
        raise ValueError(f"Run {run_id} is not a compatible successful {kind} run")
    if run["conclusion"] != "success":
        if (not reuse_after_pack_failure or kind != "kernel" or run["path"] != WORKFLOW
                or run["conclusion"] != "failure"):
            raise ValueError(f"Run {run_id} must be successful for {kind} reuse")
        jobs_api = f"{api}/attempts/{run['run_attempt']}/jobs"
        jobs = json.loads(subprocess.check_output(["gh", "api", jobs_api], encoding="utf-8"))["jobs"]
        if not any(job["name"] == COMBINED_JOB and job["conclusion"] == "failure"
                   and any(step["name"] == KERNEL_UPLOAD_STEP and step["conclusion"] == "success"
                           for step in job["steps"]) for job in jobs):
            raise ValueError(f"Run {run_id} did not upload a verified kernel before failing")
    name = name.format(profile=profile_id, number=run["run_number"])
    pages = json.loads(subprocess.check_output(["gh", "api", f"{api}/artifacts?per_page=100",
                                                "--paginate", "--slurp"], encoding="utf-8"))
    artifact = select_artifact([item for page in pages for item in page["artifacts"]], name, run)
    download_zip(repository, artifact, output)
    record = origin(repository, run["path"], run["head_sha"], run_id, run["run_attempt"], operation)
    sha256 = artifact["digest"][7:]
    print(f"Verified artifact {artifact['id']} from run {run_id}, attempt {run['run_attempt']}, SHA-256 {sha256}",
          file=sys.stderr)
    return dict(record, artifact_id=artifact["id"], artifact_sha256=sha256)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=ARTIFACTS)
    parser.add_argument("--run", type=int, required=True)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--main-only", action="store_true")
    parser.add_argument("--reuse-after-pack-failure", action="store_true")
    args = parser.parse_args()
    if args.run <= 0:
        parser.error("Expected a positive Actions run ID")
    try:
        record = download(os.environ["GITHUB_REPOSITORY"], args.run, args.kind,
                          profile(args.profile)["id"], args.output, main_only=args.main_only,
                          reuse_after_pack_failure=args.reuse_after_pack_failure)
    except (KeyError, TypeError, ValueError, OSError, RuntimeError, zipfile.BadZipFile,
            subprocess.SubprocessError) as error:
        parser.exit(1, f"Actions artifact selection failed: {error}\n")
    print(json.dumps(record, indent=2))


if __name__ == "__main__":
    main()
