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
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import job
import outdated
import tomllib
from test_workspace import FakePodman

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
        self.assertEqual(sorted(config["architecture"]), ["amd64", "arm64"])
        for entry in config["runtime"]:
            with self.subTest(purpose=entry["purpose"]):
                self.assertLessEqual(set(entry["roles"]), {"server", "client"})
                self.assertLessEqual(set(entry), {"purpose", "roles", "required", "packages", "only", "without", "brings_python", "probe",
                                                  "architectures"})
                if "architectures" in entry:
                    # the document has one command for these, for every distribution:
                    self.assertLess(set(entry["architectures"]), set(config["architecture"]))
                    self.assertFalse(entry.get("required") or "only" in entry)
                self.assertEqual("probe" in entry, not entry.get("required"))
                # the document tells what an optional package is for:
                self.assertNotEqual(bool(entry.get("required")), bool(entry.get("without")))
                self.assertTrue(entry["packages"] or set(entry["only"]) == set(config["distro"]))

    def test_unpinned_inputs_are_refused(self) -> None:
        text = (ROOT / "distros.toml").read_text(encoding="utf-8")
        for old, new in (("https://github.com/a-scie", "http://github.com/a-scie"), ('sha256 = "9a6f', 'sha256 = "'),
                         ('sha256 = "b262', 'sha256 = "'),
                         ("20261215/cpython-3.14.11%2B20261215-aarch64", "20261215/cpython-3.14.10%2B20261215-aarch64"),
                         ("ubuntu@sha256:a8", "ubuntu:26.04"), ("20261226T000000Z", "latest"), ("schema = 1", "schema = 2")):
            with self.subTest(old=old), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "distros.toml"
                self.assertIn(old, text)
                path.write_text(text.replace(old, new, 1), encoding="utf-8")
                with self.assertRaises(job.JobError):
                    job.load_config(path)

    def test_package_lists(self) -> None:
        required = job.runtime_packages("debian-13", "server", "amd64", optional=False)
        everything = job.runtime_packages("debian-13", "server", "amd64")
        self.assertLess(set(required), set(everything))
        self.assertIn("libx264-164", everything)
        self.assertNotIn("libx264-165", everything)
        self.assertNotIn("openssh-client", everything)
        # the clean systems prove that no Python of the system is needed:
        self.assertEqual(set(everything) - set(job.runtime_packages("debian-13", "server", "amd64", clean=True)),
                         {"ibus", "gir1.2-ibus-1.0"})

    def test_a_unit_test_is_only_skipped_when_there_is_no_gpu(self) -> None:
        with patch.object(sys, "path", [str(job.CHECKS), *sys.path]):
            import scenarios
        output = ("test_close (__main__.CompositorTest.test_close) ... ok\n"
                  "test_video_buffers (__main__.GPUCompositorTest.test_video_buffers) ... skipped 'no GPU'\n")
        self.assertEqual(scenarios.refused_skips(output, gpu=False), [])
        self.assertEqual(len(scenarios.refused_skips(output, gpu=True)), 1)
        other = output.replace("no GPU", "wlroots is not available")
        self.assertEqual([reason for _name, reason in scenarios.refused_skips(other, gpu=False)], ["'wlroots is not available'"])

    def test_what_only_one_architecture_has(self) -> None:
        hardware = {"libva-drm2", "libvpl2", "mesa-va-drivers"}
        for distro in job.load_config()["distro"]:
            for role in ("server", "client"):
                both, amd64, arm64 = (set(job.runtime_packages(distro, role, name)) for name in ("", "amd64", "arm64"))
                self.assertEqual((amd64 - both, arm64 - both), (hardware, set()))
        self.assertEqual(set(job.unit_modules("amd64")) - set(job.unit_modules("arm64")),
                         {"unit.codecs.libva_display_test", "unit.codecs.libva_parser_test"})
        amd64, arm64 = (job.build_arguments("debian-13", name, "1") for name in ("amd64", "arm64"))
        self.assertEqual(set(amd64["BUILD_PACKAGES"].split()) - set(arm64["BUILD_PACKAGES"].split()), {"libva-dev", "libvpl-dev"})
        self.assertIn("x86_64", amd64["PYTHON_URL"])
        self.assertIn("aarch64", arm64["PYTHON_URL"])
        self.assertIn("--without-libva", arm64["ARCHITECTURE_BUILD_OPTIONS"])
        self.assertEqual({name for name in amd64 if amd64[name] != arm64[name]}, {
            "BUILD_PACKAGES", "ARCHITECTURE_CFLAGS", "ARCHITECTURE_BUILD_OPTIONS", "PAGE_SIZE", "PYTHON_URL", "PYTHON_SHA256",
            "SCIE_JUMP_URL", "SCIE_JUMP_SHA256"})

    def test_a_build_belongs_to_its_architecture(self) -> None:
        for machine, architecture in (("x86_64", "amd64"), ("aarch64", "arm64"), ("riscv64", "")):
            with self.subTest(machine=machine), patch.object(job.os, "uname", return_value=argparse.Namespace(machine=machine)):
                if not architecture:
                    self.assertRaisesRegex(job.JobError, "no standalone build for riscv64", job.host_architecture)
                    continue
                self.assertEqual(job.host_architecture(), architecture)
                build = {"architecture": architecture, "executable": "xpra-1"}
                job.require_architecture(build)
                with self.assertRaisesRegex(job.JobError, f"xpra-1 does not run on this {architecture} host"):
                    job.require_architecture({**build, "architecture": "other"})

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


