"""The build rejects changed tracked sources and replaced manifest links."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from sync_sources import verify_sources


class SourceTests(unittest.TestCase):
    def test_matching_head_alone_does_not_validate_modified_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "project"
            project.mkdir()
            git = ["git", "-c", "core.autocrlf=false", "-C", str(project)]
            subprocess.run(git + ["init", "--quiet"], check=True)
            tracked = project / "build.config"
            tracked.write_bytes(b"original\n")
            subprocess.run(git + ["add", tracked.name], check=True)
            subprocess.run(git + ["-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                                  "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "fixture"],
                           check=True)
            revision = subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip()
            lock = {"projects": [{"path": "project", "revision": revision, "linkfiles": []}]}
            with patch("sync_sources.source_lock", return_value=lock):
                verify_sources(root, {})
                tracked.write_bytes(b"changed\n")
                with self.assertRaisesRegex(ValueError, "Tracked source files differ"):
                    verify_sources(root, {})
                tracked.write_bytes(b"original\n")
                extra = project / "extra.config"
                (project / ".git" / "info" / "exclude").write_text("extra.config\n", encoding="ascii")
                extra.write_bytes(b"untracked but ignored\n")
                with self.assertRaisesRegex(ValueError, "Unexpected file in source checkout"):
                    verify_sources(root, {})
                extra.unlink()
                lock["projects"][0]["linkfiles"] = [{"src": tracked.name, "dest": "build.config"}]
                (root / "build.config").write_bytes(tracked.read_bytes())
                with self.assertRaisesRegex(ValueError, "Manifest link does not match"):
                    verify_sources(root, {})
