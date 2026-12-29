#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""Unit tests for the publication, against a GitHub in memory."""

from __future__ import annotations

import hashlib
import io
import json
import tarfile
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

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

    def test_retention_keeps_ten_and_ignores_what_is_not_ours(self) -> None:
        self.server.add("8.0-r1-3", body="a DEB release")
        self.server.add("standalone-manual", body="made by hand")
        self.server.add("standalone-0", draft=True, body=release.marker("standalone-0", COMMIT, "1"))
        for version in range(1, 13):
            self.publish(str(version))
        self.assertEqual(release.enforce_retention(self.github, "standalone-12"), ["standalone-2", "standalone-1"])
        self.assertEqual({entry["tag_name"] for entry in self.server.releases},
                         {"8.0-r1-3", "standalone-manual", "standalone-0", *(f"standalone-{version}" for version in range(3, 13))})
        self.assertIn("8.0-r1-3", self.server.tags)

    def test_markers(self) -> None:
        good = {"tag_name": "standalone-1", "body": "text\n" + release.marker("standalone-1", COMMIT, RUN)}
        self.assertEqual(release.read_marker(good)["commit"], COMMIT)
        for body in ("", None, good["body"] * 2, good["body"].replace("standalone-1", "standalone-2"),
                     good["body"].replace(release.OWNER, "other"), release.MARKER + "{ -->"):
            with self.subTest(body=body):
                self.assertEqual(release.read_marker({**good, "body": body}), {})


