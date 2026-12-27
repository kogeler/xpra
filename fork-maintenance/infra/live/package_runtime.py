#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""Put the exact collected executable into the home directory of the user, and attest what runs from it."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

HOME = Path("/home/lab")
EXECUTABLE = HOME / "bin/xpra"
CACHE = HOME / ".cache/xpra"
# the same place for every version, for the fixtures which need the interpreter of the build:
TREE = HOME / "xpra-tree"
RECORD = HOME / "xpra-runtime.json"
CORE_MODULES = (
    "xpra.seccomp._native", "xpra.platform.posix._landlock",
    "xpra.codecs.libyuv.converter", "xpra.codecs.jph.encoder", "xpra.codecs.jph.decoder",
    "xpra.net.rencodeplus.rencodeplus", "xpra.x11.bindings.core",
)
# hardware video exists in the build for this architecture only:
ARCHITECTURE_MODULES = {"amd64": ("xpra.codecs.libva.encoder", "xpra.codecs.libva.decoder"), "arm64": ()}
SERVER_MODULES = ("xpra.wayland.server.compositor", "xpra.wayland.server.clipboard")
CLIENT_MODULES = ("xpra.client.gtk3.client_base", "xpra.x11.gtk.bindings")
FIELDS = ("distro", "architecture", "version", "commit", "base_commit", "product_tree_sha256", "executable")


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def required_modules(role: str, architecture: str) -> tuple[str, ...]:
    return CORE_MODULES + ARCHITECTURE_MODULES[architecture] + (SERVER_MODULES if role == "server" else CLIENT_MODULES)


def verify_tree(tree: Path, manifest: dict) -> int:
    """The unpacked files are exactly those of the build; only the bytecode is not in its manifest."""
    found = {str(path.relative_to(tree)) for path in tree.rglob("*") if path.is_file() and not path.is_symlink()
             and "__pycache__" not in path.parts}
    if found != set(manifest["files"]):
        raise ValueError(f"unexpected files in the cache: {sorted(found ^ set(manifest['files']))[:5]}")
    for name, entry in manifest["files"].items():
        if sha256(tree / name) != entry["sha256"]:
            raise ValueError(f"changed file in the cache: {name}")
    return len(found)


def observe(manifest: dict, role: str) -> dict:
    versions = [path for path in CACHE.iterdir() if len(path.name) == 64]
    if len(versions) != 1 or TREE.resolve() != versions[0] / "xpra.tar.gz":
        raise ValueError("the cache does not hold exactly one version")
    code = ("import importlib, json, sys; "
            "print(json.dumps({name: importlib.import_module(name).__file__ for name in sys.argv[1:]}))")
    output = subprocess.run([TREE / "python/bin/python3.14", "-c", code, *required_modules(role, manifest["architecture"])],
                            check=True, capture_output=True, text=True).stdout
    modules = {}
    for name, value in json.loads(output.splitlines()[-1]).items():
        path = Path(value).resolve(strict=True)
        relative = str(path.relative_to(TREE.resolve()))
        modules[name] = {"path": relative, "sha256": sha256(path)}
    return {"files_verified": verify_tree(TREE.resolve(), manifest), "modules": modules,
            "executable_sha256": sha256(EXECUTABLE)}


def install(directory: Path, role: str) -> None:
    if os.geteuid() == 0:
        raise ValueError("the executable needs no root")
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    EXECUTABLE.parent.mkdir(exist_ok=True)
    shutil.copyfile(directory / manifest["executable"], EXECUTABLE)
    EXECUTABLE.chmod(0o755)
    subprocess.run([EXECUTABLE, "--version"], check=True)
    version, = CACHE.iterdir()
    TREE.symlink_to(version / "xpra.tar.gz")
    shutil.copyfile(directory / "manifest.json", HOME / "xpra-manifest.json")
    record = {"schema": 2, "role": role, **{key: manifest[key] for key in FIELDS},
              "manifest_sha256": sha256(directory / "manifest.json"), **observe(manifest, role)}
    RECORD.write_text(json.dumps(record, sort_keys=True) + "\n", encoding="utf-8")


def verify() -> dict:
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    if sha256(HOME / "xpra-manifest.json") != record["manifest_sha256"]:
        raise ValueError("the manifest of the build changed")
    observed = observe(json.loads((HOME / "xpra-manifest.json").read_text(encoding="utf-8")), record["role"])
    if any(observed[key] != record[key] for key in observed):
        raise ValueError("the runtime differs from what was installed")
    return record


def validate_evidence(record: dict, expected: dict, role: str) -> None:
    """Bind the observed runtime to the frozen executable."""
    if not isinstance(record, dict) or record.get("schema") != 2 or record.get("role") != role:
        raise ValueError("missing runtime attestation")
    for key in (*FIELDS, "manifest_sha256"):
        if record.get(key) != expected[key]:
            raise ValueError(f"runtime attestation has wrong {key}")
    if record.get("executable_sha256") != expected["archive_sha256"]:
        raise ValueError("the runtime is not the accepted executable")
    if record.get("files_verified") != expected["files"]:
        raise ValueError("the runtime files were not verified completely")
    modules = record.get("modules", {})
    if set(modules) != set(required_modules(role, expected["architecture"])):
        raise ValueError("runtime critical module inventory is incomplete")
    for name, value in modules.items():
        if expected["modules"].get(value["path"]) != value["sha256"]:
            raise ValueError(f"loaded runtime module differs from the build: {name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "verify"))
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--role", choices=("server", "client"))
    args = parser.parse_args()
    if args.action == "install":
        if args.directory is None or args.role is None:
            parser.error("install requires --directory and --role")
        install(args.directory, args.role)
    else:
        print(json.dumps(verify(), sort_keys=True))