class CaseSourceTest(unittest.TestCase):
    """The unit tests of one case run on the upstream source, with or without what the case changes in the product."""

    def source(self, mode: str, changed: str = "xpra/a.py\ntests/unittests/unit/a_test.py"):
        selection = SimpleNamespace(
            open_source=lambda _root: SimpleNamespace(develop=SimpleNamespace(base="upstream")),
            load_selection=lambda _source, _name: SimpleNamespace(
                cases=[SimpleNamespace(slug=slug, commit=slug) for slug in ("needed", "asked")], tests=("unit.a_test", "focused", "full")),
            case_tree_alone=lambda _repo, tree, commit, _slug: f"{tree}+{commit}")
        with patch.object(job.contrib, "selection_module", return_value=selection), patch.object(job, "git", return_value=changed) as git:
            result = job.case_source("asked", mode)
        git.assert_called_once_with("diff", "--name-only", "upstream", "upstream+needed+asked")
        return result

    def test_both_modes_have_the_tests(self) -> None:
        for mode, product in (("tests-only", "upstream"), ("patched", "upstream+needed+asked")):
            self.assertEqual(self.source(mode), (
                {"case": "asked", "mode": mode, "product": product, "tests": "upstream+needed+asked"}, ["unit.a_test"]))

    def test_what_cannot_be_tested_is_refused(self) -> None:
        with self.assertRaisesRegex(job.JobError, r"asked changes \['xpra/b.pyx'\]"):
            self.source("patched", "xpra/b.pyx\nxpra/a.py")
        with self.assertRaisesRegex(job.JobError, "PATCH_MODE"):
            job.case_source("asked", "clean")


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
        return argparse.Namespace(**{"follow": False, **values})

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
        for name, scratch in (("one", False), ("two", False), ("three", True), ("four", False)):
            self.launch(name, {**self.record, "scratch": scratch})
            quiet(job.wait, self.names(name=name))
        # the last one may have the layers of the one from scratch:
        for name, other in (("one", "two"), ("three", "four")):
            with self.assertRaisesRegex(job.JobError, "from scratch"):
                job.compare(self.names(name=name, other=other))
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

    DAY = 24 * 60 * 60

    def setUp(self) -> None:
        self.cache = Path(self.enterContext(tempfile.TemporaryDirectory())) / "xpra"
        self.current, self.old = self.version("a", 0), self.version("b", 4)

    def version(self, character: str, days: int, payload: str = "xpra.tar.gz") -> Path:
        """An unpacked version, and how long ago it was started."""
        path = self.cache / (character * 64)
        (path / payload).mkdir(parents=True)
        (path / "in-use.lock").touch()
        for name in (path / "in-use.lock", path):
            os.utime(name, (time.time() - days * self.DAY, ) * 2)
        return path

    def start(self, code: str = "print(sorted(k for k in os.environ if 'SCIE' in k), sys.prefix)", *, user: bool = True,
              **variables: str) -> str:
        python = self.current / "xpra.tar.gz/python/bin/python3.14"
        script = (f"import sys; sys.executable = {str(python)!r}; "
                  f"exec(open({str(ROOT / 'bundle/sitecustomize.py')!r}).read()); {code}")
        environment = {**os.environ, **variables, **({"SCIE": "/x", "SCIE_ARGV0": "xpra", "SCIE_BOOT": "cups-backend"} if user else {})}
        return subprocess.run([sys.executable, "-c", script], env=environment, check=True, text=True, capture_output=True).stdout

    def left(self) -> set[str]:
        return {path.name for path in self.cache.iterdir()}

    def test_environment_and_prefix(self) -> None:
        self.assertEqual(self.start(), "[] /usr\n")

    def test_the_live_tests_can_ask_for_warnings(self) -> None:
        code = "import io; from contextlib import redirect_stderr; f = io.StringIO(); " \
               "exec('with redirect_stderr(f): warnings.warn(\\'left open\\', ResourceWarning)'); print('left open' in f.getvalue())"
        self.assertEqual(self.start(code), "False\n")
        self.assertEqual(self.start(code, XPRA_STANDALONE_WARNINGS="always::ResourceWarning"), "True\n")

    def test_an_unused_version_is_removed(self) -> None:
        (self.cache / "menu-icons").mkdir()
        (self.cache / f".old-{'c' * 64}-12").mkdir()  # an interrupted removal
        self.start()
        self.assertEqual(self.left(), {self.current.name, "menu-icons"})

    def test_a_version_which_was_started_lately_stays(self) -> None:
        lately, unpacked = self.version("c", 2), self.version("d", 0)
        os.utime(lately, (time.time() - 9 * self.DAY, ) * 2)  # it was unpacked long before
        (unpacked / "in-use.lock").unlink()  # and this one is just starting for the first time
        self.start()
        self.assertEqual(self.left(), {self.current.name, lately.name, unpacked.name})

    def test_a_start_counts_from_now(self) -> None:
        os.utime(self.current / "in-use.lock", (time.time() - 4 * self.DAY, ) * 2)
        self.start(user=False)
        self.current, self.old = self.old, self.current
        self.start()
        self.assertEqual(self.left(), {self.current.name, self.old.name})

    def test_what_belongs_to_another_program_stays(self) -> None:
        other = self.version("e", 400, payload="other.tar.gz")
        self.start()
        self.assertEqual(self.left(), {self.current.name, other.name})

    def test_a_used_version_stays(self) -> None:
        lock = os.open(self.old / "in-use.lock", os.O_RDWR)
        self.addCleanup(os.close, lock)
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

    def test_only_a_start_of_the_user_cleans(self) -> None:
        self.start(user=False)
        self.assertTrue(self.old.exists())

    def test_nothing_happens_outside_of_the_cache(self) -> None:
        self.current = self.current.rename(self.cache / "elsewhere")
        (self.current / "in-use.lock").unlink()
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
        # they are of no use to this Python, one of them would even stop it:
        foreign = {**os.environ, "PYTHONHOME": "/nonexistent", "PYTHONWARNINGS": "error"}
        for path in (moved / "bin/xpra", link):
            self.assertEqual(subprocess.run([path, "a b", "c"], check=True, text=True, capture_output=True, env=foreign).stdout,
                             "['a b', 'c']\n")

    def test_every_command_of_the_file_is_isolated(self) -> None:
        build = self.prefix.with_name("build")
        (build / "out").mkdir(parents=True)

        def lift(argv: list[str], *, cwd: Path, **_options) -> None:
            (cwd / "xpra-1").write_text("", encoding="utf-8")

        with patch.multiple(self.bundle, BUILD=build, OUTPUT=build / "out"), patch.object(self.bundle, "subprocess") as process:
            process.Popen.return_value.wait.return_value = 0
            process.run.side_effect = lambda argv, **options: lift(argv, **options) if "cwd" in options else None
            self.bundle.pack("xpra-1")
        commands = json.loads((build / "scie/lift.json").read_text(encoding="utf-8"))["scie"]["lift"]["boot"]["commands"]
        self.assertEqual({name: command["args"][0] for name, command in commands.items()}, {"": "-I", "cups-backend": "-I"})

    def test_the_place_of_the_build_is_refused(self) -> None:
        self.prefix.mkdir()
        (self.prefix / "clean").write_text("relative", encoding="utf-8")
        self.bundle.check_paths()
        (self.prefix / "dirty").write_text(f"x{self.prefix}/bin", encoding="utf-8")
        with self.assertRaisesRegex(SystemExit, "dirty"):
            self.bundle.check_paths()

    def test_a_library_must_fit_to_the_pages_of_the_kernel(self) -> None:
        def elf(alignment: int) -> bytes:
            """A header, one segment which is only a note, and one which is mapped."""
            header = b"\x7fELF" + bytes(28) + struct.pack("<Q", 64) + bytes(14) + struct.pack("<HH", 56, 2) + bytes(6)
            return header + b"".join(struct.pack("<IIQQQQQQ", kind, 0, 0, 0, 0, 0, 0, align) for kind, align in ((4, 4), (1, alignment)))

        self.prefix.mkdir()
        jump = self.prefix.with_name("jump")
        jump.write_bytes(elf(0x10000))
        (self.prefix / "text").write_text("no program", encoding="utf-8")
        (self.prefix / "good.so").write_bytes(elf(0x10000))
        (self.prefix / "small.so").write_bytes(elf(0x1000))
        with patch.object(self.bundle, "SCIE_JUMP", jump):
            self.bundle.check_page_size(0x1000)
            with self.assertRaisesRegex(SystemExit, "pages of 65536 bytes.*small.so") as raised:
                self.bundle.check_page_size(0x10000)
            self.assertNotIn("good.so", str(raised.exception))
            (self.prefix / "small.so").unlink()
            self.bundle.check_page_size(0x10000)
            jump.write_bytes(elf(0x4000))
            with self.assertRaisesRegex(SystemExit, "jump"):
                self.bundle.check_page_size(0x10000)

    def test_modes_do_not_depend_on_the_umask(self) -> None:
        for name, mode in (("program", 0o700), ("text", 0o600)):
            (self.prefix / "a").mkdir(parents=True, exist_ok=True, mode=0o700)
            (self.prefix / "a" / name).touch()
            (self.prefix / "a" / name).chmod(mode)
        self.bundle.normalize_modes()
        modes = {path.name: path.stat().st_mode & 0o777 for path in self.prefix.rglob("*")}
        self.assertEqual(modes, {"a": 0o755, "program": 0o755, "text": 0o644})