class ReceivedBuildsTest(unittest.TestCase):
    """The publication takes the files of other jobs, so it trusts only what fits to its own commit."""
    SOURCE = {"commit": COMMIT, "base_commit": "b" * 40, "product_tree_sha256": "a" * 64, "version": "8.0-r1-1"}

    def setUp(self) -> None:
        self.outside = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.artifacts = self.outside / ".artifacts"
        self.results = self.artifacts / "fork-maintenance" / "results"
        self.results.mkdir(parents=True)
        self.enterContext(patch.object(release, "ARTIFACTS", self.artifacts))
        self.enterContext(patch.object(release.job, "RESULT_ROOT", self.results))
        config = release.job.load_config()
        self.systems = [(distro, architecture) for distro in sorted(config["distro"]) for architecture in sorted(config["architecture"])]
        for distro, architecture in self.systems:
            self.receive(distro, architecture)

    def receive(self, distro: str, architecture: str, /, **changed: str) -> Path:
        """A build as the transfer leaves it, readable for everybody."""
        name = f"{distro}-{architecture}"
        directory = self.results / f"release-{name}"
        directory.mkdir(exist_ok=True)
        build = {**self.SOURCE, "distro": distro, "architecture": architecture, "executable": f"xpra-8.0-r1-1-{name}", **changed}
        (directory / build["executable"]).write_text(name, encoding="utf-8")
        (directory / "manifest.json").write_text("{}", encoding="utf-8")
        (directory / "status.json").write_text(json.dumps({
            "kind": "build", "ok": True, "build": build, "sha256": hashlib.sha256(name.encode()).hexdigest(),
            "manifest_sha256": hashlib.sha256(b"{}").hexdigest()}), encoding="utf-8")
        for path in directory.iterdir():
            path.chmod(0o644)
        for path in (directory, self.results, self.results.parent, self.artifacts, self.outside):
            path.chmod(0o755)
        return directory

    def test_everything_received_becomes_private(self) -> None:
        directory = self.results / release.received_build(self.SOURCE, "debian-13", "arm64")
        modes = {path: path.stat().st_mode & 0o777 for path in (*directory.iterdir(), directory, *directory.parents[:4])}
        self.assertEqual(modes.pop(self.outside), 0o755)
        self.assertEqual(set(modes.values()), {0o600, 0o700})
        self.assertEqual({mode for path, mode in modes.items() if path.is_dir()}, {0o700})

    def test_the_builds_of_all_systems_are_taken(self) -> None:
        self.assertEqual(release.received_builds(self.SOURCE), [
            "release-debian-13-amd64", "release-debian-13-arm64", "release-ubuntu-26.04-amd64", "release-ubuntu-26.04-arm64"])

    def test_the_files_of_a_release(self) -> None:
        assets = release.collect_assets(release.received_builds(self.SOURCE), self.results / "assets")
        names = [f"xpra-8.0-r1-1-{distro}-{architecture}" for distro, architecture in self.systems]
        self.assertEqual([path.name for path in assets],
                         [name + suffix for name in names for suffix in ("", ".manifest.json")] + ["standalone.md", "SHA256SUMS"])
        sums = dict(reversed(line.split("  ")) for line in assets[-1].read_text(encoding="utf-8").splitlines())
        self.assertEqual(sums, {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in assets[:-1]})

    def test_a_live_test_takes_both_builds_of_its_own_architecture(self) -> None:
        with (patch.object(release.job, "host_architecture", return_value="arm64"),
              patch.object(release.subprocess, "run") as run):
            release.run_live(self.SOURCE, "arm64", "live-wayland-programs")
            command = run.call_args.args[0]
            self.assertLessEqual({"live-without-gpu", "GATE=live-wayland-programs", "STACK=develop",
                                  "STANDALONE_SERVER_RUN=release-ubuntu-26.04-arm64",
                                  "STANDALONE_CLIENT_RUN=release-debian-13-arm64"}, set(command))
            self.assertTrue(run.call_args.kwargs["check"])
            # another commit with the same product is good enough, another product is not:
            run.reset_mock()
            release.run_live({**self.SOURCE, "commit": "d" * 40}, "arm64", "live-wayland-programs")
            run.assert_called_once()
            run.reset_mock()
            with self.assertRaisesRegex(release.ReleaseError, "product_tree_sha256"):
                release.run_live({**self.SOURCE, "product_tree_sha256": "d" * 64}, "arm64", "live-wayland-programs")
            with self.assertRaisesRegex(release.ReleaseError, "for amd64, but its runner is arm64"):
                release.run_live(self.SOURCE, "amd64", "live-wayland-programs")
            with patch.object(release, "zed_directory", return_value=Path("/zed")) as zed:
                release.run_live(self.SOURCE, "arm64", "live-rgb")
                self.assertIn("ZED_DIRECTORY=/zed", run.call_args.args[0])
                zed.assert_called_once_with("arm64")
            run.reset_mock()
            (self.results / "release-debian-13-arm64").rename(self.results / "other")
            with self.assertRaisesRegex(release.ReleaseError, "no build for debian-13 on arm64"):
                release.run_live(self.SOURCE, "arm64", "live-wayland-programs")
            run.assert_not_called()

    def test_a_missing_build_stops_the_publication(self) -> None:
        for distro, architecture in self.systems:
            with self.subTest(distro=distro, architecture=architecture):
                directory = self.results / f"release-{distro}-{architecture}"
                directory.rename(self.results / "other")
                with self.assertRaisesRegex(release.ReleaseError, f"no build for {distro} on {architecture}"):
                    release.received_builds(self.SOURCE)
                (self.results / "other").rename(directory)

    def test_a_build_of_something_else_is_refused(self) -> None:
        for key, value in (("commit", "d" * 40), ("product_tree_sha256", "d" * 64), ("distro", "ubuntu-26.04"),
                           ("architecture", "arm64")):
            with self.subTest(key=key):
                self.receive(*self.systems[0], **{key: value})
                with self.assertRaisesRegex(release.ReleaseError, key):
                    release.received_builds(self.SOURCE)

    def test_a_changed_file_is_refused(self) -> None:
        directory = self.receive(*self.systems[0])
        (directory / f"xpra-8.0-r1-1-{'-'.join(self.systems[0])}").write_text("other", encoding="utf-8")
        with self.assertRaisesRegex(release.job.JobError, "changed"):
            release.received_builds(self.SOURCE)


