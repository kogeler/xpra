#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""Run the entire production live suite through the existing named job lifecycle, or the part which needs no GPU."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Lock
from time import monotonic

import job
import log_audit
import programs
import runtime_audit
import shutdown_fixture
import workspace
from profiles import (
    DEFAULT_NETWORK_PROFILE,
    DETACH_CHURN_CYCLES,
    EXCHANGED_GATES,
    LIVE_PROFILE_REQUIRED_GATES,
    LIVE_SELECTION,
    NO_RENDER_NODE,
    WITHOUT_GPU_GATES,
    exchanged_gate,
)


# how many members run at the same time, unless they only have some of the processors:
DEFAULT_JOBS = 4

PEER_LOGS = ("server.stdout", "server.stderr", "client.stdout", "client.stderr")
PEER_WARNING_PATTERNS = {
    "ui-callback-error": re.compile(
        rb'(?m)^  File "(?:[^"\r\n]*/)?xpra/'
        rb'(?:server/window/compress\.py", line [0-9]+, in save_screenshot'
        rb'|client/subsystem/notification\.py", line [0-9]+, in _show_notification)\r?$',
    ),
    "packet-handler-error": re.compile(
        rb"(?m)^(?:[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9:,.]+ )?Error processing [^\r\n]+ packet",
        re.IGNORECASE,
    ),
    "wayland-display-name": re.compile(
        rb"['\"]?display-name['\"]? is not a declared signal of WaylandManager", re.IGNORECASE,
    ),
    "codec-startup-timeout": re.compile(
        rb"timed out waiting for the decode thread to load the codecs", re.IGNORECASE,
    ),
    "clipboard-rate-or-timeout": re.compile(
        rb"more than [0-9]+ clipboard requests per second|"
        rb"(?:clipboard|(?:PRIMARY|SECONDARY) selection request)[^\r\n]*timed out", re.IGNORECASE,
    ),
}


def peer_logs(run: str, report_digest: str) -> Iterator[tuple[str, str, bytes]]:
    """The complete, report-bound logs of every peer: scenario, file name, content."""
    report = job.result_path(run)
    job.ensure_private_directory(report.parent)
    job.ensure_private_regular(report)
    raw = report.read_bytes()
    if hashlib.sha256(raw).hexdigest() != report_digest:
        raise job.JobError(f"live suite report changed before peer-log validation: {run}")
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise job.JobError(f"invalid peer-log report: {run}")
    scenarios = payload.get("scenarios")
    if not isinstance(scenarios, list) or not scenarios:
        raise job.JobError(f"live suite peer logs have no scenarios: {run}")
    limit = job.live_runner_module().FRAME_LOG_SCAN_BYTES
    seen = set()
    for scenario in scenarios:
        if not isinstance(scenario, dict):
            raise job.JobError(f"invalid peer-log scenario: {run}")
        name = scenario.get("name")
        if not isinstance(name, str) or not job.NAME_RE.fullmatch(name) or name in seen:
            raise job.JobError(f"invalid peer-log scenario name: {run}")
        seen.add(name)
        directory = report.parent / name
        job.ensure_private_directory(directory)
        digests = scenario.get("artifact_sha256")
        if not isinstance(digests, dict):
            raise job.JobError(f"live suite peer logs have no artifact digests: {run}/{name}")
        detach_logs = ("client.detach.stdout", "client.detach.stderr")
        filenames = PEER_LOGS
        if payload.get("lifecycle_profile") == "detach" or any(name in digests for name in detach_logs):
            filenames += detach_logs
        if name.startswith("ssh-"):
            filenames += ("client.ssh-master.stdout", "client.ssh-master.stderr", "server.sshd.stdout", "server.sshd.stderr")
        if name.startswith("ssh-detach-churn-"):
            filenames += ("server.churn-fixture.stderr", *(
                f"client.churn-{cycle:02d}.{suffix}" for cycle in range(1, DETACH_CHURN_CYCLES + 1)
                for suffix in ("stdout", "stderr", "detach.stdout", "detach.stderr", "pointer.stderr")))
        if not programs.saves_updates(name):
            filenames += (f"{programs.SECOND_CLIENT}.stdout", f"{programs.SECOND_CLIENT}.stderr")
        for filename in filenames:
            path = directory / filename
            job.ensure_private_regular(path)
            with path.open("rb") as stream:
                content = stream.read(limit + 1)
            if len(content) > limit or hashlib.sha256(content).hexdigest() != digests.get(filename):
                raise job.JobError(f"live suite peer log is oversized or changed: {run}/{name}/{filename}")
            yield name, filename, content