class FollowTest(unittest.TestCase):

    def test_the_log_is_printed_while_the_job_runs(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "build").mkdir()
        log = root / "build/job.log"
        log.write_text("first\n", encoding="utf-8")
        output, seen = io.BytesIO(), []

        def state(_record: dict[str, str]) -> dict[str, str]:
            seen.append(output.getvalue())
            with log.open("a", encoding="utf-8") as stream:
                stream.write(f"line {len(seen)}\n")
            return {"state": "running" if len(seen) < 3 else "completed"}

        with (patch.object(job, "RUN_ROOT", root), patch.object(job.background_job, "process_state", side_effect=state),
              patch.object(job.time, "sleep"), patch.object(job.sys, "stdout", SimpleNamespace(buffer=output))):
            job.follow({"name": "build"})
        self.assertEqual(seen, [b"", b"first\nline 1\n", b"first\nline 1\nline 2\n"])
        self.assertEqual(output.getvalue(), b"first\nline 1\nline 2\nline 3\n")


class LockTest(unittest.TestCase):

    def test_every_file_of_the_lock_can_come_from_the_store(self) -> None:
        spec = importlib.util.spec_from_file_location("uv_sync", job.RUNNER_ROOT / "uv_sync.py")
        uv_sync = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(uv_sync)
        text = (job.RUNNER_ROOT / "uv.lock").read_text(encoding="utf-8")
        files = [file for package in tomllib.loads(text)["package"] for file in (*package.get("wheels", ()), *filter(None, [package.get("sdist")]))]
        self.assertGreater(len(files), 60)
        self.assertEqual({(file["url"], file["hash"]) for file in files},
                         {(url, f"sha256:{digest}") for url, _name, digest in uv_sync.FILE.findall(text)})


