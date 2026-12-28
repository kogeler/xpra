#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""Unit tests for the directory of downloads."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import downloads

TOOLS = Path(__file__).resolve().parent
FETCH = TOOLS.parent / "infra/standalone/fetch.sh"


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


class DownloadsTest(unittest.TestCase):

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store, self.bin = self.root / "store", self.root / "bin"
        self.bin.mkdir()
        self.enterContext(patch.dict(os.environ, {"XPRA_DOWNLOADS": str(self.store), "PATH": f"{self.bin}:{os.environ['PATH']}"}))
        downloads.begin(self.store)

    def program(self, name: str, text: str) -> None:
        (self.bin / name).write_text(f"#!/bin/sh\n{text}\n", encoding="utf-8")
        (self.bin / name).chmod(0o700)

    def keep(self, content: bytes, *, age: float = 0) -> Path:
        path = self.store / "sha256" / sha256(content)
        path.write_bytes(content)
        os.utime(path, (path.stat().st_mtime - age,) * 2)
        return path

    def test_only_what_was_used_is_kept(self) -> None:
        used, unused = self.keep(b"used"), self.keep(b"unused", age=100)
        (self.store / "sha256/.new.x").touch()
        key = downloads.finish(self.store, "debian-13-amd64", 0, complete=True)
        self.assertRegex(key, "^downloads-debian-13-amd64-[0-9a-f]{32}$")
        self.assertEqual([path.name for path in (self.store / "sha256").iterdir()], [used.name])
        self.assertFalse(unused.exists())

    def test_an_interrupted_run_and_a_recent_file_lose_nothing(self) -> None:
        self.keep(b"used")
        self.keep(b"unused", age=100)
        interrupted = downloads.finish(self.store, "x", 0, complete=False)
        self.assertEqual(downloads.finish(self.store, "x", 14, complete=True), interrupted)
        self.assertNotEqual(downloads.finish(self.store, "x", 0, complete=True), interrupted)

    def test_an_empty_directory_has_no_key(self) -> None:
        self.assertEqual(downloads.finish(self.store, "x", 0, complete=True), "")
        self.assertEqual(downloads.finish(self.root / "missing", "x", 0, complete=False), "")

    def test_only_the_newest_cache_of_each_kind_stays(self) -> None:
        def cache(key: str, day: int, ref: str = "develop") -> dict[str, str]:
            return {"key": key, "created_at": f"2026-12-{day}T00:00:00Z", "ref": ref}

        old = [cache("downloads-debian-13-amd64-a", 10), cache("downloads-debian-13-amd64-b", 11)]
        self.assertCountEqual(downloads.superseded([
            *old, cache("downloads-debian-13-amd64-c", 12), cache("downloads-debian-13-arm64-a", 10),
            cache("downloads-debian-13-amd64-a", 10, "other"), cache("foreign-a", 10), cache("foreign-b", 11)]), old)

    def fetch(self, digest: str) -> int:
        self.program("curl", f'for last; do :; done; echo "$last" >> {self.root}/asked; cp {self.root}/sent "$7"')
        return subprocess.run(["sh", FETCH, "https://example.invalid/x", digest, self.root / "file"], check=False,
                              capture_output=True).returncode

    def asked(self) -> int:
        path = self.root / "asked"
        return len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0

    def test_an_archive_is_taken_from_the_store_only_with_the_right_content(self) -> None:
        (self.root / "sent").write_bytes(b"archive")
        digest = sha256(b"archive")
        for damage, asked in ((False, 1), (False, 1), (True, 2)):
            with self.subTest(damage=damage, asked=asked):
                (self.root / "file").unlink(missing_ok=True)
                if damage:
                    (self.store / "sha256" / digest).write_bytes(b"other")
                self.assertEqual(self.fetch(digest), 0)
                self.assertEqual((self.root / "file").read_bytes(), b"archive")
                self.assertEqual((self.store / "sha256" / digest).read_bytes(), b"archive")
                self.assertEqual(self.asked(), asked)

    def test_a_wrong_archive_is_never_stored(self) -> None:
        (self.root / "sent").write_bytes(b"damaged")
        self.assertNotEqual(self.fetch(sha256(b"archive")), 0)
        self.assertEqual(list((self.store / "sha256").iterdir()), [])

    def image(self) -> tuple[str, dict[str, bytes]]:
        config, layer = b"config", b"layer"
        manifest = json.dumps({"config": {"digest": f"sha256:{sha256(config)}"}, "layers": [{"digest": f"sha256:{sha256(layer)}"}]}).encode()
        index = json.dumps({"manifests": [{"digest": f"sha256:{sha256(manifest)}", "platform": {
            "os": "linux", "architecture": downloads.MACHINES[os.uname().machine]}}]}).encode()
        return sha256(index), {"index.json": index, "image/manifest.json": manifest,
                               f"image/{sha256(config)}": config, f"image/{sha256(layer)}": layer}

    def test_an_image_is_accepted_only_with_all_its_hashes(self) -> None:
        digest, files = self.image()
        kept = self.store / "images" / digest
        (kept / "image").mkdir(parents=True)
        for name, content in files.items():
            (kept / name).write_bytes(content)
        self.assertTrue(downloads.image_is_intact(kept, digest))
        for name, content in files.items():
            with self.subTest(name=name):
                (kept / name).write_bytes(content + b" ")
                self.assertFalse(downloads.image_is_intact(kept, digest))
                (kept / name).unlink()
                self.assertFalse(downloads.image_is_intact(kept, digest))
                (kept / name).write_bytes(content)

    def test_an_image_which_is_not_the_pinned_one_is_refused(self) -> None:
        self.program("skopeo", 'case "$1" in copy) for last; do :; done; mkdir "${last#dir:}" ;; inspect) echo "{}" ;; esac')
        with self.assertRaisesRegex(ValueError, "not the pinned one"):
            downloads.base_image(f"docker.io/library/debian@sha256:{'0' * 64}")
        self.assertEqual(list((self.store / "images").iterdir()), [])
        with self.assertRaisesRegex(ValueError, "not pinned"):
            downloads.base_image("docker.io/library/debian:13")

    def test_nothing_changes_without_the_directory(self) -> None:
        with patch.dict(os.environ, {"XPRA_DOWNLOADS": ""}):
            self.assertEqual((downloads.base_image("debian:13"), downloads.build_options()), ("debian:13", []))

    def test_every_image_of_our_containers_is_pinned(self) -> None:
        infra = TOOLS.parent / "infra"
        pins = [line.split('"')[1] for line in (infra / "standalone/distros.toml").read_text(encoding="utf-8").splitlines()
                if line.startswith("image = ")]
        self.assertEqual(len(pins), 2)
        for pin in pins:
            self.assertRegex(pin, "^docker.io/library/(ubuntu|debian)@sha256:[0-9a-f]{64}$")
        arguments = [line for path in infra.rglob("Containerfile") for line in path.read_text(encoding="utf-8").splitlines()
                     if line.startswith(("ARG BASE_IMAGE", "ARG SERVER_SYSTEM", "ARG CLIENT_SYSTEM"))]
        self.assertEqual(sorted(arguments), ["ARG BASE_IMAGE", "ARG BASE_IMAGE", f"ARG BASE_IMAGE={pins[0]}", "ARG CLIENT_SYSTEM", "ARG SERVER_SYSTEM"])


if __name__ == "__main__":
    unittest.main()
