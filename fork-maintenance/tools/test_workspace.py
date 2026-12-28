# Copyright (C) 2026 kogeler
"""Checkouts which share one computer: labels, cleanup, processors, the knowledge base, and no way around the module."""

from __future__ import annotations

import ast
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from unittest.mock import patch

import artifacts
import contrib
import knowledge
import workspace
from test_artifacts import RECORD

MAINTENANCE = Path(__file__).resolve().parents[1]
TOOLS = MAINTENANCE / "tools"


class FakePodman:
    """The objects of one computer, for the commands which find and remove them."""

    def __init__(self) -> None:
        self.objects: dict[str, dict[str, Any]] = {}

    def add(self, kind: str, stand: str, run: str = "", *, root: Path | None = None, running: bool = False,
            tags: Sequence[str] = (), parent: str = "", layers: Sequence[str] = (), labels: dict[str, str] | None = None) -> str:
        with patch.object(workspace, "ROOT", root or workspace.ROOT):
            labels = {**workspace.labels(stand, run), **(labels or {})}
        object_id = f"{len(self.objects) + 1:064x}"
        self.objects[object_id] = {"kind": kind, "labels": labels, "running": running, "tags": list(tags), "parent": parent, "layers": list(layers),
                                   "name": f"{kind}-{len(self.objects)}"}
        return object_id

    def find(self, kind: str, name: str) -> str:
        name = name.removeprefix("sha256:")
        return next((key for key, item in self.objects.items()
                     if item["kind"] == kind and (key == name or item["name"] == name or name in item["tags"])), "")

    def remove(self, kind: str, name: str) -> int:
        key = self.find(kind, name)
        if not key:
            return 1
        item = self.objects[key]
        if name in item["tags"] and len(item["tags"]) > 1:
            item["tags"].remove(name)
            return 0
        if any(other["parent"] == key for other in self.objects.values()):
            item["tags"] = []
            return 2
        del self.objects[key]
        return 0

    def __call__(self, argv: Sequence[str], **_options: Any) -> subprocess.CompletedProcess[str]:
        assert argv[0] == "podman", argv
        words = [word for word in argv[1:] if not word.startswith("--") or word == "--filter"]
        filters = [argv[index + 1].removeprefix("label=") for index, word in enumerate(argv) if word == "--filter"]
        output, code = "", 0
        kinds = {"ps": "container", "rm": "container"}
        kind = kinds.get(words[0], words[0])
        verb = {"ps": "ls", "rm": "rm"}.get(words[0]) or words[1]
        if verb == "ls":
            def matches(item: dict[str, Any]) -> bool:
                return all(item["labels"].get(key) == value if separator else key in item["labels"]
                           for key, separator, value in (text.partition("=") for text in filters))
            output = "".join(f"{key}\n" for key, item in self.objects.items() if item["kind"] == kind and matches(item))
        elif verb == "exists":
            code = 0 if self.find(kind, words[-1]) else 1
        elif verb == "inspect":
            key = self.find(kind, words[-1])
            code = 0 if key else 125
            if key:
                item = self.objects[key]
                output = json.dumps([{"Id": key, "Name": item["name"], "RepoTags": item["tags"], "Labels": item["labels"],
                                      "Config": {"Labels": item["labels"]}, "State": {"Running": item["running"]},
                                      "RootFS": {"Layers": item["layers"]}}])
        elif verb == "rm":
            names = words[1:] if words[0] == "rm" else words[2:]
            code = max(self.remove(kind, name) for name in names)
        else:
            raise AssertionError(f"unexpected Podman command: {argv}")
        if code and _options.get("check", True):
            raise RuntimeError(f"{argv}: {code}")
        return subprocess.CompletedProcess(list(argv), code, output, "")


