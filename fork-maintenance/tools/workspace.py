#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""What belongs to this checkout on a computer which several checkouts share.

Podman, the processors and the knowledge base are shared by every worktree of
this repository. This is the only module which creates containers, networks
and images: each of them gets the label of the checkout which made it, and a
stand looks only for objects with its own label. `test_workspace.py` finds
every other place which creates one.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import podman_policy

LABEL = "io.xpra.fork-maintenance"
WORKSPACE = f"{LABEL}.workspace"
STAND = f"{LABEL}.stand"
RUN_NAME = f"{LABEL}.run-name"
REMOVE_ATTEMPTS = 20
CREATING = ("run", "create", "build", "network create")
IDENTIFIER_RE = re.compile(r"[0-9a-f]{12}")
PROCESSOR_LOCKS = "XPRA_FORK_PROCESSOR_LOCKS"


class WorkspaceError(RuntimeError):
    """The shared state of this computer does not allow the step."""


def checkout_of(path: Path) -> Path:
    """The checkout of this tool; a live job runs from a frozen copy of it below `.artifacts/`."""
    parts = path.parts
    if ".artifacts" in parts:
        return Path(*parts[:len(parts) - 1 - parts[::-1].index(".artifacts")])
    return path.parents[2]


ROOT = checkout_of(Path(__file__).resolve())


def identifier(root: Path | None = None) -> str:
    """It outlives the loss of `.artifacts/`, so a checkout knows its objects after any failure."""
    return hashlib.sha256(os.fsencode((root or ROOT).resolve())).hexdigest()[:12]


