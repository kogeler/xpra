"""Define the supported Xpra live application and lifecycle profiles."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from live_config import CLIPBOARD_POLICIES as CONFIGURED_CLIPBOARD_POLICIES
from live_config import (
    LiveConfigError,
    load_network_profiles,
    network_profile,
    network_profile_names,
    program_scenarios,
)

CLIPBOARD_POLICIES = CONFIGURED_CLIPBOARD_POLICIES
LIVE_SELECTION = "stacks/develop"
# the explicit decision to run without a GPU; a missing one is an error:
NO_RENDER_NODE = "none"
APPLICATIONS = (
    "zed",
    "hardware",
    "opengl",
    "vkcube",
    "gtk",
    "keyboard",
    "clipboard",
    "subsurface",
    "programs",
)
LIFECYCLES = ("application-exit", "detach", "transport-loss")
ENCODINGS = ("rgb", "h264")
H264_ACCEPTANCE_POLICIES = ("strict", "adaptive-alpha")
H264_FALLBACK_POLICIES = ("fallback-auto", "fallback-h264")
H264_CLIENT_POLICIES = H264_ACCEPTANCE_POLICIES + H264_FALLBACK_POLICIES
# the exact `rgb` pixels, painted by the client with OpenGL on the GPU:
RGB_OPENGL_POLICY = "strict-opengl"
ACCEPTANCE_POLICIES = (*H264_ACCEPTANCE_POLICIES, RGB_OPENGL_POLICY)
CLIENT_POLICIES = (*H264_CLIENT_POLICIES, RGB_OPENGL_POLICY)
ALPHA_SCENARIOS = ("default", "disabled", "both")
SSH_LIFECYCLE_ITERATIONS = 4
SHUTDOWN_ORDERS = ("together", "bus-first", "server-first")
SHUTDOWN_ITERATIONS = 4
# One deliberate SIGABRT of the real server proves the abort oracle and the
# fault-handler native stack; it is a control, not a teardown order under test.
SHUTDOWN_ABORT_CONTROL = "ssh-group-abort-control-01"
# Detach while a multi-window/notification session churns on a
# non-composited client desktop and the pointer keeps moving.
DETACH_CHURN_SCENARIOS = 4
DETACH_CHURN_CYCLES = 6
# Detach from a server owned by a real systemd user manager.
DETACH_PERSISTENT_SCENARIOS = 4
STACK_LIVE_ACCEPTANCE_PROFILES = frozenset(
    {
        ("zed", "application-exit", "rgb", "strict", "default"),
        ("zed", "application-exit", "h264", "adaptive-alpha", "default"),
        ("gtk", "detach", "rgb", "strict", "default"),
        ("gtk", "transport-loss", "rgb", "strict", "default"),
        ("hardware", "application-exit", "h264", "adaptive-alpha", "default"),
        ("opengl", "application-exit", "h264", "adaptive-alpha", "default"),
        ("keyboard", "application-exit", "rgb", "strict", "default"),
        ("clipboard", "application-exit", "rgb", "strict", "default"),
        ("subsurface", "application-exit", "rgb", "strict", "default"),
        ("programs", "application-exit", "rgb", "strict", "default"),
        ("programs", "application-exit", "rgb", RGB_OPENGL_POLICY, "default"),
    }
)
LIVE_ACCEPTANCE_PROFILES = STACK_LIVE_ACCEPTANCE_PROFILES
LIVE_PROFILE_REQUIRED_GATES = {
    ("zed", "application-exit", "rgb", "strict", "default"): "live-rgb",
    ("zed", "application-exit", "h264", "adaptive-alpha", "default"): "live-h264",
    ("gtk", "detach", "rgb", "strict", "default"): "live-xpra-detach",
    (
        "gtk",
        "transport-loss",
        "rgb",
        "strict",
        "default",
    ): "live-xpra-transport-loss",
    (
        "hardware",
        "application-exit",
        "h264",
        "adaptive-alpha",
        "default",
    ): "live-wayland-h264-hardware",
    (
        "opengl",
        "application-exit",
        "h264",
        "adaptive-alpha",
        "default",
    ): "live-wayland-opengl-h264-hardware",
    (
        "keyboard",
        "application-exit",
        "rgb",
        "strict",
        "default",
    ): "live-wayland-keyboard",
    (
        "clipboard",
        "application-exit",
        "rgb",
        "strict",
        "default",
    ): "live-x11-clipboard",
    (
        "subsurface",
        "application-exit",
        "rgb",
        "strict",
        "default",
    ): "live-wayland-subsurface",
    (
        "programs",
        "application-exit",
        "rgb",
        "strict",
        "default",
    ): "live-wayland-programs",
    (
        "programs",
        "application-exit",
        "rgb",
        RGB_OPENGL_POLICY,
        "default",
    ): "live-wayland-programs-opengl",
}


def gpu_client(encoding: str, policy: str) -> bool:
    """Whether the client paints on the GPU, so that it needs the render node and a desktop which uses it."""
    return encoding == "h264" or policy == RGB_OPENGL_POLICY


def exchanged_gate(gate: str) -> str:
    """The same test with the server on Debian 13 and the client on Ubuntu 26.04; the ordinary one is the other way round."""
    return f"live-debian-server-{gate.removeprefix('live-')}"


# Every test has both directions, so a new profile gets the second one by itself.
EXCHANGED_GATES = {exchanged_gate(gate): profile for profile, gate in LIVE_PROFILE_REQUIRED_GATES.items()}
# Everything which can run on a computer without a GPU: whatever does not need one for its client.
WITHOUT_GPU_GATES = {
    direction: profile for profile, gate in sorted(LIVE_PROFILE_REQUIRED_GATES.items()) if not gpu_client(*profile[2:4])
    for direction in (gate, exchanged_gate(gate))
}
DEFAULT_NETWORK_PROFILE = load_network_profiles()[0]
NETWORK_PROFILES = network_profile_names()


class ProfileError(ValueError):
    """Raised when a live profile combines incompatible boundaries."""


def validate_profile(
    *,
    application: str,
    lifecycle: str,
    encoding: str,
    h264_client_policy: str,
    alpha_scenarios: str,
    network_profile_name: str = DEFAULT_NETWORK_PROFILE,
) -> None:
    """Fail closed on unsupported or semantically ambiguous combinations."""
    if application not in APPLICATIONS:
        raise ProfileError(f"unsupported live application: {application}")
    if lifecycle not in LIFECYCLES:
        raise ProfileError(f"unsupported live lifecycle: {lifecycle}")
    if encoding not in ENCODINGS:
        raise ProfileError(f"unsupported live encoding: {encoding}")
    if h264_client_policy not in CLIENT_POLICIES:
        raise ProfileError(f"unsupported client policy: {h264_client_policy}")
    if alpha_scenarios not in ALPHA_SCENARIOS:
        raise ProfileError(f"unsupported alpha scenarios: {alpha_scenarios}")
    try:
        network_profile(network_profile_name)
    except LiveConfigError as error:
        raise ProfileError(str(error)) from error
    profile = (
        application,
        lifecycle,
        encoding,
        h264_client_policy,
        alpha_scenarios,
    )
    if profile not in LIVE_ACCEPTANCE_PROFILES:
        raise ProfileError(f"unsupported live acceptance profile: {profile!r}")


def validate_profile_selection(
    *,
    application: str,
    lifecycle: str,
    encoding: str,
    h264_client_policy: str,
    alpha_scenarios: str,
    selection: str,
    selection_kind: str,
    required_gates: tuple[str, ...],
) -> None:
    """Every live scenario exercises the complete production queue, never a case."""
    profile = (
        application,
        lifecycle,
        encoding,
        h264_client_policy,
        alpha_scenarios,
    )
    gate = LIVE_PROFILE_REQUIRED_GATES.get(profile)
    if gate is None:
        raise ProfileError(f"unsupported live acceptance profile: {profile!r}")
    if selection_kind != "stack" or selection != LIVE_SELECTION:
        raise ProfileError(
            f"all live tests require the complete {LIVE_SELECTION} queue on both endpoints"
        )


def selection_admission(
    lab_root: Path,
    selection: str,
) -> tuple[str, tuple[str, ...]]:
    """Read validated live-admission metadata from the selection authority."""
    tool = lab_root / "infra" / "upstream-tests" / "selection.py"
    if tool.is_symlink() or not tool.is_file():
        raise ProfileError(f"selection validator is unavailable: {tool}")

    def output(action: str) -> str:
        result = subprocess.run(
            (
                sys.executable,
                str(tool),
                "--lab-root",
                str(lab_root),
                "--selection",
                selection,
                action,
            ),
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode:
            detail = result.stderr.strip() or f"exit status {result.returncode}"
            raise ProfileError(f"cannot validate live selection {selection}: {detail}")
        return result.stdout.strip()

    kind = output("kind")
    required_gates = tuple(output("required-gates").splitlines())
    return kind, required_gates


def scenario_specs(
    *, alpha_scenarios: str, lifecycle: str, application: str | None = None, encoding: str | None = None,
    policy: str = "strict",
) -> tuple[tuple[str, bool], ...]:
    """Return stable scenario names and their alpha override."""
    if lifecycle != "application-exit":
        scenarios = ((lifecycle, False), *(
            (f"ssh-{lifecycle}-{iteration:02d}", False)
            for iteration in range(1, SSH_LIFECYCLE_ITERATIONS + 1)
        ))
        if lifecycle == "detach":
            scenarios += tuple((f"ssh-detach-churn-{iteration:02d}", False)
                               for iteration in range(1, DETACH_CHURN_SCENARIOS + 1))
            scenarios += tuple((f"ssh-detach-persistent-{iteration:02d}", False)
                               for iteration in range(1, DETACH_PERSISTENT_SCENARIOS + 1))
        if lifecycle == "transport-loss":
            scenarios += tuple((f"ssh-group-{order}-{iteration:02d}", False)
                               for order in SHUTDOWN_ORDERS for iteration in range(1, SHUTDOWN_ITERATIONS + 1))
            scenarios += ((SHUTDOWN_ABORT_CONTROL, False),)
        return scenarios
    if application == "programs":
        return tuple((name, False) for name in program_scenarios(policy))
    scenarios = {
        "default": (("default-alpha", False),),
        "disabled": (("alpha-disabled", True),),
        "both": (("default-alpha", False), ("alpha-disabled", True)),
    }[alpha_scenarios]
    if application == "hardware" and encoding == "h264":
        scenarios += (("decoder-loss", False),)
    return scenarios


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("application", choices=APPLICATIONS)
    parser.add_argument("lifecycle", choices=LIFECYCLES)
    parser.add_argument("encoding", choices=ENCODINGS)
    parser.add_argument("h264_client_policy", choices=ACCEPTANCE_POLICIES)
    parser.add_argument("alpha_scenarios", choices=ALPHA_SCENARIOS)
    parser.add_argument(
        "network_profile",
        choices=NETWORK_PROFILES,
        nargs="?",
        default=DEFAULT_NETWORK_PROFILE,
    )
    parser.add_argument("--selection", required=True)
    parser.add_argument(
        "--lab-root",
        type=Path,
        default=Path(__file__).resolve().parents[2],
    )
    args = parser.parse_args()
    try:
        validate_profile(
            application=args.application,
            lifecycle=args.lifecycle,
            encoding=args.encoding,
            h264_client_policy=args.h264_client_policy,
            alpha_scenarios=args.alpha_scenarios,
            network_profile_name=args.network_profile,
        )
        selection_kind, required_gates = selection_admission(
            args.lab_root,
            args.selection,
        )
        validate_profile_selection(
            application=args.application,
            lifecycle=args.lifecycle,
            encoding=args.encoding,
            h264_client_policy=args.h264_client_policy,
            alpha_scenarios=args.alpha_scenarios,
            selection=args.selection,
            selection_kind=selection_kind,
            required_gates=required_gates,
        )
    except ProfileError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