class IdentityTest(unittest.TestCase):
    def test_a_frozen_copy_of_the_tools_belongs_to_its_checkout(self) -> None:
        root = Path("/work/checkout")
        frozen = root / ".artifacts/fork-maintenance/live-results/run/inputs/harness/tools/workspace.py"
        self.assertEqual(workspace.checkout_of(root / "fork-maintenance/tools/workspace.py"), root)
        self.assertEqual(workspace.checkout_of(frozen), root)
        self.assertEqual(workspace.ROOT, MAINTENANCE.parent)

    def test_every_checkout_has_its_own_identity(self) -> None:
        self.assertRegex(workspace.identifier(), workspace.IDENTIFIER_RE)
        self.assertNotEqual(workspace.identifier(Path("/a")), workspace.identifier(Path("/b")))

    def test_an_object_is_created_only_with_the_labels_of_this_checkout(self) -> None:
        own = workspace.labels("live", "run", {"role": "server"})
        argv = workspace.create("network create", own)
        self.assertEqual(argv[:3], ["podman", "network", "create"])
        self.assertIn(f"{workspace.WORKSPACE}={workspace.identifier()}", argv)
        self.assertIn(f"{workspace.RUN_NAME}=run", argv)
        for verb, labels in (("run", {}), ("run", {**own, workspace.WORKSPACE: "0" * 12}),
                             ("run", {workspace.WORKSPACE: workspace.identifier()}), ("exec", own)):
            with self.subTest(verb=verb, labels=labels), self.assertRaises(workspace.WorkspaceError):
                workspace.create(verb, labels)

    def test_names_do_not_repeat(self) -> None:
        self.assertEqual(len({workspace.object_name("live", "server") for _ in range(100)}), 100)


