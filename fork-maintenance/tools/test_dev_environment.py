#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""Unit tests for the development environment."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import dev_environment as dev


class DevelopmentEnvironmentTest(unittest.TestCase):

    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.project, self.environment = root / "project", root / "venv"
        self.project.mkdir()
        (self.project / "uv.lock").write_text(
            'version = 1\n[[package]]\nname = "own"\nversion = "0"\nsource = { virtual = "." }\n'
            '[[package]]\nname = "some-tool"\nversion = "1.2"\nsource = { registry = "https://pypi.org/simple" }\n',
            encoding="utf-8")
        (self.environment / "bin").mkdir(parents=True)
        (self.environment / "bin/python").touch()

    def install(self, name: str, version: str) -> None:
        directory = self.environment / f"lib/python3.14/site-packages/{name}.dist-info"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n", encoding="utf-8")

    def test_only_the_locked_packages_are_accepted(self) -> None:
        with self.assertRaisesRegex(dev.DevelopmentError, "some-tool"):
            dev.check(self.environment, self.project)
        self.install("Some_Tool", "1.1")
        with self.assertRaisesRegex(dev.DevelopmentError, "some-tool"):
            dev.check(self.environment, self.project)
        self.install("Some_Tool", "1.2")
        dev.check(self.environment, self.project)
        self.install("xpra", "8.0")
        with self.assertRaisesRegex(dev.DevelopmentError, "in xpra;"):
            dev.check(self.environment, self.project)

    def test_a_missing_environment_names_the_command(self) -> None:
        with self.assertRaisesRegex(dev.DevelopmentError, "dev-venv"):
            dev.check(self.project, self.project)

    def test_nobody_else_can_write_into_the_environment(self) -> None:
        def uv(*_arguments: str) -> None:
            lock = self.environment / ".lock"
            lock.touch()
            lock.chmod(0o666)

        with patch.object(dev, "uv", uv), patch.object(dev, "check"), patch.object(dev, "ENVIRONMENT", self.environment):
            dev.sync()
        self.assertEqual([path for path in (self.environment, *self.environment.rglob("*")) if path.stat().st_mode & 0o002], [])

    def test_the_first_command_of_a_worktree_makes_private_directories(self) -> None:
        environment = self.project / ".artifacts" / "fork-maintenance" / "dev-venv"
        with (patch.object(dev, "uv", lambda *_arguments: environment.mkdir()), patch.object(dev, "check"),
              patch.object(dev, "ENVIRONMENT", environment)):
            dev.sync()
        for path in (environment.parent.parent, environment.parent, environment):
            self.assertEqual(path.stat().st_mode & 0o777, 0o700)

    def test_uv_is_installed_only_where_it_is_missing(self) -> None:
        with (patch.object(dev.shutil, "which", return_value="/usr/bin/uv"), patch.object(dev.subprocess, "run") as run):
            dev.install_uv()
        run.assert_not_called()
        with (patch.object(dev.shutil, "which", return_value=None), patch.object(dev.subprocess, "run") as run,
              patch.object(dev, "UV_ENVIRONMENT", self.project / "uv"), patch.dict(dev.os.environ, {"PATH": "/usr/bin"})):
            dev.install_uv()
            self.assertEqual(dev.os.environ["PATH"], f"{self.project}/uv/bin:/usr/bin")
        install = run.call_args_list[-1].args[0]
        self.assertIn("--require-hashes", install)
        self.assertEqual(install[-1], str(dev.UV_REQUIREMENTS))
        # one checksum for each architecture:
        self.assertEqual(dev.UV_REQUIREMENTS.read_text(encoding="utf-8").count("--hash=sha256:"), 2)

    def test_tracked_lock(self) -> None:
        packages = dev.locked()
        self.assertLessEqual({"mypy", "pillow", "ruff"}, packages.keys())
        self.assertNotIn("xpra", packages)
        upstream = (dev.MAINTENANCE_ROOT.parent / ".pre-commit-config.yaml").read_text(encoding="utf-8")
        match = re.search(r"ruff-pre-commit\n\s+rev: v(\S+)", upstream)
        self.assertIsNotNone(match)
        self.assertEqual(packages["ruff"], match[1])


if __name__ == "__main__":
    unittest.main()
