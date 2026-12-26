#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""Unit tests for the standalone build; the build itself is tested by the scenarios below `checks/`."""

from __future__ import annotations

import argparse
import fcntl
import gzip
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import job
import outdated
import tomllib

ROOT = Path(__file__).resolve().parent
WRAPPER = ROOT.parent.parent / "bin" / "xpra"


def quiet(function, *arguments):
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        return function(*arguments)


def executable(files: dict[str, bytes], *, member: tarfile.TarInfo | None = None) -> bytes:
    """The layout which scie-jump gives to a file: its program, a zip with the tree, a JSON manifest."""
    tree = io.BytesIO()
    with tarfile.open(fileobj=tree, mode="w") as archive:
        for name, data in files.items():
            info = tarfile.TarInfo("./" + name)
            info.size, info.mode = len(data), 0o644
            archive.addfile(info, io.BytesIO(data))
        if member:
            archive.addfile(member)
    payload = gzip.compress(tree.getvalue(), mtime=0)
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        archive.writestr("xpra.tar.gz", payload)
    lift = {"scie": {"lift": {"files": [
        {"name": "xpra.tar.gz", "size": len(payload), "hash": hashlib.sha256(payload).hexdigest()},
        {"name": "scie-tote", "size": len(packed.getvalue()), "hash": hashlib.sha256(packed.getvalue()).hexdigest()},
    ]}, "jump": {"size": 4}}}
    return b"JUMP" + packed.getvalue() + json.dumps(lift, separators=(",", ":")).encode()


class ConfigTest(unittest.TestCase):

    def test_tracked_configuration(self) -> None:
        config = job.load_config()
        self.assertEqual(sorted(config["distro"]), ["debian-13", "ubuntu-26.04"])
        for entry in config["runtime"]:
            with self.subTest(purpose=entry["purpose"]):
                self.assertLessEqual(set(entry["roles"]), {"server", "client"})
                self.assertLessEqual(set(entry), {"purpose", "roles", "required", "packages", "only", "without", "brings_python", "probe"})
                self.assertEqual("probe" in entry, not entry.get("required"))
                # the document tells what an optional package is for:
                self.assertNotEqual(bool(entry.get("required")), bool(entry.get("without")))
                self.assertTrue(entry["packages"] or set(entry["only"]) == set(config["distro"]))

    def test_unpinned_inputs_are_refused(self) -> None:
        text = (ROOT / "distros.toml").read_text(encoding="utf-8")
        for old, new in (("https://github.com/a-scie", "http://github.com/a-scie"), ('sha256 = "9a6f', 'sha256 = "'),
                         ("ubuntu@sha256:a8", "ubuntu:26.04"), ("20261226T000000Z", "latest"), ("schema = 1", "schema = 2")):
            with self.subTest(old=old), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "distros.toml"
                self.assertIn(old, text)
                path.write_text(text.replace(old, new, 1), encoding="utf-8")
                with self.assertRaises(job.JobError):
                    job.load_config(path)

    def test_package_lists(self) -> None:
        required = job.runtime_packages("debian-13", "server", optional=False)
        everything = job.runtime_packages("debian-13", "server")
        self.assertLess(set(required), set(everything))
        self.assertIn("libx264-164", everything)
        self.assertNotIn("libx264-165", everything)
        self.assertNotIn("openssh-client", everything)
        # the clean systems prove that no Python of the system is needed:
        self.assertEqual(set(everything) - set(job.runtime_packages("debian-13", "server", clean=True)),
                         {"ibus", "gir1.2-ibus-1.0"})

    def test_the_document_has_the_current_packages(self) -> None:
        text = job.DOCUMENT.read_text(encoding="utf-8")
        generated = text.split(job.DOCUMENT_BEGIN)[1].split(job.DOCUMENT_END)[0]
        self.assertEqual(generated.strip(), job.package_document().strip(), "run make standalone-document")

    def test_host_distribution(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "os-release"
            path.write_text('ID=debian\nVERSION_ID="13"\n', encoding="utf-8")
            self.assertEqual(job.host_distro(path), "debian-13")
            path.write_text('ID=debian\nVERSION_ID="12"\nPRETTY_NAME="Debian 12"\n', encoding="utf-8")
            with self.assertRaisesRegex(job.JobError, "Debian 12.*DISTRO="):
                job.host_distro(path)

    def test_python_packages_are_locked(self) -> None:
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        names = {package["name"] for package in tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))["package"]}
        wanted = [*project["project"]["dependencies"], *project["dependency-groups"]["build"]]
        self.assertLessEqual({name.split("<")[0] for name in wanted}, names)
        # the lock decides about versions; the one exception is explained in the file:
        self.assertEqual([name for name in wanted if not name.replace("-", "").isalnum()],
                         ["pyopengl<4", "pyopengl-accelerate<4"])

    def test_control_paths_are_not_the_product(self) -> None:
        self.assertFalse(job.product_path("fork-maintenance/Makefile"))
        self.assertFalse(job.product_path("AGENTS.md"))
        self.assertTrue(job.product_path("xpra/__init__.py"))
        self.assertTrue(job.product_path(".github-other"))


