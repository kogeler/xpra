#!/usr/bin/env python3
# Copyright (C) 2027 kogeler
"""Unit tests for the list of case reviews which several agents write."""

from __future__ import annotations

import fcntl
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from case_review import put_result

TOOL = Path(__file__).resolve().parent / "case_review.py"
SLUGS = ("first-case", "second-case", "third-case")


class CaseReviewTest(unittest.TestCase):

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.list = Path(directory.name) / "list.md"
        self.list.write_text(self.expected({}), encoding="utf8")

    @staticmethod
    def expected(results: dict[str, str]) -> str:
        return "# Cases\n" + "".join(
            f"## {slug}\n<!-- stage1:{slug}:begin -->\n{results.get(slug, 'none')}\n<!-- stage1:{slug}:end -->\n"
            for slug in SLUGS) + "the end\n"

    def test_only_the_own_block_is_replaced(self) -> None:
        put_result(self.list, "second-case", "old\n")
        put_result(self.list, "second-case", "| a \\1 | b |\n")
        self.assertEqual(self.list.read_text(encoding="utf8"), self.expected({"second-case": "| a \\1 | b |"}))

    def test_a_writer_waits_for_the_other_one(self) -> None:
        source = self.list.with_name("text")
        source.write_text("second", encoding="utf8")
        directory = os.open(self.list.parent, os.O_RDONLY)
        self.addCleanup(os.close, directory)
        fcntl.flock(directory, fcntl.LOCK_EX)
        writer = subprocess.Popen((sys.executable, "-B", TOOL, self.list, "second-case", source),
                                  stdout=subprocess.DEVNULL)
        self.addCleanup(writer.wait)
        self.addCleanup(fcntl.flock, directory, fcntl.LOCK_UN)
        with self.assertRaises(subprocess.TimeoutExpired):
            writer.wait(timeout=1)
        self.list.write_text(self.expected({"first-case": "first"}), encoding="utf8")
        fcntl.flock(directory, fcntl.LOCK_UN)
        self.assertEqual(writer.wait(), 0)
        self.assertEqual(self.list.read_text(encoding="utf8"),
                         self.expected({"first-case": "first", "second-case": "second"}))

    def test_refused_results_change_nothing(self) -> None:
        for slug, text in (("unknown-case", "text"), ("first-case", " \n"),
                           ("first-case", "<!-- stage1:second-case:begin -->")):
            with self.subTest(slug=slug, text=text), self.assertRaises(ValueError):
                put_result(self.list, slug, text)
        self.assertEqual(self.list.read_text(encoding="utf8"), self.expected({}))


if __name__ == "__main__":
    unittest.main()
