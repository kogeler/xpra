#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""Build or test one executable on a hosted runner, or assemble those of all runners and publish them as one release.

The order makes an interrupted run harmless: a draft is filled and compared
first, and only a complete one becomes public. Every release of this program
carries a marker, and nothing without that marker is ever changed or deleted.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import job
import tomllib

TAG_PREFIX = "standalone-"
OWNER = "xpra-standalone-release"
MARKER = "<!-- xpra-standalone-release: "
KEEP = 10
ARTIFACTS = job.PROJECT_ROOT / ".artifacts"
ZED = job.MAINTENANCE_ROOT / "infra" / "live" / "zed.toml"
# these need a render node, which the hosted runner does not have:
HARDWARE = ("hardware-x11", "hardware-wayland")
# these take no part in the throttled checks: a measurement, and tests without a second computer
NOT_THROTTLED = ("quic-memory", "unit")
# on a hosted runner about as slow as 0.2 on the computer of the operator:
THROTTLE = "0.5"
Gh = Callable[..., str]


class ReleaseError(RuntimeError):
    """The release cannot be published, or was taken back."""


def gh(*arguments: str) -> str:
    result = subprocess.run(["gh", *arguments], check=False, capture_output=True, text=True)
    if result.returncode:
        raise ReleaseError(f"gh {' '.join(arguments[:3])} failed: {result.stderr.strip()[-1000:]}")
    return result.stdout


def marker(tag: str, commit: str, run_id: str) -> str:
    return MARKER + json.dumps({"schema": 1, "owner": OWNER, "tag": tag, "commit": commit, "run_id": run_id}, sort_keys=True) + " -->"


def read_marker(release: dict[str, Any]) -> dict[str, Any]:
    """Our record of a release, or nothing if it is not ours."""
    lines = [line for line in (release.get("body") or "").splitlines() if line.startswith(MARKER)]
    if len(lines) != 1 or not lines[0].endswith(" -->"):
        return {}
    try:
        record = json.loads(lines[0].removeprefix(MARKER).removesuffix(" -->"))
    except ValueError:
        return {}
    if not isinstance(record, dict) or record.get("schema") != 1 or record.get("owner") != OWNER:
        return {}
    tag = record.get("tag", "")
    return record if tag == release["tag_name"] and tag.startswith(TAG_PREFIX) else {}


class GitHub:
    """The few operations on releases which are needed here."""

    def __init__(self, repository: str, run: Gh = gh) -> None:
        self.api = f"repos/{repository}"
        self.repository = repository
        self.run = run

    def releases(self) -> list[dict[str, Any]]:
        return json.loads(self.run("api", "--paginate", "--slurp", f"{self.api}/releases?per_page=100"))

    def all_releases(self) -> list[dict[str, Any]]:
        return [release for page in self.releases() for release in page]

    def tag_commit(self, tag: str) -> str:
        found = json.loads(self.run("api", f"{self.api}/git/matching-refs/tags/{tag}"))
        exact = [ref for ref in found if ref["ref"] == f"refs/tags/{tag}"]
        return exact[0]["object"]["sha"] if exact else ""

    def delete(self, release: dict[str, Any], commit: str) -> None:
        """The tag goes first: if the second step fails, the release still tells what to finish."""
        if self.tag_commit(release["tag_name"]) == commit:
            self.run("api", "--method", "DELETE", f"{self.api}/git/refs/tags/{release['tag_name']}")
        self.run("api", "--method", "DELETE", f"{self.api}/releases/{release['id']}")

    def find(self, tag: str) -> dict[str, Any] | None:
        found = [release for release in self.all_releases() if release["tag_name"] == tag]
        if len(found) > 1:
            raise ReleaseError(f"more than one release has the tag {tag}")
        return found[0] if found else None


def verify_assets(release: dict[str, Any], assets: list[Path]) -> None:
    remote = {asset["name"]: (asset["size"], asset["digest"], asset["state"]) for asset in release["assets"]}
    local = {path.name: (path.stat().st_size, "sha256:" + job.background_job.sha256_file(path), "uploaded") for path in assets}
    if remote != local:
        changed = sorted(name for name in remote.keys() | local.keys() if remote.get(name) != local.get(name))
        raise ReleaseError(f"GitHub does not have the files which were built: {changed}")