def check_peer_logs(run: str, report_digest: str) -> None:
    """Reject warning regressions in complete, report-bound logs of every peer."""
    for name, filename, content in peer_logs(run, report_digest):
        if problems := shutdown_fixture.unexpected_failures(name, filename, content, runtime_audit.failures):
            raise job.JobError(f"live suite runtime failure {','.join(problems)}: {run}/{name}/{filename}")
        for label, pattern in PEER_WARNING_PATTERNS.items():
            if pattern.search(content):
                # Never include a clipboard-bearing log line in diagnostics.
                raise job.JobError(f"live suite warning {label}: {run}/{name}/{filename}")


def unexplained_diagnostics(run: str, report_digest: str) -> list[str]:
    """The errors and warnings of one collected run which no explanation covers."""
    table = log_audit.EXPLAINED
    if job.load_private_json(job.result_path(run))["invocation"]["render_node"] == NO_RENDER_NODE:
        table += log_audit.WITHOUT_RENDER_NODE
    return [f"{run}/{found}" for found in log_audit.unexplained(peer_logs(run, report_digest), table)]


def validate_member(run: str, record: dict[str, object]) -> str:
    job.verify_collected(run, record)
    status = job.load_private_json(job.status_path(run))
    if status.get("result") != "success":
        raise job.JobError(f"live suite member did not pass: {run}")
    result, digest, checks = job.report_validation(run, record, inspect_current_images=False)
    if result != "passed" or not checks or not all(checks.values()):
        raise job.JobError(f"live suite member evidence no longer validates: {run}")
    check_peer_logs(run, digest)
    return digest


class MemberFailed(Exception):
    """A step of one member has failed; its output says why."""


Profile = tuple[str, str, str, str, str]
Members = list[tuple[str, Profile]]


def exchanged(run: str) -> bool:
    """This member has its server on Debian 13 and its client on Ubuntu 26.04."""
    return run.endswith(tuple(f"-{name}" for name in EXCHANGED_GATES))


def gate(run: str, profile: Profile) -> str:
    ordinary = LIVE_PROFILE_REQUIRED_GATES[profile]
    return exchanged_gate(ordinary) if exchanged(run) else ordinary


def without_gpu_members(prefix: str, only: str = "") -> Members:
    """What can run on a computer without a GPU: never the complete suite."""
    job.validate_name(prefix)
    if only and only not in WITHOUT_GPU_GATES:
        raise job.JobError(f"{only} does not run without a GPU; choose one of {', '.join(WITHOUT_GPU_GATES)}")
    return [(f"{prefix}-{name}", profile) for name, profile in WITHOUT_GPU_GATES.items() if only in ("", name)]


def members(prefix: str) -> Members:
    """Every profile in both directions, next to each other: a failure shows at once if it belongs to one of them."""
    job.validate_name(prefix)
    # Exercise the shared clipboard/draw queue first, then the other profiles.
    profiles = sorted(
        LIVE_PROFILE_REQUIRED_GATES,
        key=lambda profile: (profile[0] not in {"clipboard", "subsurface"}, profile),
    )
    return [(f"{prefix}-{name}", profile) for profile in profiles
            for name in (LIVE_PROFILE_REQUIRED_GATES[profile], exchanged_gate(LIVE_PROFILE_REQUIRED_GATES[profile]))]