class TwoCheckouts(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "main"
        self.other = self.repo.parent / "other"
        for argv in (("init", "-q", "-b", "develop", str(self.repo)),
                     ("-C", str(self.repo), "-c", "user.name=T", "-c", "user.email=t@example.invalid",
                      "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "base"),
                     ("-C", str(self.repo), "worktree", "add", "-q", "-b", "other", str(self.other))):
            subprocess.run(("git", *argv), check=True)
        self.podman = FakePodman()
        run = workspace.command
        self.enterContext(patch.object(workspace, "ROOT", self.repo))
        self.enterContext(patch.object(workspace, "command", side_effect=lambda argv, **options: (
            self.podman if argv[0] == "podman" else run)(argv, **options)))

    def call(self, function: Any, repo: Path) -> tuple[int, str]:
        with patch.object(workspace, "ROOT", repo), contextlib.redirect_stdout(io.StringIO()) as output:
            return function(repo), output.getvalue()

    def fill(self, root: Path, run: str = "same") -> list[str]:
        base = self.podman.add("image", "xpra-standalone", root=root, tags=("a", "b"))
        return [self.podman.add("container", "live", run, root=root, running=True), self.podman.add("network", "live", run, root=root),
                base, self.podman.add("image", "xpra-standalone", root=root, parent=base)]


class CleanupTest(TwoCheckouts):
    def test_equal_names_in_two_checkouts_do_not_meet(self) -> None:
        self.fill(self.repo)
        theirs = self.fill(self.other)
        stranger = self.podman.add("container", "live", "same", labels={workspace.WORKSPACE: ""})
        code, output = self.call(workspace.clean, self.repo)
        self.assertEqual((code, output), (0, "removed=4\n"))
        self.assertCountEqual(self.podman.objects, [*theirs, stranger])

    def test_an_unfinished_job_keeps_its_objects_and_the_images(self) -> None:
        kept = self.fill(self.repo)
        leftover = self.podman.add("container", "live", "gone")
        other_stand = self.podman.add("container", "xpra-standalone", "same")
        record = contrib.cleanup_state_root(self.repo) / "jobs/live/same.owner.json"
        record.parent.mkdir(mode=0o700, parents=True)
        for path in record.relative_to(self.repo).parents:
            (self.repo / path).chmod(0o700)
        record.write_text("{}\n", encoding="utf-8")
        _code, output = self.call(workspace.clean, self.repo)
        self.assertIn("removed=2", output)
        self.assertEqual(output.count("kept for a job"), 4)
        self.assertCountEqual(self.podman.objects, kept)
        self.assertNotIn(leftover, self.podman.objects)
        self.assertNotIn(other_stand, self.podman.objects)

    def test_an_image_which_others_use_is_named(self) -> None:
        image = self.podman.add("image", "live", tags=("tag",))
        self.podman.add("image", "live", root=self.other, parent=image)
        code, output = self.call(workspace.clean, self.repo)
        self.assertEqual(code, 1)
        self.assertIn("still in use", output)

    def test_orphans_are_the_objects_of_checkouts_which_are_gone(self) -> None:
        present = self.fill(self.repo) + self.fill(self.other)
        gone = self.repo.parent / "gone"
        self.podman.add("image", "live", root=gone)
        self.podman.add("container", "live", "x", root=gone)
        running = self.podman.add("container", "live", "x", root=self.repo.parent / "running", running=True)
        with self.assertRaisesRegex(workspace.WorkspaceError, "main checkout only"):
            self.call(workspace.orphans, self.other)
        code, output = self.call(workspace.orphans, self.repo)
        self.assertCountEqual(self.podman.objects, [*present, running])
        self.assertEqual(code, 1)
        self.assertIn("left alone", output)
        self.assertIn("orphans=2", output)
        # removing the worktree makes an orphan of what it left behind:
        subprocess.run(("git", "-C", str(self.repo), "worktree", "remove", "--force", str(self.other)), check=True)
        self.podman.objects = {key: {**item, "running": False} for key, item in self.podman.objects.items()}
        self.assertEqual(self.call(workspace.orphans, self.repo)[0], 0)
        self.assertCountEqual(self.podman.objects, present[:4])

    def test_the_filesystem_cleanup_sees_only_this_checkout(self) -> None:
        self.fill(self.repo, "mine-1")
        self.fill(self.other, "mine-2")
        self.assertEqual(artifacts.podman_identities(), {"upstream": set(), "live": {"mine-1"}, "standalone": set()})
        self.assertEqual(len(contrib.runtime_cycle_blockers("mine")), 2)
        self.podman.add("container", "somebody", "mine-3")
        with self.assertRaisesRegex(contrib.ContribError, "unknown stand"):
            artifacts.podman_identities()

    def test_a_container_with_running_programs_needs_more_than_one_call(self) -> None:
        container = self.podman.add("container", "live", "gone", running=True)
        calls = []

        def podman(argv: Sequence[str], **options: Any) -> subprocess.CompletedProcess[str]:
            calls.append(list(argv))
            if argv[1] == "rm" and len(calls) < 6:
                return subprocess.CompletedProcess(argv, 125, "", "removing exec sessions")
            return self.podman(argv, **options)

        with patch.object(workspace.time, "sleep"):
            workspace.remove_container(container, podman)
            self.assertNotIn(container, self.podman.objects)
            calls.clear()
            stuck = self.podman.add("container", "live", "stuck")
            with self.assertRaisesRegex(workspace.WorkspaceError, "exec sessions"):
                workspace.remove_container(stuck, lambda argv, **options: subprocess.CompletedProcess(
                    argv, 125 if argv[1] == "rm" else 0, "", "removing exec sessions"))
            # another process has removed it meanwhile:
            workspace.remove_container("f" * 64, self.podman)

    def test_an_object_which_disappears_meanwhile_is_not_an_error(self) -> None:
        found = self.fill(self.repo)
        listing = self.podman.__call__
        with patch.object(workspace, "command", side_effect=lambda argv, **options: (
                self.podman.objects.pop(found[0], None) if argv[1:3] == ["container", "inspect"] else None,
                listing(argv, **options))[1]):
            self.assertEqual([item.kind for item in workspace.objects(workspace.filters())], ["network", "image", "image"])


HOLD = """
import sys, time
sys.path.insert(0, {tools!r})
import workspace, os, subprocess
from pathlib import Path
fds = workspace.reserve_processors({count}, Path({directory!r}))
{then}
"""


class ProcessorsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory())) / "locks"
        self.available = sorted(os.sched_getaffinity(0))
        if len(self.available) < 4:
            self.skipTest("needs four processors")

    def hold(self, count: int, then: str = "time.sleep(60)") -> tuple[subprocess.Popen[str], set[int]]:
        script = HOLD.format(tools=str(TOOLS), count=count, directory=str(self.directory), then=then)
        process = subprocess.Popen([sys.executable, "-B", "-c", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(process.communicate)
        self.addCleanup(process.kill)
        assert process.stdout is not None
        line = process.stdout.readline()
        return process, set(map(int, line.strip().removeprefix("processors=").split(","))) if line else set()

    def test_two_reservations_have_different_processors(self) -> None:
        first, one = self.hold(2)
        _second, two = self.hold(2)
        self.assertEqual((len(one), len(two), one & two), (2, 2, set()))
        self.assertEqual(os.sched_getaffinity(first.pid), one)

    def test_too_few_free_processors_are_refused_at_once(self) -> None:
        self.hold(len(self.available) - 1)
        begun = time.monotonic()
        refused, _none = self.hold(2)
        self.assertEqual(refused.wait(timeout=20), 1)
        assert refused.stderr is not None
        self.assertIn("only 1 of", refused.stderr.read())
        self.assertLess(time.monotonic() - begun, 15)
        # the refused one kept nothing:
        self.assertEqual(len(self.hold(1)[1]), 1)

    def test_a_killed_job_frees_its_processors(self) -> None:
        everything = len(self.available)
        first, _all = self.hold(everything)
        first.kill()
        first.wait()
        self.assertEqual(len(self.hold(everything)[1]), everything)

    def test_the_reservation_lives_as_long_as_the_last_process_which_got_it(self) -> None:
        everything = len(self.available)
        first, _all = self.hold(everything, "p = subprocess.Popen(['sleep', '60'], pass_fds=fds); print(p.pid, flush=True)")
        assert first.stdout is not None
        child = int(first.stdout.readline())
        first.wait()
        self.assertEqual(os.sched_getaffinity(child), set(self.available))
        self.assertEqual(self.hold(1)[1], set())
        os.kill(child, 9)
        for _attempt in range(100):
            if held := self.hold(1)[1]:
                break
            time.sleep(0.05)
        self.assertEqual(len(held), 1)

    def test_a_suite_hands_its_reservation_to_its_jobs(self) -> None:
        with patch.object(workspace, "processor_directory", return_value=self.directory):
            self.assertEqual(workspace.processors(None), ())
            before = os.sched_getaffinity(0)
            with contextlib.redirect_stdout(io.StringIO()):
                descriptors = workspace.processors(2)
            try:
                handed = workspace.inherit(descriptors)
                self.assertEqual(handed["pass_fds"], descriptors)
                with patch.dict(os.environ, handed["env"]):
                    # a job of the suite does not reserve again, and does not hand it to anything by accident
                    self.assertEqual(workspace.processors(2), descriptors)
                    self.assertNotIn(workspace.PROCESSOR_LOCKS, os.environ)
                with patch.dict(os.environ, {workspace.PROCESSOR_LOCKS: "0"}), self.assertRaises((workspace.WorkspaceError, OSError)):
                    workspace.processors(2)
            finally:
                os.sched_setaffinity(0, before)
                for descriptor in descriptors:
                    os.close(descriptor)


WRITE_RECORD = """
import sys
sys.path.insert(0, {tools!r})
from pathlib import Path
import knowledge, workspace
repo = workspace.main_checkout(Path({root!r}))
for number in range(8):
    path = knowledge.new_record(repo, f"{name}-{{number}}")
    with knowledge.exclusive(repo / ".artifacts/fork-maintenance"):
        path.write_text({record!r})
"""


class KnowledgeBaseTest(TwoCheckouts):
    def test_worktrees_write_into_the_one_base(self) -> None:
        self.assertEqual(workspace.main_checkout(self.other), self.repo)
        (self.repo / ".artifacts").mkdir(mode=0o700)
        writers = [subprocess.Popen([sys.executable, "-B", "-c", WRITE_RECORD.format(
            tools=str(TOOLS), root=str(root), name=root.name, record=RECORD)]) for root in (self.repo, self.other)]
        self.assertEqual([writer.wait(timeout=60) for writer in writers], [0, 0])
        self.assertEqual(knowledge.write_index(self.repo), 16)
        self.assertEqual(knowledge.inspect(contrib.cleanup_state_root(self.repo))[1], ())
        self.assertFalse((self.other / ".artifacts").exists())

    def test_the_registry_waits_for_another_writer(self) -> None:
        state = contrib.cleanup_state_root(self.repo)
        state.parent.mkdir(mode=0o700)
        knowledge.new_record(self.repo, "one").write_text(RECORD, encoding="utf-8")
        script = (f"import sys; sys.path.insert(0, {str(TOOLS)!r}); import knowledge; from pathlib import Path; "
                  f"print(knowledge.write_index(Path({str(self.repo)!r})), flush=True)")
        with knowledge.exclusive(state):
            writer = subprocess.Popen([sys.executable, "-B", "-c", script], stdout=subprocess.PIPE, text=True)
            self.addCleanup(writer.communicate)
            with self.assertRaises(subprocess.TimeoutExpired):
                writer.wait(timeout=1)
            # the other writer finishes its record under the lock:
            (state / "knowledge/sessions/two.md").write_text(RECORD, encoding="utf-8")
        self.assertEqual(writer.wait(timeout=20), 0)
        self.assertEqual(knowledge.inspect(state)[1], ())

    def test_nothing_survives_in_a_closed_worktree(self) -> None:
        (self.other / ".gitignore").write_text("/.artifacts/\n", encoding="utf-8")
        state = contrib.cleanup_state_root(self.other)
        with patch.object(workspace, "ROOT", self.other), patch.object(contrib, "validate_cleanup_host"):
            self.assertEqual(artifacts.operate(self.other, "plan", scope=artifacts.CLOSE).blocked, ())
            record = state / "knowledge/sessions/mine.md"
            record.parent.mkdir(mode=0o700, parents=True)
            record.write_text(RECORD, encoding="utf-8")
            blocked = dict(artifacts.operate(self.other, "plan", scope=artifacts.CLOSE).blocked)
        self.assertIn("in the main checkout", blocked["knowledge/sessions/mine.md"])


CREATING = {"run", "create", "build", "commit", "import", "load", "pull", "kube", "play", "compose"}
GROUPS = {"container", "image", "network", "pod", "volume", "secret", "manifest"}
# the wrapper which runs what the checks of the executable ask inside of their containers:
WRAPPERS = {("infra/standalone/checks/lab.py", "podman")}


def creates(words: list[str | None]) -> bool:
    """These first arguments of Podman make an object, or nobody can tell."""
    if not words or words[0] is None:
        return words[1:] not in (["inspect"], ["exists"])
    return words[0] in CREATING or words[0] in GROUPS and (len(words) < 2 or words[1] is None or words[1] in CREATING)


def bypasses(source: str, name: str) -> list[str]:
    """Places which create an object of Podman without the module of this checkout."""
    found = []

    def words(nodes: Sequence[ast.expr]) -> list[str | None]:
        return [node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None for node in nodes[:2]]

    def visit(node: ast.AST, function: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name
        if isinstance(node, (ast.List, ast.Tuple)) and node.elts and words(node.elts[:1]) == ["podman"]:
            if creates(words(node.elts[1:3])) and (name, function) not in WRAPPERS:
                found.append(f"{name}:{node.lineno}")
        if isinstance(node, ast.Call):
            called = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if called == "podman" and creates(words(node.args[:2])):
                found.append(f"{name}:{node.lineno}")
        for child in ast.iter_child_nodes(node):
            visit(child, function)

    visit(ast.parse(source), "")
    return found


class BypassTest(unittest.TestCase):
    def test_every_object_is_created_through_the_module(self) -> None:
        found = []
        for path in sorted((*(MAINTENANCE / "tools").rglob("*.py"), *(MAINTENANCE / "infra").rglob("*.py"))):
            if path.name.startswith("test_") or path == TOOLS / "workspace.py":
                continue
            text = path.read_text(encoding="utf-8")
            if path == TOOLS / "downloads.py":
                # a pinned base image is the same one for every checkout, and belongs to none of them
                text = text.replace('"podman", "pull"', '"podman", "tag"')
            found += bypasses(text, path.relative_to(MAINTENANCE).as_posix())
        shell = re.compile(r"(?:podman|\$\(PODMAN\)|docker)\"?\s+(?:(?:container|image|network|pod|volume)\s+)?(?:run|create|build|pull)\b")
        workflows = (MAINTENANCE.parent / ".github" / "workflows").glob("*.yml")
        for path in (MAINTENANCE / "Makefile", *(MAINTENANCE / "infra").rglob("Makefile"), *(MAINTENANCE / "infra").rglob("*.sh"),
                     *(MAINTENANCE / "bin").iterdir(), *workflows):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                if shell.search(line):
                    found.append(f"{path.name}:{number}")
        self.assertEqual(found, [])

    def test_the_search_finds_each_way_to_create_one(self) -> None:
        for text in ('run(["podman", "run", image])', 'argv = ["podman", "network", "create", name]', 'podman("build", "-")',
                     'lab.podman("run", "-d")', '["podman", verb]', '["podman", *arguments]', '["podman", "volume", "create"]',
                     '["podman"]', 'podman(*arguments)'):
            with self.subTest(text=text):
                self.assertEqual(bypasses(text, "x.py"), ["x.py:1"])
        for text in ('["podman", "ps", "--all"]', 'podman("exec", "-i", name)', '["podman", kind, "inspect", name]', '["podman", "network", "rm", name]'):
            with self.subTest(text=text):
                self.assertEqual(bypasses(text, "x.py"), [])


if __name__ == "__main__":
    unittest.main()