def publish(github: GitHub, *, tag: str, commit: str, title: str, notes: str, assets: list[Path], run_id: str) -> None:
    if (previous := github.find(tag)) is not None:
        # a draft of an earlier attempt of this same workflow run
        if not previous["draft"] or read_marker(previous).get("run_id") != run_id:
            raise ReleaseError(f"{tag} exists already; raise the number of the fork in tools/package_version.py")
        github.delete(previous, commit)
    if github.tag_commit(tag):
        raise ReleaseError(f"the tag {tag} exists already")
    body = assets[0].parent / "notes.md"
    body.write_text(f"{notes}\n\n{marker(tag, commit, run_id)}\n", encoding="utf-8")
    try:
        github.run("release", "create", tag, "--repo", github.repository, "--draft", "--target", commit, "--title", title,
                   "--notes-file", str(body), *map(str, assets))
        draft = github.find(tag)
        if draft is None or not draft["draft"] or read_marker(draft).get("commit") != commit:
            raise ReleaseError("the draft is not what was created")
        verify_assets(draft, assets)
        github.run("release", "edit", tag, "--repo", github.repository, "--draft=false")
        published = github.find(tag)
        if published is None or published["draft"] or github.tag_commit(tag) != commit:
            raise ReleaseError("the release is not public at the right commit")
        verify_assets(published, assets)
    except (ReleaseError, KeyError, ValueError) as error:
        failed = github.find(tag)
        if failed is not None and read_marker(failed).get("run_id") == run_id:
            github.delete(failed, commit)
            raise ReleaseError(f"{error}; the release was taken back") from error
        raise


def enforce_retention(github: GitHub, current: str) -> list[str]:
    """Keep the newest releases of this program; the DEB releases and manual ones are not touched."""
    ours = [release for release in github.all_releases() if not release["draft"] and read_marker(release)]
    ours.sort(key=lambda release: release["published_at"], reverse=True)
    if current not in [release["tag_name"] for release in ours[:KEEP]]:
        raise ReleaseError("the new release is not among the newest ones")
    for release in ours[KEEP:]:
        github.delete(release, read_marker(release)["commit"])
    return [release["tag_name"] for release in ours[KEEP:]]


def collect_assets(builds: list[str], destination: Path) -> list[Path]:
    destination.mkdir(mode=0o700)
    assets = []
    for name in builds:
        payload, directory = job.load_build(name)
        executable = destination / payload["build"]["executable"]
        shutil.copy(directory / executable.name, executable)
        manifest = destination / f"{executable.name}.manifest.json"
        shutil.copy(directory / "manifest.json", manifest)
        assets += [executable, manifest]
    document = destination / "standalone.md"
    shutil.copy(job.DOCUMENT, document)
    assets.append(document)
    sums = destination / "SHA256SUMS"
    sums.write_text("".join(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in assets), encoding="utf-8")
    return [*assets, sums]


def release_notes(version: str, source: dict[str, Any]) -> str:
    return f"""Xpra {version} as one executable file for Ubuntu 26.04 and Debian 13, on amd64 and arm64.

Download the file for your system and architecture, make it executable and start it: there is nothing to install.
`standalone.md` has the APT packages and examples, `SHA256SUMS` the checksums.

Source: commit {source['commit']}, based on upstream {source['base_commit']}."""


PROGRAM = (sys.executable, str(job.RUNNER_ROOT / "job.py"))


def run_job(command: str, name: str, *arguments: str) -> None:
    subprocess.run([*PROGRAM, command, name, *arguments], check=True)
    try:
        subprocess.run([*PROGRAM, "wait", name, "--follow"], check=True)
    except subprocess.CalledProcessError as error:
        raise ReleaseError(f"{name} failed") from error
    subprocess.run([*PROGRAM, "remove", name], check=True)


def build_name(distro: str, architecture: str) -> str:
    """The build of one job of the workflow; the workflow hands it over under this name."""
    return f"release-{distro}-{architecture}"


def prove_reproducible(name: str, distro: str) -> None:
    """A second build from scratch has the same bytes. It leaves nothing behind: the disk of a runner is small."""
    again = f"{name}-again"
    run_job("start", again, "--distro", distro, "--scratch")
    subprocess.run([*PROGRAM, "compare", name, again], check=True)
    payload, directory = job.load_build(again)
    # the checks still need the images of the first build, and the second one may have reused one of them:
    spare = sorted(set(payload["images"].values()) - set(job.load_build(name)[0]["images"].values()))
    job.command(["podman", "image", "rm", *spare])
    shutil.rmtree(directory)


def require_runner(architecture: str) -> None:
    if architecture != job.host_architecture():
        raise ReleaseError(f"this job is for {architecture}, but its runner is {job.host_architecture()}")


def build(distro: str, architecture: str) -> None:
    require_runner(architecture)
    run_job("start", build_name(distro, architecture), "--distro", distro)


def hosted_scenarios() -> list[str]:
    sys.path.insert(0, str(job.CHECKS))
    import scenarios

    return [name for name in scenarios.SCENARIOS if name not in HARDWARE]


def build_and_check(distro: str, architecture: str) -> None:
    build(distro, architecture)
    name = build_name(distro, architecture)
    prove_reproducible(name, distro)
    run_job("check", f"{name}-check", "--build", name, "--only", ",".join(hosted_scenarios()))


def check_throttled(source: dict[str, Any], distro: str, architecture: str) -> None:
    """The scenarios once more, with little of a processor for each computer: this changes the order of the events."""
    require_runner(architecture)
    name = received_build(source, distro, architecture)
    run_job("check", f"{name}-throttled-check", "--build", name, "--throttle", THROTTLE,
            "--only", ",".join(n for n in hosted_scenarios() if n not in NOT_THROTTLED))


