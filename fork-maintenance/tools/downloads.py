#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""The directory of downloads, which the hosted workflows keep between their runs.

A file has its hash as its name, and whoever takes one compares the content first. The hashes do not come from the
cache: the package lists of APT are fresh and signed, all others are in this repository. A wrong file in the cache is
only downloaded again. Without XPRA_DOWNLOADS everything is downloaded as usual.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

RETRY = Path(__file__).resolve().parent / "retry.sh"
KINDS = ("sha256", "images")
PREFIX = "downloads-"
MACHINES = {"x86_64": "amd64", "aarch64": "arm64"}
IMAGES = threading.Lock()


def directory() -> Path | None:
    value = os.environ.get("XPRA_DOWNLOADS", "")
    return Path(value) if value else None


def build_options() -> list[str]:
    """Options of `podman build`: every step sees the directory as /downloads."""
    path = directory()
    return ["--volume", f"{path}:/downloads"] if path else []


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def image_is_intact(kept: Path, index_digest: str) -> bool:
    """The index has the pinned digest, it names the manifest, and the manifest names all other files."""
    index, image = kept / "index.json", kept / "image"
    try:
        if digest(index) != index_digest:
            return False
        wanted = {"os": "linux", "architecture": MACHINES[platform.machine()]}
        manifests = [entry["digest"] for entry in json.loads(index.read_bytes())["manifests"]
                     if wanted.items() <= entry["platform"].items()]
        if f"sha256:{digest(image / 'manifest.json')}" not in manifests:
            return False
        manifest = json.loads((image / "manifest.json").read_bytes())
        names = [entry["digest"].removeprefix("sha256:") for entry in (manifest["config"], *manifest["layers"])]
        return all(digest(image / name) == name for name in names)
    except (OSError, KeyError, ValueError):
        return False


def base_image(reference: str) -> str:
    """The pinned image itself, or a local name of the same one from the directory of downloads."""
    path = directory()
    if path is None:
        return reference
    _name, separator, index_digest = reference.partition("@sha256:")
    if not separator:
        raise ValueError(f"the image is not pinned: {reference}")
    kept, local = path / "images" / index_digest, f"localhost/xpra-base:{index_digest[:16]}"
    with IMAGES:  # several images are built at once
        provide_image(reference, index_digest, kept, local)
    return local


def provide_image(reference: str, index_digest: str, kept: Path, local: str) -> None:
    if not image_is_intact(kept, index_digest):
        shutil.rmtree(kept, ignore_errors=True)
        with tempfile.TemporaryDirectory(dir=kept.parent, prefix=".new.") as scratch:
            fresh = Path(scratch) / "fresh"
            fresh.mkdir()
            subprocess.run(["sh", RETRY, "skopeo", "copy", "--quiet", "--preserve-digests", f"docker://{reference}",
                            f"dir:{fresh / 'image'}"], check=True)
            with (fresh / "index.json").open("wb") as stream:
                subprocess.run(["sh", RETRY, "skopeo", "inspect", "--raw", f"docker://{reference}"], check=True, stdout=stream)
            if not image_is_intact(fresh, index_digest):
                raise ValueError(f"the download of {reference} is not the pinned one")
            fresh.rename(kept)
    os.utime(kept)
    # not with skopeo: Ubuntu lets only podman make the user namespace which the storage needs
    image = subprocess.run(["podman", "pull", "--quiet", f"dir:{kept / 'image'}"], check=True, stdout=subprocess.PIPE, text=True)
    subprocess.run(["podman", "tag", image.stdout.strip(), local], check=True)


def begin(path: Path) -> None:
    for name in KINDS:
        (path / name).mkdir(parents=True, exist_ok=True)
    (path / "started").touch()


def finish(path: Path, name: str, keep_days: int, *, complete: bool) -> str:
    """Drop what nobody has used, and return the key of the content; an empty directory has none."""
    if not (path / "started").exists():
        return ""
    started = (path / "started").stat().st_mtime
    names = []
    for entry in sorted(entry for kind in KINDS for entry in (path / kind).iterdir()):
        unused = entry.stat().st_mtime < started
        # an interrupted run has not used everything yet
        if entry.name.startswith(".") or (complete and unused and entry.stat().st_mtime <= time.time() - keep_days * 86400):
            shutil.rmtree(entry) if entry.is_dir() else entry.unlink()
        else:
            names.append(str(entry.relative_to(path)))
    return f"{PREFIX}{name}-{hashlib.sha256('\n'.join(names).encode()).hexdigest()[:32]}" if names else ""


def superseded(caches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """All caches of this tool except for the newest one of each name."""
    seen, old = set(), []
    for cache in sorted(caches, key=lambda cache: cache["created_at"], reverse=True):
        name = cache["key"].rpartition("-")[0]
        if cache["key"].startswith(PREFIX):
            if (name, cache["ref"]) in seen:
                old.append(cache)
            seen.add((name, cache["ref"]))
    return old


def clean(repository: str) -> None:
    pages = json.loads(subprocess.run(["gh", "api", "--paginate", "--slurp", f"repos/{repository}/actions/caches?key={PREFIX}&per_page=100"],
                                      check=True, capture_output=True, text=True).stdout)
    for cache in superseded([cache for page in pages for cache in page["actions_caches"]]):
        subprocess.run(["gh", "api", "--method", "DELETE", f"repos/{repository}/actions/caches/{cache['id']}"], check=True)
        print(f"deleted {cache['key']}, {cache['size_in_bytes']} bytes")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("begin")
    end = commands.add_parser("finish")
    end.add_argument("name")
    end.add_argument("--keep-days", type=int, default=0, help="keep for so long what this run has not used")
    end.add_argument("--status", required=True, help="the status of the job: only a successful one has used everything")
    commands.add_parser("clean")
    args = parser.parse_args()
    if args.command == "clean":
        clean(os.environ["GITHUB_REPOSITORY"])
        return 0
    path = directory()
    if path is None:
        raise SystemExit("XPRA_DOWNLOADS is not set")
    if args.command == "begin":
        begin(path)
        return 0
    key = finish(path, args.name, args.keep_days, complete=args.status == "success")
    print(f"key={key}")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
        stream.write(f"key={key}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
