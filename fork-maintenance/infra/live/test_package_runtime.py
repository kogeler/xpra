# Copyright (C) 2026 kogeler
"""The exact executable and what was observed to run from it are separate requirements."""

import copy
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import package_runtime as runtime


def evidence(role, architecture="amd64"):
    """What the freeze recorded about one build, and what a container reported about it."""
    build = {"distro": "distribution", "architecture": architecture, "version": "1", "commit": "c" * 40, "base_commit": "a" * 40,
             "product_tree_sha256": "e" * 64, "executable": "xpra-1", "manifest_sha256": "f" * 64}
    modules = {name: {"path": f"python/lib/python3.14/site-packages/{name.replace('.', '/')}.so", "sha256": "c" * 64}
               for name in runtime.required_modules(role, architecture)}
    expected = {"schema": 2, "source_commit": "a" * 40, "selection_sha256": "b" * 64, **build, "archive_sha256": "9" * 64,
                "files": 7, "modules": {value["path"]: value["sha256"] for value in modules.values()}}
    record = {"schema": 2, "role": role, **build, "executable_sha256": "9" * 64, "files_verified": 7, "modules": modules}
    return expected, record


class PackageRuntimeTest(unittest.TestCase):
    def test_complete_inventory_is_required_on_both_roles(self):
        for role in ("server", "client"):
            expected, record = evidence(role)
            runtime.validate_evidence(record, expected, role)
            for name in record["modules"]:
                changed = copy.deepcopy(record)
                del changed["modules"][name]
                with self.subTest(role=role, missing=name), self.assertRaises(ValueError):
                    runtime.validate_evidence(changed, expected, role)

    def test_only_amd64_has_hardware_video(self):
        for role in ("server", "client"):
            self.assertEqual(set(runtime.required_modules(role, "amd64")) - set(runtime.required_modules(role, "arm64")),
                             {"xpra.codecs.libva.encoder", "xpra.codecs.libva.decoder"})
            expected, record = evidence(role, "arm64")
            runtime.validate_evidence(record, expected, role)
            # an inventory of the other architecture is not one of this build:
            with self.assertRaisesRegex(ValueError, "inventory"):
                runtime.validate_evidence({**record, "modules": evidence(role)[1]["modules"]}, expected, role)

    def test_another_build_role_or_module_cannot_pass(self):
        expected, original = evidence("client")
        module = runtime.CORE_MODULES[0]
        changes = [lambda r, key=key: r.update({key: "other"}) for key in (*runtime.FIELDS, "manifest_sha256", "executable_sha256")]
        changes += [
            lambda r: r.update(schema=1), lambda r: r.update(role="server"), lambda r: r.update(files_verified=6),
            lambda r: r["modules"][module].update(path="/usr/lib/python3/dist-packages/xpra/seccomp/_native.so"),
            lambda r: r["modules"][module].update(sha256="d" * 64),
        ]
        for index, change in enumerate(changes):
            record = copy.deepcopy(original)
            change(record)
            with self.subTest(change=index), self.assertRaises(ValueError):
                runtime.validate_evidence(record, expected, "client")

    def test_every_unpacked_file_is_compared(self):
        with tempfile.TemporaryDirectory() as raw:
            tree = Path(raw)
            (tree / "xpra/__pycache__").mkdir(parents=True)
            (tree / "xpra/a.py").write_bytes(b"a")
            (tree / "xpra/__pycache__/a.pyc").write_bytes(b"not in the manifest")
            manifest = {"files": {"xpra/a.py": {"sha256": hashlib.sha256(b"a").hexdigest(), "mode": "0644"}}}
            self.assertEqual(runtime.verify_tree(tree, manifest), 1)
            (tree / "extra").touch()
            with self.assertRaisesRegex(ValueError, "unexpected files.*extra"):
                runtime.verify_tree(tree, manifest)
            (tree / "extra").unlink()
            (tree / "xpra/a.py").write_bytes(b"b")
            with self.assertRaisesRegex(ValueError, "changed file"):
                runtime.verify_tree(tree, manifest)

    def test_installation_refuses_root(self):
        with patch.object(runtime.os, "geteuid", return_value=0), self.assertRaisesRegex(ValueError, "no root"):
            runtime.install(Path("/never-read"), "client")

    def test_a_second_version_in_the_cache_is_refused(self):
        with tempfile.TemporaryDirectory() as raw, patch.object(runtime, "CACHE", Path(raw)):
            for character in "ab":
                (Path(raw) / (character * 64)).mkdir()
            with self.assertRaisesRegex(ValueError, "exactly one version"):
                runtime.observe({"files": {}}, "client")


if __name__ == "__main__":
    unittest.main()