class ResultTest(unittest.TestCase):

    def setUp(self) -> None:
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.record = {"build": {"executable": "xpra-1", "commit": "a" * 40}}
        self.files = {"bin/xpra": b"script", "python/lib/__pycache__/a.pyc": b"bytecode"}
        self.manifest = {**self.record["build"], "links": {}, "files": {
            "bin/xpra": {"sha256": hashlib.sha256(b"script").hexdigest(), "mode": "0644"}}}

    def write(self, data: bytes) -> None:
        (self.directory / "xpra-1").write_bytes(data)
        (self.directory / "manifest.json").write_text(json.dumps(self.manifest), encoding="utf-8")

    def test_matching_result(self) -> None:
        self.write(executable(self.files))
        self.assertEqual(job.validate_build(self.directory, self.record), self.manifest)

    def test_other_contents_are_refused(self) -> None:
        for files in ({**self.files, "bin/xpra": b"other"}, {**self.files, "extra": b""}, {}):
            with self.subTest(files=files):
                self.write(executable(files))
                with self.assertRaisesRegex(job.JobError, "differs from its manifest"):
                    job.validate_build(self.directory, self.record)

    def test_damaged_and_unsafe_payloads(self) -> None:
        data = bytearray(executable(self.files))
        data[60] ^= 1
        self.write(bytes(data))
        with self.assertRaises((job.JobError, zipfile.BadZipFile, *job.EXPECTED_ERRORS)):
            job.validate_build(self.directory, self.record)
        device = tarfile.TarInfo("device")
        device.type = tarfile.CHRTYPE
        for member, message in ((tarfile.TarInfo("../escape"), "unsafe"), (device, "unsupported")):
            self.write(executable(self.files, member=member))
            with self.assertRaisesRegex(job.JobError, message):
                job.validate_build(self.directory, self.record)

    def test_foreign_manifest_and_files(self) -> None:
        self.write(executable(self.files))
        with self.assertRaisesRegex(job.JobError, "does not belong"):
            job.validate_build(self.directory, {"build": {"executable": "xpra-1", "commit": "b" * 40}})
        (self.directory / "more").touch()
        with self.assertRaisesRegex(job.JobError, "unexpected set"):
            job.validate_build(self.directory, self.record)