def received_build(source: dict[str, Any], distro: str, architecture: str, identity: tuple[str, ...] = (
        "commit", "base_commit", "product_tree_sha256", "version")) -> str:
    """One build, which another job of this workflow run has made from the same commit."""
    name = build_name(distro, architecture)
    directory = job.RESULT_ROOT / name
    if not directory.is_dir():
        raise ReleaseError(f"there is no build for {distro} on {architecture}")
    # the transfer does not keep the private modes, and makes the directories which are missing:
    for path in (directory, *directory.parents):
        if not path.is_relative_to(ARTIFACTS):
            break
        path.chmod(0o700)
    for path in directory.iterdir():
        path.chmod(0o600)
    build = job.load_build(name)[0]["build"]
    expected = {"distro": distro, "architecture": architecture,
                "executable": job.executable_name(source["version"], distro, architecture),
                **{key: source[key] for key in identity}}
    if wrong := sorted(key for key, value in expected.items() if build.get(key) != value):
        raise ReleaseError(f"{name} is not the build of this commit: {wrong}")
    return name


def received_builds(source: dict[str, Any]) -> list[str]:
    config = job.load_config()
    return [received_build(source, distro, architecture)
            for distro in sorted(config["distro"]) for architecture in sorted(config["architecture"])]


def zed_directory(architecture: str) -> Path:
    """Download the pinned editor of the live tests; the archive holds one directory."""
    config = tomllib.loads(ZED.read_text(encoding="utf-8"))
    pin, target = config[architecture], job.STATE_ROOT / f"zed-{config['version']}-{architecture}"
    target.mkdir(mode=0o700, parents=True)
    archive = target / "archive"
    subprocess.run(["sh", job.RETRY, "sh", job.RUNNER_ROOT / "fetch.sh", pin["url"], pin["sha256"], archive], check=True)
    with tarfile.open(archive) as stream:
        stream.extractall(target, filter="data")
    archive.unlink()
    return target / "zed.app"


def run_live(source: dict[str, Any], architecture: str, gate: str) -> None:
    """One live test which needs no GPU, with the server and the client which another job has built.

    A change of the tests is not a change of the product, so the commit is left to the publication.
    """
    require_runner(architecture)
    server, client = (received_build(source, distro, architecture, ("base_commit", "product_tree_sha256", "version"))
                      for distro in ("ubuntu-26.04", "debian-13"))
    command = ["make", "--no-print-directory", "-C", str(job.MAINTENANCE_ROOT), "live-without-gpu", "CASE=", "STACK=develop",
               "RUN=hosted", f"GATE={gate}", f"STANDALONE_SERVER_RUN={server}", f"STANDALONE_CLIENT_RUN={client}"]
    if gate in ("live-rgb", "live-debian-server-rgb"):
        command.append(f"ZED_DIRECTORY={zed_directory(architecture)}")
    subprocess.run(command, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("test", "throttled", "live", "build", "assemble", "publish"))
    step = parser.parse_args().step
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise ReleaseError("only a hosted workflow does this")
    source = job.source_identity()
    if source["commit"] != os.environ["GITHUB_SHA"]:
        raise ReleaseError("the checkout is not the dispatched commit")
    # the tests get no token of GitHub, and need none. The version may be published already:
    if step == "live":
        run_live(source, os.environ["XPRA_CI_ARCHITECTURE"], os.environ["XPRA_CI_LIVE_GATE"])
        return 0
    if step in ("test", "throttled"):
        system = os.environ["XPRA_CI_DISTRO"], os.environ["XPRA_CI_ARCHITECTURE"]
        build_and_check(*system) if step == "test" else check_throttled(source, *system)
        return 0
    tag, github = TAG_PREFIX + source["version"], GitHub(os.environ["GITHUB_REPOSITORY"])
    if (existing := github.find(tag)) is not None and not existing["draft"]:
        raise ReleaseError(f"{tag} is published already; raise the number of the fork in tools/package_version.py")
    if step == "build":
        build(os.environ["XPRA_CI_DISTRO"], os.environ["XPRA_CI_ARCHITECTURE"])
        return 0
    run_id, attempt = os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_RUN_ATTEMPT"]
    assets = collect_assets(received_builds(source), job.STATE_ROOT / f"release-{run_id}-{attempt}-{int(time.time())}")
    for path in assets:
        print(f"{path.stat().st_size:>11} {path.name}")
    if step == "assemble":
        return 0
    publish(github, tag=tag, commit=source["commit"], title=f"Xpra {source['version']}",
            notes=release_notes(source["version"], source), assets=assets, run_id=run_id)
    print(f"published {tag}; removed {', '.join(enforce_retention(github, tag)) or 'no older release'}")
    return 0


if __name__ == "__main__":
    os.umask(0o077)
    try:
        raise SystemExit(main())
    except (ReleaseError, job.JobError, *job.EXPECTED_ERRORS, subprocess.CalledProcessError) as error:
        print(f"error: {error}", file=sys.stderr)
        raise SystemExit(2) from error