def runtime_images(run: str, digest: str) -> tuple[str, str]:
    """Equal source contexts cannot substitute for equal executed image IDs."""
    path = job.result_path(run)
    job.ensure_private_regular(path)
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise job.JobError("live suite report changed before runtime-image comparison")
    try:
        payload = json.loads(raw)
        images = tuple(payload["images"][role]["id"] for role in ("server", "client"))
        if not all(isinstance(value, str) and re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", value) for value in images):
            raise ValueError("invalid image ID")
        return tuple("sha256:" + value.removeprefix("sha256:") for value in images)
    except (KeyError, TypeError, ValueError) as error:
        raise job.JobError("live suite lacks exact runtime-image identities") from error


def current_inputs() -> tuple[str, str, str]:
    runner = job.live_runner_module()
    source, _marker, _revision = runner.resolve_embedded_source()
    selection = runner.resolve_patch_selection(LIVE_SELECTION, None)
    return source, selection.digest, job.harness_sha256()


def retained_record(run: str) -> dict[str, object]:
    owner = job.record_path(run)
    if owner.exists() or owner.is_symlink():
        return job.load_record(run)
    record = job.load_remove_transaction(run)["record"]
    if any(path.exists() or path.is_symlink() for path in job.removal_runtime_paths(run).values()):
        raise job.JobError(f"live suite member removal is incomplete: {run}")
    if not job.record_is_current(record):
        raise job.JobError(f"live suite member harness is stale: {run}")
    job.validate_input_provenance(
        record["input_provenance"], application=record["application"], run=run,
        selection=record["selection"], harness_digest=record["harness_sha256"],
    )
    return record


def bound_member(run: str, profile: Profile, expected_inputs: tuple[str, str, str]) -> tuple[dict[str, object], str]:
    """The record and the report digest of one passed member, which ran this profile on the current candidate."""
    record = retained_record(run)
    observed = tuple(record[key] for key in (
        "application", "lifecycle", "encoding", "h264_client_policy", "alpha_scenarios",
    ))
    if observed != profile:
        raise job.JobError(f"wrong live suite profile: {run}")
    digest = validate_member(run, record)
    provenance = record["input_provenance"]
    identity = (
        provenance["source_commit"], provenance["server_selection_sha256"],
        provenance["harness_sha256"],
    )
    if identity != expected_inputs:
        raise job.JobError(f"live suite member does not bind the current candidate: {run}")
    packages = provenance["packages"]
    if (packages["server"]["distro"], packages["client"]["distro"]) != (
        ("debian-13", "ubuntu-26.04") if exchanged(run) else ("ubuntu-26.04", "debian-13")
    ):
        raise job.JobError(f"live suite member has the wrong executables: {run}")
    return record, digest


def check(prefix: str) -> dict[str, object]:
    """Revalidate the retained named results of all profiles in both directions, not a caller-supplied subset."""
    expected_inputs = current_inputs()
    common: tuple[object, ...] | None = None
    zed: tuple[object, object] | None = None
    # the contexts and images, and the executables, of each direction:
    built: dict[bool, tuple[object, ...]] = {}
    executables: dict[bool, tuple[str, str]] = {}
    results: dict[str, str] = {}
    for run, profile in members(prefix):
        record, digest = bound_member(run, profile, expected_inputs)
        if record["render_node"] == NO_RENDER_NODE:
            raise job.JobError(f"the complete live suite needs a GPU: {run}")
        # Application fixtures differ; source, queue and physical profile must not.
        provenance = record["input_provenance"]
        packages = provenance["packages"]
        pair = packages["server"]["archive_sha256"], packages["client"]["archive_sha256"]
        if executables.setdefault(exchanged(run), pair) != pair:
            raise job.JobError(f"live suite member has the wrong executables: {run}")
        shared = tuple(provenance[key] for key in (
            "source_archive_sha256", "source_workflow_sha256", "server_selection_resolution_sha256",
        )) + (record["render_node"], record["network_profile"])
        if common is not None and shared != common:
            raise job.JobError(f"live suite members have different frozen inputs: {run}")
        common = shared
        # each direction has its own images, because the systems of its endpoints are exchanged
        own = (provenance["server_context_sha256"], provenance["server_context_archive_sha256"], *runtime_images(run, digest))
        if built.setdefault(exchanged(run), own) != own:
            raise job.JobError(f"live suite members of one direction have different frozen inputs: {run}")
        if profile[0] == "zed":
            application = (provenance["zed_archive_sha256"], provenance["zed_binary_sha256"])
            if zed is not None and application != zed:
                raise job.JobError("live suite Zed payload changed between its members")
            zed = application
        results[run] = digest
    if executables[True] != executables[False][::-1]:
        raise job.JobError("live suite did not exchange the same two executables")
    if current_inputs() != expected_inputs:
        raise job.JobError("live suite inputs changed during verification")
    if found := [text for run, digest in results.items() for text in unexplained_diagnostics(run, digest)]:
        raise job.JobError("\n".join(("live suite logs contain unexplained diagnostics:", *found)))
    return {
        "schema": 1, "result": "passed", "selection": LIVE_SELECTION,
        "source_commit": expected_inputs[0], "selection_sha256": expected_inputs[1],
        "harness_sha256": expected_inputs[2], "reports": results,
        "log_audit_sha256": job.sha256_file(Path(log_audit.__file__)),
    }


def continuation(prefix: str, first: str | None) -> list[tuple[str, tuple[str, str, str, str, str]]]:
    """The ordered members to run: all of them, or those from one gate to the last."""
    runs = members(prefix)
    if not first:
        return runs
    gates = [gate(run, profile) for run, profile in runs]
    if first not in gates:
        raise job.JobError(f"unknown live suite gate: {first}")
    return runs[gates.index(first):]


def in_order_of_images(runs: Members) -> tuple[Members, Members]:
    """The first member of each direction builds the images which the other ones of that direction have to share."""
    first: dict[bool, tuple[str, Profile]] = {}
    for member in runs:
        first.setdefault(exchanged(member[0]), member)
    return list(first.values()), [member for member in runs if member not in first.values()]


def run_members(runs: Members, args: argparse.Namespace, expected: tuple[str, str, str]) -> tuple[int, int]:
    """
    Run these, up to `args.jobs` of them at the same time.
    Returns the first error code, and the number of unexplained diagnostics.
    After a failure nothing more is started, and those which are running still end in the ordinary way.
    """
    for run, _profile in runs:
        for path in (
            job.record_path(run), job.freeze_record_path(run), job.freeze_prelaunch_path(run),
            job.remove_transaction_path(run), job.status_path(run), job.log_path(run),
            job.result_path(run).parent,
        ):
            if path.exists() or path.is_symlink():
                raise job.JobError(f"live suite requires fresh RUN names: {path}")
    stop = Event()
    # for the output, and for everything which this process does itself:
    lock = Lock()
    codes: list[int] = []
    passed: list[str] = []
    failed: list[str] = []
    unexplained: list[str] = []

    def run_member(run: str, profile: Profile) -> None:
        with lock:
            if stop.is_set():
                return
            if current_inputs() != expected:
                raise job.JobError("live suite candidate changed; do not combine different candidates")
            print(f"live suite: {run}", flush=True)
        begun = monotonic()
        application, lifecycle, encoding, policy, alpha = profile
        command = [
            "make", "--no-print-directory", "-C", str(job.MAINTENANCE_ROOT), "live-start",
            "CASE=", "STACK=develop", "PATCH_MODE=patched", f"RUN={run}",
            f"APPLICATION={application}", f"LIFECYCLE={lifecycle}", f"ENCODING={encoding}",
            f"H264_CLIENT_POLICY={policy}", f"ALPHA_SCENARIOS={alpha}",
            f"NETWORK_PROFILE={args.network_profile}",
        ]
        if exchanged(run):
            command += [f"STANDALONE_{role}_RUN={os.environ.get(f'XPRA_FORK_STANDALONE_{other}_RUN', '')}"
                        for role, other in (("SERVER", "CLIENT"), ("CLIENT", "SERVER"))]
        if args.render_node:
            command.append(f"RENDER_NODE={args.render_node}")
        if args.zed_directory:
            command.append(f"ZED_DIRECTORY={args.zed_directory}")
        for invocation in (
            command,
            [sys.executable, str(Path(job.__file__)), "wait", run],
            [sys.executable, str(Path(job.__file__)), "remove", run],
        ):
            result = subprocess.run(
                invocation, check=False, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                **workspace.inherit(args.reserved))
            with lock:
                # the lines of one step stay together:
                print(result.stdout, end="", flush=True)
                if result.returncode:
                    codes.append(result.returncode)
                    print(f"live suite stopped at {run}; inspect its named logs before retrying", file=sys.stderr, flush=True)
                    raise MemberFailed(run)
        with lock:
            # A rendering/paste pass cannot conceal a late startup or conversion
            # warning. Stop before launching another physical profile.
            digest = validate_member(run, retained_record(run))
            # The other diagnostics are read from the retained logs again by every check,
            # so the remaining profiles can still run and show theirs.
            for text in unexplained_diagnostics(run, digest):
                print(f"unexplained diagnostic: {text}", flush=True)
                unexplained.append(text)
            passed.append(run)
            print(f"live suite: {run} passed in {(monotonic() - begun) / 60:.1f} minutes", flush=True)

    def attempt(run: str, profile: Profile) -> None:
        try:
            run_member(run, profile)
        except BaseException:
            failed.append(run)
            stop.set()
            raise

    try:
        for members_at_once in in_order_of_images(runs):
            with ThreadPoolExecutor(max_workers=args.jobs) as pool:
                started = [pool.submit(attempt, run, profile) for run, profile in members_at_once]
            for future in started:
                future.result()
    except MemberFailed:
        pass
    finally:
        if failed:
            for name, names in (("passed", passed), ("failed", failed), ("not run", [
                    run for run, _profile in runs if run not in passed + failed])):
                print(f"live suite: {name}: {' '.join(names) or 'none'}", file=sys.stderr, flush=True)
    return codes[0] if codes else 0, len(unexplained)


def run_without_gpu(args: argparse.Namespace) -> int:
    """Run the gates which need no GPU, or one of them; each one is checked like a member of the complete suite."""
    expected = current_inputs()
    runs = without_gpu_members(args.run, args.gate)
    args.render_node = NO_RENDER_NODE
    code, unexplained = run_members(runs, args, expected)
    if code or unexplained:
        return code or 1
    reports = {}
    for run, profile in runs:
        record, reports[run] = bound_member(run, profile, expected)
        if record["render_node"] != NO_RENDER_NODE:
            raise job.JobError(f"this member had a GPU: {run}")
    print(json.dumps({"schema": 1, "result": "passed", "gpu": False, "source_commit": expected[0],
                      "selection_sha256": expected[1], "harness_sha256": expected[2], "reports": reports},
                     indent=2, sort_keys=True))
    return 0


def run_all(args: argparse.Namespace) -> int:
    if args.render_node == NO_RENDER_NODE:
        raise job.JobError("the complete live suite needs a GPU; `make live-without-gpu` runs the gates which do not")
    expected = current_inputs()
    code, unexplained = run_members(continuation(args.run, args.from_gate), args, expected)
    if code:
        return code
    if args.from_gate:
        # the profiles before the gate ran under another prefix, or on another candidate:
        print(
            f"live suite continued from {args.from_gate} through the last profile; "
            "this is not acceptance: run a complete suite under a fresh prefix",
            flush=True,
        )
        return int(bool(unexplained))
    print(json.dumps(check(args.run), indent=2, sort_keys=True))
    return 0


def main() -> int:
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "check", "without-gpu"))
    parser.add_argument("run", help="fresh prefix for the named jobs")
    parser.add_argument("--network-profile", default=DEFAULT_NETWORK_PROFILE)
    parser.add_argument("--render-node")
    parser.add_argument("--zed-directory")
    parser.add_argument(
        "--from", dest="from_gate",
        help="continue with this gate and the ones after it (run only, never acceptance)",
    )
    parser.add_argument("--gate", default="", help="only this gate (without-gpu only)")
    parser.add_argument("--cpus", type=int, help="run on this number of processors, which no other such job has")
    parser.add_argument("--jobs", type=int, help=f"run this many members at the same time: {DEFAULT_JOBS}, or 1 with --cpus")
    args = parser.parse_args()
    if args.jobs is None:
        args.jobs = 1 if args.cpus else DEFAULT_JOBS
    if args.jobs < 1:
        parser.error("--jobs must be at least 1")
    try:
        args.reserved = workspace.processors(args.cpus)
        if args.action == "without-gpu":
            return run_without_gpu(args)
        if args.gate:
            raise job.JobError("the complete live suite has no single gate")
        if args.action == "run":
            return run_all(args)
        if args.from_gate:
            raise job.JobError("live suite check always verifies all profiles")
        print(json.dumps(check(args.run), indent=2, sort_keys=True))
        return 0
    except (job.JobError, workspace.WorkspaceError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
