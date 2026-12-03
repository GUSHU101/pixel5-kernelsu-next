"""Fetch only immutable Google source revisions into a new workspace."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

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
    """Check revisions, tracked edits, extra files and manifest links before building."""
    root = root.resolve()
    lock = source_lock(settings)
    projects = lock["projects"]
    project_dirs = {project_path(project, root) for project in projects}
    links = {link_paths(project, link, root)[1] for project in projects
             for link in project["linkfiles"]}
    manifest = root / "source-lock.json"
    if manifest.exists() or manifest.is_symlink():
        if manifest.is_symlink() or json.loads(manifest.read_text(encoding="utf-8")) != lock:
            raise ValueError("Source workspace lock differs from the profile")
    allowed_files = links | {manifest}
    allowed_paths = project_dirs | allowed_files
    parents = {parent for path in allowed_paths for parent in path.parents
               if parent.is_relative_to(root)}
    for directory, subdirs, files in os.walk(root):
        parent = Path(directory)
        for name in subdirs + files:
            path = parent / name
            if path not in allowed_paths and path not in parents:
                raise ValueError(f"Unexpected source workspace entry: {path.relative_to(root)}")
            if path in parents and path.is_symlink() and path not in links:
                raise ValueError(f"Unexpected symlink in source workspace: {path.relative_to(root)}")
        subdirs[:] = [name for name in subdirs if parent / name not in project_dirs]
    for project in projects:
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
        nested = [child.relative_to(path).as_posix() for child in project_dirs
                  if child != path and child.is_relative_to(path)]
        link_files = {link.relative_to(path).as_posix() for link in links if link.is_relative_to(path)}
        other = subprocess.check_output(git + ["ls-files", "--others", "-z"], encoding="utf-8")
        for entry in filter(None, other.split("\0")):
            relative = PurePosixPath(entry).as_posix()
            if (relative not in link_files
                    and not any(relative == child or relative.startswith(child + "/") for child in nested)):
                raise ValueError(f"Unexpected file in source checkout {project['path']}: {entry}")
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