class LifecycleTest(unittest.TestCase):
    """Real background processes, whose program stands in for podman."""

    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        state = root / ".artifacts" / "fork-maintenance" / "standalone"
        for name, value in (("STATE_ROOT", state), ("RUN_ROOT", state / "runs"), ("RESULT_ROOT", state / "results"),
                            ("LOCAL_ROOT", state / "local"), ("LOCK", state / ".lifecycle.lock")):
            self.enterContext(patch.object(job, name, value))
        self.enterContext(patch.object(job, "remove_containers"))
        os.umask(0o077)
        self.build = {"id": "1" * 64, "version": "8.0-r1-1", "commit": "a" * 40, "distro": "debian-13", "executable": "xpra-1"}
        self.record = {"kind": "build", "build": self.build, "source": {}, "scratch": False}
        files = {"bin/xpra": b"script"}
        manifest = {**self.build, "links": {}, "files": {
            "bin/xpra": {"sha256": hashlib.sha256(b"script").hexdigest(), "mode": "0644"}}}
        self.program = (
            "import pathlib, sys; run = pathlib.Path(sys.argv[1]); out = run / 'out'; out.mkdir(); "
            f"(out / 'xpra-1').write_bytes({executable(files)!r}); (out / 'manifest.json').write_text({json.dumps(manifest)!r}); "
            "(run / 'images.json').write_text('{}'); (run / 'images.json').chmod(0o600)")

    def launch(self, name: str, record: dict | None = None, program: str = "") -> None:
        quiet(job.launch, name, record or self.record,
              [sys.executable, "-c", program or self.program, str(job.RUN_ROOT / name)])

    @staticmethod
    def names(**values) -> argparse.Namespace:
        return argparse.Namespace(**values)

    def test_a_build_is_collected_and_removed(self) -> None:
        self.launch("one")
        self.assertEqual(quiet(job.wait, self.names(name="one")), 0)
        payload, directory = job.load_build("one")
        self.assertEqual(payload["build"], self.build)
        self.assertTrue(os.access(directory / "xpra-1", os.X_OK))
        with self.assertRaisesRegex(job.JobError, "already collected"):
            quiet(job.collect, self.names(name="one"))
        with self.assertRaisesRegex(job.JobError, "already used"):
            self.launch("one")
        quiet(job.remove, self.names(name="one"))
        self.assertFalse((job.RUN_ROOT / "one").exists())
        (directory / "xpra-1").write_bytes(b"changed")
        with self.assertRaisesRegex(job.JobError, "changed after"):
            job.load_build("one")

    def test_a_failed_build_keeps_its_log_only(self) -> None:
        self.launch("bad", program=self.program + "; print('why'); sys.exit(3)")
        self.assertEqual(quiet(job.wait, self.names(name="bad")), 1)
        self.assertEqual({path.name for path in (job.RESULT_ROOT / "bad").iterdir()}, {"status.json", "job.log"})
        with self.assertRaisesRegex(job.JobError, "not a successful build"):
            job.load_build("bad")

    def test_uncollected_and_running_jobs(self) -> None:
        self.launch("slow", program="import time; time.sleep(60)")
        with self.assertRaisesRegex(job.JobError, "is running"):
            quiet(job.collect, self.names(name="slow"))
        with self.assertRaisesRegex(job.JobError, "not collected"):
            quiet(job.remove, self.names(name="slow"))
        quiet(job.abort, self.names(name="slow"))
        self.assertFalse((job.RUN_ROOT / "slow").exists())

    def test_comparison_needs_a_build_from_scratch(self) -> None:
        for name, scratch in (("one", False), ("two", False), ("three", True)):
            self.launch(name, {**self.record, "scratch": scratch})
            quiet(job.wait, self.names(name=name))
        with self.assertRaisesRegex(job.JobError, "from scratch"):
            job.compare(self.names(name="one", other="two"))
        self.assertEqual(quiet(job.compare, self.names(name="one", other="three")), 0)

    def local(self) -> int:
        with patch.object(job, "build_record", return_value=self.record), patch.object(
                job, "launch_build", side_effect=self.launch):
            return quiet(job.local, self.names(distro="debian-13"))

    def test_local_build_is_replaced_and_leaves_nothing_else(self) -> None:
        self.assertEqual(self.local(), 0)
        self.assertEqual({path.name for path in job.LOCAL_ROOT.iterdir()}, {"xpra", "build.json"})
        self.assertEqual([*job.RUN_ROOT.iterdir(), *job.RESULT_ROOT.iterdir()], [])
        with patch.object(job, "launch", side_effect=AssertionError("it is up to date")):
            self.assertEqual(self.local(), 0)
        (job.LOCAL_ROOT / "xpra").write_bytes(b"changed")
        self.assertEqual(self.local(), 0)
        self.assertNotEqual((job.LOCAL_ROOT / "xpra").read_bytes(), b"changed")

    def test_local_build_continues_after_an_interruption(self) -> None:
        name = "local-" + "1" * 16
        self.launch(name)
        with patch.object(job, "launch", side_effect=AssertionError("it runs already")):
            self.assertEqual(self.local(), 0)
        self.assertTrue((job.LOCAL_ROOT / "xpra").exists())

    def test_invalid_names(self) -> None:
        for name in ("../x", "", ".hidden", "a/b"):
            with self.subTest(name=name), self.assertRaises(job.JobError):
                job.validate_name(name)