class OutdatedTest(unittest.TestCase):

    TARGETS = ("x86_64", "aarch64")

    def run_with(self, *, pypi: str = "", python: str = "", known: str = "", scie: str = "", targets: tuple[str, ...] = TARGETS) -> tuple[int, str]:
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
                suffix = "-unknown-linux-gnu-install_only_stripped.tar.gz"
                names = [f"cpython-{v}+20270101-{target}{suffix}" for target in self.TARGETS for v in ("3.15.9", current["python"])]
                names += [f"cpython-{python}+20270101-{target}{suffix}" for target in targets if python]
                return {"assets": [{"name": name} for name in names]}
            if "jump" in url:
                def release(version: str, wanted: tuple[str, ...], early: bool = False) -> dict:
                    return {"tag_name": f"v{version}", "prerelease": early, "assets": [{"name": f"scie-jump-linux-{t}"} for t in wanted]}
                newer = [release(scie, targets)] if scie else []
                return [release("99.0.0", self.TARGETS, True), *newer, release(current["scie_jump"], self.TARGETS)]
            if "gitlab" in url:
                return [{"tag_name": v} for v in ("0.20.3", "0.19.9-rc1", current["wlroots"], "0.19.1")]
            return {"tag_name": "v" + current["html5"]}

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
        self.assertRegex(self.run_with(scie="2.0.0")[1], r"scie_jump \S+ -> 2\.0\.0")

    def test_a_version_without_every_architecture_is_not_offered(self) -> None:
        for target in self.TARGETS:
            with self.subTest(target=target):
                self.assertIn(" 0 older, 0 vulnerable", self.run_with(python="3.14.99", scie="2.0.0", targets=(target, ))[1])

    def test_only_a_fixable_vulnerability_is_an_error(self) -> None:
        self.assertEqual(self.run_with(known="pillow")[0], 0)
        self.assertEqual(self.run_with(known="pillow", pypi="pillow")[0], 1)


