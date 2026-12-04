"""Download an expected artifact from a successful Pixel 5 Actions run."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from common import COMMIT_RE, profile

WORKFLOW = ".github/workflows/pixel5.yml"
LEGACY_BUILD = ".github/workflows/build.yml"
LEGACY_PACK = ".github/workflows/pack.yml"
LEGACY_COMPARE = ".github/workflows/reproducibility.yml"
LEGACY_RELEASE = ".github/workflows/release-candidate.yml"
COMBINED_JOB = "Build and pack Pixel 5 boot"
KERNEL_UPLOAD_STEP = "Upload verified build artifacts"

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


def download(repository: str, run_id: int, kind: str, profile_id: str, output: Path,
             *, main_only: bool = False, reuse_after_pack_failure: bool = False) -> dict:
    name, operation, legacy = ARTIFACTS[kind]
    api = f"repos/{repository}/actions/runs/{run_id}"
    run = json.loads(subprocess.check_output(["gh", "api", api], encoding="utf-8"))
    if (run["event"] != "workflow_dispatch" or run["id"] != run_id or run["repository"]["full_name"] != repository
            or not COMMIT_RE.fullmatch(run["head_sha"]) or run["path"] not in (legacy | {WORKFLOW})
            or (main_only and run["head_branch"] != "main")):
        raise ValueError(f"Run {run_id} is not a compatible successful {kind} run")
    if run["conclusion"] != "success":
        if (not reuse_after_pack_failure or kind != "kernel" or run["path"] != WORKFLOW
                or run["conclusion"] != "failure" or run["status"] != "completed"):
            raise ValueError(f"Run {run_id} must be successful for {kind} reuse")
        jobs_api = f"{api}/attempts/{run['run_attempt']}/jobs"
        jobs = json.loads(subprocess.check_output(["gh", "api", jobs_api], encoding="utf-8"))["jobs"]
        if not any(job["name"] == COMBINED_JOB and job["conclusion"] == "failure"
                   and any(step["name"] == KERNEL_UPLOAD_STEP and step["conclusion"] == "success"
                           for step in job["steps"]) for job in jobs):
            raise ValueError(f"Run {run_id} did not upload a verified kernel before failing")
    name = name.format(profile=profile_id, number=run["run_number"])
    artifacts = json.loads(subprocess.check_output(["gh", "api", f"{api}/artifacts"], encoding="utf-8"))
    matches = [item for item in artifacts["artifacts"] if item["name"] == name and item["expired"] is False]
    if len(matches) != 1:
        raise ValueError(f"Run {run_id} must contain one available artifact named {name}")
    subprocess.run(["gh", "run", "download", str(run_id), "--repo", repository,
                    "--name", name, "--dir", str(output)], check=True, stdout=sys.stderr)
    return origin(repository, run["path"], run["head_sha"], run_id, run["run_attempt"], operation)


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
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Actions artifact selection failed: {error}\n")
    print(json.dumps(record, indent=2))


if __name__ == "__main__":
    main()