class ZedTest(unittest.TestCase):

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(release.job, "STATE_ROOT", self.root / "state"))
        self.archive = io.BytesIO()
        with tarfile.open(fileobj=self.archive, mode="w:gz") as stream:
            member = tarfile.TarInfo("zed.app/libexec/zed-editor")
            member.size, member.mode = 4, 0o755
            stream.addfile(member, io.BytesIO(b"\x7fELF"))
        self.enterContext(patch.object(release, "ZED", self.root / "zed.toml"))
        self.pin(hashlib.sha256(self.archive.getvalue()).hexdigest())
        (self.root / "sent").write_bytes(self.archive.getvalue())
        self.damaged(0)
        self.enterContext(patch.dict(release.os.environ, {"PATH": f"{self.root}:{release.os.environ['PATH']}"}))

    def damaged(self, count: int) -> None:
        """A server which sends another file at first, and no pause between the attempts."""
        for name, text in (("sleep", "exit 0"), ("curl", f"""shift $(($# - 2)); cd {self.root} && echo "$2" >> asked
if [ "$(wc -l < asked)" -gt {count} ]; then cp sent "$1"; else echo damaged > "$1"; fi""")):
            (self.root / name).write_text(f"#!/bin/sh\n{text}\n", encoding="utf-8")
            (self.root / name).chmod(0o700)

    def asked(self) -> list[str]:
        return (self.root / "asked").read_text(encoding="utf-8").splitlines()

    def pin(self, digest: str) -> None:
        release.ZED.write_text(f'version = "1"\n[arm64]\nurl = "https://example.invalid/zed"\nsha256 = "{digest}"\n', encoding="utf-8")

    def test_the_editor_is_downloaded_and_can_be_started(self) -> None:
        directory = release.zed_directory("arm64")
        self.assertTrue(release.os.access(directory / "libexec/zed-editor", release.os.X_OK))
        self.assertEqual([path.name for path in directory.parent.iterdir()], ["zed.app"])
        self.assertEqual(self.asked(), ["https://example.invalid/zed"])

    def test_a_damaged_file_is_downloaded_again(self) -> None:
        self.damaged(2)
        self.assertTrue((release.zed_directory("arm64") / "libexec/zed-editor").exists())
        self.assertEqual(len(self.asked()), 3)

    def test_another_file_is_refused(self) -> None:
        self.pin("0" * 64)
        with self.assertRaises(release.subprocess.CalledProcessError):
            release.zed_directory("arm64")
        self.assertEqual(len(self.asked()), 4)

    def test_the_tracked_pin(self) -> None:
        config = release.tomllib.loads((release.job.MAINTENANCE_ROOT / "infra/live/zed.toml").read_text(encoding="utf-8"))
        for architecture in release.job.load_config()["architecture"]:
            self.assertRegex(config[architecture]["sha256"], "^[0-9a-f]{64}$")
            self.assertIn(f"/v{config['version']}/", config[architecture]["url"])


class BuildTest(unittest.TestCase):
    """What one job of the workflow does, without podman."""

    def setUp(self) -> None:
        self.results = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(release.job, "RESULT_ROOT", self.results))
        self.enterContext(patch.object(release.job, "host_architecture", return_value="arm64"))
        self.images = {"release-debian-13-arm64": {"installed": "1" * 64, "result": "2" * 64},
                       "release-debian-13-arm64-again": {"installed": "3" * 64, "result": "4" * 64}}
        self.enterContext(patch.object(release.job, "load_build", side_effect=lambda name: (
            {"images": self.images[name]}, self.results / name)))
        self.podman = self.enterContext(patch.object(release.job, "command"))
        self.steps: list[list[str]] = []
        self.different = False
        self.enterContext(patch.object(release.subprocess, "run", side_effect=self.step))

    def step(self, argv: list[str], *, check: bool) -> None:
        self.assertEqual(tuple(argv[:2]), release.PROGRAM)
        self.steps.append(argv[2:])
        if argv[2] == "start":
            (self.results / argv[3]).mkdir()
        if argv[2] == "compare" and self.different:
            raise release.subprocess.CalledProcessError(2, argv)

    def test_a_build_is_repeated_from_scratch_before_the_checks(self) -> None:
        release.build_and_check("debian-13", "arm64")
        name = "release-debian-13-arm64"
        self.assertEqual([step[:2] for step in self.steps if step[0] in ("start", "compare", "check")],
                         [["start", name], ["start", f"{name}-again"], ["compare", name], ["check", f"{name}-check"]])
        self.assertEqual([step[1] for step in self.steps if "--scratch" in step], [f"{name}-again"])
        scenarios = self.steps[-3][-1].split(",")
        self.assertIn("static", scenarios)
        self.assertFalse(set(scenarios) & set(release.HARDWARE))
        # only the build of the release is left:
        self.assertEqual([path.name for path in self.results.iterdir()], [name])
        self.podman.assert_called_once_with(["podman", "image", "rm", "3" * 64, "4" * 64])

    def test_an_image_which_both_builds_use_stays(self) -> None:
        self.images["release-debian-13-arm64-again"]["installed"] = "1" * 64
        release.build_and_check("debian-13", "arm64")
        self.podman.assert_called_once_with(["podman", "image", "rm", "4" * 64])

    def test_the_release_only_builds(self) -> None:
        release.build("debian-13", "arm64")
        self.assertEqual([step[0] for step in self.steps], ["start", "wait", "remove"])
        self.podman.assert_not_called()

    def test_the_throttled_checks_take_the_build_of_another_job(self) -> None:
        with patch.object(release, "received_build", return_value="release-debian-13-arm64") as received:
            release.check_throttled({"commit": COMMIT}, "debian-13", "arm64")
            received.assert_called_once_with({"commit": COMMIT}, "debian-13", "arm64")
        check = self.steps[0]
        self.assertEqual(check[:6], ["check", "release-debian-13-arm64-throttled-check", "--build", "release-debian-13-arm64",
                                     "--throttle", release.THROTTLE])
        self.assertEqual(set(release.hosted_scenarios()) - set(check[-1].split(",")), set(release.NOT_THROTTLED))
        self.assertNotIn("start", [step[0] for step in self.steps])

    def test_other_bytes_stop_the_job(self) -> None:
        self.different = True
        with self.assertRaises(release.subprocess.CalledProcessError):
            release.build_and_check("debian-13", "arm64")
        self.assertNotIn("check", [step[0] for step in self.steps])

    def test_a_runner_of_another_architecture_is_refused(self) -> None:
        with self.assertRaisesRegex(release.ReleaseError, "for amd64, but its runner is arm64"):
            release.build_and_check("debian-13", "amd64")
        self.assertEqual(self.steps, [])


