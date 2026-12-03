"""Fetch only immutable Google source revisions into a new workspace."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common import PROFILE_ID, profile, relative_posix, source_lock


def run(*args, cwd=None):
    subprocess.run(args, cwd=cwd, check=True)


def project_path(project: dict, root: Path) -> Path:
    relative = relative_posix(project["path"], "source project path")
    target = root / Path(*relative.parts)
    if target.resolve() != target or not target.is_relative_to(root):
        raise ValueError("Source project path escapes the workspace")
    return target


def link_paths(project: dict, link: dict, root: Path) -> tuple[Path, Path]:
    project_root = project_path(project, root)
    relative_source = relative_posix(link["src"], "linkfile source")
    relative_dest = relative_posix(link["dest"], "linkfile destination")
    source = (project_root / Path(*relative_source.parts)).resolve()
    dest = root / Path(*relative_dest.parts)
    if (not source.is_relative_to(project_root) or not source.is_file()
            or dest.parent.resolve() != dest.parent):
        raise ValueError(f"Unsafe or missing linkfile source: {link['src']}")
    return source, dest


def verify_sources(root: Path, settings: dict) -> None:
    """Check source revisions, tracked edits and manifest links before building."""
    root = root.resolve()
    for project in source_lock(settings)["projects"]:
        path = project_path(project, root)
        git = ["git", "-C", str(path)]
        top, revision = subprocess.check_output(
            git + ["rev-parse", "--show-toplevel", "HEAD"], encoding="utf-8").splitlines()
        if Path(top).resolve() != path or revision != project["revision"]:
            raise ValueError(f"Wrong source checkout: {project['path']}")
        diff = subprocess.run(git + [
            "diff", "--quiet", "--no-ext-diff", "--ignore-submodules=all", "HEAD", "--"
        ])
        if diff.returncode == 1:
            raise ValueError(f"Tracked source files differ from the lock: {project['path']}")
        diff.check_returncode()
        for link in project["linkfiles"]:
            source, dest = link_paths(project, link, root)
            if not dest.is_symlink() or dest.resolve() != source:
                raise ValueError(f"Manifest link does not match the lock: {link['dest']}")


def checkout(project: dict, root: Path):
    target = project_path(project, root)
    target.mkdir(parents=True, exist_ok=True)
    if (target / ".git").exists():
        raise ValueError(f"Source checkout already exists: {target}; use a new workspace")
    run("git", "init", "--quiet", str(target))
    run("git", "-C", str(target), "remote", "add", "origin", project["url"])
    run("git", "-C", str(target), "-c", "protocol.version=2", "fetch",
        "--depth=1", "--no-tags", "origin", project["revision"])
    run("git", "-C", str(target), "checkout", "--quiet", "--detach", "FETCH_HEAD")
    actual = subprocess.check_output(["git", "-C", str(target), "rev-parse", "HEAD"], text=True).strip()
    if actual != project["revision"]:
        raise ValueError("Fetched source revision does not match lock")
    print(f"Pinned {project['path']} at {actual}", flush=True)


def sync(root: Path, p: dict, jobs: int):
    root = root.resolve()
    if root.exists() and any(root.iterdir()):
        raise ValueError("Source workspace must be empty")
    root.mkdir(parents=True, exist_ok=True)
    lock = source_lock(p)
    pending = list(lock["projects"])
    # Parent repos must be checked out before repos nested in their trees.
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        while pending:
            ready = [item for item in pending if not any(
                item["path"].startswith(other["path"] + "/") for other in pending if item is not other)]
            list(pool.map(lambda item: checkout(item, root), ready))
            pending = [item for item in pending if item not in ready]
    for item in lock["projects"]:
        for link in item["linkfiles"]:
            source, dest = link_paths(item, link, root)
            if dest.exists() or dest.is_symlink():
                raise ValueError(f"Link destination already exists: {dest}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.symlink_to(Path(os.path.relpath(source, dest.parent)))
    (root / "source-lock.json").write_text(json.dumps(lock, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default=PROFILE_ID)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--jobs", type=int, choices=range(1, 9), default=4)
    args = parser.parse_args()
    sync(args.workspace.resolve(), profile(args.profile), args.jobs)
