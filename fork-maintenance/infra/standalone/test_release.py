#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""Unit tests for the publication, against a GitHub in memory."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import release

COMMIT, RUN = "c" * 40, "77"


class FakeGitHub:
    """Understands the commands which release.py uses, and can fail at any of them."""

    def __init__(self) -> None:
        self.releases: list[dict] = []
        self.tags: dict[str, str] = {}
        self.clock = 0
        self.fail_at = ""
        self.corrupt = False

    def add(self, tag: str, *, body: str = "", draft: bool = False, commit: str = COMMIT, assets: list[Path] = ()) -> dict:
        self.clock += 1
        entry = {"id": self.clock, "tag_name": tag, "draft": draft, "body": body, "published_at": f"2026-01-01T00:00:{self.clock:02}Z",
                 "target": commit, "assets": [{
                     "name": path.name, "size": path.stat().st_size, "state": "uploaded",
                     "digest": "sha256:" + ("0" * 64 if self.corrupt else hashlib.sha256(path.read_bytes()).hexdigest()),
                 } for path in assets]}
        self.releases.append(entry)
        if not draft:
            self.tags[tag] = commit
        return entry

    def __call__(self, *argv: str) -> str:
        if self.fail_at and self.fail_at in " ".join(argv):
            self.fail_at = ""
            raise release.ReleaseError("gh failed")
        if argv[0] == "api" and "DELETE" in argv:
            kind, value = argv[-1].split("/")[-2:]
            if kind == "tags":
                del self.tags[value]
            else:
                self.releases = [entry for entry in self.releases if entry["id"] != int(value)]
            return ""
        if argv[0] == "api":
            if "matching-refs" in argv[-1]:
                prefix = argv[-1].split("/tags/")[1]
                return json.dumps([{"ref": f"refs/tags/{tag}", "object": {"sha": sha}} for tag, sha in self.tags.items()
                                   if tag.startswith(prefix)])
            return json.dumps([self.releases])
        if argv[1] == "create":
            self.add(argv[2], draft="--draft" in argv, commit=argv[argv.index("--target") + 1],
                     body=Path(argv[argv.index("--notes-file") + 1]).read_text(encoding="utf-8"),
                     assets=[Path(value) for value in argv[argv.index("--notes-file") + 2:]])
            return ""
        entry = next(entry for entry in self.releases if entry["tag_name"] == argv[2])
        entry["draft"] = False
        self.tags[argv[2]] = entry["target"]
        return ""


class PublishTest(unittest.TestCase):

    def setUp(self) -> None:
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.assets = [directory / "xpra-1", directory / "SHA256SUMS"]
        for path in self.assets:
            path.write_text(path.name, encoding="utf-8")
        self.server = FakeGitHub()
        self.github = release.GitHub("owner/repository", self.server)

    def publish(self, version: str = "1", run_id: str = RUN) -> None:
        release.publish(self.github, tag=f"standalone-{version}", commit=COMMIT, title="t", notes="n", assets=self.assets, run_id=run_id)

    def test_a_complete_release_becomes_public(self) -> None:
        self.publish()
        entry, = self.server.releases
        self.assertFalse(entry["draft"])
        self.assertEqual(self.server.tags, {"standalone-1": COMMIT})
        self.assertEqual({asset["name"] for asset in entry["assets"]}, {"xpra-1", "SHA256SUMS"})

    def test_a_failure_takes_only_the_own_release_back(self) -> None:
        self.server.add("8.0-r1-3", body="a DEB release")
        for step in ("release edit", "corrupt"):
            with self.subTest(step=step):
                self.server.corrupt = step == "corrupt"
                self.server.fail_at = "" if self.server.corrupt else step
                with self.assertRaisesRegex(release.ReleaseError, "taken back"):
                    self.publish()
                self.assertEqual([entry["tag_name"] for entry in self.server.releases], ["8.0-r1-3"])
                self.assertEqual(set(self.server.tags), {"8.0-r1-3"})

    def test_an_existing_release_is_never_replaced(self) -> None:
        self.publish()
        before = json.dumps(self.server.releases)
        for run_id in (RUN, "78"):
            with self.assertRaisesRegex(release.ReleaseError, "exists already"):
                self.publish(run_id=run_id)
        self.assertEqual(json.dumps(self.server.releases), before)

    def test_only_a_draft_of_the_same_run_is_replaced(self) -> None:
        self.server.add("standalone-1", draft=True, body=release.marker("standalone-1", COMMIT, "78"))
        with self.assertRaisesRegex(release.ReleaseError, "exists already"):
            self.publish()
        self.server.releases[0]["body"] = release.marker("standalone-1", COMMIT, RUN)
        self.publish()
        self.assertEqual(len(self.server.releases), 1)

    def test_a_foreign_tag_is_not_moved(self) -> None:
        self.server.tags["standalone-1"] = "d" * 40
        with self.assertRaisesRegex(release.ReleaseError, "tag standalone-1 exists"):
            self.publish()
        self.assertEqual(self.server.tags["standalone-1"], "d" * 40)

    def test_retention_keeps_three_and_ignores_what_is_not_ours(self) -> None:
        self.server.add("8.0-r1-3", body="a DEB release")
        self.server.add("standalone-manual", body="made by hand")
        self.server.add("standalone-0", draft=True, body=release.marker("standalone-0", COMMIT, "1"))
        for version in ("1", "2", "3", "4", "5"):
            self.publish(version)
        self.assertEqual(release.enforce_retention(self.github, "standalone-5"), ["standalone-2", "standalone-1"])
        self.assertEqual({entry["tag_name"] for entry in self.server.releases},
                         {"8.0-r1-3", "standalone-manual", "standalone-0", "standalone-3", "standalone-4", "standalone-5"})
        self.assertIn("8.0-r1-3", self.server.tags)

    def test_markers(self) -> None:
        good = {"tag_name": "standalone-1", "body": "text\n" + release.marker("standalone-1", COMMIT, RUN)}
        self.assertEqual(release.read_marker(good)["commit"], COMMIT)
        for body in ("", None, good["body"] * 2, good["body"].replace("standalone-1", "standalone-2"),
                     good["body"].replace(release.OWNER, "other"), release.MARKER + "{ -->"):
            with self.subTest(body=body):
                self.assertEqual(release.read_marker({**good, "body": body}), {})


if __name__ == "__main__":
    unittest.main()
