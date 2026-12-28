#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""The one virtual environment for development: linters and the libraries of the fork's own tools.

It never holds Xpra. `uv sync` repeats safely: it finishes an interrupted call and serializes parallel ones.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import os
import shutil
import subprocess
import sys
from pathlib import Path

import tomllib

MAINTENANCE_ROOT = Path(__file__).resolve().parent.parent
PROJECT = MAINTENANCE_ROOT / "infra" / "dev"
ENVIRONMENT = MAINTENANCE_ROOT.parent / ".artifacts" / "fork-maintenance" / "dev-venv"
# for a hosted runner without uv, from the pin of the standalone build:
UV_ENVIRONMENT = ENVIRONMENT.with_name("uv-venv")
RETRY = MAINTENANCE_ROOT / "tools" / "retry.sh"
UV_REQUIREMENTS = MAINTENANCE_ROOT / "infra" / "standalone" / "uv-requirements.txt"


class DevelopmentError(RuntimeError):
    """The environment cannot be used."""


def locked(project: Path = PROJECT) -> dict[str, str]:
    lock = tomllib.loads((project / "uv.lock").read_text(encoding="utf-8"))
    return {package["name"]: package["version"] for package in lock["package"] if "registry" in package["source"]}


def installed(environment: Path) -> dict[str, str]:
    paths = [str(path) for path in environment.glob("lib/python*/site-packages")]
    return {distribution.metadata["Name"].lower().replace("_", "-"): distribution.version
            for distribution in importlib.metadata.distributions(path=paths)}


def check(environment: Path = ENVIRONMENT, project: Path = PROJECT) -> None:
    """Offline: exactly the locked packages, so neither Xpra nor a forgotten experiment."""
    if not (environment / "bin/python").exists():
        raise DevelopmentError("there is no development environment; run: make -C fork-maintenance dev-venv")
    wanted, found = locked(project), installed(environment)
    if wanted != found:
        changed = sorted(name for name in wanted.keys() | found.keys() if wanted.get(name) != found.get(name))
        raise DevelopmentError(f"the development environment differs from its lock in {', '.join(changed)}; "
                                "run: make -C fork-maintenance dev-venv")


def make_private(directory: Path) -> None:
    """This can be the first command in a new worktree, and the stands refuse a state directory which others can read."""
    for path in (directory.parent, directory):  # `parents=True` would ignore the mode
        path.mkdir(mode=0o700, exist_ok=True)


def install_uv() -> None:
    """Install the pinned uv below .artifacts, unless this computer has one."""
    if shutil.which("uv"):
        return
    make_private(UV_ENVIRONMENT.parent)
    subprocess.run([sys.executable, "-m", "venv", "--clear", str(UV_ENVIRONMENT)], check=True)
    subprocess.run(["sh", str(RETRY), str(UV_ENVIRONMENT / "bin/python"), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                    "--require-hashes", "--only-binary", ":all:", "-r", str(UV_REQUIREMENTS)], check=True)
    os.environ["PATH"] = f"{UV_ENVIRONMENT / 'bin'}:{os.environ['PATH']}"


def uv(*arguments: str) -> None:
    environment = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(ENVIRONMENT)}
    environment.pop("VIRTUAL_ENV", None)
    try:
        subprocess.run(["uv", *arguments, "--project", str(PROJECT)], env=environment, check=True)
    except FileNotFoundError as error:
        raise DevelopmentError("uv is not installed, see https://docs.astral.sh/uv/") from error


def sync() -> None:
    make_private(ENVIRONMENT.parent)
    uv("sync", "--locked", "--quiet", "--python", str(Path(sys.executable).resolve()), "--no-python-downloads")
    ENVIRONMENT.chmod(0o700)
    # uv lets everybody write its lock file, and `artifacts-close` refuses such files:
    if (lock := ENVIRONMENT / ".lock").exists():
        lock.chmod(0o600)
    check()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("sync", "upgrade", "check"))
    parser.add_argument("--install-uv", action="store_true", help="install the pinned uv first if this computer has none")
    args = parser.parse_args()
    command = args.command
    try:
        if args.install_uv:
            install_uv()
        if command == "upgrade":
            uv("lock", "--upgrade")
        if command == "check":
            check()
        else:
            sync()
    except (DevelopmentError, OSError, subprocess.CalledProcessError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(ENVIRONMENT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