class CacheTest(unittest.TestCase):
    """The program which runs at the start of the bundled Python."""

    def setUp(self) -> None:
        self.cache = Path(self.enterContext(tempfile.TemporaryDirectory())) / "xpra"
        self.current, self.old = (self.version(character) for character in "ab")
        past = time.time() - 3600
        os.utime(self.old, (past, past))

    def version(self, character: str) -> Path:
        path = self.cache / (character * 64)
        (path / "xpra.tar.gz").mkdir(parents=True)
        return path

    def start(self, code: str = "print(sorted(k for k in os.environ if 'SCIE' in k), sys.prefix)", *, user: bool = True) -> str:
        python = self.current / "xpra.tar.gz/python/bin/python3.14"
        script = (f"import sys; sys.executable = {str(python)!r}; "
                  f"exec(open({str(ROOT / 'bundle/sitecustomize.py')!r}).read()); {code}")
        environment = {**os.environ, **({"SCIE": "/x", "SCIE_ARGV0": "xpra", "SCIE_BOOT": "cups-backend"} if user else {})}
        return subprocess.run([sys.executable, "-c", script], env=environment, check=True, text=True, capture_output=True).stdout

    def test_environment_and_prefix(self) -> None:
        self.assertEqual(self.start(), "[] /usr\n")

    def test_an_unused_version_is_removed(self) -> None:
        (self.cache / "menu-icons").mkdir()
        interrupted = self.cache / f".old-{'c' * 64}-12"
        interrupted.mkdir()
        self.start()
        self.assertEqual({path.name for path in self.cache.iterdir()}, {self.current.name, "menu-icons"})

    def test_a_used_version_stays(self) -> None:
        lock = os.open(self.old / "in-use.lock", os.O_RDWR | os.O_CREAT)
        self.addCleanup(os.close, lock)
        past = time.time() - 3600
        os.utime(self.old, (past, past))
        fcntl.flock(lock, fcntl.LOCK_SH)
        self.start()
        self.assertTrue(self.old.exists())
        fcntl.flock(lock, fcntl.LOCK_UN)
        self.start()
        self.assertFalse(self.old.exists())

    def test_a_process_holds_its_own_version_until_the_end(self) -> None:
        probe = (f"import subprocess; print(subprocess.run(['flock', '-n', '-x', {str(self.current / 'in-use.lock')!r}, 'true'])"
                 ".returncode)")
        self.assertEqual(self.start(probe), "1\n")
        self.assertEqual(subprocess.run(["flock", "-n", "-x", self.current / "in-use.lock", "true"], check=False).returncode, 0)

    def test_a_new_version_and_other_starts_remove_nothing(self) -> None:
        self.start(user=False)
        self.assertTrue(self.old.exists())
        os.utime(self.old)
        self.start()
        self.assertTrue(self.old.exists())

    def test_nothing_happens_outside_of_the_cache(self) -> None:
        self.current = self.current.rename(self.cache / "elsewhere")
        self.start()
        self.assertTrue(self.old.exists())
        self.assertFalse((self.current / "in-use.lock").exists())