class StepTest(unittest.TestCase):

    def test_only_the_publication_changes_github(self) -> None:
        environment = {"GITHUB_ACTIONS": "true", "GITHUB_SHA": COMMIT, "GITHUB_REPOSITORY": "owner/repository",
                       "GITHUB_RUN_ID": RUN, "GITHUB_RUN_ATTEMPT": "1"}
        source = {"commit": COMMIT, "base_commit": "b" * 40, "version": "8.0-r1-1"}
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        asset = directory / "xpra-1"
        asset.write_text("x", encoding="utf-8")
        server = FakeGitHub()
        github = release.GitHub
        with (patch.dict(release.os.environ, environment), patch.object(release.job, "source_identity", return_value=source),
              patch.object(release, "received_builds", return_value=[]), patch.object(release, "collect_assets", return_value=[asset]),
              patch.object(release, "GitHub", lambda repository: github(repository, server)), redirect_stdout(io.StringIO())):
            for step, releases in (("assemble", []), ("publish", ["standalone-8.0-r1-1"])):
                with self.subTest(step=step), patch.object(release.sys, "argv", ["release.py", step]):
                    self.assertEqual(release.main(), 0)
                    self.assertEqual([entry["tag_name"] for entry in server.releases], releases)
            with (patch.object(release.sys, "argv", ["release.py", "live"]), patch.object(release, "run_live") as live,
                  patch.dict(release.os.environ, {"XPRA_CI_ARCHITECTURE": "arm64", "XPRA_CI_LIVE_GATE": "live-rgb"})):
                # no token: it does not ask GitHub, not even whether the version is published already
                self.assertEqual(release.main(), 0)
                live.assert_called_once_with(source, "arm64", "live-rgb")
            with patch.dict(release.os.environ, {"XPRA_CI_DISTRO": "debian-13", "XPRA_CI_ARCHITECTURE": "arm64"}):
                for step, function, arguments in (("test", "build_and_check", ()), ("throttled", "check_throttled", (source, ))):
                    with (self.subTest(step=step), patch.object(release.sys, "argv", ["release.py", step]),
                          patch.object(release, function) as called):
                        self.assertEqual(release.main(), 0)
                        called.assert_called_once_with(*arguments, "debian-13", "arm64")
            for step in ("build", "assemble", "publish"):
                with (self.subTest(step=step), patch.object(release.sys, "argv", ["release.py", step]),
                      self.assertRaisesRegex(release.ReleaseError, "published already")):
                    release.main()


if __name__ == "__main__":
    unittest.main()
