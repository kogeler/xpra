#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""Unit tests for the repeated downloads, and the rule that every download is repeated."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
RETRY = TOOLS / "retry.sh"
RECIPES = ("Containerfile", "*.sh", "job.py")
DOWNLOAD = re.compile(r"\b(apt-get\b[^&|;]*?\b(?:update|install|source)\b|pip install|uv sync|python3 \S*uv_sync\.py|sh \S*fetch\.sh)")


def unprotected(text: str) -> list[str]:
    """Commands of a recipe which download something without retry.sh."""
    joined = re.sub(r"(?m)^\s*#.*$", "", text).replace("\\\n", " ")
    return [part.strip() for part in re.split(r"&&|\|\||[;\n]", joined)
            if DOWNLOAD.search(part) and "retry.sh" not in part and not part.endswith(" --check")]


class RetryTest(unittest.TestCase):

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.program("sleep", 'echo "$1" >> pauses')

    def program(self, name: str, text: str) -> None:
        (self.root / name).write_text(f"#!/bin/sh\n{text}\n", encoding="utf-8")
        (self.root / name).chmod(0o700)

    def download(self, failures: int) -> tuple[int, list[str], list[str]]:
        for name in ("calls", "pauses"):
            (self.root / name).write_text("", encoding="utf-8")
        self.program("download", f'echo "$#:$*" >> calls; test "$(wc -l < calls)" -gt {failures} || exit 7')
        result = subprocess.run(["sh", str(RETRY), "download", "a b", "c"], cwd=self.root, check=False, capture_output=True,
                                env={"PATH": f"{self.root}:{os.environ['PATH']}"})
        return (result.returncode, *((self.root / name).read_text(encoding="utf-8").split("\n")[:-1] for name in ("calls", "pauses")))

    def test_a_failed_download_is_repeated_until_it_works(self) -> None:
        for failures in range(4):
            with self.subTest(failures=failures):
                self.assertEqual(self.download(failures), (0, ["2:a b c"] * (failures + 1), ["5", "15", "40"][:failures]))

    def test_the_last_failure_is_the_result(self) -> None:
        self.assertEqual(self.download(100), (7, ["2:a b c"] * 4, ["5", "15", "40"]))

    def test_apt_gets_a_new_connection_every_minute(self) -> None:
        self.program("timeout", 'echo "$*" >> calls; test "$(wc -l < calls)" -gt 2 || exit 124')
        self.program("apt-get", 'echo "installs $*" >> calls')
        result = subprocess.run(["sh", str(RETRY), "apt-get", "install", "-y", "gcc"], cwd=self.root, check=False,
                                capture_output=True, env={"PATH": f"{self.root}:{os.environ['PATH']}"})
        self.assertEqual(result.returncode, 0)
        self.assertEqual((self.root / "calls").read_text(encoding="utf-8").splitlines(),
                         ["60 apt-get install -y gcc --download-only"] * 3 + ["installs install -y gcc"])
        self.assertFalse((self.root / "pauses").exists())

    def test_packages_come_from_the_store_only_with_the_hash_of_apt(self) -> None:
        store, archives = self.root / "store", self.root / "archives"
        good, bad = (hashlib.sha256(name.encode()).hexdigest() for name in ("good", "bad"))
        for path in (store, archives):
            path.mkdir(parents=True)
        (store / good).write_text("good", encoding="utf-8")
        (store / bad).write_text("damaged", encoding="utf-8")
        script = self.root / "retry.sh"
        script.write_text(RETRY.read_text(encoding="utf-8").replace("store=/downloads/sha256 ", f"store={store} ")
                          .replace("archives=/var/cache/apt/archives", f"archives={archives}"), encoding="utf-8")
        self.program("apt-get", f"""case "$*" in
  *--print-uris*) for n in good:{good} bad:{bad}; do echo "'http://x/$n' ${{n%%:*}}_1%3a2_all.deb 4 SHA256:${{n##*:}}"; done ;;
  *--download-only) for n in good bad; do f={archives}/${{n}}_1%3a2_all.deb; [ -e "$f" ] || {{ echo $n >> asked; printf $n > "$f"; }}; done ;;
  *) echo installed >> asked ;;
esac""")
        result = subprocess.run(["sh", str(script), "apt-get", "install", "-y", "good", "bad"], cwd=self.root, check=False,
                                capture_output=True, env={"PATH": f"{self.root}:{os.environ['PATH']}"})
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        self.assertEqual((self.root / "asked").read_text(encoding="utf-8").split(), ["bad", "installed"])
        self.assertEqual({path.name: path.read_text(encoding="utf-8") for path in store.iterdir()}, {good: "good", bad: "bad"})

    def test_every_download_of_a_container_is_repeated(self) -> None:
        infra, found, checked = TOOLS.parent / "infra", {}, 0
        for path in sorted(path for name in RECIPES for path in infra.rglob(name)):
            text = path.read_text(encoding="utf-8")
            if path.suffix == ".py":  # only the recipes which these files contain
                text = "\n".join(re.findall(r'"([^"\n]*\bRUN [^"\n]*)"', text))
            checked += len(DOWNLOAD.findall(text))
            if commands := unprotected(text):
                found[str(path.relative_to(infra))] = commands
        self.assertEqual(found, {})
        self.assertGreater(checked, 20)

    def test_the_source_of_libva_is_repeated(self) -> None:
        text = (TOOLS.parent / "infra/live/build_libva_trace.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'(\*RETRY, )?"apt-get", "(\w+)"', text), [("*RETRY, ", "update"), ("*RETRY, ", "source")])

    def test_only_the_lists_of_a_snapshot_may_be_expired(self) -> None:
        updates = []
        for name in ("infra/standalone/Containerfile", "infra/standalone/checks/Containerfile"):
            updates += re.findall(r"apt-get update .*", (TOOLS.parent / name).read_text(encoding="utf-8"))
        self.assertEqual(["--snapshot" in update for update in updates], [False, True] * 2)
        for update in updates:
            self.assertEqual("Acquire::Check-Valid-Until=false" in update, "--snapshot" in update, update)

    def test_the_rule_finds_a_bare_download(self) -> None:
        self.assertEqual(unprotected("RUN sh /x/retry.sh apt-get update \\\n && apt-get install -qy \\\n    gcc\n# apt-get update\n"),
                         ["apt-get install -qy      gcc"])
        for command in ("uv sync -q", "python3 -m pip install x", "sh /build/fetch.sh a b c", "apt-get -y install x"):
            self.assertEqual(unprotected(command), [command])


if __name__ == "__main__":
    unittest.main()