class BundleTest(unittest.TestCase):

    def setUp(self) -> None:
        self.prefix = Path(self.enterContext(tempfile.TemporaryDirectory())) / "tree"
        spec = importlib.util.spec_from_file_location("bundle_program", ROOT / "bundle/bundle.py")
        self.bundle = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, {"PREFIX": str(self.prefix), "SOURCE_DATE_EPOCH": "0"}):
            spec.loader.exec_module(self.bundle)

    def test_scripts_find_the_interpreter_next_to_them(self) -> None:
        script = self.prefix / "bin/xpra"
        script.parent.mkdir(parents=True)
        script.write_text("#!/usr/bin/env python3\nimport sys\nprint(sys.argv[1:])\n", encoding="utf-8")
        script.chmod(0o755)
        interpreter = self.prefix / "python/bin/python3.14"
        interpreter.parent.mkdir(parents=True)
        interpreter.symlink_to(sys.executable)
        self.bundle.relative_scripts()
        moved = self.prefix.rename(self.prefix.with_name("other place"))
        link = moved.with_name("link")
        link.symlink_to(moved / "bin/xpra")
        for path in (moved / "bin/xpra", link):
            self.assertEqual(subprocess.run([path, "a b", "c"], check=True, text=True, capture_output=True).stdout, "['a b', 'c']\n")

    def test_the_place_of_the_build_is_refused(self) -> None:
        self.prefix.mkdir()
        (self.prefix / "clean").write_text("relative", encoding="utf-8")
        self.bundle.check_paths()
        (self.prefix / "dirty").write_text(f"x{self.prefix}/bin", encoding="utf-8")
        with self.assertRaisesRegex(SystemExit, "dirty"):
            self.bundle.check_paths()

    def test_modes_do_not_depend_on_the_umask(self) -> None:
        for name, mode in (("program", 0o700), ("text", 0o600)):
            (self.prefix / "a").mkdir(parents=True, exist_ok=True, mode=0o700)
            (self.prefix / "a" / name).touch()
            (self.prefix / "a" / name).chmod(mode)
        self.bundle.normalize_modes()
        modes = {path.name: path.stat().st_mode & 0o777 for path in self.prefix.rglob("*")}
        self.assertEqual(modes, {"a": 0o755, "program": 0o755, "text": 0o644})


class OutdatedTest(unittest.TestCase):

    def run_with(self, *, pypi: str = "", python: str = "", known: str = "") -> tuple[int, str]:
        lock = {p["name"]: p["version"] for p in tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))["package"]}
        current = outdated.pinned(job.load_config(), (ROOT / "uv-requirements.txt").read_text(encoding="utf-8"))

        def get(url: str, data: bytes | None):
            if url == outdated.OSV:
                queries = json.loads(data)["queries"]
                self.assertEqual({key for query in queries for key in query}, {"package", "version"})
                return {"results": [{"vulns": [{"id": "X-1"}]} if q["package"]["name"] == known else {} for q in queries]}
            if "pypi.org" in url:
                name = url.split("/")[-2]
                return {"info": {"version": "999" if name == pypi else lock.get(name, current["uv"])}}
            if "python-build-standalone" in url:
                return {"assets": [{"name": f"cpython-{v}+2-x"} for v in ("3.15.9", python or current["python"])]}
            if "gitlab" in url:
                return [{"tag_name": v} for v in ("0.20.3", "0.19.9-rc1", current["wlroots"], "0.19.1")]
            return {"tag_name": "v" + current["scie_jump" if "jump" in url else "html5"]}

        output = io.StringIO()
        with redirect_stdout(output):
            return outdated.main(get), output.getvalue()

    def test_everything_is_new(self) -> None:
        code, text = self.run_with()
        self.assertEqual(code, 0)
        self.assertIn(" 0 older, 0 vulnerable", text)

    def test_older_versions_are_named(self) -> None:
        code, text = self.run_with(pypi="pillow", python="3.14.99")
        self.assertEqual(code, 0)
        self.assertRegex(text, r"pillow \S+ -> 999")
        self.assertRegex(text, r"python 3\.14\.\d+ -> 3\.14\.99")

    def test_only_a_fixable_vulnerability_is_an_error(self) -> None:
        self.assertEqual(self.run_with(known="pillow")[0], 0)
        self.assertEqual(self.run_with(known="pillow", pypi="pillow")[0], 1)