class SharedComputerTest(unittest.TestCase):
    """Two checkouts whose jobs have equal names."""

    def test_only_the_objects_of_this_checkout_are_removed(self) -> None:
        podman = FakePodman()
        kept = [podman.add("container", job.OWNER, "same", root=Path("/another/checkout")),
                podman.add("network", job.OWNER, "same", root=Path("/another/checkout")),
                podman.add("container", job.OWNER, "same-2"), podman.add("container", "live", "same")]
        podman.add("container", job.OWNER, "same")
        podman.add("network", job.OWNER, "same")
        with patch.object(job, "command", side_effect=podman):
            job.remove_containers("same")
        self.assertEqual(list(podman.objects), kept)

    def test_the_build_itself_names_its_image(self) -> None:
        """Another build can take the tag before this one is asked for."""
        calls = []

        def build(argv: list[str], _entries: object) -> None:
            calls.append(argv)
            Path(argv[argv.index("--iidfile") + 1]).write_text("sha256:" + "a" * 64, encoding="ascii")

        with (tempfile.TemporaryDirectory() as raw, patch.object(job.container_payload, "stream_to_process", side_effect=build),
              patch.object(job, "command", side_effect=AssertionError("the tag says nothing"))):
            context = Path(raw) / "context"
            context.mkdir()
            self.assertEqual(job.build_image("result", context, {}, job.workspace.image_name(job.IMAGE, "debian-13")), "a" * 64)
            self.assertEqual([path.name for path in Path(raw).iterdir()], ["context"])
        self.assertIn(f"localhost/xpra-standalone:{job.workspace.identifier()}-debian-13", calls[0])
        self.assertIn(f"{job.workspace.WORKSPACE}={job.workspace.identifier()}", calls[0])


class LocalRunTest(unittest.TestCase):
    """Rule of the fork: nothing starts Xpra from its Python sources or from an installed package."""

    FORBIDDEN = re.compile(r"python[\d.]*[\"']?,?\s+(-m\s+xpra\b|\S*xpra/scripts/main\.py|\S*bin/xpra\b)|/usr/bin/xpra\b")
    # tests of the sources, and the builder itself:
    EXCEPT = ("cases/", "infra/upstream-tests/", "infra/standalone/")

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
