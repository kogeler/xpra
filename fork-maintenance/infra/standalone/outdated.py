#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""What of the standalone build is older than its newest release, and what has known vulnerabilities.

Sends nothing but the names and the versions of public packages.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import tomllib

ROOT = Path(__file__).resolve().parent
OSV = "https://api.osv.dev/v1/querybatch"
Fetch = Callable[[str, bytes | None], Any]


def fetch(url: str, data: bytes | None = None) -> Any:
    request = urllib.request.Request(url, data=data, headers={"User-Agent": "python", "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - only the https addresses below
        return json.load(response)


def release_key(value: str) -> tuple[int, ...]:
    return tuple(int(part) for part in value.split("."))


def newest(versions: list[str], series: str) -> str:
    """The newest final release of one series, ie: `0.19`."""
    found = [v for v in versions if re.fullmatch(re.escape(series) + r"(\.\d+)+", v)]
    if not found:
        raise ValueError(f"no release of {series} found")
    return max(found, key=release_key)


def series(version: str) -> str:
    return ".".join(version.split(".")[:2])


def pinned(config: dict[str, Any], requirements: str) -> dict[str, str]:
    uv = re.search(r"^uv==(\S+)", requirements, re.M)
    if uv is None:
        raise ValueError("uv is not pinned")
    return {name: config[name]["version"] for name in ("python", "wlroots", "scie_jump", "html5")} | {"uv": uv[1]}


def file_names(config: dict[str, Any], name: str) -> list[str]:
    """The files of one program for all architectures."""
    return [unquote(config[name][architecture]["url"].rsplit("/", 1)[1]) for architecture in config["architecture"]]


def python_versions(assets: list[str], pinned_names: list[str], version: str) -> list[str]:
    """The versions of Python which one release has for every architecture."""
    found = []
    for name in pinned_names:
        head, tail = name.split(version)
        # the date of the release follows the version:
        pattern = re.escape(head) + r"(\d+\.\d+\.\d+)" + re.sub(r"\d{8}", r"\\d{8}", re.escape(tail), count=1)
        found.append({match[1] for asset in assets if (match := re.fullmatch(pattern, asset))})
    return sorted(set.intersection(*found))


def complete_release(releases: list[dict[str, Any]], names: list[str]) -> str:
    """The newest final release which has the files for every architecture."""
    for release in releases:
        if not release["prerelease"] and set(names) <= {asset["name"] for asset in release["assets"]}:
            return release["tag_name"].removeprefix("v")
    raise ValueError(f"no release has all of {names}")


def available(config: dict[str, Any], current: dict[str, str], get: Fetch) -> dict[str, str]:
    """The newest releases which could replace the pinned ones."""
    github = "https://api.github.com/repos/"
    python = get(github + "astral-sh/python-build-standalone/releases/latest", None)
    pythons = python_versions([asset["name"] for asset in python["assets"]], file_names(config, "python"), current["python"])
    wlroots = get("https://gitlab.freedesktop.org/api/v4/projects/wlroots%2Fwlroots/releases?per_page=100", None)
    return {
        "python": newest(pythons, series(current["python"])),
        # a newer series needs newer libraries than Debian 13 has
        "wlroots": newest([release["tag_name"] for release in wlroots], series(current["wlroots"])),
        "scie_jump": complete_release(get(github + "a-scie/jump/releases?per_page=30", None), file_names(config, "scie_jump")),
        "html5": get(github + "Xpra-org/xpra-html5/releases/latest", None)["tag_name"].removeprefix("v"),
        "uv": get("https://pypi.org/pypi/uv/json", None)["info"]["version"],
    }


def newest_packages(names: list[str], get: Fetch) -> dict[str, str]:
    with ThreadPoolExecutor(max_workers=8) as pool:
        found = pool.map(lambda name: get(f"https://pypi.org/pypi/{name}/json", None)["info"]["version"], names)
        return dict(zip(names, found, strict=True))


def vulnerabilities(packages: dict[str, str], python: str, get: Fetch) -> dict[str, list[str]]:
    queries = [("python", "Bitnami", python), *((name, "PyPI", version) for name, version in packages.items())]
    payload = {"queries": [{"package": {"name": name, "ecosystem": ecosystem}, "version": version}
                           for name, ecosystem, version in queries]}
    results = get(OSV, json.dumps(payload).encode())["results"]
    if len(results) != len(queries):
        raise ValueError("incomplete answer about vulnerabilities")
    return {name: [entry["id"] for entry in result["vulns"]]
            for (name, _ecosystem, _version), result in zip(queries, results, strict=True) if result.get("vulns")}


def main(get: Fetch = fetch) -> int:
    config = tomllib.loads((ROOT / "distros.toml").read_text(encoding="utf-8"))
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    packages = {p["name"]: p["version"] for p in lock["package"] if "registry" in p["source"]}
    current = pinned(config, (ROOT / "uv-requirements.txt").read_text(encoding="utf-8"))
    latest = available(config, current, get) | newest_packages(sorted(packages), get)
    behind = {name: (version, latest[name]) for name, version in {**packages, **current}.items() if latest[name] != version}
    for name, (old, new) in sorted(behind.items()):
        print(f"older than the newest release: {name} {old} -> {new}")
    known = vulnerabilities(packages, current["python"], get)
    for name, identifiers in sorted(known.items()):
        advice = f"update to {latest[name]}" if name in behind else "this is the newest release"
        print(f"known vulnerabilities, {advice}: {name}: {', '.join(identifiers)}")
    print(f"{len(packages) + len(current)} checked, {len(behind)} older, {len(known)} vulnerable")
    # an update cannot help while the newest release is affected too
    return 1 if known.keys() & behind.keys() else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError) as error:
        print(f"error: {error}", file=sys.stderr)
        raise SystemExit(2) from error