def command(argv: Sequence[str], *, check: bool = True, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    podman_policy.validate_podman_argv(argv)
    result = subprocess.run(list(argv), check=False, cwd=cwd, text=True, capture_output=True)
    if check and result.returncode:
        raise WorkspaceError(f"command failed ({result.returncode}): {argv!r}\n{result.stdout}{result.stderr}")
    return result


# --- objects of Podman ------------------------------------------------------


def labels(stand: str, run: str = "", more: Mapping[str, str] | None = None) -> dict[str, str]:
    """The complete labels of one object; `more` has the short names of what the stand adds."""
    values = {"stand": stand, "workspace": identifier(), **({"run-name": run} if run else {}), **(more or {})}
    return {f"{LABEL}.{name}": str(value) for name, value in values.items()}


def create(verb: str, object_labels: Mapping[str, str]) -> list[str]:
    """The beginning of the one kind of command which makes a container, a network or an image."""
    if verb not in CREATING:
        raise WorkspaceError(f"podman {verb} does not create an object of a stand")
    if object_labels.get(WORKSPACE) != identifier() or not object_labels.get(STAND):
        raise WorkspaceError(f"podman {verb} has no label of this checkout and its stand")
    return ["podman", *verb.split(), *(text for name, value in object_labels.items() for text in ("--label", f"{name}={value}"))]


def filters(stand: str = "", run: str = "") -> list[str]:
    """Only objects of this checkout, and of one stand or one job of it."""
    wanted = {WORKSPACE: identifier(), **({STAND: stand} if stand else {}), **({RUN_NAME: run} if run else {})}
    return [text for name, value in wanted.items() for text in ("--filter", f"label={name}={value}")]


def object_name(stand: str, *roles: str, token: str = "") -> str:
    return "-".join((stand, *roles, token or uuid.uuid4().hex[:12]))


def image_name(repository: str, tag: str) -> str:
    """For people and for the listing: the ID which the build returned decides what runs."""
    return f"localhost/{repository}:{identifier()}-{tag}"


LISTS = {
    "container": ("podman", "ps", "--all", "--quiet", "--no-trunc"),
    "network": ("podman", "network", "ls", "--quiet", "--no-trunc"),
    "image": ("podman", "image", "ls", "--quiet", "--no-trunc"),
}


@dataclass(frozen=True)
class Object:
    kind: str
    id: str
    names: tuple[str, ...]
    labels: dict[str, str]
    running: bool = False

    @property
    def stand(self) -> str:
        return self.labels.get(STAND, "")

    @property
    def run(self) -> str:
        return self.labels.get(RUN_NAME, "")


def inspect(kind: str, object_id: str) -> Object | None:
    """One object, or nothing when it is gone meanwhile."""
    result = command(["podman", kind, "inspect", object_id], check=False)
    if result.returncode:
        exists = command(["podman", kind, "exists", object_id], check=False).returncode
        if exists == 1:
            return None
        raise WorkspaceError(f"cannot inspect the {kind} {object_id}: {result.stderr.strip()}")
    item: dict[str, Any] = json.loads(result.stdout)[0]
    if kind == "image":
        names = tuple(item.get("RepoTags") or ())
    else:
        names = (str(item.get("Name", item.get("name", ""))).lstrip("/"),)
    found = (item.get("Config") or {}).get("Labels") or item.get("Labels") or item.get("labels") or {}
    return Object(kind, str(item.get("Id", item.get("id", ""))).removeprefix("sha256:"), names, dict(found),
                  bool((item.get("State") or {}).get("Running")) if kind == "container" else False)


def objects(selected: Sequence[str], kinds: Sequence[str] = tuple(LISTS)) -> list[Object]:
    found = []
    for kind in kinds:
        ids = dict.fromkeys(command([*LISTS[kind], *selected]).stdout.split())
        found += [item for object_id in ids if (item := inspect(kind, object_id.removeprefix("sha256:"))) is not None]
    return found


def remove_container(object_id: str, run: Callable[..., subprocess.CompletedProcess[str]] | None = None) -> None:
    """Stop and remove one container of this checkout.

    Podman 5.7 can fail while programs which `podman exec` started still run:
    each call then ends one of them, and the container stays.
    """
    run = run or command
    for _attempt in range(REMOVE_ATTEMPTS):
        result = run(["podman", "rm", "--force", object_id], check=False)
        if result.returncode == 0 or run(["podman", "container", "exists", object_id], check=False).returncode == 1:
            return
        time.sleep(0.2)
    raise WorkspaceError(f"cannot remove the container {object_id}: {result.stderr.strip()}")


def remove(selected: Sequence[Object]) -> list[Object]:
    """Remove these objects, and return those which something else still uses."""
    for item in selected:
        if item.kind == "container":
            with contextlib.suppress(WorkspaceError):  # it is named as left
                remove_container(item.id)
    for item in selected:
        if item.kind == "network":
            command(["podman", "network", "rm", item.id], check=False)
    images = [item for item in selected if item.kind == "image"]
    # an image goes after those which were made from it:
    while images:
        left = []
        for item in images:
            for name in item.names or (item.id,):
                command(["podman", "image", "rm", name], check=False)
            if (now := inspect("image", item.id)) is not None:
                left.append(now)
        if [(item.id, item.names) for item in left] == [(item.id, item.names) for item in images]:
            break
        images = left
    return [now for item in selected if (now := inspect(item.kind, item.id)) is not None]


# --- the checkouts of this repository ---------------------------------------


def main_checkout(root: Path | None = None) -> Path:
    """The checkout with the repository itself; it has what all worktrees share."""
    common = Path(command(["git", "-C", str(root or ROOT), "rev-parse", "--path-format=absolute", "--git-common-dir"]).stdout.strip())
    if common.name != ".git":
        raise WorkspaceError(f"the repository has no main checkout: {common}")
    return common.parent.resolve()


def checkouts(root: Path | None = None) -> list[Path]:
    listing = command(["git", "-C", str(root or ROOT), "worktree", "list", "--porcelain", "-z"]).stdout.split("\0")
    return [Path(line.removeprefix("worktree ")) for line in listing if line.startswith("worktree ")]


@contextmanager
def directory_lock(directory: Path) -> Iterator[None]:
    """Exclude the other checkouts while this one changes a shared directory. It leaves no file behind."""
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


# --- processors -------------------------------------------------------------


def processor_directory() -> Path:
    return Path(f"/run/user/{os.getuid()}/xpra-fork-maintenance-processors")


def reserve_processors(count: int, directory: Path | None = None) -> tuple[int, ...]:
    """Run this process and its children on processors which no other reservation has.

    The locks belong to the returned descriptors: they end with the last
    process which inherited them, however it ends.
    """
    available = sorted(os.sched_getaffinity(0))
    if count < 1:
        raise WorkspaceError("CPUS must be a positive number")
    directory = directory or processor_directory()
    directory.mkdir(mode=0o700, exist_ok=True)
    taken: dict[int, int] = {}
    with directory_lock(directory):
        for processor in available:
            if len(taken) == count:
                break
            descriptor = os.open(directory / f"{processor}.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                os.close(descriptor)
            else:
                taken[processor] = descriptor
        if len(taken) < count:
            for descriptor in taken.values():
                os.close(descriptor)
            raise WorkspaceError(f"only {len(taken)} of {len(available)} processors are free, CPUS={count} needs more")
    os.sched_setaffinity(0, taken)
    print(f"processors={','.join(map(str, taken))}", flush=True)
    return tuple(taken.values())


def processors(count: int | None) -> tuple[int, ...]:
    """The reservation of a job: the one of its suite, a new one, or none."""
    inherited = os.environ.pop(PROCESSOR_LOCKS, "")
    if inherited:
        descriptors = tuple(int(value) for value in inherited.split(","))
        for descriptor in descriptors:
            if Path(os.readlink(f"/proc/self/fd/{descriptor}")).parent != processor_directory():
                raise WorkspaceError("the inherited reservation of processors is not one")
        return descriptors
    return reserve_processors(count) if count else ()


def inherit(descriptors: Sequence[int]) -> dict[str, Any]:
    """Arguments of `subprocess.run` which hand a reservation to a child."""
    if not descriptors:
        return {}
    return {"pass_fds": tuple(descriptors), "env": {**os.environ, PROCESSOR_LOCKS: ",".join(map(str, descriptors))}}


# --- commands ---------------------------------------------------------------


def describe(item: Object) -> str:
    return "\t".join((item.kind, item.id[:12], item.stand, item.run or "-", ",".join(item.names) or "-"))


def clean(repo: Path) -> int:
    """Remove the objects of this checkout which no job owns."""
    import artifacts
    import contrib

    root = contrib.cleanup_state_root(repo)
    for directory in (root.parent, root):
        directory.mkdir(mode=0o700, exist_ok=True)
    with contrib.cleanup_lifecycle_locks(repo):
        jobs = artifacts.job_names(root)[0]
        owned = {(stand, name) for group, stand in artifacts.STANDS.items() for name in jobs[group]}
        found = objects(filters())
        kept = [item for item in found if item.kind != "image" and (item.stand, item.run) in owned
                or item.kind == "image" and owned]
        left = remove([item for item in found if item not in kept])
    for item in kept:
        print(f"kept for a job\t{describe(item)}")
    for item in left:
        print(f"still in use\t{describe(item)}")
    print(f"removed={len(found) - len(kept) - len(left)}")
    return 1 if left else 0


def orphans(repo: Path) -> int:
    """Remove the objects of checkouts which do not exist any more."""
    if main_checkout(repo) != repo.resolve():
        raise WorkspaceError("workspace-orphans runs in the main checkout only")
    present = {identifier(path) for path in checkouts(repo)}
    lost: dict[str, list[Object]] = {}
    for item in objects(["--filter", f"label={WORKSPACE}"]):
        if (owner := item.labels[WORKSPACE]) not in present:
            lost.setdefault(owner, []).append(item)
    code = 0
    for owner, found in sorted(lost.items()):
        if any(item.running for item in found):
            print(f"{owner}: left alone, a container is running")
            code = 1
            continue
        left = remove(found)
        for item in left:
            print(f"{owner}: still in use\t{describe(item)}")
        print(f"{owner}: removed={len(found) - len(left)}")
        code = code or int(bool(left))
    print(f"orphans={len(lost)}")
    return code


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("identifier", "list", "clean", "orphans"))
    action = parser.parse_args().action
    try:
        if action == "identifier":
            print(identifier())
            return 0
        if action == "clean":
            return clean(ROOT)
        if action == "orphans":
            return orphans(ROOT)
        print(f"workspace={identifier()} {ROOT}")
        for item in objects(filters()):
            print(describe(item))
        return 0
    except (RuntimeError, ValueError, OSError) as error:
        print(f"workspace: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
