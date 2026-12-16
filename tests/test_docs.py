"""Check repository-relative Markdown links against the tracked delivery set."""
from pathlib import Path
import posixpath
import re
import shutil
import subprocess
import unittest


class DocumentationTests(unittest.TestCase):
    def test_relative_links_are_tracked(self):
        root = Path(__file__).resolve().parents[1]
        if not (root / ".git").exists() or not shutil.which("git"):
            self.skipTest("No Git index in this source archive")
        files = set(subprocess.check_output(["git", "ls-files", "-z"], cwd=root).decode().split("\0"))
        for name in sorted(files):
            if not name.endswith(".md"):
                continue
            for link in re.findall(r"\]\(([^)]+)\)", (root / name).read_text(encoding="utf-8")):
                if ":" in link or link.startswith("#"):
                    continue
                dest = posixpath.normpath(posixpath.join(posixpath.dirname(name), link.split("#")[0]))
                self.assertTrue(dest in files or any(f.startswith(dest + "/") for f in files),
                                f"{name} links to untracked target {link}")