class LocalRunTest(unittest.TestCase):
    """Rule of the fork: nothing starts Xpra from its Python sources or from an installed package."""

    FORBIDDEN = re.compile(r"python[\d.]*[\"']?,?\s+(-m\s+xpra\b|\S*xpra/scripts/main\.py|\S*bin/xpra\b)|/usr/bin/xpra\b")
    # tests of the sources, the builders themselves, and the live suite until it uses the executable:
    EXCEPT = ("cases/", "infra/upstream-tests/", "infra/standalone/", "infra/deb-packages/", "infra/live/")

    def test_no_other_way_to_start(self) -> None:
        root = ROOT.parent.parent
        found = []
        for name in subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=root, check=True,
                                   text=True, capture_output=True).stdout.splitlines():
            path = root / name
            if path.is_file() and not name.startswith(self.EXCEPT) and self.FORBIDDEN.search(path.read_text(encoding="utf-8")):
                found.append(name)
        self.assertEqual(found, [])

    def test_the_pattern(self) -> None:
        for text in ("python3 -m xpra start", "python3.14 xpra/scripts/main.py", "exec /usr/bin/xpra attach"):
            self.assertRegex(text, self.FORBIDDEN)
        self.assertNotRegex("fork-maintenance/bin/xpra --version", self.FORBIDDEN)


class WrapperTest(unittest.TestCase):

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.wrapper = self.root / "fork-maintenance/bin/xpra"
        self.wrapper.parent.mkdir(parents=True)
        shutil.copy(WRAPPER, self.wrapper)
        self.state = self.root / ".artifacts/fork-maintenance/standalone/local"
        self.git("init", "-q")
        self.commit("xpra.py", "1")

    def git(self, *arguments: str) -> str:
        return subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false",
                               *arguments], cwd=self.root, check=True, text=True, capture_output=True).stdout.strip()

    def commit(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self.git("add", name)
        self.git("commit", "-q", "-m", "change")

    def call(self) -> subprocess.CompletedProcess[str]:
        link = self.root / "link"
        if not link.is_symlink():
            link.symlink_to(self.wrapper)
        return subprocess.run([link, "attach", "a b"], check=False, text=True, capture_output=True)

    def test_a_missing_build_is_an_error(self) -> None:
        result = self.call()
        self.assertEqual(result.returncode, 1)
        self.assertIn("standalone-local", result.stderr)

    def test_arguments_and_the_warning_about_an_old_build(self) -> None:
        self.state.mkdir(parents=True)
        (self.state / "xpra").write_text('#!/bin/sh\nprintf "%s|" "$@"\n', encoding="utf-8")
        (self.state / "xpra").chmod(0o700)
        record = {"build": {"base_commit": "0" * 40, "commit": self.git("rev-parse", "HEAD")}, "sha256": ""}
        (self.state / "build.json").write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")
        self.commit("fork-maintenance/README.md", "control files are not part of the product")
        result = self.call()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "attach|a b|", ""))
        self.commit("xpra.py", "2")
        result = self.call()
        self.assertEqual((result.returncode, result.stdout), (0, "attach|a b|"))
        self.assertIn("not from the current HEAD", result.stderr)


if __name__ == "__main__":
    unittest.main()
