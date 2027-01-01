#!/usr/bin/env python3
"""Exercise tracked applications across isolated Xpra live sessions."""

from __future__ import annotations

import argparse
import ast
import atexit
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path, PurePosixPath
from typing import Any

TOOLS_ROOT = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(TOOLS_ROOT))

import clipboard_fixture_common  # noqa: E402 - preserve post-bootstrap import order
import container_payload  # noqa: E402 - needs the tools-path bootstrap above
import dev_environment  # noqa: E402 - needs the tools-path bootstrap above
import downloads  # noqa: E402 - needs the tools-path bootstrap above
import decoder_recovery  # noqa: E402 - preserve post-bootstrap import order
import live_config  # noqa: E402 - preserve post-bootstrap import order
import package_runtime  # noqa: E402 - preserve post-bootstrap import order
import peer_processes  # noqa: E402 - preserve post-bootstrap import order
import PIL  # noqa: E402 - preserve post-bootstrap import order
import podman_policy  # noqa: E402 - needs the tools-path bootstrap above
import workspace  # noqa: E402 - needs the tools-path bootstrap above
import runtime_audit  # noqa: E402 - needs the tools-path bootstrap above
import ssh_fixture  # noqa: E402 - preserve post-bootstrap import order
import shutdown_fixture  # noqa: E402 - preserve post-bootstrap import order
import programs  # noqa: E402 - preserve post-bootstrap import order
from PIL import Image, ImageChops, ImageStat  # noqa: E402 - preserve post-bootstrap import order
from profiles import (  # noqa: E402 - preserve post-bootstrap import order
    ACCEPTANCE_POLICIES,
    ALPHA_SCENARIOS,
    APPLICATIONS,
    CLIENT_POLICIES,
    CLIPBOARD_POLICIES,
    DEFAULT_NETWORK_PROFILE,
    DETACH_CHURN_CYCLES,
    H264_ACCEPTANCE_POLICIES,
    H264_FALLBACK_POLICIES,
    LIFECYCLES,
    NETWORK_PROFILES,
    LIVE_SELECTION,
    NO_RENDER_NODE,
    ProfileError,
    gpu_client,
    scenario_specs,
    validate_profile,
    validate_profile_selection,
)
from xwd_to_png import decode_xwd, save_alpha_visualization  # noqa: E402 - preserve post-bootstrap import order

INFRA_ROOT = Path(__file__).resolve().parent
MAINTENANCE_ROOT = INFRA_ROOT.parent.parent
MAIN_REPOSITORY_ROOT = MAINTENANCE_ROOT.parent
SOURCE_REPOSITORY = MAIN_REPOSITORY_ROOT
SELECTION_TOOL = INFRA_ROOT.parent / "upstream-tests" / "selection.py"
STANDALONE_JOB = INFRA_ROOT.parent / "standalone" / "job.py"
DEVELOPMENT_LOCK = dev_environment.PROJECT / "uv.lock"
BACKGROUND_SUPERVISOR = MAINTENANCE_ROOT / "tools" / "background_job.py"
PAYLOAD_HELPER = MAINTENANCE_ROOT / "tools" / "container_payload.py"
PODMAN_POLICY = MAINTENANCE_ROOT / "tools" / "podman_policy.py"
WORKSPACE_TOOL = MAINTENANCE_ROOT / "tools" / "workspace.py"
LIVE_CONFIG_MODULE = INFRA_ROOT / "live_config.py"
NETWORK_PROFILES_CONFIG = MAINTENANCE_ROOT / "profiles.yml"
LIVE_CLI_CONFIG = MAINTENANCE_ROOT / "live-cli.yml"
DEFAULT_STATE_ROOT = MAIN_REPOSITORY_ROOT / ".artifacts" / "fork-maintenance"
DEFAULT_ZED_DIRECTORY = Path.home() / ".local" / "zed.app"
DEFAULT_RENDER_NODE = Path("/dev/dri/renderD128")
SERVER_DISPLAY = ":150"
SERVER_PORT = 14500
SERVER_WS_PORT = 14501
CLIENT_PROXY_PORT = 14501
CLIENT_DISPLAY = ":0"
WAIT_SECONDS = 60.0
# A lifecycle watchdog, not a transfer deadline: explicit stop follows client
# exit, after all forward, selection and reverse clipboard operations.
CLIPBOARD_MONITOR_SECONDS = 120.0
CLIPBOARD_JSONL_BYTES = 1024 * 1024
CLIPBOARD_JSONL_EVENTS = 128
# the ordinary direction, and the exchanged one of the live-debian-server-* gates:
SYSTEM_PAIRS = (("ubuntu-26.04", "debian-13"), ("debian-13", "ubuntu-26.04"))
# where a user has the executable, and the interpreter inside of its unpacked files:
XPRA_EXECUTABLE = str(package_runtime.EXECUTABLE)
XPRA_PYTHON = str(package_runtime.TREE / "python/bin/python3.14")
EXPECTED_PILLOW_VERSION = dev_environment.locked()["pillow"]
INTERACTION_READY_TITLE = "Xpra Hardware Interaction Ready"
INTERACTION_CLICKED_TITLE = "Xpra Hardware Interaction Clicked"
INTERACTION_CLICK_MARKER = "/tmp/xpra-hardware-pointer-clicked"
INTERACTION_KEY_MARKER = "/tmp/xpra-hardware-keyboard-escape"
INTERACTION_READY_MARKER = "/tmp/xpra-hardware-interaction-ready"
INTERACTION_IDENTITY_ARTIFACT = "interaction.identity.json"
INTERACTION_FIXTURE_SCRIPT = "/opt/xpra-fork-maintenance/interaction_fixture.py"
INTERACTION_SCROLL_ARTIFACT = "interaction.scroll.jsonl"
INTERACTION_SCROLL_BUTTONS = (5, 5, 4, 4, 7, 6)
EMPTY_DAMAGE_PARENT_TITLE = "Xpra Empty Damage Parent"
EMPTY_DAMAGE_CHILD_TITLE = "Xpra Empty Damage Child"
EMPTY_DAMAGE_READY_MARKER = "/tmp/xpra-empty-damage-fixture-ready"
EMPTY_DAMAGE_START_MARKER = "/tmp/xpra-empty-damage-pressure-start"
EMPTY_DAMAGE_PRESSURE_MARKER = "/tmp/xpra-empty-damage-pressure-ready"
EMPTY_DAMAGE_CLICK_MARKER = "/tmp/xpra-empty-damage-child-clicked"
EMPTY_DAMAGE_INPUT_DEADLINE_SECONDS = 3.0
SUBSURFACE_FIXTURE_TITLE = "Xpra Wayland Subsurface Fixture"
SUBSURFACE_REPARENT_TARGET_TITLE = "Xpra Wayland Subsurface Reparent Target"
SUBSURFACE_READY_MARKER = "/tmp/xpra-subsurface-ready"
SUBSURFACE_UPDATE_MARKER = "/tmp/xpra-subsurface-update-two"
SUBSURFACE_RESTORE_MARKER = "/tmp/xpra-subsurface-restore-one"
SUBSURFACE_MOVE_MARKER = "/tmp/xpra-subsurface-move-lower"
SUBSURFACE_STACK_MARKER = "/tmp/xpra-subsurface-create-upper"
SUBSURFACE_LOWER_UPDATE_MARKER = "/tmp/xpra-subsurface-update-lower-under-upper"
SUBSURFACE_FRAME_GENERATION_MARKERS = (
    "/tmp/xpra-subsurface-frame-generation-one",
    "/tmp/xpra-subsurface-frame-generation-two",
)
SUBSURFACE_CONTINUOUS_START_MARKER = "/tmp/xpra-subsurface-continuous-start"
SUBSURFACE_CONTINUOUS_STOP_MARKER = "/tmp/xpra-subsurface-continuous-stop"
SUBSURFACE_CLICK_MARKER = "/tmp/xpra-subsurface-upper-clicked"
SUBSURFACE_DESTROY_LOWER_MARKER = "/tmp/xpra-subsurface-destroy-lower"
SUBSURFACE_DETACH_UPPER_MARKER = "/tmp/xpra-subsurface-detach-upper"
SUBSURFACE_REPARENT_UPPER_MARKER = "/tmp/xpra-subsurface-reparent-upper"
SUBSURFACE_EXIT_MARKER = "/tmp/xpra-subsurface-exit"
SUBSURFACE_INPUT_DEADLINE_SECONDS = 3.0
SUBSURFACE_INPUT_DEADLINE_NS = int(SUBSURFACE_INPUT_DEADLINE_SECONDS * 1_000_000_000)
SUBSURFACE_POINTER_TIMING_ARTIFACT = "subsurface-pointer-timing.json"
SUBSURFACE_CONTINUOUS_LIVENESS_ARTIFACT = "subsurface-continuous-liveness.json"
SUBSURFACE_CONTINUOUS_INFO_ARTIFACT = "server-info-subsurface-continuous-final.txt"
SUBSURFACE_CONTINUOUS_FINAL_PHASE = "continuous-final"
SUBSURFACE_FIXTURE_SCHEMA = 6
SUBSURFACE_CONTINUOUS_MIN_GENERATIONS = 2
SUBSURFACE_CONTINUOUS_MAX_GENERATIONS = 256
SUBSURFACE_CONTINUOUS_MIN_INTERVAL_NS = 50_000_000
SUBSURFACE_CONTINUOUS_ACTIVE_DEADLINE_NS = 5_000_000_000
# reading one capture takes longer than several states last, so they are taken in series, and equal ones are read once:
SUBSURFACE_CONTINUOUS_CAPTURES = """set -eu
for index in 0 1 2 3 4 5 6 7; do
    xwd -silent -id "$1" -out "$2-$index.xwd"
    sleep 0.03
done
sha256sum "$2"-[0-7].xwd
"""
SUBSURFACE_LOWER_BUFFER_SCALE = 2
SUBSURFACE_UPPER_BUFFER_TRANSFORM = "180"
SUBSURFACE_PARENT_DIMENSIONS = {
    "primary": (420, 300),
    "secondary": (360, 260),
}
SUBSURFACE_LOWER_DIMENSIONS = (220, 140)
SUBSURFACE_LOWER_BUFFER_DIMENSIONS = tuple(
    value * SUBSURFACE_LOWER_BUFFER_SCALE for value in SUBSURFACE_LOWER_DIMENSIONS
)
SUBSURFACE_INITIAL_OFFSET = (72, 64)
SUBSURFACE_MOVED_OFFSET = (48, 110)
SUBSURFACE_UPPER_DIMENSIONS = (160, 100)
SUBSURFACE_UPPER_OFFSET = (150, 150)
SUBSURFACE_REPARENT_OFFSET = (80, 70)
SUBSURFACE_POINTER_PARENT_COORDINATES = (
    SUBSURFACE_UPPER_OFFSET[0] + SUBSURFACE_UPPER_DIMENSIONS[0] // 2,
    SUBSURFACE_UPPER_OFFSET[1] + SUBSURFACE_UPPER_DIMENSIONS[1] // 2,
)
SUBSURFACE_POINTER_SURFACE_COORDINATES = (
    SUBSURFACE_UPPER_DIMENSIONS[0] // 2,
    SUBSURFACE_UPPER_DIMENSIONS[1] // 2,
)
SUBSURFACE_OVERLAP_GEOMETRY = (
    SUBSURFACE_UPPER_OFFSET[0],
    SUBSURFACE_UPPER_OFFSET[1],
    SUBSURFACE_MOVED_OFFSET[0]
    + SUBSURFACE_LOWER_DIMENSIONS[0]
    - SUBSURFACE_UPPER_OFFSET[0],
    SUBSURFACE_MOVED_OFFSET[1]
    + SUBSURFACE_LOWER_DIMENSIONS[1]
    - SUBSURFACE_UPPER_OFFSET[1],
)
SUBSURFACE_CONTINUOUS_GEOMETRY = (160, 160, 32, 32)
SUBSURFACE_CONTINUOUS_SOURCE_ORIGINS = {
    "primary": SUBSURFACE_CONTINUOUS_GEOMETRY[:2],
    "lower": (
        SUBSURFACE_CONTINUOUS_GEOMETRY[0] - SUBSURFACE_MOVED_OFFSET[0],
        SUBSURFACE_CONTINUOUS_GEOMETRY[1] - SUBSURFACE_MOVED_OFFSET[1],
    ),
    "upper": (
        SUBSURFACE_CONTINUOUS_GEOMETRY[0] - SUBSURFACE_UPPER_OFFSET[0],
        SUBSURFACE_CONTINUOUS_GEOMETRY[1] - SUBSURFACE_UPPER_OFFSET[1],
    ),
}
SUBSURFACE_PHASES = (
    "initial",
    "changed",
    "restored",
    "moved",
    "stacked",
    "lower-updated",
    "lower-frame-one",
    "lower-frame-two",
    "lower-destroyed",
    "upper-detached",
    "reparented",
)
SUBSURFACE_PARENT_ROLES = ("primary", "secondary")
SUBSURFACE_FRAME_PHASES = ("lower-frame-one", "lower-frame-two")
SUBSURFACE_PHASE_CHILD_LAYOUTS = {
    "initial": (("lower", "primary", SUBSURFACE_INITIAL_OFFSET),),
    "changed": (("lower", "primary", SUBSURFACE_INITIAL_OFFSET),),
    "restored": (("lower", "primary", SUBSURFACE_INITIAL_OFFSET),),
    "moved": (("lower", "primary", SUBSURFACE_MOVED_OFFSET),),
    "stacked": (
        ("lower", "primary", SUBSURFACE_MOVED_OFFSET),
        ("upper", "primary", SUBSURFACE_UPPER_OFFSET),
    ),
    "lower-updated": (
        ("lower", "primary", SUBSURFACE_MOVED_OFFSET),
        ("upper", "primary", SUBSURFACE_UPPER_OFFSET),
    ),
    **{
        phase: (
            ("lower", "primary", SUBSURFACE_MOVED_OFFSET),
            ("upper", "primary", SUBSURFACE_UPPER_OFFSET),
        )
        for phase in SUBSURFACE_FRAME_PHASES
    },
    "lower-destroyed": (("upper", "primary", SUBSURFACE_UPPER_OFFSET),),
    "upper-detached": (),
    "reparented": (("reparented-upper", "secondary", SUBSURFACE_REPARENT_OFFSET),),
}
SUBSURFACE_LOWER_PATTERNS = {
    "initial": "lower-one", "changed": "lower-two", "restored": "lower-one",
    "moved": "lower-one", "stacked": "lower-one", "lower-updated": "lower-two",
    "lower-frame-one": "lower-three", "lower-frame-two": "lower-four",
}
# the fixture's `continuous-start` event, after its fixed prefix:
SUBSURFACE_CONTINUOUS_START_INDEX = 8
SUBSURFACE_CONTINUOUS_ACTIVE_CAPTURES = ("continuous-lower-3", "continuous-lower-4")
SUBSURFACE_INFO_ARTIFACTS = {
    phase: f"server-info-subsurface-{phase}.txt" for phase in SUBSURFACE_PHASES
}
KEYBOARD_FIXTURE_TITLE = "Xpra Wayland Keyboard Fixture"
KEYBOARD_SCENARIO_BASENAME = "live-wayland-keyboard.json"
CLIPBOARD_FIXTURE_TITLE = "Xpra Wayland Clipboard Fixture"
CLIPBOARD_OWNER_COMMAND = "/tmp/xpra-x11-clipboard-owner-command"
CLIPBOARD_MONITOR_COMMAND = "/tmp/xpra-x11-clipboard-monitor-command"
WAYLAND_CLIPBOARD_COMMAND = "/tmp/xpra-wayland-clipboard-command"
CLIPBOARD_CLIENT_SURVIVAL_ARTIFACT = "clipboard-client-survival.identity.json"
CLIPBOARD_TRANSITIONS_ARTIFACT = "clipboard-transitions.json"
CLIPBOARD_SELECTION_RE = re.compile(r"emit\('selection', (?P<source>[0-9]+)\) callbacks=")
CLIPBOARD_F8_RE = re.compile(r"keyboard event: wid=[1-9][0-9]*, keyname='F8', True,")
CLIPBOARD_COMMAND_PUBLISHER = r"""
import os
import pathlib
import secrets
import sys

path = pathlib.Path(sys.argv[1])
payload = (sys.argv[2] + "\n").encode("ascii")
partial = path.with_name(f".{path.name}.{secrets.token_hex(16)}.partial")
descriptor = -1
try:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    flags |= getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(partial, flags, 0o600)
    offset = 0
    while offset < len(payload):
        written = os.write(descriptor, payload[offset:])
        if written <= 0:
            raise OSError("short clipboard command write")
        offset += written
    os.fsync(descriptor)
    os.close(descriptor)
    descriptor = -1
    os.link(partial, path, follow_symlinks=False)
finally:
    if descriptor >= 0:
        os.close(descriptor)
    partial.unlink(missing_ok=True)
"""
CLIPBOARD_LIVE_CHECK_NAMES = (
    "local_initial_targets",
    "local_initial_marker",
    "initial_forward_policy",
    "local_updated_targets",
    "local_updated_marker",
    "owner_xid_stable",
    "ownership_timestamp_advanced",
    "updated_forward_policy",
    "repeated_forward_policy",
    "client_survived_owner_changes",
    "reverse_policy",
    "event_sequence_exact",
    "compositor_source_transitions_fresh",
    "cross_peer_order_exact",
    "native_paste_input",
    "primary_burst_final_value",
    "clipboard_requests_completed",
    "no_clipboard_rate_or_timeout",
    "fixture_processes_clean",
    "no_plaintext_marker_artifacts",
)
SUBSURFACE_LIVE_CHECK_NAMES = (
    "fixture_event_stream_exact",
    "two_parent_wire_windows",
    "parent_queues_drained",
    "same_lower_updated_repeatedly",
    "lower_moved_without_buffer_attach",
    "overlapping_sibling_stack_exact",
    "initial_alpha_composite_exact",
    "changed_alpha_composite_exact",
    "restored_alpha_composite_exact",
    "moved_alpha_composite_exact",
    "lower_update_preserves_upper",
    "child_frame_generations_exact",
    "continuous_child_active_liveness",
    "continuous_callback_accounting_exact",
    "continuous_final_composite_exact",
    "sibling_destroy_restores_parent_and_upper",
    "upper_detach_restores_primary",
    "reparent_preserves_surface_and_buffer",
    "reparent_composite_exact",
    "client_pointer_path",
    "fixture_pointer_path",
    "parents_live_until_exit",
    "fixture_clean_exit",
)
LEGACY_SOURCE_VARIANT_SELECTORS = {"master": ()}
HARNESS_INPUTS = (
    INFRA_ROOT / ".containerignore",
    INFRA_ROOT / "Containerfile",
    INFRA_ROOT / "build_libva_trace.py",
    INFRA_ROOT / "libva_trace.patch",
    INFRA_ROOT / "libva_trace_test.c",
    INFRA_ROOT / "libva_seccomp_probe.py",
    INFRA_ROOT / "package_runtime.py",
    INFRA_ROOT / "peer_processes.py",
    INFRA_ROOT / "ssh_fixture.py",
    INFRA_ROOT / "shutdown_fixture.py",
    INFRA_ROOT / "churn_fixture.py",
    INFRA_ROOT / "persistent_fixture.py",
    INFRA_ROOT / "xpra-live-user-manager.service",
    INFRA_ROOT / "decoder_loss_fixture.py",
    INFRA_ROOT / "late_codecs_fixture.py",
    INFRA_ROOT / "decoder_recovery.py",
    INFRA_ROOT / "clipboard_fixture_common.py",
    INFRA_ROOT / "empty_damage_fixture.c",
    INFRA_ROOT / "interaction_fixture.py",
    INFRA_ROOT / "job.py",
    LIVE_CONFIG_MODULE,
    INFRA_ROOT / "profiles.py",
    DEVELOPMENT_LOCK,
    INFRA_ROOT / "run.py",
    INFRA_ROOT / "suite.py",
    INFRA_ROOT / "start_hardware_fixture.sh",
    INFRA_ROOT / "start_wayland_clipboard_fixture.sh",
    INFRA_ROOT / "start_wayland_keyboard_fixture.sh",
    INFRA_ROOT / "start_wayland_subsurface_fixture.sh",
    INFRA_ROOT / "start_zed.sh",
    INFRA_ROOT / "wayland_keyboard_fixture.py",
    INFRA_ROOT / "wayland_clipboard_fixture.py",
    INFRA_ROOT / "x11_clipboard_fixture.py",
    INFRA_ROOT / "subsurface_fixture.c",
    INFRA_ROOT / "programs.py",
    INFRA_ROOT / "program_fixture.py",
    INFRA_ROOT / "xkb_xtest_driver.c",
    INFRA_ROOT / "virtual_pointer_device.c",
    INFRA_ROOT / "wlr-virtual-pointer-v1.xml",
    INFRA_ROOT / "xwd_to_png.py",
    SELECTION_TOOL,
    STANDALONE_JOB,
    STANDALONE_JOB.with_name("distros.toml"),
    TOOLS_ROOT / "package_version.py",
    TOOLS_ROOT / "dev_environment.py",
    TOOLS_ROOT / "contrib.py",
    BACKGROUND_SUPERVISOR,
    PAYLOAD_HELPER,
    TOOLS_ROOT / "retry.sh",
    TOOLS_ROOT / "downloads.py",
    PODMAN_POLICY,
    WORKSPACE_TOOL,
    TOOLS_ROOT / "runtime_audit.py",
    NETWORK_PROFILES_CONFIG,
    LIVE_CLI_CONFIG,
)
BUILD_CONTEXT_INPUTS = (
    INFRA_ROOT / ".containerignore",
    INFRA_ROOT / "Containerfile",
    INFRA_ROOT / "build_libva_trace.py",
    INFRA_ROOT / "libva_trace.patch",
    INFRA_ROOT / "libva_trace_test.c",
    INFRA_ROOT / "libva_seccomp_probe.py",
    INFRA_ROOT / "package_runtime.py",
    INFRA_ROOT / "peer_processes.py",
    INFRA_ROOT / "ssh_fixture.py",
    INFRA_ROOT / "shutdown_fixture.py",
    INFRA_ROOT / "churn_fixture.py",
    INFRA_ROOT / "persistent_fixture.py",
    INFRA_ROOT / "xpra-live-user-manager.service",
    INFRA_ROOT / "decoder_loss_fixture.py",
    INFRA_ROOT / "late_codecs_fixture.py",
    INFRA_ROOT / "clipboard_fixture_common.py",
    INFRA_ROOT / "empty_damage_fixture.c",
    INFRA_ROOT / "interaction_fixture.py",
    INFRA_ROOT / "start_hardware_fixture.sh",
    INFRA_ROOT / "start_wayland_clipboard_fixture.sh",
    INFRA_ROOT / "start_wayland_keyboard_fixture.sh",
    INFRA_ROOT / "start_wayland_subsurface_fixture.sh",
    INFRA_ROOT / "start_zed.sh",
    INFRA_ROOT / "wayland_keyboard_fixture.py",
    INFRA_ROOT / "wayland_clipboard_fixture.py",
    INFRA_ROOT / "x11_clipboard_fixture.py",
    INFRA_ROOT / "subsurface_fixture.c",
    INFRA_ROOT / "program_fixture.py",
    INFRA_ROOT / "xkb_xtest_driver.c",
    INFRA_ROOT / "virtual_pointer_device.c",
    INFRA_ROOT / "wlr-virtual-pointer-v1.xml",
    PAYLOAD_HELPER,
    TOOLS_ROOT / "retry.sh",
)
CONTAINER_PAYLOAD = "/opt/xpra-fork-maintenance/container_payload.py"
PEER_PROCESSES_HELPER = "/opt/xpra-fork-maintenance/peer_processes.py"
SSH_FIXTURE_HELPER = "/opt/xpra-fork-maintenance/ssh_fixture.py"
SHUTDOWN_FIXTURE_HELPER = "/opt/xpra-fork-maintenance/shutdown_fixture.py"
CHURN_FIXTURE_HELPER = "/opt/xpra-fork-maintenance/churn_fixture.py"
PROGRAM_FIXTURE_SCRIPT = "/opt/xpra-fork-maintenance/program_fixture.py"
PERSISTENT_FIXTURE_HELPER = "/opt/xpra-fork-maintenance/persistent_fixture.py"
# A systemd-booted container runs init as its root; exec as the lab user there.
EXEC_USERS: dict[str, str] = {}
# the clients whose desktop is Sway, and its Wayland display, see `capture_xwd`:
SWAY_DISPLAYS: dict[str, str] = {}
# a second client display: a real window manager without a compositor
SECOND_DISPLAY = ":1"
CLIENT_SCREEN = "1600x1200"
LARGE_CLIENT_SCREEN = "3840x2160"
LARGE_SCREEN_SCENARIOS = ("program-large", *programs.STALLS)
# the interpreter of the build ignores the variables of Python itself:
XPRA_DIAGNOSTICS = ("XPRA_FAULTHANDLER=1", "XPRA_STANDALONE_WARNINGS=always::ResourceWarning")
LIVE_CONTAINER_UID = 1001
LIVE_CONTAINER_GID = 1001
FRAME_LOG_CHUNK_BYTES = 256 * 1024
FRAME_LOG_SCAN_BYTES = 64 * 1024 * 1024
FRAME_LOG_TOTAL_BYTES = 8 * 1024 * 1024
H264_MIN_AGGREGATE_PIXEL_PERCENT = 90
H264_MIN_DAMAGE_SPAN_MS = 1000
H264_MIN_FRAME_PIXEL_PERCENT = 99
H264_MIN_MAIN_FRAMES = 10
ZED_THEME_TOGGLE_CYCLES = 8
ZED_THEME_TOGGLE_DELAY = 0.125
MAINTENANCE_LABEL_PREFIX = "io.xpra.fork-maintenance."
CONTAINER_LOG_DELTA_PROBE = r"""
import errno
import json
import os
import pathlib
import stat
import sys

offsets = json.loads(sys.argv[1])
match_limit = int(sys.argv[2])
scan_limit = int(sys.argv[3])
root = pathlib.Path(sys.argv[4])
markers = json.loads(sys.argv[5])
result = {}
for name, offset in offsets.items():
    path = root / name
    descriptor = -1
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        details = os.fstat(descriptor)
        if not stat.S_ISREG(details.st_mode):
            result[name] = {'error': 'unsafe'}
            continue
        if details.st_size < offset:
            result[name] = {'error': 'truncated', 'size': details.st_size}
            continue
        remaining = min(scan_limit, details.st_size - offset)
        os.lseek(descriptor, offset, os.SEEK_SET)
        chunks = []
        while remaining:
            block = os.read(descriptor, min(1024 * 1024, remaining))
            if not block:
                result[name] = {'error': 'truncated', 'size': os.fstat(descriptor).st_size}
                break
            chunks.append(block)
            remaining -= len(block)
        if name in result:
            continue
        current = os.fstat(descriptor)
        if (
            not stat.S_ISREG(current.st_mode)
            or current.st_dev != details.st_dev
            or current.st_ino != details.st_ino
            or current.st_mode != details.st_mode
        ):
            result[name] = {'error': 'unsafe'}
            continue
        if current.st_size < details.st_size:
            result[name] = {'error': 'truncated', 'size': current.st_size}
            continue
        payload = b''.join(chunks)
        newline = payload.rfind(b'\n')
        if newline < 0:
            if len(payload) >= scan_limit:
                result[name] = {'error': 'line-too-long'}
                continue
            complete = b''
        else:
            complete = payload[:newline + 1]
        encoded_markers = tuple(value.encode() for value in markers[name])
        matched = b''.join(
            line for line in complete.splitlines(keepends=True)
            if any(marker in line for marker in encoded_markers)
        )
        if len(matched) > match_limit:
            result[name] = {'error': 'matched-overflow'}
            continue
        result[name] = {
            'data': matched.decode('utf-8', errors='replace'),
            'next': offset + len(complete),
            'scanned': len(complete),
            'size': details.st_size,
        }
    except OSError as error:
        result[name] = {
            'error': 'unsafe' if error.errno == errno.ELOOP else 'unavailable'
        }
    finally:
        if descriptor >= 0:
            os.close(descriptor)
print(json.dumps(result, sort_keys=True))
"""

FRAME_LOG_MARKERS = {
    "server.stderr": (
        "commit wid ",
        "no compatible rgb format for 'RGBX'!",
        "only: ('BGRX', 'BGRA')",
        "rgb_encode using",
        "do_set_client_properties(",
        "client does not support any csc modes with h264",
        "no common encodings found",
        "no video pipeline options found",
        "failed to create data packet",
        "failed to encode h264 frame",
        "h264 video compression failed",
        ") keymap installed",
        "get_keycode: ",
        "fake_key(",
        "wlr_seat_keyboard_notify_key(",
    ),
    "client.stdout": (
        "seccomp installed=True",
        decoder_recovery.MARKER,
        "invalid encoding:",
        "register_window",
        "draw_region(",
        "choose_decoder(",
        "paint_with_video_decoder: new libva",
        "do_video_paint('h264'",
        "record_decode_time(",
        "do_present_fbo(",
        "cairo._do_paint_rgb",
        "draw_widget(",
        "cairo_draw: window size=",
        "sending updated mappings to the server",
    ),
    "client.stderr": (
        "register_window",
        "draw_region(",
        "choose_decoder(",
        "paint_with_video_decoder: new libva",
        "do_video_paint('h264'",
        "record_decode_time(",
        "do_present_fbo(",
        "cairo._do_paint_rgb",
        "draw_widget(",
        "cairo_draw: window size=",
        "sending updated mappings to the server",
    ),
}

SERVER_ARTIFACT_PATTERNS = (
    re.compile(r"server(?:\..+|-va.*)"),
    re.compile(r"screen-updates"),
    re.compile(r"zed\..+"),
    re.compile(r"vkcube\.(?:exit|pid|stderr|stdout)"),
    re.compile(r"opengl\.(?:exit|pid|stderr|stdout)"),
    re.compile(r"interaction\.(?:exit|identity\.json|scroll\.jsonl|stderr|stdout)"),
    re.compile(r"keyboard-fixture\.(?:exit|pid|stderr|stdout)"),
    re.compile(r"clipboard-fixture\.(?:exit|pid|stderr|stdout)"),
    re.compile(r"native-paste-input\.jsonl"),
    re.compile(r"empty-damage\.(?:exit|pid|stderr|stdout)"),
    re.compile(r"subsurface-fixture\.(?:exit|pid|stderr|stdout)"),
    re.compile(r"program\.(?:jsonl|pid)"),
)
CLIENT_ARTIFACT_PATTERNS = (
    re.compile(r"client(?:\..+|-va.*)"),
    re.compile(r"client-libva-seccomp-(?:errno|log)\.strace"),
    re.compile(r"transport-proxy\..+"),
    re.compile(r"sway(?:\..+|-child\.env|-pointer\.(?:stdout|stderr))"),
    re.compile(r"xwayland-xdpyinfo\.txt"),
    re.compile(r"(?:xvfb|openbox|picom)\..+"),
    re.compile(r"clipboard-(?:consumer-[a-z0-9-]+|monitor|owner)\.(?:exit|pid|stderr|stdout)"),
    re.compile(r"native-primary-consumer\.jsonl"),
    re.compile(r"(?:root|window|interaction)-.+"),
    re.compile(r"empty-damage-.+"),
    re.compile(r"subsurface-client-.+"),
    re.compile(r"program-[a-z0-9]+\.(?:xwd|screen\.png)"),
)


@dataclass(frozen=True)
class HardwareFixtureSpec:
    """Bind one primary graphics API to the shared multi-window fixture."""

    api: str
    command: str
    primary_name: str
    title_patterns: tuple[str, ...]

    @property
    def pid_file(self) -> str:
        return f"{self.primary_name}.pid"


HARDWARE_FIXTURES = {
    "hardware": HardwareFixtureSpec(
        api="vulkan",
        command="/opt/xpra-fork-maintenance/start_hardware_fixture.sh",
        primary_name="vkcube",
        title_patterns=("vkcube",),
    ),
    "opengl": HardwareFixtureSpec(
        api="opengl",
        command="/opt/xpra-fork-maintenance/start_hardware_fixture.sh opengl",
        primary_name="opengl",
        title_patterns=("glmark2",),
    ),
}
MULTIWINDOW_HARDWARE_APPLICATIONS = frozenset(HARDWARE_FIXTURES)


class LabFailure(RuntimeError):
    """Raised when a required diagnostic boundary is unavailable."""


def hardware_fixture_spec(application: str) -> HardwareFixtureSpec:
    try:
        return HARDWARE_FIXTURES[application]
    except KeyError as error:
        raise LabFailure(f"application is not a multi-window hardware fixture: {application}") from error


def ensure_private_directory(path: Path, *, create: bool = False) -> None:
    if path.is_symlink():
        raise LabFailure(f"private directory must not be a symlink: {path}")
    if create:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        info = path.lstat()
    except OSError as error:
        raise LabFailure(f"private directory is unavailable: {path}") from error
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise LabFailure(f"private directory is not owned by this user: {path}")
    if create and stat.S_IMODE(info.st_mode) != 0o700:
        path.chmod(0o700)
        info = path.lstat()
    if stat.S_IMODE(info.st_mode) != 0o700:
        raise LabFailure(
            f"unsafe private directory mode for {path}: {stat.S_IMODE(info.st_mode):o}"
        )


def ensure_trusted_parent_directory(path: Path) -> None:
    if path.is_symlink():
        raise LabFailure(f"state parent must not be a symlink: {path}")
    try:
        info = path.lstat()
    except OSError as error:
        raise LabFailure(f"state parent is unavailable: {path}") from error
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise LabFailure(f"state parent is not owned by this user: {path}")
    if info.st_mode & 0o022:
        raise LabFailure(f"state parent is writable by another user: {path}")


def ensure_private_regular_file(path: Path) -> None:
    try:
        info = path.lstat()
    except OSError as error:
        raise LabFailure(f"private file is unavailable: {path}") from error
    if (
        not stat.S_ISREG(info.st_mode)
        or path.is_symlink()
        or info.st_uid != os.getuid()
        or info.st_nlink != 1
        or stat.S_IMODE(info.st_mode) & 0o077
    ):
        raise LabFailure(f"unsafe private file: {path}")


def privatize_regular_tree(root: Path) -> None:
    """Normalize one owned tree to private directories and owner-only files."""
    if root.is_symlink() or not root.is_dir() or root.lstat().st_uid != os.getuid():
        raise LabFailure(f"cannot privatize an unsafe tree: {root}")
    for directory_name, directory_names, file_names in os.walk(
        root,
        followlinks=False,
    ):
        directory = Path(directory_name)
        directory.chmod(0o700)
        for name in tuple(directory_names):
            path = directory / name
            if path.is_symlink():
                directory_names.remove(name)
                continue
            if not path.is_dir():
                raise LabFailure(f"private tree contains an unsafe directory: {path}")
        for name in file_names:
            path = directory / name
            if path.is_symlink():
                continue
            if not path.is_file():
                raise LabFailure(f"private tree contains an unsafe file: {path}")
            mode = path.stat().st_mode
            path.chmod(0o700 if mode & stat.S_IXUSR else 0o600)


def replace_private_json(path: Path, payload: dict[str, Any]) -> None:
    ensure_private_directory(path.parent)
    descriptor, temporary_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@dataclass(frozen=True)
class Scenario:
    name: str
    disable_alpha: bool
    clipboard_policy: str | None = None


def transport_encoding_options(
    encoding: str,
    h264_client_policy: str,
    *,
    client: bool,
) -> list[str]:
    """Return the exact Xpra encoding arguments for one tracked live profile."""
    if h264_client_policy not in CLIENT_POLICIES:
        raise LabFailure(f"unsupported client policy: {h264_client_policy}")
    if encoding == "rgb":
        if h264_client_policy not in live_config.TRANSPORT_POLICIES["rgb"]:
            raise LabFailure("non-strict H.264 policies require the H.264 live profile")
    elif encoding != "h264":
        raise LabFailure(f"unsupported live encoding: {encoding}")
    role = "client" if client else "server"
    try:
        return list(live_config.transport_options(role, encoding, h264_client_policy))
    except live_config.LiveConfigError as error:
        raise LabFailure(str(error)) from error


def static_cli_options(role: str, block: str) -> list[str]:
    """Load one tracked static Xpra option block for command assembly."""
    try:
        return list(live_config.static_cli_options(role, block))
    except live_config.LiveConfigError as error:
        raise LabFailure(str(error)) from error


def clipboard_cli_options(role: str, policy: str) -> list[str]:
    """Load one role-specific clipboard policy from the tracked CLI authority."""
    try:
        return list(live_config.clipboard_options(role, policy))
    except live_config.LiveConfigError as error:
        raise LabFailure(str(error)) from error


def program_cli_options(role: str, scenario: str) -> list[str]:
    """Load the encoding options of one program scenario."""
    try:
        return list(live_config.program_options(role, scenario))
    except live_config.LiveConfigError as error:
        raise LabFailure(str(error)) from error


def command_cli_options(role: str, command: str) -> list[str]:
    """Load one tracked static Xpra subcommand option block."""
    try:
        return list(live_config.command_cli_options(role, command))
    except live_config.LiveConfigError as error:
        raise LabFailure(str(error)) from error


def client_network_options(profile_name: str) -> list[str]:
    """Render one tracked client-only network and quality profile."""
    try:
        return list(live_config.network_profile(profile_name).client_options())
    except live_config.LiveConfigError as error:
        raise LabFailure(str(error)) from error


def live_user_options() -> list[str]:
    return [
        "--userns",
        podman_policy.keep_id_userns(LIVE_CONTAINER_UID, LIVE_CONTAINER_GID),
        "--user",
        f"{LIVE_CONTAINER_UID}:{LIVE_CONTAINER_GID}",
    ]


def client_shared_memory_options(server: str) -> tuple[str, ...]:
    """A client on the computer of the server, as far as `/dev/shm` goes."""
    return (f"--userns=container:{server}", f"--ipc=container:{server}", "--user", f"{LIVE_CONTAINER_UID}:{LIVE_CONTAINER_GID}")


def persistent_server_options() -> list[str]:
    """Boot systemd in the server container; its init runs as container root."""
    return [
        "--userns",
        podman_policy.keep_id_userns(LIVE_CONTAINER_UID, LIVE_CONTAINER_GID),
        "--user",
        "0:0",
        "--systemd=always",
    ]


def start_persistent_manager(server: str) -> dict[str, Any]:
    """Start the real systemd user manager which will own the Xpra service."""
    def system_state() -> str:
        return run(["podman", "exec", "--user", "0", server, "systemctl", "is-system-running"],
                   check=False, announce=False).stdout.strip()

    wait_for("server systemd boot", lambda: system_state() in {"running", "degraded"})
    run(["podman", "exec", "--user", "0", server, "systemctl", "start", "xpra-live-user-manager.service"])
    wait_for("persistent systemd user manager", lambda: podman_exec(
        server, ["python3", PERSISTENT_FIXTURE_HELPER, "manager-ready"], check=False, announce=False,
    ).returncode == 0)
    return {"schema": 1, "system_state": system_state()}


def persistent_state(server: str, directory: Path, phase: str) -> dict[str, Any]:
    record = json.loads(podman_exec(server, ["python3", PERSISTENT_FIXTURE_HELPER, "state"], announce=False).stdout)
    replace_private_json(directory / f"server.persistent-{phase}.json", record)
    return record


def persistent_service_checks(evidence: Any, server_pid: Any, server_exit_status: Any) -> dict[str, bool]:
    """Recomputed by the worker and the independent collector."""
    if not isinstance(evidence, dict) or evidence.get("schema") != 1:
        return {"persistent_service_receipts": False}

    def owned(record: Any) -> bool:
        return bool(isinstance(record, dict) and record.get("unit") == "xpra-live.service"
                    and record.get("ActiveState") == "active" and record.get("MainPID") == server_pid
                    and record.get("NRestarts") == 0 and record.get("manager_is_user_instance") is True
                    and isinstance(record.get("main_process"), dict) and isinstance(record.get("manager_process"), dict)
                    and record["main_process"].get("parent_pid") == record["manager_process"].get("pid")
                    and isinstance(record.get("ControlGroup"), str)
                    and record["ControlGroup"].endswith("/app.slice/xpra-live.service"))

    stopped = evidence.get("after_exit")
    receipt = evidence.get("exit_receipt")
    return {
        "persistent_service_receipts": all(key in evidence for key in (
            "started", "before_detach", "after_detach", "after_exit", "exit_receipt")),
        "persistent_service_started_by_user_manager": owned(evidence.get("started")),
        "persistent_service_owned_before_detach": owned(evidence.get("before_detach")),
        "persistent_service_survived_detach": owned(evidence.get("after_detach"))
        and evidence["after_detach"].get("main_process") == evidence.get("before_detach", {}).get("main_process"),
        "persistent_service_stopped_cleanly": bool(isinstance(stopped, dict) and stopped.get("ActiveState") == "inactive"
                                                    and stopped.get("Result") == "success" and stopped.get("MainPID") == 0
                                                    and stopped.get("NRestarts") == 0),
        "persistent_service_exit_receipt": bool(isinstance(receipt, dict) and receipt.get("origin") == "exit"
                                                and type(server_exit_status) is int
                                                and receipt.get("status") == server_exit_status == 0),
    }


def scenario_acceptance(report: dict[str, Any], cleanup: dict[str, Any]) -> bool:
    collection = report.get("container_artifact_collection")
    lifecycle = report.get("lifecycle")
    lifecycle_profile = report.get("lifecycle_profile")
    classification = report.get("classification")
    try:
        expected_lifecycle = lifecycle_boundary_checks(
            lifecycle_profile,
            lifecycle,
        )
    except (AttributeError, LabFailure):
        expected_lifecycle = {}
    boundaries = (
        classification.get("boundaries") if isinstance(classification, dict) else None
    )
    lifecycle_accepted = bool(
        expected_lifecycle
        and all(expected_lifecycle.values())
        and isinstance(lifecycle, dict)
        and isinstance(lifecycle_profile, str)
        and lifecycle.get("mode") == lifecycle_profile
        and isinstance(boundaries, dict)
        and boundaries.get("lifecycle") == expected_lifecycle
    )
    return bool(collection) and all(
        isinstance(item, dict) and item.get("status") == "collected"
        for item in collection
    ) and (
        cleanup.get("passed") is True
        and lifecycle_accepted
        and isinstance(classification, dict)
        and classification.get("diagnostic_only") is not True
        and classification.get("first_failed_boundary") == "passed"
    )


@dataclass(frozen=True)
class SourceSnapshot:
    archive_path: Path
    archive_sha256: str
    commit: str
    commit_marker: str
    revision: int
    workflow_sha256: str


@dataclass(frozen=True)
class PatchSelection:
    case_slugs: tuple[str, ...]
    digest: str
    kind: str
    name: str
    patches: tuple[Path, ...]
    required_gates: tuple[str, ...]
    selector_digests: tuple[tuple[str, str], ...]
    selectors: tuple[str, ...]


@dataclass(frozen=True)
class BuildContext:
    digest: str
    manifest: dict[str, Any]
    patches: tuple[Path, ...]
    path: Path
    resolution: dict[str, Any]
    selection: PatchSelection
    archive_sha256: str | None = None


@dataclass(frozen=True)
class BoundInputs:
    client_context: BuildContext
    input_manifest_sha256: str
    input_tree_sha256: str
    server_context: BuildContext
    snapshot: SourceSnapshot
    keyboard_scenario: dict[str, Any] | None
    keyboard_scenario_path: Path | None
    keyboard_scenario_sha256: str | None
    zed_archive: Path | None
    zed_archive_sha256: str | None
    zed_binary_sha256: str | None


def format_command(command: list[str]) -> str:
    return shlex.join(command)


def run(
    command: list[str],
    *,
    check: bool = True,
    capture: bool = True,
    timeout: float | None = None,
    announce: bool = True,
) -> subprocess.CompletedProcess[str]:
    try:
        podman_policy.validate_podman_argv(command)
    except podman_policy.PodmanPolicyError as error:
        raise LabFailure(str(error)) from error
    if announce:
        print(f"+ {format_command(command)}", flush=True)
    result = subprocess.run(
        command,
        check=False,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        text=True,
        timeout=timeout,
    )
    if check and result.returncode:
        details = ""
        if capture:
            details = f"\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        raise LabFailure(
            f"command exited with status {result.returncode}: "
            f"{format_command(command)}{details}"
        )
    return result


def podman_exec(
    container: str,
    command: list[str],
    *,
    check: bool = True,
    detach: bool = False,
    announce: bool = True,
    timeout: float | None = None,
) -> subprocess.CompletedProcess[str]:
    invocation = ["podman", "exec"]
    if container in EXEC_USERS:
        invocation.extend(("--user", EXEC_USERS[container]))
    if detach:
        invocation.append("--detach")
    invocation.extend((container, *command))
    return run(
        invocation,
        check=check,
        announce=announce,
        timeout=timeout,
    )


def stream_build_context(command: list[str], context: Path) -> None:
    """Send one immutable Podman build context through stdin."""
    print(f"+ {format_command(command)} < validated-tar({context})", flush=True)
    entries = tuple(
        container_payload.PayloadEntry(path, PurePosixPath(path.name))
        for path in sorted(context.iterdir(), key=lambda item: os.fsencode(item.name))
    )
    try:
        container_payload.stream_to_process(command, entries)
    except container_payload.PayloadError as error:
        raise LabFailure(str(error)) from error


def stream_bound_build_context(command: list[str], context: BuildContext) -> None:
    """Send the exact context archive frozen and bound by live-start."""
    if context.archive_sha256 is None or sha256_file(context.path) != context.archive_sha256:
        raise LabFailure("frozen live build-context archive changed before use")
    print(f"+ {format_command(command)} < frozen-tar({context.path})", flush=True)
    try:
        container_payload.stream_archive_to_process(
            command,
            context.path,
            expected_sha256=context.archive_sha256,
        )
    except container_payload.PayloadError as error:
        raise LabFailure(str(error)) from error


def _artifact_relative(value: str) -> str:
    try:
        return str(container_payload.archive_path(value))
    except container_payload.PayloadError as error:
        raise LabFailure(str(error)) from error


def container_artifact_exists(container: str, relative: str) -> bool:
    relative = _artifact_relative(relative)
    return (
        podman_exec(
            container,
            ["test", "-e", f"/artifacts/{relative}"],
            check=False,
            announce=False,
        ).returncode
        == 0
    )


def container_artifact_contains(container: str, relative: str, marker: str) -> bool:
    relative = _artifact_relative(relative)
    return (
        podman_exec(
            container,
            ["grep", "--fixed-strings", "--quiet", "--", marker, f"/artifacts/{relative}"],
            check=False,
            announce=False,
        ).returncode
        == 0
    )


def container_artifact_size(container: str, relative: str) -> int:
    """Return an exact remote artifact size without copying its active content."""
    relative = _artifact_relative(relative)
    probe = r"""
import os
import stat
import sys

details = os.lstat(sys.argv[1])
if not stat.S_ISREG(details.st_mode):
    raise SystemExit(2)
print(details.st_size)
"""
    result = podman_exec(
        container,
        ["python3", "-c", probe, f"/artifacts/{relative}"],
        check=False,
        announce=False,
    )
    if result.returncode:
        raise LabFailure(f"container artifact is not a regular file: {relative}")
    value = result.stdout.strip()
    if not re.fullmatch(r"[0-9]+", value):
        raise LabFailure(f"invalid container artifact size for {relative}: {value!r}")
    return int(value)


def container_artifact_suffix_matches(
    container: str,
    relative: str,
    offset: int,
    patterns: tuple[str, ...],
) -> bool:
    relative = _artifact_relative(relative)
    if offset < 0 or not patterns:
        raise LabFailure("invalid container artifact suffix query")
    script = r"""
import os
import re
import stat
import sys

offset = int(sys.argv[2])
limit = int(sys.argv[3])
flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
try:
    descriptor = os.open(sys.argv[1], flags)
    with os.fdopen(descriptor, 'rb') as stream:
        details = os.fstat(stream.fileno())
        if not stat.S_ISREG(details.st_mode) or details.st_size < offset:
            raise SystemExit(3)
        stream.seek(offset)
        payload = stream.read(limit + 1)
except OSError:
    raise SystemExit(3)
if len(payload) > limit:
    raise SystemExit(2)
data = payload.decode('utf-8', errors='replace')
try:
    matched = all(re.search(pattern, data) for pattern in sys.argv[4:])
except re.error:
    raise SystemExit(3)
raise SystemExit(0 if matched else 1)
"""
    result = podman_exec(
        container,
        [
            "python3",
            "-c",
            script,
            f"/artifacts/{relative}",
            str(offset),
            str(FRAME_LOG_TOTAL_BYTES),
            *patterns,
        ],
        check=False,
        announce=False,
    )
    if result.returncode not in {0, 1}:
        raise LabFailure(f"container artifact suffix exceeds its limit: {relative}")
    return result.returncode == 0


def container_artifact_files(
    container: str,
    relative: str,
    name: str,
) -> tuple[str, ...]:
    relative = _artifact_relative(relative)
    if "/" in name or name in {"", ".", ".."}:
        raise LabFailure(f"invalid artifact basename query: {name!r}")
    listing = podman_exec(
        container,
        [
            "find",
            f"/artifacts/{relative}",
            "-type",
            "f",
            "-name",
            name,
            "-printf",
            "%P\\0",
        ],
        announce=False,
    )
    return tuple(
        _artifact_relative(f"{relative}/{value}")
        for value in listing.stdout.split("\0")
        if value
    )


def pull_container_artifacts(
    container: str,
    destination: Path,
    relatives: tuple[str, ...],
) -> None:
    """Receive exact live artifacts through the common validated tar stream."""
    if not relatives:
        return
    ensure_private_directory(destination)
    command = [
        "podman",
        "exec",
        *(("--user", EXEC_USERS[container]) if container in EXEC_USERS else ()),
        container,
        "python3",
        CONTAINER_PAYLOAD,
        "create",
    ]
    seen: set[str] = set()
    for value in relatives:
        relative = _artifact_relative(value)
        if relative in seen:
            continue
        seen.add(relative)
        command.extend(
            ("--entry-json", json.dumps([f"/artifacts/{relative}", relative]))
        )
    try:
        container_payload.merge_from_process(command, destination)
    except container_payload.PayloadError as error:
        raise LabFailure(str(error)) from error


def read_container_log_deltas(
    container: str,
    offsets: dict[str, int],
    *,
    markers: dict[str, tuple[str, ...]] | None = None,
) -> dict[str, tuple[int, str]]:
    """Scan one stable log snapshot and return only bounded evidence lines."""
    if not offsets or any(
        _artifact_relative(name) != name
        or "/" in name
        or not isinstance(offset, int)
        or offset < 0
        for name, offset in offsets.items()
    ):
        raise LabFailure("invalid incremental container-log request")
    selected_markers = markers or {
        name: FRAME_LOG_MARKERS[name]
        for name in offsets
        if name in FRAME_LOG_MARKERS
    }
    if (
        set(selected_markers) != set(offsets)
        or any(
            not isinstance(values, tuple)
            or not values
            or any(
                not isinstance(value, str) or not value or "\n" in value
                for value in values
            )
            for values in selected_markers.values()
        )
    ):
        raise LabFailure("invalid incremental container-log markers")
    response = podman_exec(
        container,
        [
            "python3",
            "-c",
            CONTAINER_LOG_DELTA_PROBE,
            json.dumps(offsets, sort_keys=True),
            str(FRAME_LOG_CHUNK_BYTES),
            str(FRAME_LOG_SCAN_BYTES),
            "/artifacts",
            json.dumps(selected_markers, sort_keys=True),
        ],
        announce=False,
    )
    try:
        payload = json.loads(response.stdout)
    except json.JSONDecodeError as error:
        raise LabFailure("incremental container-log probe returned invalid JSON") from error
    if not isinstance(payload, dict) or set(payload) != set(offsets):
        raise LabFailure("incremental container-log probe returned invalid fields")
    result: dict[str, tuple[int, str]] = {}
    for name, old_offset in offsets.items():
        item = payload[name]
        if not isinstance(item, dict):
            raise LabFailure(f"incremental container-log probe is invalid: {name}")
        error = item.get("error")
        if error == "truncated":
            raise LabFailure(f"container log was truncated during frame polling: {name}")
        if error in {"unavailable", "unsafe"}:
            raise LabFailure(f"container log is {error} during frame polling: {name}")
        if error in {"line-too-long", "matched-overflow"}:
            raise LabFailure(f"container log evidence exceeds its limit: {name}")
        if error is not None:
            raise LabFailure(f"incremental container-log probe is invalid: {name}")
        data = item.get("data")
        next_offset = item.get("next")
        scanned = item.get("scanned")
        size = item.get("size")
        if (
            not isinstance(data, str)
            or not isinstance(next_offset, int)
            or isinstance(next_offset, bool)
            or not isinstance(size, int)
            or isinstance(size, bool)
            or not isinstance(scanned, int)
            or isinstance(scanned, bool)
            or next_offset < old_offset
            or scanned != next_offset - old_offset
            or scanned > FRAME_LOG_SCAN_BYTES
            or len(data.encode()) > FRAME_LOG_CHUNK_BYTES
            or size < next_offset
        ):
            raise LabFailure(f"incremental container-log probe is inconsistent: {name}")
        result[name] = next_offset, data
    return result


def pull_all_container_artifacts(
    container: str,
    destination: Path,
    role: str,
    *,
    include_screen_updates: bool = True,
) -> None:
    if type(include_screen_updates) is not bool:
        raise LabFailure("invalid screen-update collection policy")
    listing = podman_exec(
        container,
        [
            "find",
            "/artifacts",
            "-mindepth",
            "1",
            "-maxdepth",
            "1",
            "-printf",
            "%f\\0",
        ],
        announce=False,
    )
    relatives = tuple(name for name in listing.stdout.split("\0") if name)
    patterns = {
        "server": SERVER_ARTIFACT_PATTERNS,
        "client": CLIENT_ARTIFACT_PATTERNS,
    }.get(role)
    if patterns is None:
        raise LabFailure(f"invalid live artifact role: {role}")
    other_patterns = (
        CLIENT_ARTIFACT_PATTERNS if role == "server" else SERVER_ARTIFACT_PATTERNS
    )
    ambiguous = [
        relative
        for relative in relatives
        if any(pattern.fullmatch(relative) for pattern in patterns)
        and any(pattern.fullmatch(relative) for pattern in other_patterns)
    ]
    if ambiguous:
        raise LabFailure(
            f"ambiguous {role} artifact names: {', '.join(sorted(ambiguous))}"
        )
    unexpected = [
        relative
        for relative in relatives
        if not any(pattern.fullmatch(relative) for pattern in patterns)
    ]
    if unexpected:
        raise LabFailure(
            f"unexpected {role} artifact names: {', '.join(sorted(unexpected))}"
        )
    selected = tuple(
        relative
        for relative in relatives
        if include_screen_updates or relative != "screen-updates"
    )
    pull_container_artifacts(container, destination, selected)


def wait_for_container_artifact(
    container: str,
    directory: Path,
    relative: str,
    description: str,
) -> Path:
    wait_for(description, lambda: container_artifact_exists(container, relative))
    pull_container_artifacts(container, directory, (relative,))
    return directory / _artifact_relative(relative)


def parse_clipboard_jsonl_text(data: str, label: str) -> list[dict[str, Any]]:
    """Parse one bounded fixture JSONL stream without accepting loose records."""
    if len(data.encode("utf-8")) > CLIPBOARD_JSONL_BYTES:
        raise LabFailure(f"clipboard fixture evidence is too large: {label}")
    for marker in clipboard_fixture_common.MARKERS.values():
        if marker in data:
            raise LabFailure(f"clipboard fixture exposed marker text: {label}")
    lines = data.splitlines()
    if not lines or len(lines) > CLIPBOARD_JSONL_EVENTS:
        raise LabFailure(f"clipboard fixture record count is invalid: {label}")
    records: list[dict[str, Any]] = []
    previous_monotonic_ns = 0
    for sequence, line in enumerate(lines):
        try:
            record = json.loads(line, object_pairs_hook=_json_object_without_duplicates)
        except json.JSONDecodeError as error:
            raise LabFailure(f"clipboard fixture JSON is invalid: {label}") from error
        monotonic_ns = record.get("monotonic_ns") if isinstance(record, dict) else None
        if (
            not isinstance(record, dict)
            or type(record.get("schema")) is not int
            or record.get("schema") != 1
            or type(record.get("sequence")) is not int
            or record.get("sequence") != sequence
            or type(monotonic_ns) is not int
            or monotonic_ns <= previous_monotonic_ns
            or not isinstance(record.get("event"), str)
            or not record["event"]
        ):
            raise LabFailure(f"clipboard fixture record is inconsistent: {label}")
        previous_monotonic_ns = monotonic_ns
        records.append(record)
    return records


def read_container_clipboard_records(
    container: str,
    relative: str,
) -> list[dict[str, Any]]:
    """Read a live bounded fixture stream from an owned container."""
    relative = _artifact_relative(relative)
    if container_artifact_size(container, relative) > CLIPBOARD_JSONL_BYTES:
        raise LabFailure(f"clipboard fixture evidence is too large: {relative}")
    result = podman_exec(
        container,
        ["cat", f"/artifacts/{relative}"],
        announce=False,
    )
    return parse_clipboard_jsonl_text(result.stdout, relative)


def read_clipboard_records(path: Path) -> list[dict[str, Any]]:
    """Read one collected clipboard fixture authority file."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size > CLIPBOARD_JSONL_BYTES:
        raise LabFailure(f"clipboard fixture authority is invalid: {path}")
    return parse_clipboard_jsonl_text(
        path.read_text(encoding="utf-8", errors="strict"),
        path.name,
    )


def wait_for_clipboard_event_count(
    container: str,
    relative: str,
    event: str,
    count: int,
    description: str,
) -> list[dict[str, Any]]:
    """Wait for an exact fixture event count and return the current stream."""
    records: list[dict[str, Any]] = []

    def reached() -> bool:
        nonlocal records
        if not container_artifact_exists(container, relative):
            return False
        try:
            current = read_container_clipboard_records(container, relative)
        except LabFailure:
            return False
        observed = sum(record.get("event") == event for record in current)
        if observed > count:
            raise LabFailure(f"clipboard fixture emitted duplicate {event} events")
        records = current
        return observed == count

    wait_for(description, reached)
    return records


def write_clipboard_command(container: str, path: str, command: str) -> None:
    """Publish one fixed fixture command without shell interpolation."""
    marker_ids = clipboard_fixture_common.marker_ids()
    allowed_by_path = {
        CLIPBOARD_MONITOR_COMMAND: {"stop"},
        CLIPBOARD_OWNER_COMMAND: {
            "quit",
            *(f"set:{marker_id}" for marker_id in marker_ids),
        },
        WAYLAND_CLIPBOARD_COMMAND: {
            "quit",
            "select", "select-end",
            *(f"{operation}:{marker_id}" for operation in ("own", "paste", "read") for marker_id in marker_ids),
        },
    }
    if command not in allowed_by_path.get(path, set()):
        raise LabFailure("invalid clipboard fixture command")
    podman_exec(
        container,
        ["python3", "-c", CLIPBOARD_COMMAND_PUBLISHER, path, command],
    )


def _clipboard_marker_fields(record: dict[str, Any]) -> dict[str, Any]:
    names = {
        "expected_length",
        "expected_sha256",
        "marker_id",
        "matches",
        "observed_length",
        "observed_sha256",
    }
    return {name: record.get(name) for name in names}


def _clipboard_marker_valid(
    record: dict[str, Any],
    marker_id: str,
    *,
    matches: bool,
    require_absent: bool = False,
) -> bool:
    observed = (
        clipboard_fixture_common.marker_text(marker_id)
        if matches
        else None
    )
    expected = clipboard_fixture_common.marker_summary(marker_id, observed)
    return bool(
        _clipboard_marker_fields(record) == expected
        and (not require_absent or record.get("observed_length") is None)
    )


def _clipboard_conversion_valid(
    record: object,
    marker_id: str,
    *,
    owner_xid: int | None = None,
) -> bool:
    if not isinstance(record, dict) or record.get("event") != "conversion-result":
        return False
    targets = record.get("targets")
    text = record.get("text")
    marker = record.get("marker")
    known_targets = record.get("known_targets")
    if not all(isinstance(value, dict) for value in (targets, text, marker, known_targets)):
        return False
    target_events = targets.get("events")
    text_events = text.get("events")
    event_types = lambda events: {  # noqa: E731 - local event-type projection
        event.get("type") for event in events if isinstance(event, dict)
    }
    owners_match = (
        owner_xid is None
        or (
            record.get("owner_before_xid") == owner_xid
            and record.get("owner_after_xid") == owner_xid
        )
    )
    return bool(
        record.get("backend") == "x11"
        and record.get("owner_stable") is True
        and owners_match
        and known_targets.get("UTF8_STRING") is True
        and targets.get("completed") is True
        and targets.get("overflow") is False
        and isinstance(target_events, list)
        and {"PropertyNotify", "SelectionNotify"} <= event_types(target_events)
        and isinstance(targets.get("selection_notify"), dict)
        and targets["selection_notify"].get("send_event") is True
        and text.get("completed") is True
        and text.get("overflow") is False
        and isinstance(text_events, list)
        and {"PropertyNotify", "SelectionNotify"} <= event_types(text_events)
        and isinstance(text.get("selection_notify"), dict)
        and text["selection_notify"].get("send_event") is True
        and _clipboard_marker_valid(marker, marker_id, matches=True)
    )


def _clipboard_decimal_artifact(path: Path, *, positive: bool) -> int | None:
    if path.is_symlink() or not path.is_file():
        return None
    value = path.read_text(encoding="ascii", errors="strict")
    pattern = r"[1-9][0-9]*\n" if positive else r"0\n"
    return int(value) if re.fullmatch(pattern, value) else None


def _clipboard_artifacts_hide_markers(directory: Path) -> bool:
    markers = tuple(
        value.encode("utf-8")
        for value in clipboard_fixture_common.MARKERS.values()
    )
    overlap = max(map(len, markers)) - 1
    for path in sorted(directory.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        tail = b""
        with path.open("rb") as stream:
            while block := stream.read(1024 * 1024):
                payload = tail + block
                if any(marker in payload for marker in markers):
                    return False
                tail = payload[-overlap:]
    return True


def _clipboard_client_survival_from_artifact(directory: Path) -> bool:
    """Validate the exact Xpra client identity before and after owner changes."""
    path = directory / CLIPBOARD_CLIENT_SURVIVAL_ARTIFACT
    try:
        ensure_private_regular_file(path)
        raw = path.read_bytes()
        if not raw or len(raw) > 16 * 1024 or b"\0" in raw:
            return False
        payload = json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=_json_object_without_duplicates,
        )
    except (LabFailure, OSError, UnicodeError, json.JSONDecodeError):
        return False
    if not isinstance(payload, dict) or set(payload) != {"after", "before", "schema"}:
        return False
    before = payload.get("before")
    after = payload.get("after")
    client_pid = _clipboard_decimal_artifact(directory / "client.pid", positive=True)
    return bool(
        type(payload.get("schema")) is int
        and payload["schema"] == 1
        and valid_process_identity(before)
        and valid_process_identity(after)
        and before == after
        and client_pid == before["pid"]
    )


def _clipboard_fixture_processes_clean(directory: Path) -> bool:
    pid_names = ("clipboard-fixture.pid", "clipboard-monitor.pid", "clipboard-owner.pid")
    exit_names = (
        "clipboard-fixture.exit",
        "clipboard-monitor.exit",
        "clipboard-owner.exit",
        "clipboard-consumer-initial.exit",
        "clipboard-consumer-repeat.exit",
        "clipboard-consumer-reverse.exit",
        "clipboard-consumer-updated.exit",
    )
    stderr_names = tuple(name.replace(".exit", ".stderr") for name in exit_names)
    stdout_names = (
        "clipboard-fixture.stdout",
        "clipboard-monitor.stdout",
        "clipboard-owner.stdout",
        "clipboard-consumer-initial.stdout",
        "clipboard-consumer-repeat.stdout",
        "clipboard-consumer-reverse.stdout",
        "clipboard-consumer-updated.stdout",
    )
    expected_names = {
        CLIPBOARD_CLIENT_SURVIVAL_ARTIFACT,
        CLIPBOARD_TRANSITIONS_ARTIFACT,
        *pid_names,
        *exit_names,
        *stderr_names,
        *stdout_names,
    }
    observed_names = {
        path.name
        for path in directory.iterdir()
        if path.name.startswith("clipboard-")
    }
    return bool(
        observed_names == expected_names
        and all(_clipboard_decimal_artifact(directory / name, positive=True) for name in pid_names)
        and all(
            _clipboard_decimal_artifact(directory / name, positive=False) == 0
            for name in exit_names
        )
        and all(
            (directory / name).is_file()
            and not (directory / name).is_symlink()
            and (directory / name).stat().st_size == 0
            for name in stderr_names
        )
    )


def clipboard_transition_evidence(directory: Path) -> dict[str, Any]:
    """Reparse safe compositor selection events in contiguous frozen intervals."""
    path = directory / CLIPBOARD_TRANSITIONS_ARTIFACT
    ensure_private_regular_file(path)
    raw = path.read_bytes()
    if not raw or len(raw) > 16 * 1024:
        raise LabFailure("clipboard transition authority has an invalid size")
    authority = json.loads(raw, object_pairs_hook=_json_object_without_duplicates)
    if (
        not isinstance(authority, dict)
        or set(authority) != {"schema", "phases", "client_exit_observed_ns"}
        or type(authority["schema"]) is not int
        or authority["schema"] != 1
        or not isinstance(authority["phases"], list)
        or len(authority["phases"]) != 4
    ):
        raise LabFailure("clipboard transition authority has an invalid schema")
    log_path = directory / "server.stderr"
    ensure_private_regular_file(log_path)
    previous_end = 0
    previous_observed = 0
    phases: list[dict[str, Any]] = []
    with log_path.open("rb") as stream:
        for phase, name in zip(authority["phases"], ("initial", "updated", "repeat", "reverse"), strict=True):
            if not isinstance(phase, dict) or set(phase) != {"name", "log_range", "observed_ns"}:
                raise LabFailure("clipboard transition phase is invalid")
            bounds = phase["log_range"]
            observed = phase["observed_ns"]
            if (
                phase["name"] != name
                or not isinstance(bounds, list) or len(bounds) != 2
                or any(type(value) is not int for value in bounds)
                or bounds[0] != previous_end or bounds[1] < bounds[0]
                or bounds[1] - bounds[0] > FRAME_LOG_TOTAL_BYTES
                or type(observed) is not int or observed <= previous_observed
            ):
                raise LabFailure("clipboard transition intervals are inconsistent")
            payload = stream.read(bounds[1] - bounds[0])
            if len(payload) != bounds[1] - bounds[0]:
                raise LabFailure("clipboard transition interval exceeds its log")
            text = payload.decode("utf-8", errors="strict")
            sources = tuple(CLIPBOARD_SELECTION_RE.finditer(text))
            inputs = tuple(CLIPBOARD_F8_RE.finditer(text))
            if text.count("emit('selection',") != len(sources):
                raise LabFailure("clipboard compositor selection event is malformed")
            phases.append({
                **phase,
                "source_pointers": [int(event.group("source")) for event in sources],
                "f8_before_source": bool(
                    len(inputs) == len(sources) == 1
                    and inputs[0].start() < sources[0].start()
                ),
                "f8_count": len(inputs),
                "sha256": hashlib.sha256(payload).hexdigest(),
            })
            previous_end = bounds[1]
            previous_observed = observed
    if (
        type(authority["client_exit_observed_ns"]) is not int
        or authority["client_exit_observed_ns"] <= previous_observed
        or _clipboard_decimal_artifact(directory / "client.exit", positive=False) != 0
    ):
        raise LabFailure("clipboard terminal authority does not bind a successful client exit")
    return {"schema": 1, "phases": phases,
            "client_exit_observed_ns": authority["client_exit_observed_ns"]}


def clipboard_cross_peer_checks(interaction: dict[str, Any]) -> tuple[bool, bool]:
    """Require current source publication and the complete cross-peer timeline."""
    try:
        policy = interaction["policy"]
        phases = interaction["transitions"]["phases"]
        owner = interaction["owner"]["records"]
        wayland = interaction["wayland"]["records"]
        monitor = interaction["xfixes"]["records"]
        local = interaction["local"]
        forward = policy in {"both", "to-server"}
        sources = [pointer for phase in phases for pointer in phase["source_pointers"]]
        # one owner change can be announced, and published, more than once:
        sources_valid = bool(
            len(phases) == 4
            and all(
                bool(phase["source_pointers"]) is forward
                and all(pointer > 0 for pointer in phase["source_pointers"])
                and not phase["f8_before_source"]
                and phase["f8_count"] == 0
                for phase in phases[:3]
            )
            and len(phases[3]["source_pointers"]) == 1
            and phases[3]["source_pointers"][0] > 0
            and phases[3]["f8_before_source"]
            and phases[3]["f8_count"] == 1
            and all(left != right for left, right in pairwise(sources))
        )
        def stamp(record: dict[str, Any]) -> int:
            return record["monotonic_ns"]
        ordered = bool(
            stamp(owner[0]) < stamp(local["initial"]) < stamp(wayland[1])
            and stamp(wayland[2]) < stamp(monitor[0])
            and stamp(monitor[0]) < min(stamp(owner[1]), stamp(monitor[1]))
            and max(stamp(owner[1]), stamp(monitor[1])) < stamp(local["updated"]) < stamp(wayland[3])
            and stamp(wayland[4]) < min(stamp(owner[2]), stamp(monitor[2]))
            and max(stamp(owner[2]), stamp(monitor[2])) < stamp(local["repeat"]) < stamp(wayland[5])
            and all(phases[index]["observed_ns"] < stamp(wayland[1 + 2 * index]) for index in range(3))
            and stamp(wayland[6]) < stamp(wayland[7]) < stamp(wayland[8])
            < stamp(wayland[9]) < stamp(wayland[10]) < stamp(local["reverse"])
            < phases[3]["observed_ns"] < stamp(wayland[11]) < stamp(wayland[12])
            < interaction["transitions"]["client_exit_observed_ns"]
            < monitor[-1]["stop_requested_ns"] <= monitor[-1]["drained_ns"] <= stamp(monitor[-1])
            and (policy != "both" or stamp(wayland[8]) < stamp(monitor[3]) < stamp(local["reverse"]))
            and (policy != "both" or stamp(wayland[12]) < stamp(monitor[4]) < stamp(monitor[-1]))
        )
        return sources_valid, ordered
    except (KeyError, IndexError, TypeError, ValueError):
        return False, False


def clipboard_primary_final_record(record: dict[str, Any], last_key_ns: int) -> bool:
    length, digest = clipboard_fixture_common.content_digest(
        clipboard_fixture_common.marker_bytes("one")[:1]
    )
    return bool(
        record.get("event") == "text-result"
        and record.get("observed_length") == length
        and record.get("observed_sha256") == digest
        and type(record.get("monotonic_ns")) is int
        and last_key_ns <= record["monotonic_ns"] <= last_key_ns + 2_500_000_000
    )


def clipboard_native_checks(directory: Path, policy: str,
                            wayland_records: list[dict[str, Any]]) -> dict[str, bool]:
    """Reparse the native stimulus, consumer completions and entire peer logs."""
    checks = dict.fromkeys(("native_paste_input", "primary_burst_final_value",
                            "clipboard_requests_completed", "no_clipboard_rate_or_timeout"), False)
    try:
        logs = []
        for name in ("server.stdout", "server.stderr", "client.stdout", "client.stderr"):
            path = directory / name
            if path.is_symlink() or not path.is_file() or path.stat().st_size > FRAME_LOG_SCAN_BYTES:
                return checks
            logs.append(path.read_text(encoding="utf-8", errors="strict"))
        checks["no_clipboard_rate_or_timeout"] = not any(re.search(
            r"more than [0-9]+ clipboard requests per second|clipboard[^\r\n]*timed out",
            log, re.IGNORECASE,
        ) for log in logs)
        native = read_clipboard_records(directory / "native-paste-input.jsonl")
        consumer = read_clipboard_records(directory / "native-primary-consumer.jsonl")
        allowed = {"clipboard-owner-change", "key-input", "menu-populated", "gtk-paste-done",
                   "gtk-read-done", "selection-armed", "selection-finished"}
        if any(record["event"] not in allowed for record in native):
            return checks
        forward = policy in {"both", "to-server"}
        completions = [record for record in native if record["event"] in {"gtk-paste-done", "gtk-read-done"}]
        requests = [record for record in wayland_records if record.get("event") == "paste-requested"]
        results = [record for record in wayland_records if record.get("event") == "paste-result"]
        paste_valid = len(completions) == len(requests) == len(results) == 3
        for index, (done, request, result) in enumerate(zip(completions, requests, results, strict=False)):
            marker_id = ("one", "two", "one")[index]
            paste_valid = paste_valid and bool(
                done["event"] == ("gtk-paste-done" if forward else "gtk-read-done")
                and done.get("request_id") == request.get("request_id") == index + 1
                and request["monotonic_ns"] < done["monotonic_ns"] < result["monotonic_ns"]
                and _clipboard_marker_valid(done, marker_id, matches=forward, require_absent=not forward)
            )
            if forward:
                key = 112 if index == 1 else 118  # GTK menu Paste / Ctrl+V
                paste_valid = paste_valid and any(
                    event["event"] == "key-input" and event.get("keyval") == key
                    and (index == 1 or event.get("modifiers", 0) & 4)
                    and request["monotonic_ns"] < event["monotonic_ns"] < done["monotonic_ns"]
                    for event in native
                )
        menus = [record for record in native if record["event"] == "menu-populated"]
        paste_valid = paste_valid and bool(
            len(menus) == (1 if forward else 0)
            and (not forward or (
                menus[0].get("sensitive_items", 0) > 0
                and requests[1]["monotonic_ns"] < menus[0]["monotonic_ns"] < completions[1]["monotonic_ns"]
            ))
        )
        checks["native_paste_input"] = paste_valid
        pending: dict[int, dict[str, Any]] = {}
        text_pending: set[int] = set()
        text_results = []
        completed = 0
        for record in consumer[:-1]:
            request_id = record.get("request_id")
            if type(request_id) is not int or request_id <= 0:
                return checks
            event = record["event"]
            if event == "targets-request":
                if request_id != len(pending) + 1:
                    return checks
                pending[request_id] = record
            elif event == "targets-result":
                request = pending.get(request_id)
                if request is None or "result" in request:
                    return checks
                count = record.get("count")
                if (type(count) is not int or not 0 <= count <= 256
                        or not 0 < record["monotonic_ns"] - request["monotonic_ns"] < 2_500_000_000):
                    return checks
                request["result"] = record
                completed += 1
                if count:
                    text_pending.add(request_id)
            elif event == "text-result":
                if request_id not in text_pending:
                    return checks
                if not 0 < record["monotonic_ns"] - pending[request_id]["monotonic_ns"] < 2_500_000_000:
                    return checks
                text_pending.remove(request_id)
                text_results.append(record)
            else:
                return checks
        checks["clipboard_requests_completed"] = bool(
            completed == len(pending) > 0 and not text_pending
            and consumer[-1]["event"] == "consumer-stopped"
            and consumer[-1].get("pending_targets") == [] and consumer[-1].get("pending_text") == []
        )
        arms = [record for record in native if record["event"] == "selection-armed"]
        ends = [record for record in native if record["event"] == "selection-finished"]
        stimulus = not forward and not arms and not ends
        if forward and len(arms) == len(ends) == 1:
            end = ends[0]
            first_key_ns = end.get("first_key_ns")
            last_key_ns = end.get("last_key_ns")
            stimulus = bool(
                end.get("characters") == 29 and end.get("selection") == [0, 1]
                and end.get("key_events") == 59 and type(first_key_ns) is int and type(last_key_ns) is int
                and results[2]["monotonic_ns"] < arms[0]["monotonic_ns"] < first_key_ns
                <= last_key_ns <= end["monotonic_ns"]
                and last_key_ns - first_key_ns < 2_000_000_000
                and sum(record["event"] == "clipboard-owner-change" and record.get("selection") == "PRIMARY"
                        and arms[0]["monotonic_ns"] < record["monotonic_ns"] < end["monotonic_ns"]
                        for record in native) >= 29
            )
        if policy == "both":
            checks["primary_burst_final_value"] = stimulus and any(
                clipboard_primary_final_record(record, ends[0]["last_key_ns"]) for record in text_results
            )
        else:
            allowed_values = {clipboard_fixture_common.content_digest(clipboard_fixture_common.marker_bytes(marker))
                              for marker in ("one", "two")}
            nonempty = [record for record in text_results if record.get("observed_length")]
            checks["primary_burst_final_value"] = bool(
                stimulus and nonempty
                and all((record.get("observed_length"), record.get("observed_sha256")) in allowed_values
                        for record in nonempty)
                and (nonempty[-1].get("observed_length"), nonempty[-1].get("observed_sha256"))
                == clipboard_fixture_common.content_digest(clipboard_fixture_common.marker_bytes("one"))
            )
    except (LabFailure, OSError, UnicodeError, KeyError, IndexError, TypeError, ValueError):
        return checks
    return checks


def clipboard_interaction_checks(
    interaction: dict[str, Any],
    directory: Path,
) -> dict[str, bool]:
    """Derive the exact clipboard acceptance checks from structured evidence."""
    policy = interaction.get("policy")
    owner = interaction.get("owner")
    wayland = interaction.get("wayland")
    xfixes = interaction.get("xfixes")
    local = interaction.get("local", {})
    if (
        policy not in CLIPBOARD_POLICIES
        or not isinstance(owner, dict)
        or not isinstance(wayland, dict)
        or not isinstance(xfixes, dict)
        or not isinstance(local, dict)
    ):
        return dict.fromkeys(CLIPBOARD_LIVE_CHECK_NAMES, False)
    owner_records = owner.get("records", [])
    wayland_records = wayland.get("records", [])
    xfixes_records = xfixes.get("records", [])
    if not all(
        isinstance(records, list)
        and all(isinstance(record, dict) for record in records)
        for records in (owner_records, wayland_records, xfixes_records)
    ):
        return dict.fromkeys(CLIPBOARD_LIVE_CHECK_NAMES, False)
    owner_events = [record.get("event") for record in owner_records]
    wayland_events = [record.get("event") for record in wayland_records]
    xfixes_events = [record.get("event") for record in xfixes_records]
    owner_sequence = (
        "owner-ready",
        "owner-updated",
        "owner-updated",
        "owner-command-accepted",
        "owner-stopping",
    )
    wayland_sequence = (
        "ready",
        "paste-requested",
        "paste-result",
        "paste-requested",
        "paste-result",
        "paste-requested",
        "paste-result",
        "owner-armed",
        "owner-input",
        "owner-set",
        "owner-confirmed",
        "escape-received",
        "closed",
    )
    expected_notification_count = 4 if policy == "both" else 2
    expected_xfixes_sequence = [
        "monitor-ready",
        *("xfixes-selection-notify" for _ in range(expected_notification_count)),
        "monitor-result",
    ]
    event_sequence_exact = bool(
        owner_events == list(owner_sequence)
        and wayland_events == list(wayland_sequence)
        and xfixes_events == expected_xfixes_sequence
    )
    ready = owner_records[0] if len(owner_records) == len(owner_sequence) else {}
    updates = owner_records[1:3] if len(owner_records) == len(owner_sequence) else []
    owner_stopping = (
        owner_records[4] if len(owner_records) == len(owner_sequence) else {}
    )
    owner_xid = ready.get("clipboard_owner_xid")
    owner_xid_valid = type(owner_xid) is int and owner_xid > 0
    owner_xid_stable = bool(
        owner_xid_valid
        and ready.get("owner_valid") is True
        and len(updates) == 2
        and [record.get("marker_id") for record in updates] == ["two", "one"]
        and all(
            record.get("same_clipboard_owner_xid") is True
            and record.get("same_primary_owner_xid") is True
            and record.get("clipboard_owner_xid") == owner_xid
            and record.get("previous_clipboard_owner_xid") == owner_xid
            for record in updates
        )
    )
    notifications = [
        record for record in xfixes_records
        if record.get("event") == "xfixes-selection-notify"
    ]
    monitor_ready = (
        xfixes_records[0]
        if len(xfixes_records) == expected_notification_count + 2
        else {}
    )
    monitor_result = (
        xfixes_records[-1]
        if len(xfixes_records) == expected_notification_count + 2
        else {}
    )
    notification_payloads = [
        {
            key: value
            for key, value in record.items()
            if key not in {"event", "monotonic_ns", "schema", "sequence"}
        }
        for record in notifications
    ]
    local_notifications = notifications[:2]
    local_timestamps_advanced = bool(
        len(local_notifications) == 2
        and all(
            record.get("selection_is_clipboard") is True
            and record.get("subtype") == 0
            and record.get("owner_xid") == owner_xid
            and type(record.get("selection_timestamp")) is int
            and record["selection_timestamp"] > 0
            for record in local_notifications
        )
        and local_notifications[1]["selection_timestamp"]
        > local_notifications[0]["selection_timestamp"]
    )
    monitor_evidence_exact = bool(
        len(notifications) == expected_notification_count
        and monitor_ready.get("owner_before_xid") == owner_xid
        and monitor_ready.get("subscribed_window_xids")
        == [monitor_ready.get("root_xid")]
        and monitor_result.get("event_count") == expected_notification_count
        and monitor_result.get("events") == notification_payloads
        and monitor_result.get("overflow") is False
        and monitor_result.get("stop_requested") is True
        and monitor_ready.get("pid") == monitor_result.get("pid")
        == _clipboard_decimal_artifact(directory / "clipboard-monitor.pid", positive=True)
        and monitor_result.get("subscribed_window_xids") == [monitor_ready.get("root_xid")]
        and all(
            event.get("send_event") is False
            and event.get("window_xid") == monitor_ready.get("root_xid")
            for event in notifications
        )
    )
    paste_results = [
        record for record in wayland_records if record.get("event") == "paste-result"
    ]
    forward = policy in {"both", "to-server"}
    forward_valid = [
        _clipboard_marker_valid(
            record,
            marker_id,
            matches=forward,
            require_absent=not forward,
        )
        and record.get("within_entry_bound") is forward
        for record, marker_id in zip(paste_results, ("one", "two", "one"), strict=False)
    ]
    paste_requests = [
        record for record in wayland_records if record.get("event") == "paste-requested"
    ]
    wayland_ready = wayland_records[0] if len(wayland_records) == len(wayland_sequence) else {}
    wayland_owner_armed = (
        wayland_records[7] if len(wayland_records) == len(wayland_sequence) else {}
    )
    wayland_owner_set = (
        wayland_records[9] if len(wayland_records) == len(wayland_sequence) else {}
    )
    wayland_owner_confirmed = (
        wayland_records[10] if len(wayland_records) == len(wayland_sequence) else {}
    )
    wayland_closed = (
        wayland_records[12] if len(wayland_records) == len(wayland_sequence) else {}
    )
    owner_pid = _clipboard_decimal_artifact(
        directory / "clipboard-owner.pid",
        positive=True,
    )
    fixture_pid = _clipboard_decimal_artifact(
        directory / "clipboard-fixture.pid",
        positive=True,
    )
    owner_confirmation_valid = bool(
        wayland_owner_confirmed.get("event") == "owner-confirmed"
        and _clipboard_marker_valid(wayland_owner_confirmed, "three", matches=True)
        and wayland_owner_confirmed.get("command_id") == 4
    )
    structure_exact = bool(
        event_sequence_exact
        and _clipboard_marker_valid(ready, "one", matches=True)
        and len(updates) == 2
        and _clipboard_marker_valid(updates[0], "two", matches=True)
        and _clipboard_marker_valid(updates[1], "one", matches=True)
        and [record.get("marker_id") for record in paste_requests]
        == ["one", "two", "one"]
        and [record.get("request_id") for record in paste_requests] == [1, 2, 3]
        and [record.get("command_id") for record in paste_requests] == [1, 2, 3]
        and [record.get("request_id") for record in paste_results] == [1, 2, 3]
        and [record.get("command_id") for record in paste_results] == [1, 2, 3]
        and wayland_ready.get("backend") == "wayland"
        and wayland_ready.get("title") == CLIPBOARD_FIXTURE_TITLE
        and wayland_owner_armed.get("command_id") == 4
        and wayland_owner_armed.get("marker_id") == "three"
        and wayland_records[8].get("command_id") == 4
        and wayland_records[8].get("keyval") == 65477
        and _clipboard_marker_valid(wayland_owner_set, "three", matches=True)
        and wayland_owner_set.get("command_id") == 4
        and owner_confirmation_valid
        and owner_pid == ready.get("pid") == owner_stopping.get("pid")
        and fixture_pid == wayland_ready.get("pid") == wayland_closed.get("pid")
    )
    reverse = local.get("reverse")
    reverse_observed_owner = (
        reverse.get("owner_before_xid") if isinstance(reverse, dict) else None
    )
    reverse_owner_xid = (
        reverse_observed_owner
        if policy == "both"
        and type(reverse_observed_owner) is int
        and reverse_observed_owner > 0
        and reverse_observed_owner != owner_xid
        else owner_xid if policy in {"to-server", "off"} and owner_xid_valid else None
    )
    reverse_notification = notifications[2] if len(notifications) == 4 else {}
    terminal_notification = notifications[3] if len(notifications) == 4 else {}
    if policy == "both":
        reverse_route_valid = bool(
            monitor_evidence_exact
            and local_timestamps_advanced
            and reverse_owner_xid is not None
            and reverse_notification.get("selection_is_clipboard") is True
            and reverse_notification.get("subtype") == 0
            and reverse_notification.get("owner_xid") == reverse_owner_xid
            and type(reverse_notification.get("selection_timestamp")) is int
            and reverse_notification["selection_timestamp"]
            > local_notifications[1]["selection_timestamp"]
            and terminal_notification.get("owner_xid") == 0
            and terminal_notification.get("selection_is_clipboard") is True
            and terminal_notification.get("subtype") in {0, 1, 2}
            and type(terminal_notification.get("timestamp")) is int
            and terminal_notification["timestamp"] >= reverse_notification["timestamp"]
            and type(terminal_notification.get("selection_timestamp")) is int
            and terminal_notification["selection_timestamp"] >= reverse_notification["selection_timestamp"]
            and monitor_result.get("owner_after_xid") == 0
        )
    else:
        reverse_route_valid = bool(
            monitor_evidence_exact
            and policy in {"to-server", "off"}
            and len(notifications) == 2
            and monitor_result.get("owner_after_xid") == owner_xid
        )
    source_transitions, peer_order = clipboard_cross_peer_checks(interaction)
    checks = {
        "local_initial_targets": _clipboard_conversion_valid(
            local.get("initial"), "one", owner_xid=owner_xid if owner_xid_valid else None
        ),
        "local_initial_marker": _clipboard_conversion_valid(
            local.get("initial"), "one", owner_xid=owner_xid if owner_xid_valid else None
        ),
        "initial_forward_policy": len(forward_valid) == 3 and forward_valid[0],
        "local_updated_targets": _clipboard_conversion_valid(
            local.get("updated"), "two", owner_xid=owner_xid if owner_xid_valid else None
        ),
        "local_updated_marker": _clipboard_conversion_valid(
            local.get("updated"), "two", owner_xid=owner_xid if owner_xid_valid else None
        ),
        "owner_xid_stable": owner_xid_stable,
        "ownership_timestamp_advanced": (
            local_timestamps_advanced and monitor_evidence_exact
        ),
        "updated_forward_policy": len(forward_valid) == 3 and forward_valid[1],
        "repeated_forward_policy": bool(
            len(forward_valid) == 3
            and forward_valid[2]
            and _clipboard_conversion_valid(
                local.get("repeat"),
                "one",
                owner_xid=owner_xid if owner_xid_valid else None,
            )
        ),
        "client_survived_owner_changes": interaction.get(
            "client_alive_after_changes"
        ) is True and _clipboard_client_survival_from_artifact(directory),
        "reverse_policy": bool(
            reverse_route_valid
            and owner_confirmation_valid
            and _clipboard_conversion_valid(
                reverse,
                "three" if policy == "both" else "one",
                owner_xid=reverse_owner_xid,
            )
        ),
        "event_sequence_exact": structure_exact,
        "compositor_source_transitions_fresh": source_transitions,
        "cross_peer_order_exact": peer_order,
        "fixture_processes_clean": _clipboard_fixture_processes_clean(directory),
        "no_plaintext_marker_artifacts": _clipboard_artifacts_hide_markers(directory),
    }
    checks.update(clipboard_native_checks(directory, str(policy), wayland_records))
    return {name: bool(checks[name]) for name in CLIPBOARD_LIVE_CHECK_NAMES}


def _clipboard_evidence_from_artifacts(
    directory: Path,
    policy: str,
) -> dict[str, Any]:
    local: dict[str, dict[str, Any]] = {}
    for name in ("initial", "updated", "repeat", "reverse"):
        records = read_clipboard_records(
            directory / f"clipboard-consumer-{name}.stdout"
        )
        if len(records) != 1:
            raise LabFailure("clipboard consumer emitted an unexpected record count")
        local[name] = records[0]
    evidence: dict[str, Any] = {
        "attempted": True,
        "client_alive_after_changes": _clipboard_client_survival_from_artifact(
            directory
        ),
        "local": local,
        "owner": {
            "records": read_clipboard_records(directory / "clipboard-owner.stdout")
        },
        "policy": policy,
        "transitions": clipboard_transition_evidence(directory),
        "wayland": {
            "records": read_clipboard_records(directory / "clipboard-fixture.stdout")
        },
        "xfixes": {
            "records": read_clipboard_records(directory / "clipboard-monitor.stdout")
        },
    }
    evidence["checks"] = clipboard_interaction_checks(evidence, directory)
    return evidence


def clipboard_artifact_evidence_matches(
    interaction: object,
    directory: Path,
) -> bool:
    """Rebuild clipboard evidence from collected authority artifacts."""
    if not isinstance(interaction, dict):
        return False
    try:
        expected = _clipboard_evidence_from_artifacts(
            directory,
            str(interaction.get("policy")),
        )
    except (LabFailure, OSError, UnicodeError, ValueError):
        return False
    return expected == interaction and all(expected["checks"].values())


def send_zed_payload(
    container: str,
    zed_archive: Path,
    expected_sha256: str,
) -> None:
    """Populate the optional application input from one frozen archive."""
    if sha256_file(zed_archive) != expected_sha256:
        raise LabFailure("frozen Zed payload digest changed before transfer")
    try:
        container_payload.stream_archive_to_process(
            [
                "podman",
                "exec",
                "--interactive",
                container,
                "python3",
                CONTAINER_PAYLOAD,
                "extract",
                "--destination",
                "/home/lab/live-input",
            ],
            zed_archive,
            expected_sha256=expected_sha256,
        )
    except container_payload.PayloadError as error:
        raise LabFailure(str(error)) from error


def inspect_maintenance_image(
    image: str,
    *,
    role: str,
    source_commit: str,
    context_digest: str,
) -> dict[str, Any]:
    payload = json.loads(run(["podman", "image", "inspect", image]).stdout)
    if not isinstance(payload, list) or len(payload) != 1:
        raise LabFailure(f"unexpected Podman image inspection result for {image}")
    inspection = payload[0]
    if not isinstance(inspection, dict):
        raise LabFailure(f"invalid Podman image inspection result for {image}")
    labels = inspection.get("Labels")
    if not isinstance(labels, dict):
        config = inspection.get("Config")
        labels = config.get("Labels") if isinstance(config, dict) else None
    if not isinstance(labels, dict):
        raise LabFailure(f"image has no fork-maintenance provenance labels: {image}")
    if not all(
        isinstance(key, str) and isinstance(value, str)
        for key, value in labels.items()
    ):
        raise LabFailure(f"image has invalid provenance labels: {image}")
    expected = {
        **workspace.labels("live", more={"context": context_digest, "role": role, "source": source_commit}),
    }
    maintenance_labels = {
        key: value for key, value in labels.items() if key.startswith(MAINTENANCE_LABEL_PREFIX)
    }
    if maintenance_labels != expected:
        raise LabFailure(
            f"image provenance labels do not match the frozen inputs for {image}: "
            f"expected {json.dumps(expected, sort_keys=True)}, "
            f"observed {json.dumps(labels, sort_keys=True)}"
        )
    image_id = inspection.get("Id")
    if not isinstance(image_id, str) or not re.fullmatch(
        r"(?:sha256:)?[0-9a-f]{64}", image_id
    ):
        raise LabFailure(f"image has no immutable identifier: {image}")
    return {"id": image_id, "labels": maintenance_labels}


def present_image(image: str, *, role: str, base: str, source_commit: str, context_digest: str) -> str:
    """The image which an earlier job of this checkout has built from the same inputs, or nothing.

    The members of a suite have to run the same images. The layer cache cannot
    promise that: two checkouts which build at the same time both add a layer
    for the same step, and a later build takes any of them.
    """
    if run(["podman", "image", "exists", image], check=False, announce=False).returncode:
        return ""
    try:
        found = inspect_maintenance_image(image, role=role, source_commit=source_commit, context_digest=context_digest)["id"]
    except LabFailure:
        return ""
    layers, below = (
        json.loads(run(["podman", "image", "inspect", name], announce=False).stdout)[0]["RootFS"]["Layers"]
        if run(["podman", "image", "exists", name], check=False, announce=False).returncode == 0 else []
        for name in (found, base)
    )
    # a newer base image needs a new build
    return found if below and layers[:len(below)] == below else ""


def verify_container_image(container: str, expected_image_id: str) -> None:
    payload = json.loads(run(["podman", "container", "inspect", container]).stdout)
    if not isinstance(payload, list) or len(payload) != 1:
        raise LabFailure(f"unexpected Podman inspection result for {container}")
    inspection = payload[0]
    actual = inspection.get("Image") if isinstance(inspection, dict) else None
    normalize = lambda value: str(value).removeprefix("sha256:")  # noqa: E731 - local image-ID projection
    if not re.fullmatch(r"[0-9a-f]{64}", normalize(actual)):
        raise LabFailure(f"container has no immutable image ID: {container}")
    if normalize(actual) != normalize(expected_image_id):
        raise LabFailure(
            f"container {container} uses image {actual}, expected {expected_image_id}"
        )


def inspect_podman_object(kind: str, name: str) -> tuple[str, dict[str, str]]:
    if kind not in {"container", "network"}:
        raise LabFailure(f"unsupported Podman object kind: {kind}")
    result = run(["podman", kind, "inspect", name], check=False, announce=False)
    if result.returncode:
        raise LabFailure(f"could not inspect {kind} {name}")
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise LabFailure(
            f"invalid Podman inspection result for {kind} {name}"
        ) from error
    if not isinstance(payload, list) or len(payload) != 1:
        raise LabFailure(f"unexpected Podman inspection result for {kind} {name}")
    inspection = payload[0]
    if not isinstance(inspection, dict):
        raise LabFailure(f"invalid Podman inspection object for {kind} {name}")
    if kind == "container":
        object_id = str(inspection.get("Id", ""))
        config = inspection.get("Config")
        labels = config.get("Labels") if isinstance(config, dict) else None
    else:
        object_id = str(inspection.get("id", inspection.get("ID", "")))
        label_fields = [
            (field, inspection[field])
            for field in ("Labels", "labels")
            if field in inspection
        ]
        if not label_fields or any(
            not isinstance(value, dict) for _field, value in label_fields
        ):
            raise LabFailure(f"network has invalid provenance labels: {name}")
        labels = label_fields[0][1]
        if any(value != labels for _field, value in label_fields[1:]):
            raise LabFailure(f"network has conflicting provenance labels: {name}")
    if not isinstance(labels, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in labels.items()
    ):
        raise LabFailure(f"{kind} has invalid provenance labels: {name}")
    if not re.fullmatch(r"[0-9a-f]{64}", object_id):
        raise LabFailure(f"{kind} has no immutable ID: {name}")
    return object_id, labels


def inspect_podman_object_labels(kind: str, name: str) -> dict[str, str]:
    return inspect_podman_object(kind, name)[1]


def list_podman_object_names(kind: str) -> subprocess.CompletedProcess[str]:
    if kind == "container":
        command = ["podman", "ps", "--all", "--format", "{{.Names}}"]
    elif kind == "network":
        command = ["podman", "network", "ls", "--format", "{{.Name}}"]
    else:
        raise LabFailure(f"unsupported Podman object kind: {kind}")
    return run(command, check=False, announce=False)


def remove_owned_podman_object(
    kind: str,
    name: str,
    expected_labels: dict[str, str],
    expected_id: str | None = None,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "expected_labels": expected_labels,
        "name": name,
    }
    try:
        object_id, labels = inspect_podman_object(kind, name)
    except LabFailure as error:
        entry.update({"error": str(error), "status": "inspect-failed"})
        return entry
    observed = {key: labels.get(key) for key in expected_labels}
    entry["observed_labels"] = observed
    entry["observed_id"] = object_id
    if expected_id is not None and object_id != expected_id:
        entry["status"] = "identity-mismatch"
        return entry
    if observed != expected_labels:
        entry["status"] = "ownership-mismatch"
        return entry
    command = ["podman", "rm", "--force", object_id]
    if kind == "network":
        command = ["podman", "network", "rm", object_id]
    result = run(command, check=False)
    postcheck = list_podman_object_names(kind)
    remaining_names = (
        {line.strip() for line in postcheck.stdout.splitlines() if line.strip()}
        if postcheck.returncode == 0
        else set()
    )
    entry.update(
        {
            "remove_returncode": result.returncode,
            "remove_stderr": result.stderr,
            "remove_stdout": result.stdout,
            "postcheck_returncode": postcheck.returncode,
            "postcheck_stderr": postcheck.stderr,
            "postcheck_stdout": postcheck.stdout,
        }
    )
    if postcheck.returncode:
        entry.update(
            {
                "error": "could not verify that the Podman object is absent",
                "postcondition": "unverified",
                "status": "remove-failed",
            }
        )
    elif name in remaining_names:
        entry.update(
            {
                "error": "Podman object remains after removal",
                "postcondition": "present",
                "status": "remove-failed",
            }
        )
    else:
        entry.update({"postcondition": "absent", "status": "removed"})
    return entry


def wait_for(
    description: str,
    predicate: Callable[[], bool],
    *,
    timeout: float = WAIT_SECONDS,
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            print(f"PASS: {description}", flush=True)
            return
        time.sleep(0.1)
    raise LabFailure(f"timed out waiting for {description}")


def container_process_running(container: str, pid: int) -> bool:
    """False once the PID has exited: a zombie can no longer write evidence."""
    result = podman_exec(container, ["cat", f"/proc/{pid}/stat"], check=False, announce=False)
    if result.returncode:
        return False
    process = result.stdout
    closing = process.rfind(")")
    fields = process[closing + 2:].split()
    if closing < 0 or not process.startswith(f"{pid} (") or not fields:
        raise LabFailure(f"invalid procfs state for process {pid}")
    return fields[0] not in {"Z", "X"}


def container_process_exists(container: str, pid: int) -> bool:
    return (
        podman_exec(
            container,
            ["kill", "-0", str(pid)],
            check=False,
            announce=False,
        ).returncode
        == 0
    )


def valid_process_identity(value: Any) -> bool:
    """Validate one bounded procfs process identity."""
    if not isinstance(value, dict) or set(value) != {
        "argv",
        "cmdline_sha256",
        "pid",
        "schema",
        "start_ticks",
    }:
        return False
    pid = value.get("pid")
    argv = value.get("argv")
    cmdline_sha256 = value.get("cmdline_sha256")
    if not (
        isinstance(argv, list)
        and 1 <= len(argv) <= 256
        and all(isinstance(argument, str) and "\0" not in argument for argument in argv)
    ):
        return False
    try:
        cmdline = b"\0".join(os.fsencode(argument) for argument in argv) + b"\0"
    except UnicodeEncodeError:
        return False
    if len(cmdline) > 1024 * 1024:
        return False
    expected_cmdline_sha256 = hashlib.sha256(cmdline).hexdigest()
    return bool(
        type(value.get("schema")) is int
        and value["schema"] == 1
        and isinstance(pid, int)
        and not isinstance(pid, bool)
        and 0 < pid <= 2**31 - 1
        and isinstance(value.get("start_ticks"), str)
        and len(value["start_ticks"]) <= 32
        and re.fullmatch(r"[1-9][0-9]*", value["start_ticks"])
        and isinstance(cmdline_sha256, str)
        and re.fullmatch(r"[0-9a-f]{64}", cmdline_sha256)
        and cmdline_sha256 == expected_cmdline_sha256
    )


def valid_interaction_fixture_identity(value: Any) -> bool:
    """Validate the complete identity published by the GTK fixture itself."""
    argv = value.get("argv") if isinstance(value, dict) else None
    return bool(
        valid_process_identity(value)
        and len(argv) == 2
        and re.fullmatch(r"python3(?:\.[0-9]+)?", PurePosixPath(argv[0]).name)
        and argv[1] == INTERACTION_FIXTURE_SCRIPT
    )


def load_interaction_fixture_identity(path: Path) -> dict[str, Any]:
    """Load one bounded, private fixture-owned process identity artifact."""
    ensure_private_regular_file(path)
    raw = path.read_bytes()
    if not raw or len(raw) > 4096 or b"\0" in raw:
        raise LabFailure("interaction fixture identity has an invalid size")
    try:
        payload = json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=_json_object_without_duplicates,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise LabFailure("interaction fixture identity is not valid JSON") from error
    if not valid_interaction_fixture_identity(payload):
        raise LabFailure("interaction fixture identity has invalid fields")
    return payload


def container_process_identity(container: str, pid: int) -> dict[str, Any] | None:
    """Read one live process identity from procfs in its container namespace."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        raise LabFailure(f"invalid container process PID: {pid!r}")
    probe = r"""
import hashlib
import json
import os
import pathlib
import select
import sys
import time

pid = int(sys.argv[1])
root = pathlib.Path('/proc') / str(pid)
try:
    descriptor = os.pidfd_open(pid)
except ProcessLookupError:
    raise SystemExit(3)
try:
    poller = select.poll()
    poller.register(descriptor, select.POLLIN)
    for attempt in range(5):
        if poller.poll(0):
            raise SystemExit(3)
        try:
            stat_before = (root / 'stat').read_text(encoding='ascii')
            cmdline = (root / 'cmdline').read_bytes()
            # a process title is filled up with NUL bytes:
            cmdline = cmdline and cmdline.rstrip(b'\0') + b'\0'
            stat_after = (root / 'stat').read_text(encoding='ascii')
        except (FileNotFoundError, ProcessLookupError):
            # reaped before the open (ENOENT) or between open and read (ESRCH)
            if poller.poll(0):
                raise SystemExit(3)
            if attempt < 4:
                time.sleep(0.01)
                continue
            raise SystemExit(4)
        end_before = stat_before.rfind(')')
        end_after = stat_after.rfind(')')
        before = stat_before[end_before + 2:].split() if end_before >= 0 else []
        after = stat_after[end_after + 2:].split() if end_after >= 0 else []
        if (
            poller.poll(0)
            or (before and before[0].casefold() in {'x', 'z'})
            or (after and after[0].casefold() in {'x', 'z'})
        ):
            raise SystemExit(3)
        if len(before) < 20 or len(after) < 20 or len(cmdline) > 1024 * 1024:
            raise SystemExit(4)
        if before[19] != after[19]:
            raise SystemExit(4)
        argv = [os.fsdecode(value) for value in cmdline.split(b'\0') if value]
        if not cmdline or not argv:
            # an exiting process releases its memory, and so its command line,
            # before it becomes a zombie: wait for its own exit notification
            if poller.poll(2000):
                raise SystemExit(3)
            raise SystemExit(4)
        print(json.dumps({
            'argv': argv,
            'cmdline_sha256': hashlib.sha256(cmdline).hexdigest(),
            'pid': pid,
            'schema': 1,
            'start_ticks': before[19],
        }, sort_keys=True))
        raise SystemExit(0)
    raise SystemExit(4)
finally:
    os.close(descriptor)
"""
    result = podman_exec(
        container,
        ["python3", "-c", probe, str(pid)],
        check=False,
        announce=False,
    )
    if result.returncode == 3:
        return None
    if result.returncode:
        raise LabFailure(
            f"could not read the container process identity (status {result.returncode}): "
            f"{(result.stderr or '').strip()[-1000:]}"
        )
    try:
        payload = json.loads(
            result.stdout,
            object_pairs_hook=_json_object_without_duplicates,
        )
    except json.JSONDecodeError as error:
        raise LabFailure("container process identity probe returned invalid JSON") from error
    if not valid_process_identity(payload):
        raise LabFailure("container process identity has invalid fields")
    return payload


def require_interaction_fixture_identity(
    container: str,
    expected: dict[str, Any],
    *,
    server_pid: int,
) -> dict[str, Any]:
    """Require the same live fixture process and forbid the Xpra server PID."""
    if not valid_interaction_fixture_identity(expected):
        raise LabFailure("expected interaction fixture identity is invalid")
    if expected["pid"] == server_pid:
        raise LabFailure("interaction fixture identity aliases the Xpra server")
    observed = require_process_identity(
        container,
        expected,
        role="interaction fixture",
    )
    return observed


def require_process_identity(
    container: str,
    expected: dict[str, Any],
    *,
    role: str,
) -> dict[str, Any]:
    """Require one unchanged, non-zombie process identity."""
    if not valid_process_identity(expected):
        raise LabFailure(f"expected {role} process identity is invalid")
    observed = container_process_identity(container, expected["pid"])
    if observed is None:
        raise LabFailure(f"{role} process is not running")
    if observed != expected:
        raise LabFailure(f"{role} process identity changed")
    return observed


def interaction_fixture_identity_is_gone(
    container: str,
    expected: dict[str, Any],
) -> bool:
    """Return true only when the published process is gone, not when PID was reused."""
    return process_identity_is_gone(
        container,
        expected,
        role="interaction fixture",
    )


def process_identity_is_gone(
    container: str,
    expected: dict[str, Any],
    *,
    role: str,
) -> bool:
    """Observe exact process exit while failing closed on PID reuse."""
    if not valid_process_identity(expected):
        raise LabFailure(f"expected {role} process identity is invalid")
    observed = container_process_identity(container, expected["pid"])
    if observed is None:
        return True
    if observed != expected:
        raise LabFailure(f"{role} PID was reused before exit observation")
    return False


def terminate_interaction_fixture(
    container: str,
    expected: dict[str, Any],
    *,
    server_identity: dict[str, Any],
) -> dict[str, Any]:
    """Signal only the exact published fixture through a verified Linux pidfd."""
    if not valid_process_identity(server_identity):
        raise LabFailure("expected Xpra server identity is invalid")
    identity = require_interaction_fixture_identity(
        container,
        expected,
        server_pid=server_identity["pid"],
    )
    probe = r"""
import hashlib
import json
import os
import pathlib
import select
import signal
import sys

pid = int(sys.argv[1])
expected_start = sys.argv[2]
expected_hash = sys.argv[3]
expected_argv = json.loads(sys.argv[4])
server_pid = int(sys.argv[5])
server_start = sys.argv[6]
server_hash = sys.argv[7]
server_argv = json.loads(sys.argv[8])

def snapshot(process_pid):
    root = pathlib.Path('/proc') / str(process_pid)
    stat_before = (root / 'stat').read_text(encoding='ascii')
    cmdline = (root / 'cmdline').read_bytes()
    # a process title is filled up with NUL bytes:
    cmdline = cmdline and cmdline.rstrip(b'\0') + b'\0'
    stat_after = (root / 'stat').read_text(encoding='ascii')
    end_before = stat_before.rfind(')')
    end_after = stat_after.rfind(')')
    before = stat_before[end_before + 2:].split() if end_before >= 0 else []
    after = stat_after[end_after + 2:].split() if end_after >= 0 else []
    argv = [os.fsdecode(value) for value in cmdline.split(b'\0') if value]
    if (
        len(before) < 20
        or len(after) < 20
        or before[0].casefold() in {'x', 'z'}
        or after[0].casefold() in {'x', 'z'}
        or before[19] != after[19]
        or not cmdline
        or not argv
        or len(cmdline) > 1024 * 1024
    ):
        raise SystemExit(4)
    return before[19], hashlib.sha256(cmdline).hexdigest(), argv

try:
    descriptor = os.pidfd_open(pid)
except ProcessLookupError:
    raise SystemExit(3)
try:
    try:
        server_descriptor = os.pidfd_open(server_pid)
    except ProcessLookupError:
        raise SystemExit(5)
    try:
        server_poller = select.poll()
        server_poller.register(server_descriptor, select.POLLIN)
        if server_poller.poll(0):
            raise SystemExit(5)
        try:
            observed_server = snapshot(server_pid)
        except (FileNotFoundError, ProcessLookupError):
            raise SystemExit(5)
        if observed_server != (server_start, server_hash, server_argv):
            raise SystemExit(5)
        try:
            observed_fixture = snapshot(pid)
        except (FileNotFoundError, ProcessLookupError):
            raise SystemExit(3)
        if observed_fixture != (expected_start, expected_hash, expected_argv):
            raise SystemExit(4)
        if server_poller.poll(0):
            raise SystemExit(5)
        signal.pidfd_send_signal(descriptor, signal.SIGTERM)
    finally:
        os.close(server_descriptor)
finally:
    os.close(descriptor)
"""
    result = podman_exec(
        container,
        [
            "python3",
            "-c",
            probe,
            str(identity["pid"]),
            identity["start_ticks"],
            identity["cmdline_sha256"],
            json.dumps(identity["argv"]),
            str(server_identity["pid"]),
            server_identity["start_ticks"],
            server_identity["cmdline_sha256"],
            json.dumps(server_identity["argv"]),
        ],
        check=False,
        announce=False,
    )
    if result.returncode:
        raise LabFailure(
            "could not terminate the exact interaction fixture while the "
            f"Xpra server was live (status {result.returncode})"
        )
    return {
        "identity": identity,
        "pidfd": True,
        "server_identity": server_identity,
        "server_pidfd": True,
        "signal": "SIGTERM",
        "returncode": result.returncode,
    }


def quiesce_failed_workloads(
    processes: tuple[tuple[str, str, int], ...],
    *,
    timeout: float = 15,
) -> dict[str, Any]:
    """Stop exact scenario processes before collecting failure evidence."""
    evidence: list[dict[str, Any]] = []
    active: list[tuple[str, str, int]] = []
    for role, container, pid in processes:
        item: dict[str, Any] = {"container": container, "pid": pid, "role": role}
        if pid <= 0:
            item["status"] = "not-started"
            evidence.append(item)
            continue
        try:
            alive = container_process_running(container, pid)
        except BaseException as error:  # noqa: BLE001
            item.update({"error": str(error), "status": "probe-failed"})
            evidence.append(item)
            continue
        if not alive:
            item["status"] = "already-exited"
            evidence.append(item)
            continue
        termination = podman_exec(
            container,
            ["kill", "-TERM", str(pid)],
            check=False,
            announce=False,
        )
        item.update(
            {
                "termination_returncode": termination.returncode,
                "termination_stderr": termination.stderr,
                "termination_stdout": termination.stdout,
                "status": "termination-requested",
            }
        )
        evidence.append(item)
        active.append((role, container, pid))

    deadline = time.monotonic() + timeout
    remaining = list(active)
    while remaining and time.monotonic() < deadline:
        remaining = [
            value
            for value in remaining
            if container_process_running(value[1], value[2])
        ]
        if remaining:
            time.sleep(0.1)
    remaining_keys = {(container, pid) for _role, container, pid in remaining}
    for item in evidence:
        key = item["container"], item["pid"]
        if item["status"] == "termination-requested":
            item["status"] = "still-running" if key in remaining_keys else "exited"
    passed = not remaining and all(
        item["status"] in {"already-exited", "exited", "not-started"}
        for item in evidence
    )
    return {"passed": passed, "processes": evidence}


def wait_for_log(
    container: str,
    pid: int,
    path: Path,
    marker: str,
    description: str,
) -> None:
    relative = path.name

    def ready() -> bool:
        if container_artifact_contains(container, relative, marker):
            return True
        if not container_process_exists(container, pid):
            tail = ""
            if container_artifact_exists(container, relative):
                pull_container_artifacts(container, path.parent, (relative,))
                tail = "\n".join(
                    path.read_text(encoding="utf-8", errors="replace").splitlines()[
                        -80:
                    ]
                )
            raise LabFailure(f"process exited before {description}:\n{tail}")
        return False

    wait_for(description, ready)


def fail_with_exited_server_artifacts(
    server: str,
    directory: Path,
    message: str,
) -> None:
    """Collect complete quiesced server evidence, then raise one diagnostic."""
    pull_all_container_artifacts(server, directory, "server")
    sections: list[str] = []
    for name in (
        "server.stderr",
        "interaction.stderr",
        "interaction.exit",
        "vkcube.stderr",
        "vkcube.exit",
        "opengl.stderr",
        "opengl.stdout",
        "opengl.exit",
    ):
        path = directory / name
        if not path.is_file():
            continue
        tail = "\n".join(
            path.read_text(encoding="utf-8", errors="replace").splitlines()[-80:]
        )
        sections.append(f"[{name}]\n{tail}")
    detail = "\n".join(sections)
    suffix = f"\n{detail}" if detail else ""
    raise LabFailure(f"{message}{suffix}")


def wait_for_server_tcp_endpoint(
    server: str,
    server_pid: int,
    client: str,
    host: str,
    port: int,
    server_log: Path,
) -> None:
    """Wait until the Xpra TCP endpoint is reachable from the client container."""
    if not host or port < 1 or port > 65535:
        raise LabFailure("invalid server TCP endpoint")
    probe = r"""
import socket
import sys

try:
    connection = socket.create_connection((sys.argv[1], int(sys.argv[2])), timeout=0.5)
except OSError:
    raise SystemExit(75)
connection.close()
"""

    def server_exited() -> None:
        fail_with_exited_server_artifacts(
            server,
            server_log.parent,
            "Xpra server exited before its TCP endpoint was ready",
        )

    def reachable() -> bool:
        if not container_process_exists(server, server_pid):
            server_exited()
        result = podman_exec(
            client,
            ["python3", "-c", probe, host, str(port)],
            check=False,
            announce=False,
        )
        if not container_process_exists(server, server_pid):
            server_exited()
        if result.returncode == 0:
            return True
        if result.returncode == 75:
            return False
        detail = result.stderr.strip()
        suffix = f": {detail[-2000:]}" if detail else ""
        raise LabFailure(f"client TCP readiness probe failed{suffix}")

    wait_for("Xpra server TCP endpoint from the client container", reachable)


def wait_for_hardware_fixture(
    server: str,
    server_pid: int,
    directory: Path,
    application: str,
) -> None:
    """Require the selected graphics child and shared GTK auxiliary readiness."""
    fixture = hardware_fixture_spec(application)
    probe = r"""
import hashlib
import json
import os
import re
import stat
import sys
from pathlib import Path

def child_state(name):
    path = Path('/artifacts') / f'{name}.pid'
    try:
        details = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(details.st_mode):
        return False
    payload = path.read_bytes()
    if len(payload) > 32 or not re.fullmatch(rb'[1-9][0-9]*\n?', payload):
        return False
    try:
        os.kill(int(payload), 0)
    except OSError:
        return False
    return True


def interaction_state(expected_script):
    path = Path('/artifacts/interaction.identity.json')
    try:
        details = path.lstat()
    except FileNotFoundError:
        return None
    if (
        not stat.S_ISREG(details.st_mode)
        or details.st_uid != os.getuid()
        or details.st_nlink != 1
        or stat.S_IMODE(details.st_mode) & 0o077
    ):
        return False
    try:
        raw = path.read_bytes()
        identity = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    if (
        not raw
        or len(raw) > 4096
        or not isinstance(identity, dict)
        or set(identity) != {'argv', 'cmdline_sha256', 'pid', 'schema', 'start_ticks'}
        or type(identity.get('schema')) is not int
        or identity.get('schema') != 1
        or not isinstance(identity.get('pid'), int)
        or isinstance(identity.get('pid'), bool)
        or not 0 < identity['pid'] <= 2**31 - 1
        or not isinstance(identity.get('start_ticks'), str)
        or re.fullmatch(r'[1-9][0-9]{0,31}', identity['start_ticks']) is None
        or not isinstance(identity.get('cmdline_sha256'), str)
        or re.fullmatch(r'[0-9a-f]{64}', identity['cmdline_sha256']) is None
        or identity.get('argv') != ['python3', expected_script]
    ):
        return False
    root = Path('/proc') / str(identity['pid'])
    try:
        stat_before = (root / 'stat').read_text(encoding='ascii')
        cmdline = (root / 'cmdline').read_bytes()
        # a process title is filled up with NUL bytes:
        cmdline = cmdline and cmdline.rstrip(b'\0') + b'\0'
        stat_after = (root / 'stat').read_text(encoding='ascii')
    except (FileNotFoundError, ProcessLookupError):
        return False
    end_before = stat_before.rfind(')')
    end_after = stat_after.rfind(')')
    before = stat_before[end_before + 2:].split() if end_before >= 0 else []
    after = stat_after[end_after + 2:].split() if end_after >= 0 else []
    argv = [os.fsdecode(value) for value in cmdline.split(b'\0') if value]
    return bool(
        len(before) >= 20
        and len(after) >= 20
        and before[0].casefold() not in {'x', 'z'}
        and after[0].casefold() not in {'x', 'z'}
        and before[19] == after[19] == identity['start_ticks']
        and argv == identity['argv']
        and hashlib.sha256(cmdline).hexdigest() == identity['cmdline_sha256']
    )


primary_name = sys.argv[1]
expected_script = sys.argv[2]
states = (interaction_state(expected_script), child_state(primary_name))
if False in states:
    raise SystemExit(76)
markers = [Path('/tmp/xpra-hardware-interaction-ready')]
marker_states = []
for marker in markers:
    try:
        marker_details = marker.lstat()
    except FileNotFoundError:
        marker_states.append(False)
        continue
    if not stat.S_ISREG(marker_details.st_mode):
        raise SystemExit(76)
    marker_states.append(True)
if all(state is True for state in states) and all(marker_states):
    raise SystemExit(0)
raise SystemExit(75)
"""

    def server_exited(message: str) -> None:
        fail_with_exited_server_artifacts(server, directory, message)

    def stop_failed_fixture() -> None:
        podman_exec(
            server,
            ["kill", "-TERM", str(server_pid)],
            check=False,
            announce=False,
        )
        wait_for(
            f"Xpra server exit after {fixture.api} fixture readiness failure",
            lambda: not container_process_exists(server, server_pid),
            timeout=15,
        )
        server_exited(f"{fixture.api} fixture child exited before GTK readiness")

    def ready() -> bool:
        if not container_process_exists(server, server_pid):
            server_exited(f"Xpra server exited before {fixture.api} fixture readiness")
        result = podman_exec(
            server,
            [
                "python3",
                "-c",
                probe,
                fixture.primary_name,
                INTERACTION_FIXTURE_SCRIPT,
            ],
            check=False,
            announce=False,
        )
        if not container_process_exists(server, server_pid):
            server_exited(f"Xpra server exited before {fixture.api} fixture readiness")
        if result.returncode == 0:
            return True
        if result.returncode == 75:
            return False
        if result.returncode == 76:
            stop_failed_fixture()
        detail = result.stderr.strip()
        suffix = f": {detail[-2000:]}" if detail else ""
        raise LabFailure(f"{fixture.api} fixture readiness probe failed{suffix}")

    wait_for(f"hardware fixture GTK and {fixture.api} readiness", ready)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _json_object_without_duplicates(
    pairs: list[tuple[str, Any]],
) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for key, item in pairs:
        if key in value:
            raise LabFailure(f"JSON object repeats field: {key}")
        value[key] = item
    return value


def load_keyboard_scenario(path: Path) -> dict[str, Any]:
    """Load one bounded, versioned, case-owned keyboard scenario."""
    if path.is_symlink() or not path.is_file():
        raise LabFailure(f"keyboard scenario is unavailable: {path}")
    raw = path.read_bytes()
    if not raw or len(raw) > 64 * 1024 or b"\0" in raw:
        raise LabFailure("keyboard scenario has an invalid size")
    try:
        text_value = raw.decode("utf-8", errors="strict")
        payload = json.loads(
            text_value,
            object_pairs_hook=_json_object_without_duplicates,
        )
    except UnicodeDecodeError as error:
        raise LabFailure("keyboard scenario is not UTF-8") from error
    except json.JSONDecodeError as error:
        raise LabFailure("keyboard scenario is not valid JSON") from error
    if (
        not isinstance(payload, dict)
        or set(payload) != {"schema", "name", "phases"}
        or _exact_int(payload.get("schema")) != 2
        or not isinstance(payload.get("name"), str)
        or re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", payload["name"]) is None
    ):
        raise LabFailure("keyboard scenario header is invalid")
    phases = payload.get("phases")
    if not isinstance(phases, list) or len(phases) != 2:
        raise LabFailure("keyboard scenario must define two phases")
    phase_names: set[str] = set()
    configurations: list[str] = []
    models: list[str] = []
    output_vectors: list[tuple[str, ...]] = []
    for phase in phases:
        if not isinstance(phase, dict) or set(phase) != {
            "name",
            "rmlvo",
            "inputs",
        }:
            raise LabFailure("keyboard scenario phase is invalid")
        name = phase.get("name")
        if (
            not isinstance(name, str)
            or re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) is None
            or name in phase_names
        ):
            raise LabFailure("keyboard scenario phase name is invalid")
        phase_names.add(name)
        rmlvo = phase.get("rmlvo")
        if not isinstance(rmlvo, dict) or set(rmlvo) != {
            "rules",
            "model",
            "layouts",
            "variants",
            "options",
        }:
            raise LabFailure("keyboard scenario RMLVO fields are invalid")
        for field in ("rules", "model"):
            value = rmlvo.get(field)
            if (
                not isinstance(value, str)
                or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", value) is None
            ):
                raise LabFailure(f"keyboard scenario {field} is invalid")
        layouts = rmlvo.get("layouts")
        variants = rmlvo.get("variants")
        if (
            not isinstance(layouts, list)
            or not 3 <= len(layouts) <= 4
            or any(
                not isinstance(value, str)
                or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", value) is None
                for value in layouts
            )
            or not isinstance(variants, list)
            or len(variants) != len(layouts)
            or any(
                not isinstance(value, str)
                or value
                and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", value) is None
                for value in variants
            )
        ):
            raise LabFailure("keyboard scenario layouts or variants are invalid")
        options = rmlvo.get("options")
        if (
            not isinstance(options, str)
            or len(options.encode("utf-8")) > 1024
            or options
            and any(
                re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_:-]{0,127}", value) is None
                for value in options.split(",")
            )
        ):
            raise LabFailure("keyboard scenario options are invalid")
        inputs = phase.get("inputs")
        if not isinstance(inputs, list) or not 1 <= len(inputs) <= 16:
            raise LabFailure("keyboard scenario must define 1 to 16 inputs per phase")
        groups: set[int] = set()
        for item in inputs:
            if not isinstance(item, dict) or set(item) != {
                "keycode",
                "group",
                "expected_text",
            }:
                raise LabFailure("keyboard scenario input is invalid")
            keycode = _exact_int(item.get("keycode"))
            if keycode is None or not 8 <= keycode <= 255:
                raise LabFailure("keyboard scenario input keycode is invalid")
            group = _exact_int(item.get("group"))
            expected = item.get("expected_text")
            if (
                group is None
                or group not in range(len(layouts))
                or not isinstance(expected, str)
                or len(expected) != 1
                or expected.isspace()
                or ord(expected) < 32
                or 0xD800 <= ord(expected) <= 0xDFFF
            ):
                raise LabFailure("keyboard scenario group or expected text is invalid")
            expected.encode("utf-8", errors="strict")
            groups.add(group)
        if groups != set(range(len(layouts))):
            raise LabFailure("keyboard scenario must exercise every group")
        output_vectors.append(tuple(item["expected_text"] for item in inputs))
        models.append(rmlvo["model"])
        configurations.append(
            json.dumps(rmlvo, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
        )
    if len(set(configurations)) != len(configurations):
        raise LabFailure("keyboard scenario replacement configuration is unchanged")
    if len(set(models)) != len(models):
        raise LabFailure("keyboard scenario phases must use distinct models")
    if len(set(output_vectors)) != len(output_vectors):
        raise LabFailure("keyboard scenario replacement output is unchanged")
    return payload


def selected_keyboard_scenario(
    selection: PatchSelection,
) -> tuple[Path, dict[str, Any], str]:
    """Resolve one generic case-owned scenario from the selected case set."""
    candidates = tuple(
        MAINTENANCE_ROOT / "cases" / slug / "tests" / KEYBOARD_SCENARIO_BASENAME
        for slug in selection.case_slugs
        if (MAINTENANCE_ROOT / "cases" / slug / "tests" / KEYBOARD_SCENARIO_BASENAME).is_file()
    )
    if len(candidates) != 1:
        raise LabFailure(
            "the keyboard profile requires one selected case-owned "
            f"{KEYBOARD_SCENARIO_BASENAME} scenario"
        )
    path = candidates[0]
    scenario = load_keyboard_scenario(path)
    return path, scenario, sha256_file(path)


def harness_sha256() -> str:
    digest = hashlib.sha256()
    for path in HARNESS_INPUTS:
        if path.is_symlink() or not path.is_file():
            raise LabFailure(f"live harness input is unavailable: {path}")
        digest.update(path.relative_to(MAINTENANCE_ROOT).as_posix().encode())
        digest.update(b"\0")
        digest.update(bytes.fromhex(sha256_file(path)))
        digest.update(b"\0")
    return digest.hexdigest()


def harness_snapshot_sha256(root: Path) -> str:
    digest = hashlib.sha256()
    for source in HARNESS_INPUTS:
        relative = source.relative_to(MAINTENANCE_ROOT)
        path = root / relative
        if path.is_symlink() or not path.is_file():
            raise LabFailure(f"frozen live harness input is unavailable: {relative}")
        digest.update(relative.as_posix().encode())
        digest.update(b"\0")
        digest.update(bytes.fromhex(sha256_file(path)))
        digest.update(b"\0")
    return digest.hexdigest()


def artifact_sha256(directory: Path) -> dict[str, str]:
    return {
        path.relative_to(directory).as_posix(): sha256_file(path)
        for path in sorted(directory.rglob("*"))
        if path.is_file() and not path.is_symlink() and path.name != "report.json"
    }


def selection_output_at(
    lab_root: Path,
    selector: str,
    action: str,
    *arguments: str,
) -> str:
    if not SELECTION_TOOL.is_file() or SELECTION_TOOL.is_symlink():
        raise LabFailure(f"selection validator is unavailable: {SELECTION_TOOL}")
    return run(
        [
            sys.executable,
            str(SELECTION_TOOL),
            "--lab-root",
            str(lab_root),
            "--selection",
            selector,
            action,
            *arguments,
        ],
        announce=False,
    ).stdout.strip()


def selection_output(selector: str, action: str, *arguments: str) -> str:
    return selection_output_at(MAINTENANCE_ROOT, selector, action, *arguments)


_SELECTION_LABS: dict[str, Path] = {}


def selection_lab(selector: str) -> Path:
    """A private frozen selection: manifests plus each case commit's diff.

    Cases are commits on develop; ``selection.py snapshot`` writes their diffs
    as ``cases/<slug>/fix.patch`` below this lab only, never in the tracked tree.
    """
    lab = _SELECTION_LABS.get(selector)
    if lab is None:
        parent = Path(tempfile.mkdtemp(prefix="xpra-live-selection-"))
        atexit.register(shutil.rmtree, parent, True)
        lab = parent / "lab"
        selection_output(selector, "snapshot", "--destination", str(lab))
        if selection_output_at(lab, selector, "digest") != selection_output(selector, "digest"):
            raise LabFailure(f"selection changed while it was frozen: {selector}")
        _SELECTION_LABS[selector] = lab
    return lab


def patch_relative(patch: Path) -> Path:
    """``cases/<slug>/fix.patch``: the lab-independent name of a frozen case diff."""
    relative = Path(*patch.parts[-3:])
    if len(patch.parts) < 3 or relative.parts[0] != "cases" or relative.parts[2] != "fix.patch":
        raise LabFailure(f"not a frozen case patch: {patch}")
    return relative


def selected_patch_paths(selector: str) -> tuple[Path, ...]:
    lab = selection_lab(selector)
    paths: list[Path] = []
    for value in selection_output_at(lab, selector, "patches").splitlines():
        relative = Path(value)
        if (
            len(relative.parts) != 3
            or relative.parts[0] != "cases"
            or relative.parts[2] != "fix.patch"
            or relative.is_absolute()
            or ".." in relative.parts
        ):
            raise LabFailure(f"selection returned an unsafe patch path: {value!r}")
        path = lab / relative
        if path.is_symlink() or not path.is_file():
            raise LabFailure(f"selection patch is not a regular file: {relative}")
        paths.append(path)
    if not paths:
        raise LabFailure(f"selection has no patches: {selector}")
    return tuple(paths)


def resolve_patch_selection(
    selection_name: str | None,
    legacy_variant: str | None,
) -> PatchSelection:
    if selection_name and legacy_variant:
        raise LabFailure("--selection and --source-variant cannot be used together")
    if selection_name:
        selectors = (selection_name,)
        name = selection_name
        kind = selection_output(selection_name, "kind")
        required_gates = tuple(
            selection_output(selection_name, "required-gates").splitlines()
        )
    else:
        name = legacy_variant or "master"
        selectors = LEGACY_SOURCE_VARIANT_SELECTORS[name]
        kind = "legacy"
        required_gates = ()

    patches: list[Path] = []
    case_slugs: list[str] = []
    selector_digests: list[tuple[str, str]] = []
    for selector in selectors:
        digest = selection_output(selector, "digest")
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise LabFailure(f"selection returned an invalid digest: {selector}")
        selector_digests.append((selector, digest))
        selector_patches = selected_patch_paths(selector)
        selector_cases = selection_output(selector, "cases").splitlines()
        if [path.parent.name for path in selector_patches] != selector_cases:
            raise LabFailure(f"selection case and patch order do not match: {selector}")
        patches.extend(selector_patches)
        case_slugs.extend(selector_cases)
    if len(patches) != len(set(patches)):
        raise LabFailure(f"selection resolves the same patch more than once: {name}")
    if len(case_slugs) != len(set(case_slugs)):
        raise LabFailure(f"selection resolves the same case more than once: {name}")

    if selection_name:
        selection_digest = selector_digests[0][1]
    else:
        digest = hashlib.sha256()
        digest.update(f"legacy-selection\0{name}\0".encode())
        for selector, selector_digest in selector_digests:
            digest.update(f"{selector}\0{selector_digest}\0".encode())
        if not selectors:
            digest.update(b"clean-fork-master\0")
        selection_digest = digest.hexdigest()
    return PatchSelection(
        case_slugs=tuple(case_slugs),
        digest=selection_digest,
        kind=kind,
        name=name,
        patches=tuple(patches),
        required_gates=required_gates,
        selector_digests=tuple(selector_digests),
        selectors=selectors,
    )


def validate_live_profile_selection(
    *,
    application: str,
    lifecycle: str,
    encoding: str,
    h264_client_policy: str,
    alpha_scenarios: str,
    selection: PatchSelection,
) -> None:
    """Apply profile admission to validated selection metadata."""
    try:
        validate_profile_selection(
            application=application,
            lifecycle=lifecycle,
            encoding=encoding,
            h264_client_policy=h264_client_policy,
            alpha_scenarios=alpha_scenarios,
            selection=selection.name,
            selection_kind=selection.kind,
            required_gates=selection.required_gates,
        )
    except ProfileError as error:
        raise LabFailure(str(error)) from error


def client_selection_for_application(
    application: str,
    server_selection: PatchSelection,
) -> PatchSelection:
    """Use production composition on both endpoints for every application."""
    if server_selection.kind != "stack" or server_selection.name != "stacks/develop":
        raise LabFailure("all live tests require the complete stacks/develop queue")
    return server_selection


def validate_endpoint_contexts(
    application: str,
    server_context: BuildContext,
    client_context: BuildContext,
) -> None:
    """Fail closed when a live profile binds the wrong endpoint selection."""
    server = server_context.selection
    client = client_context.selection
    client_selection_for_application(application, server)
    selection_fields = (
        "case_slugs",
        "digest",
        "kind",
        "name",
        "patches",
        "required_gates",
        "selector_digests",
        "selectors",
    )
    if any(getattr(client, field) != getattr(server, field) for field in selection_fields):
        raise LabFailure(
            f"{application} endpoints do not use the same selected patch queue"
        )
    if (
        client_context.digest != server_context.digest
        or client_context.resolution != server_context.resolution
        or client_context.manifest != server_context.manifest
        or client_context.archive_sha256 != server_context.archive_sha256
    ):
        raise LabFailure(f"{application} endpoint build contexts are not identical")


def ensure_patch_selection_current(selection: PatchSelection) -> None:
    for selector, expected in selection.selector_digests:
        observed = selection_output(selector, "digest")
        if observed != expected:
            raise LabFailure(
                f"selection changed while its build inputs were being frozen: {selector}"
            )


def clean_selection_resolution(
    selection: PatchSelection,
    source_commit: str,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema": 1,
        "source_commit": source_commit,
        "selection": selection.name,
        "selection_sha256": selection.digest,
        "declared_cases": [],
        "base_dependencies": [],
        "patches": [],
        "applied_cases": [],
        "already_present_cases": [],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    payload["resolution_sha256"] = hashlib.sha256(canonical).hexdigest()
    return payload


def resolve_selection_at_source(
    selection: PatchSelection,
    snapshot: SourceSnapshot,
    source_directory: Path,
) -> dict[str, Any]:
    if not selection.selectors:
        return clean_selection_resolution(selection, snapshot.commit)
    if selection.selectors != (selection.name,):
        raise LabFailure(
            "deprecated cumulative source variants cannot resolve merged patches; "
            "use --selection with one case or stack"
        )
    raw = selection_output(
        selection.name,
        "resolve",
        "--source-tree",
        str(source_directory),
        "--source-commit",
        snapshot.commit,
    )
    try:
        resolution = json.loads(raw)
    except json.JSONDecodeError as error:
        raise LabFailure("selection resolver returned invalid JSON") from error
    if not isinstance(resolution, dict):
        raise LabFailure("selection resolver returned a non-object")
    expected_patches = [
        {
            "case": case_slug,
            "patch": patch_relative(patch).as_posix(),
            "patch_sha256": sha256_file(patch),
        }
        for case_slug, patch in zip(
            selection.case_slugs, selection.patches, strict=True
        )
    ]
    if (
        resolution.get("schema") != 1
        or resolution.get("source_commit") != snapshot.commit
        or resolution.get("selection") != selection.name
        or resolution.get("selection_sha256") != selection.digest
        or resolution.get("declared_cases") != list(selection.case_slugs)
    ):
        raise LabFailure("selection resolution provenance is inconsistent")
    entries = resolution.get("patches")
    if not isinstance(entries, list) or len(entries) != len(expected_patches):
        raise LabFailure("selection resolution patch series is inconsistent")
    applied: list[str] = []
    already_present: list[str] = []
    for entry, expected in zip(entries, expected_patches, strict=True):
        if not isinstance(entry, dict) or any(
            entry.get(key) != value for key, value in expected.items()
        ):
            raise LabFailure("selection resolution patch identity is inconsistent")
        status = entry.get("status")
        if status == "apply":
            applied.append(expected["case"])
        elif status == "already-present":
            already_present.append(expected["case"])
        else:
            raise LabFailure("selection resolution has an invalid patch status")
    if (
        resolution.get("applied_cases") != applied
        or resolution.get("already_present_cases") != already_present
    ):
        raise LabFailure("selection resolution effective series is inconsistent")
    recorded_digest = resolution.get("resolution_sha256")
    payload = dict(resolution)
    payload.pop("resolution_sha256", None)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    if (
        not isinstance(recorded_digest, str)
        or recorded_digest != hashlib.sha256(canonical).hexdigest()
    ):
        raise LabFailure("selection resolution digest is inconsistent")
    return resolution


def git_output(*arguments: str) -> str:
    return run(["git", "-C", str(SOURCE_REPOSITORY), *arguments]).stdout.strip()


def resolve_embedded_source() -> tuple[str, str, int]:
    if not (SOURCE_REPOSITORY / ".git").exists():
        raise LabFailure(f"Xpra fork checkout is missing: {SOURCE_REPOSITORY}")
    if git_output("rev-parse", "--is-inside-work-tree") != "true":
        raise LabFailure(f"Xpra source is not a working tree: {SOURCE_REPOSITORY}")
    branch = git_output("branch", "--show-current")
    if branch in ("", "master"):
        raise LabFailure("live tests run from a branch with the fork commits, not from master or a detached HEAD")
    head = git_output("rev-parse", "HEAD")
    local_refs = git_output("for-each-ref", "--format=%(refname)", "refs/heads/master").splitlines()
    source_ref = "refs/heads/master" if "refs/heads/master" in local_refs else "refs/remotes/origin/master"
    source_tip = git_output("rev-parse", source_ref)
    if not re.fullmatch(r"[0-9a-f]{40}", head) or not re.fullmatch(
        r"[0-9a-f]{40}", source_tip
    ):
        raise LabFailure(f"could not resolve {branch} or {source_ref}")
    bases = git_output("merge-base", "--all", source_tip, head).splitlines()
    if len(bases) != 1 or not re.fullmatch(r"[0-9a-f]{40}", bases[0]):
        raise LabFailure(f"{branch} has no single embedded source boundary")
    commit = bases[0]
    describe = git_output("describe", "--long", "--always", "--tags", commit)
    parts = describe.split("-")
    commit_marker = parts[-1] if len(parts) >= 3 else f"g{commit[:9]}"
    revision = (
        int(git_output("rev-list", "--count", "--first-parent", commit)) + 5014
    )
    if (
        git_output("rev-parse", "HEAD") != head
        or git_output("rev-parse", source_ref) != source_tip
    ):
        raise LabFailure(f"{branch} or source ref changed while freezing source")
    return commit, commit_marker, revision


def create_source_snapshot(
    state_root: Path,
    *,
    temporary_root: Path | None = None,
) -> SourceSnapshot:
    commit, commit_marker, revision = resolve_embedded_source()
    archive_root = state_root / "source-archives"
    ensure_private_directory(archive_root, create=True)
    temporary_directory = temporary_root or archive_root
    ensure_private_directory(temporary_directory, create=True)
    with tempfile.NamedTemporaryFile(
        dir=temporary_directory,
        prefix=f".{commit}.",
        suffix=".tar",
        delete=False,
    ) as stream:
        temporary_archive = Path(stream.name)
    try:
        run(
            [
                "git",
                "-C",
                str(SOURCE_REPOSITORY),
                "archive",
                "--format=tar",
                f"--output={temporary_archive}",
                commit,
            ]
        )
        archive_sha256 = sha256_file(temporary_archive)
        archive_path = archive_root / f"{commit}-{archive_sha256}.tar"
        try:
            os.link(temporary_archive, archive_path)
        except FileExistsError:
            ensure_private_regular_file(archive_path)
            if sha256_file(archive_path) != archive_sha256:
                raise LabFailure(f"cached source archive is corrupt: {archive_path}")
        temporary_archive.unlink()
    finally:
        if temporary_archive.exists():
            temporary_archive.unlink()
    ensure_private_regular_file(archive_path)
    with tarfile.open(archive_path, mode="r:") as archive:
        try:
            workflow = archive.extractfile(".github/workflows/test.yml")
        except KeyError as error:
            raise LabFailure("fork-master source archive has no test workflow") from error
        if workflow is None:
            raise LabFailure("fork-master source archive has no test workflow")
        with workflow:
            workflow_sha256 = hashlib.sha256(workflow.read()).hexdigest()
    return SourceSnapshot(
        archive_path=archive_path,
        archive_sha256=archive_sha256,
        commit=commit,
        commit_marker=commit_marker,
        revision=revision,
        workflow_sha256=workflow_sha256,
    )


def write_source_metadata(
    source: Path, snapshot: SourceSnapshot, patched: bool
) -> None:
    metadata = (
        "BRANCH = 'master'\n"
        f"COMMIT = {snapshot.commit_marker!r}\n"
        f"LOCAL_MODIFICATIONS = {int(patched)}\n"
        f"REVISION = {snapshot.revision}\n"
    )
    (source / "xpra" / "src_info.py").write_text(metadata, encoding="utf-8")


def extract_source_archive(snapshot: SourceSnapshot, destination: Path) -> None:
    destination.mkdir()
    with tarfile.open(snapshot.archive_path, mode="r:") as archive:
        for member in archive.getmembers():
            member_path = Path(member.name)
            if member_path.is_absolute() or ".." in member_path.parts:
                raise LabFailure(f"unsafe path in Xpra source archive: {member.name}")
            if ".git" in member_path.parts:
                raise LabFailure("Xpra source archive unexpectedly contains .git data")
        archive.extractall(destination, filter="data")


def tree_sha256(root: Path) -> str:
    digest = hashlib.sha256()
    for directory, directory_names, file_names in os.walk(root, followlinks=False):
        directory_names.sort()
        file_names.sort()
        directory_path = Path(directory)
        relative_directory = directory_path.relative_to(root).as_posix() or "."
        digest.update(
            f"D\0{relative_directory}\0"
            f"{stat.S_IMODE(directory_path.lstat().st_mode):o}\0".encode()
        )
        for name in tuple(directory_names):
            path = directory_path / name
            if not path.is_symlink():
                continue
            directory_names.remove(name)
            relative = path.relative_to(root).as_posix()
            digest.update(f"L\0{relative}\0{os.readlink(path)}\0".encode())
        for name in file_names:
            path = directory_path / name
            relative = path.relative_to(root).as_posix()
            metadata = path.lstat()
            if stat.S_ISLNK(metadata.st_mode):
                digest.update(f"L\0{relative}\0{os.readlink(path)}\0".encode())
                continue
            if not stat.S_ISREG(metadata.st_mode):
                raise LabFailure(f"unsupported build-context entry: {path}")
            digest.update(
                f"F\0{relative}\0{stat.S_IMODE(metadata.st_mode):o}\0".encode()
            )
            with path.open("rb") as stream:
                while block := stream.read(1024 * 1024):
                    digest.update(block)
            digest.update(b"\0")
    return digest.hexdigest()


def prepare_build_context(
    state_root: Path,
    snapshot: SourceSnapshot,
    selection: PatchSelection,
    *,
    temporary_root: Path | None = None,
    package_runs: dict[str, str] | None = None,
) -> BuildContext:
    patches = selection.patches
    ensure_patch_selection_current(selection)
    for patch in patches:
        if not patch.is_file():
            raise LabFailure(f"case patch is missing: {patch}")
    context_root = state_root / "build-contexts" / "live"
    ensure_private_directory(context_root, create=True)
    temporary_directory = temporary_root or context_root
    ensure_private_directory(temporary_directory, create=True)
    temporary = Path(tempfile.mkdtemp(prefix=".context.", dir=temporary_directory))
    ensure_private_directory(temporary)
    try:
        for source in BUILD_CONTEXT_INPUTS:
            shutil.copy2(source, temporary / source.name)
        source_directory = temporary / "source"
        extract_source_archive(snapshot, source_directory)
        resolution = resolve_selection_at_source(
            selection,
            snapshot,
            source_directory,
        )
        write_source_metadata(
            source_directory,
            snapshot,
            bool(resolution["applied_cases"]),
        )

        patches_directory = temporary / "patches"
        patches_directory.mkdir()
        series: list[str] = []
        already_present: list[str] = []
        patch_manifest: dict[str, str] = {}
        resolution_entries = resolution["patches"]
        if not isinstance(resolution_entries, list):
            raise LabFailure("selection resolution patch series is invalid")
        for index, (patch, resolution_entry) in enumerate(
            zip(patches, resolution_entries, strict=True),
            start=1,
        ):
            if not isinstance(resolution_entry, dict):
                raise LabFailure("selection resolution patch entry is invalid")
            destination_name = f"{index:04d}-{patch.parent.name}.patch"
            shutil.copy2(patch, patches_directory / destination_name)
            if resolution_entry["status"] == "apply":
                series.append(destination_name)
            else:
                already_present.append(destination_name)
            patch_manifest[patch_relative(patch).as_posix()] = sha256_file(patch)
        dependency_entries = resolution["base_dependencies"]
        if not isinstance(dependency_entries, list):
            raise LabFailure("selection resolution base dependencies are invalid")
        for index, dependency_entry in enumerate(dependency_entries, start=1):
            if not isinstance(dependency_entry, dict):
                raise LabFailure("selection resolution base dependency is invalid")
            relative = Path(str(dependency_entry.get("patch", "")))
            if (
                relative.is_absolute()
                or ".." in relative.parts
                or relative.as_posix() != dependency_entry.get("patch")
            ):
                raise LabFailure("selection resolution dependency path is unsafe")
            patch = selection_lab(selection.name) / relative
            if (
                patch.is_symlink()
                or not patch.is_file()
                or sha256_file(patch) != dependency_entry.get("patch_sha256")
            ):
                raise LabFailure("selection resolution dependency patch is stale")
            destination_name = (
                f"dependency-{index:04d}-{dependency_entry['dependency']}.patch"
            )
            shutil.copy2(patch, patches_directory / destination_name)
            already_present.append(destination_name)
        (patches_directory / "series").write_text(
            "".join(f"{name}\n" for name in series),
            encoding="utf-8",
        )
        (patches_directory / "already-present").write_text(
            "".join(f"{name}\n" for name in already_present),
            encoding="utf-8",
        )
        manifest: dict[str, Any] = {
            "format": 1,
            "patches": patch_manifest,
            "patch_series": [
                {
                    "path": patch_relative(patch).as_posix(),
                    "sha256": sha256_file(patch),
                }
                for patch in patches
            ],
            "selection": {
                "case_slugs": list(selection.case_slugs),
                "digest": selection.digest,
                "kind": selection.kind,
                "name": selection.name,
                "required_gates": list(selection.required_gates),
                "resolution": resolution,
                "selector_digests": dict(selection.selector_digests),
                "selectors": list(selection.selectors),
            },
            "source": {
                "archive_sha256": snapshot.archive_sha256,
                "commit": snapshot.commit,
                "commit_marker": snapshot.commit_marker,
                "revision": snapshot.revision,
                "workflow_sha256": snapshot.workflow_sha256,
            },
        }
        if package_runs is not None:
            if set(package_runs) != {"server", "client"}:
                raise LabFailure("live acceptance requires both exact standalone builds")
            packages_directory = temporary / "packages"
            packages_directory.mkdir(mode=0o700)
            manifest["packages"] = {}
            for role in ("server", "client"):
                result = run([
                    sys.executable, str(STANDALONE_JOB), "live-input", package_runs[role],
                    "--role", role, "--source", snapshot.commit,
                    "--selection-sha256", selection.digest,
                    "--destination", str(packages_directory / role),
                ])
                manifest["packages"][role] = json.loads(result.stdout)
            if tuple(manifest["packages"][role]["distro"] for role in ("server", "client")) not in SYSTEM_PAIRS:
                raise LabFailure("one endpoint runs on Ubuntu 26.04 and the other one on Debian 13")
            if manifest["packages"]["server"]["architecture"] != manifest["packages"]["client"]["architecture"]:
                raise LabFailure("live endpoint packages have different architectures")
            if manifest["packages"]["server"]["version"] != manifest["packages"]["client"]["version"]:
                raise LabFailure("live endpoint packages have different versions")
        (temporary / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        ensure_patch_selection_current(selection)
        privatize_regular_tree(temporary)
        context_digest = tree_sha256(temporary)
        context_path = context_root / context_digest
        if context_path.is_symlink():
            raise LabFailure(f"cached build context is a symlink: {context_path}")
        if not context_path.exists():
            try:
                container_payload.rename_no_replace(temporary, context_path)
            except FileExistsError:
                pass
            except container_payload.PayloadError as error:
                raise LabFailure(str(error)) from error
        ensure_private_directory(context_path)
        if temporary.exists():
            if tree_sha256(context_path) != context_digest:
                raise LabFailure(f"cached build context is corrupt: {context_path}")
            cached_manifest = json.loads(
                (context_path / "manifest.json").read_text(encoding="utf-8")
            )
            if cached_manifest != manifest:
                raise LabFailure(
                    f"cached build context has wrong provenance: {context_path}"
                )
            shutil.rmtree(temporary)
        return BuildContext(
            digest=context_digest,
            manifest=manifest,
            patches=patches,
            path=context_path,
            resolution=resolution,
            selection=selection,
        )
    except BaseException:
        if temporary.exists():
            shutil.rmtree(temporary)
        raise


def snapshot_patch_selection(
    destination: Path,
    context: BuildContext,
) -> None:
    selection = context.selection
    ensure_patch_selection_current(selection)
    destination.mkdir()
    (destination / "selection.json").write_text(
        json.dumps(
            {
                "case_slugs": selection.case_slugs,
                "digest": selection.digest,
                "kind": selection.kind,
                "name": selection.name,
                "patches": [
                    patch_relative(path).as_posix() for path in selection.patches
                ],
                "required_gates": selection.required_gates,
                "resolution": context.resolution,
                "selector_digests": dict(selection.selector_digests),
                "selectors": selection.selectors,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    snapshots = destination / "validated-manifests"
    snapshots.mkdir()
    for index, selector in enumerate(selection.selectors, start=1):
        selector_snapshot = snapshots / f"{index:04d}-{selector.replace('/', '-')}"
        selection_output(
            selector,
            "snapshot",
            "--destination",
            str(selector_snapshot),
        )
        frozen_digest = selection_output_at(selector_snapshot, selector, "digest")
        expected_digest = dict(selection.selector_digests)[selector]
        if frozen_digest != expected_digest:
            raise LabFailure(f"frozen selection digest is inconsistent: {selector}")
        if selection.selectors == (selection.name,):
            frozen_kind = selection_output_at(selector_snapshot, selector, "kind")
            frozen_gates = tuple(
                selection_output_at(
                    selector_snapshot,
                    selector,
                    "required-gates",
                ).splitlines()
            )
            if (
                frozen_kind != selection.kind
                or frozen_gates != selection.required_gates
            ):
                raise LabFailure(
                    f"frozen selection admission is inconsistent: {selector}"
                )
    ensure_patch_selection_current(selection)


def snapshot_build_inputs(
    result_directory: Path,
    snapshot: SourceSnapshot,
    server_context: BuildContext,
    client_context: BuildContext,
    zed_directory: Path | None,
    *,
    keyboard_scenario: tuple[Path, dict[str, Any], str] | None = None,
    zed_binary_sha256: str | None = None,
) -> tuple[str, Path | None, str | None]:
    inputs = result_directory / "inputs"
    harness = inputs / "harness"
    harness.mkdir(parents=True)
    for source in HARNESS_INPUTS:
        relative = source.relative_to(MAINTENANCE_ROOT)
        destination = harness / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    shutil.copy2(snapshot.archive_path, inputs / "source.tar")
    contexts = inputs / "contexts"
    contexts.mkdir()
    context_archive_sha256: dict[str, str] = {}
    for role, context in (
        ("server", server_context),
        ("client", client_context),
    ):
        archive_path = contexts / f"{role}.tar"
        with archive_path.open("xb") as stream:
            container_payload.write_archive(
                stream,
                tuple(
                    container_payload.PayloadEntry(
                        path,
                        PurePosixPath(path.name),
                    )
                    for path in sorted(
                        context.path.iterdir(),
                        key=lambda item: os.fsencode(item.name),
                    )
                ),
            )
        (contexts / f"{role}.manifest.json").write_text(
            json.dumps(context.manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        context_archive_sha256[role] = sha256_file(archive_path)
        if tree_sha256(context.path) != context.digest:
            raise LabFailure(f"{role} build context changed while it was frozen")
    selections = inputs / "selections"
    selections.mkdir()
    snapshot_patch_selection(selections / "server", server_context)
    snapshot_patch_selection(selections / "client", client_context)
    keyboard_scenario_manifest: dict[str, Any] | None = None
    if keyboard_scenario is not None:
        scenario_path, scenario, scenario_sha256 = keyboard_scenario
        if sha256_file(scenario_path) != scenario_sha256:
            raise LabFailure("keyboard scenario changed while it was being frozen")
        scenario_destination = inputs / "keyboard-scenario.json"
        shutil.copy2(scenario_path, scenario_destination)
        if load_keyboard_scenario(scenario_destination) != scenario:
            raise LabFailure("frozen keyboard scenario content is inconsistent")
        keyboard_scenario_manifest = {
            "name": scenario["name"],
            "path": scenario_path.relative_to(MAINTENANCE_ROOT).as_posix(),
            "schema": scenario["schema"],
            "sha256": scenario_sha256,
        }
    zed_archive: Path | None = None
    zed_archive_sha256: str | None = None
    if zed_directory is not None:
        zed_archive = inputs / "zed.tar"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(zed_archive, flags, 0o600)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                descriptor = -1
                container_payload.write_archive(
                    stream,
                    (
                        container_payload.PayloadEntry(
                            zed_directory,
                            PurePosixPath("zed.app"),
                        ),
                    ),
                )
        finally:
            if descriptor >= 0:
                os.close(descriptor)
        zed_archive_sha256 = sha256_file(zed_archive)
    manifest = {
        "schema": 2,
        "client_context_archive_sha256": context_archive_sha256["client"],
        "client_context_sha256": client_context.digest,
        "client_selection": client_context.selection.name,
        "client_selection_resolution_sha256": client_context.resolution[
            "resolution_sha256"
        ],
        "client_selection_sha256": client_context.selection.digest,
        "harness": {
            path.relative_to(MAINTENANCE_ROOT).as_posix(): sha256_file(
                harness / path.relative_to(MAINTENANCE_ROOT)
            )
            for path in HARNESS_INPUTS
        },
        "harness_sha256": harness_snapshot_sha256(harness),
        "packages": server_context.manifest.get("packages"),
        "keyboard_scenario": keyboard_scenario_manifest,
        "server_context_archive_sha256": context_archive_sha256["server"],
        "server_context_sha256": server_context.digest,
        "server_selection": server_context.selection.name,
        "server_selection_sha256": server_context.selection.digest,
        "server_selection_resolution_sha256": server_context.resolution[
            "resolution_sha256"
        ],
        "source_archive_sha256": snapshot.archive_sha256,
        "source_commit": snapshot.commit,
        "source_commit_marker": snapshot.commit_marker,
        "source_revision": snapshot.revision,
        "source_workflow_sha256": snapshot.workflow_sha256,
        "zed_archive_sha256": zed_archive_sha256,
        "zed_binary_sha256": zed_binary_sha256,
    }
    manifest_path = inputs / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    privatize_regular_tree(inputs)
    checksum_lines: list[str] = []
    for path in sorted(inputs.rglob("*")):
        if path.is_file() and not path.is_symlink() and path.name != "SHA256SUMS":
            checksum_lines.append(
                f"{sha256_file(path)}  {path.relative_to(inputs).as_posix()}\n"
            )
    checksums = inputs / "SHA256SUMS"
    checksums.write_text("".join(checksum_lines), encoding="utf-8")
    checksums.chmod(0o600)
    return sha256_file(manifest_path), zed_archive, zed_archive_sha256


def freeze_owned_inputs(
    result_directory: Path,
    state_root: Path,
    *,
    application: str,
    selection_name: str | None,
    zed_directory: Path | None,
) -> dict[str, Any]:
    """Freeze every mutable named-run input before its owner is launched."""
    if selection_name is None:
        raise LabFailure("live acceptance requires one non-empty case or stack selection")
    package_runs = configured_package_runs()
    ensure_private_directory(result_directory)
    if tuple(result_directory.iterdir()):
        raise LabFailure(f"live input staging directory is not empty: {result_directory}")
    initial_harness_sha256 = harness_sha256()
    if application == "zed":
        if zed_directory is None:
            raise LabFailure("Zed input directory is required for the Zed profile")
        zed_binary = zed_directory / "libexec" / "zed-editor"
        if not zed_binary.is_file() or not os.access(zed_binary, os.X_OK):
            raise LabFailure(f"Zed executable is unavailable: {zed_binary}")
        zed_binary_sha256 = sha256_file(zed_binary)
    else:
        zed_binary = None
        zed_binary_sha256 = None

    freeze_root = result_directory / ".freeze"
    freeze_root.mkdir(mode=0o700)
    try:
        snapshot = create_source_snapshot(state_root, temporary_root=freeze_root)
        server_selection = resolve_patch_selection(selection_name, None)
        client_selection_for_application(
            application,
            server_selection,
        )
        keyboard_scenario = (
            selected_keyboard_scenario(server_selection)
            if application == "keyboard"
            else None
        )
        server_context = prepare_build_context(
            state_root,
            snapshot,
            server_selection,
            temporary_root=freeze_root,
            package_runs=package_runs,
        )
        client_context = server_context
        validate_endpoint_contexts(application, server_context, client_context)
        input_manifest_sha256, _zed_archive, _zed_archive_sha256 = (
            snapshot_build_inputs(
                result_directory,
                snapshot,
                server_context,
                client_context,
                zed_directory if application == "zed" else None,
                keyboard_scenario=keyboard_scenario,
                zed_binary_sha256=zed_binary_sha256,
            )
        )
        if zed_binary is not None and sha256_file(zed_binary) != zed_binary_sha256:
            raise LabFailure("Zed executable changed while its payload was frozen")
        if harness_sha256() != initial_harness_sha256:
            raise LabFailure("live harness changed while its inputs were being frozen")
    finally:
        if freeze_root.exists():
            shutil.rmtree(freeze_root)

    inputs = result_directory / "inputs"
    manifest = json.loads((inputs / "manifest.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise LabFailure("frozen live input manifest is not an object")
    if manifest.get("harness_sha256") != initial_harness_sha256:
        raise LabFailure("frozen live harness digest does not match its source")
    return {
        **manifest,
        "input_manifest_sha256": input_manifest_sha256,
        "input_tree_sha256": tree_sha256(inputs),
    }


def system_image(manifest: dict[str, Any], role: str) -> str:
    """The pinned base image of the system for which the executable of this role was built."""
    systems = tomllib.loads(STANDALONE_JOB.with_name("distros.toml").read_text(encoding="utf-8"))["distro"]
    return downloads.base_image(systems[manifest["packages"][role]["distro"]]["image"])


def system_build_arguments(manifest: dict[str, Any]) -> list[str]:
    return [value for role in ("server", "client")
            for value in ("--build-arg", f"{role.upper()}_SYSTEM={system_image(manifest, role)}")]


def configured_package_runs() -> dict[str, str]:
    runs = {
        role: os.environ.get(f"XPRA_FORK_STANDALONE_{role.upper()}_RUN", "")
        for role in ("server", "client")
    }
    if not all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name) for name in runs.values()):
        raise LabFailure("set STANDALONE_SERVER_RUN and STANDALONE_CLIENT_RUN to collected standalone builds")
    return runs


def _validated_input_checksums(inputs: Path) -> dict[str, str]:
    checksum_path = inputs / "SHA256SUMS"
    ensure_private_regular_file(checksum_path)
    expected: dict[str, str] = {}
    for line in checksum_path.read_text(encoding="utf-8").splitlines():
        digest, separator, relative_value = line.partition("  ")
        try:
            relative = container_payload.archive_path(relative_value)
        except container_payload.PayloadError as error:
            raise LabFailure("frozen live input checksum has an unsafe path") from error
        key = str(relative)
        if not separator or not re.fullmatch(r"[0-9a-f]{64}", digest) or key in expected:
            raise LabFailure("frozen live input checksum manifest is invalid")
        expected[key] = digest
    observed: dict[str, str] = {}
    for directory, directory_names, file_names in os.walk(inputs, followlinks=False):
        root = Path(directory)
        for name in directory_names:
            path = root / name
            if path.is_symlink() or not path.is_dir():
                raise LabFailure(f"frozen live inputs contain an unsafe directory: {path}")
        for name in file_names:
            path = root / name
            if path.is_symlink() or not path.is_file():
                raise LabFailure(f"frozen live inputs contain an unsafe file: {path}")
            if path != checksum_path:
                observed[path.relative_to(inputs).as_posix()] = sha256_file(path)
    if observed != expected:
        raise LabFailure("frozen live input checksums do not match their files")
    return observed


def _validate_frozen_selection(
    inputs: Path,
    role: str,
    selection: PatchSelection,
    resolution: dict[str, Any],
) -> None:
    """Replay admission metadata from the immutable selection snapshot."""
    root = inputs / "selections" / role
    ensure_private_directory(root)
    record_path = root / "selection.json"
    ensure_private_regular_file(record_path)
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise LabFailure(f"frozen {role} selection record is invalid JSON") from error
    required = {
        "case_slugs",
        "digest",
        "kind",
        "name",
        "patches",
        "required_gates",
        "resolution",
        "selector_digests",
        "selectors",
    }
    if not isinstance(record, dict) or set(record) != required:
        raise LabFailure(f"frozen {role} selection record fields are inconsistent")
    recorded_patches = record.get("patches")
    expected_record = {
        "case_slugs": list(selection.case_slugs),
        "digest": selection.digest,
        "kind": selection.kind,
        "name": selection.name,
        "required_gates": list(selection.required_gates),
        "resolution": resolution,
        "selector_digests": dict(selection.selector_digests),
        "selectors": list(selection.selectors),
    }
    if (
        any(record.get(key) != value for key, value in expected_record.items())
        or not isinstance(recorded_patches, list)
        or not all(isinstance(value, str) for value in recorded_patches)
    ):
        raise LabFailure(f"frozen {role} selection record is inconsistent")
    if selection.selectors == (selection.name,):
        if selection.kind not in {"case", "stack"}:
            raise LabFailure(f"frozen {role} named selection kind is inconsistent")
    elif (
        selection.kind != "legacy"
        or selection.required_gates
        or (not selection.selectors and (selection.case_slugs or recorded_patches))
    ):
        raise LabFailure(f"frozen {role} legacy selection admission is inconsistent")

    snapshots = root / "validated-manifests"
    ensure_private_directory(snapshots)
    expected_directories = {
        f"{index:04d}-{selector.replace('/', '-')}"
        for index, selector in enumerate(selection.selectors, start=1)
    }
    if {path.name for path in snapshots.iterdir()} != expected_directories:
        raise LabFailure(f"frozen {role} selection snapshots are inconsistent")
    frozen_patches: list[str] = []
    frozen_cases: list[str] = []
    for index, selector in enumerate(selection.selectors, start=1):
        snapshot = snapshots / f"{index:04d}-{selector.replace('/', '-')}"
        ensure_private_directory(snapshot)
        expected_digest = dict(selection.selector_digests)[selector]
        if selection_output_at(snapshot, selector, "digest") != expected_digest:
            raise LabFailure(f"frozen {role} selection digest is inconsistent")
        frozen_patches.extend(
            selection_output_at(snapshot, selector, "patches").splitlines()
        )
        frozen_cases.extend(selection_output_at(snapshot, selector, "cases").splitlines())
        if selection.selectors == (selection.name,):
            if selection_output_at(snapshot, selector, "kind") != selection.kind:
                raise LabFailure(f"frozen {role} selection kind is inconsistent")
            gates = tuple(
                selection_output_at(snapshot, selector, "required-gates").splitlines()
            )
            if gates != selection.required_gates:
                raise LabFailure(
                    f"frozen {role} selection required gates are inconsistent"
                )
    if frozen_patches != recorded_patches or frozen_cases != list(selection.case_slugs):
        raise LabFailure(f"frozen {role} selection contents are inconsistent")


def _bound_context(inputs: Path, role: str, manifest: dict[str, Any]) -> BuildContext:
    context_manifest_path = inputs / "contexts" / f"{role}.manifest.json"
    ensure_private_regular_file(context_manifest_path)
    try:
        context_manifest = json.loads(context_manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise LabFailure(f"frozen {role} context manifest is invalid JSON") from error
    if not isinstance(context_manifest, dict):
        raise LabFailure(f"frozen {role} context manifest is not an object")
    packages = context_manifest.get("packages")
    if not isinstance(packages, dict) or set(packages) != {"server", "client"} or packages != manifest.get("packages"):
        raise LabFailure("frozen live context does not bind both accepted executables")
    if tuple(isinstance(packages[role], dict) and packages[role].get("distro") for role in ("server", "client")) not in SYSTEM_PAIRS:
        raise LabFailure("frozen runtime provenance has the wrong systems")
    for endpoint in ("server", "client"):
        record = packages[endpoint]
        if (not isinstance(record, dict) or record.get("schema") != 2
                or record.get("source_commit") != manifest.get("source_commit")
                or record.get("selection_sha256") != manifest.get(f"{endpoint}_selection_sha256")
                or not re.fullmatch(r"[0-9a-f]{64}", str(record.get("archive_sha256", "")))):
            raise LabFailure("frozen runtime provenance is inconsistent")
    selection_value = context_manifest.get("selection")
    if not isinstance(selection_value, dict):
        raise LabFailure(f"frozen {role} selection provenance is missing")
    case_slugs = selection_value.get("case_slugs")
    selectors = selection_value.get("selectors")
    selector_digests = selection_value.get("selector_digests")
    resolution = selection_value.get("resolution")
    selection_name = selection_value.get("name")
    selection_digest = selection_value.get("digest")
    selection_kind = selection_value.get("kind")
    required_gates = selection_value.get("required_gates")
    if (
        not isinstance(case_slugs, list)
        or not all(isinstance(value, str) for value in case_slugs)
        or not isinstance(selectors, list)
        or not all(isinstance(value, str) for value in selectors)
        or not isinstance(selector_digests, dict)
        or set(selector_digests) != set(selectors)
        or not all(
            isinstance(key, str)
            and isinstance(value, str)
            and re.fullmatch(r"[0-9a-f]{64}", value)
            for key, value in selector_digests.items()
        )
        or not isinstance(resolution, dict)
        or not isinstance(selection_name, str)
        or not isinstance(selection_digest, str)
        or not re.fullmatch(r"[0-9a-f]{64}", selection_digest)
        or selection_kind not in {"case", "stack", "legacy"}
        or not isinstance(required_gates, list)
        or not all(isinstance(value, str) for value in required_gates)
        or len(required_gates) != len(set(required_gates))
    ):
        raise LabFailure(f"frozen {role} selection provenance is invalid")
    context_digest = manifest.get(f"{role}_context_sha256")
    context_archive_sha256 = manifest.get(f"{role}_context_archive_sha256")
    if (
        not isinstance(context_digest, str)
        or not re.fullmatch(r"[0-9a-f]{64}", context_digest)
        or not isinstance(context_archive_sha256, str)
        or not re.fullmatch(r"[0-9a-f]{64}", context_archive_sha256)
        or manifest.get(f"{role}_selection") != selection_name
        or manifest.get(f"{role}_selection_sha256") != selection_digest
        or manifest.get(f"{role}_selection_resolution_sha256")
        != resolution.get("resolution_sha256")
    ):
        raise LabFailure(f"frozen {role} context provenance is inconsistent")
    archive = inputs / "contexts" / f"{role}.tar"
    ensure_private_regular_file(archive)
    if sha256_file(archive) != context_archive_sha256:
        raise LabFailure(f"frozen {role} context archive changed")
    with tempfile.TemporaryDirectory(
        prefix=f".{role}-context-validation-",
        dir=inputs.parent,
    ) as temporary_name:
        extracted = Path(temporary_name) / "context"
        try:
            with archive.open("rb") as stream:
                container_payload.extract_archive(stream, extracted)
        except container_payload.PayloadError as error:
            raise LabFailure(f"frozen {role} context archive is invalid") from error
        if tree_sha256(extracted) != context_digest:
            raise LabFailure(
                f"frozen {role} context archive does not match its context digest"
            )
    selection = PatchSelection(
        case_slugs=tuple(case_slugs),
        digest=selection_digest,
        kind=selection_kind,
        name=selection_name,
        patches=(),
        required_gates=tuple(required_gates),
        selector_digests=tuple((key, selector_digests[key]) for key in selectors),
        selectors=tuple(selectors),
    )
    _validate_frozen_selection(inputs, role, selection, resolution)
    return BuildContext(
        digest=context_digest,
        manifest=context_manifest,
        patches=(),
        path=archive,
        resolution=resolution,
        selection=selection,
        archive_sha256=context_archive_sha256,
    )


def load_bound_inputs(
    inputs: Path,
    *,
    expected_manifest_sha256: str,
    expected_tree_sha256: str,
) -> BoundInputs:
    """Load and fully validate the immutable input tree bound by live-start."""
    ensure_private_directory(inputs)
    if tree_sha256(inputs) != expected_tree_sha256:
        raise LabFailure("frozen live input tree does not match its owner record")
    _validated_input_checksums(inputs)
    manifest_path = inputs / "manifest.json"
    ensure_private_regular_file(manifest_path)
    if sha256_file(manifest_path) != expected_manifest_sha256:
        raise LabFailure("frozen live input manifest does not match its owner record")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise LabFailure("frozen live input manifest is invalid JSON") from error
    if not isinstance(manifest, dict) or manifest.get("schema") != 2:
        raise LabFailure("frozen live input manifest has an unsupported schema")
    source_archive = inputs / "source.tar"
    ensure_private_regular_file(source_archive)
    source_commit = manifest.get("source_commit")
    source_archive_sha256 = manifest.get("source_archive_sha256")
    source_workflow_sha256 = manifest.get("source_workflow_sha256")
    source_commit_marker = manifest.get("source_commit_marker")
    source_revision = manifest.get("source_revision")
    if (
        not isinstance(source_commit, str)
        or not re.fullmatch(r"[0-9a-f]{40}", source_commit)
        or not isinstance(source_archive_sha256, str)
        or not re.fullmatch(r"[0-9a-f]{64}", source_archive_sha256)
        or sha256_file(source_archive) != source_archive_sha256
        or not isinstance(source_workflow_sha256, str)
        or not re.fullmatch(r"[0-9a-f]{64}", source_workflow_sha256)
        or not isinstance(source_commit_marker, str)
        or not isinstance(source_revision, int)
    ):
        raise LabFailure("frozen live source provenance is invalid")
    if manifest.get("harness_sha256") != harness_sha256():
        raise LabFailure("executing live harness does not match the frozen input manifest")
    zed_archive_sha256 = manifest.get("zed_archive_sha256")
    zed_binary_sha256 = manifest.get("zed_binary_sha256")
    zed_archive = inputs / "zed.tar"
    if zed_archive_sha256 is None:
        if zed_archive.exists() or zed_archive.is_symlink() or zed_binary_sha256 is not None:
            raise LabFailure("unexpected Zed data in frozen live inputs")
        zed_archive_path: Path | None = None
    else:
        if (
            not isinstance(zed_archive_sha256, str)
            or not re.fullmatch(r"[0-9a-f]{64}", zed_archive_sha256)
            or not isinstance(zed_binary_sha256, str)
            or not re.fullmatch(r"[0-9a-f]{64}", zed_binary_sha256)
        ):
            raise LabFailure("frozen Zed provenance is invalid")
        ensure_private_regular_file(zed_archive)
        if sha256_file(zed_archive) != zed_archive_sha256:
            raise LabFailure("frozen Zed archive changed")
        zed_archive_path = zed_archive
    keyboard_descriptor = manifest.get("keyboard_scenario")
    keyboard_path = inputs / "keyboard-scenario.json"
    if keyboard_descriptor is None:
        if keyboard_path.exists() or keyboard_path.is_symlink():
            raise LabFailure("unexpected keyboard scenario in frozen live inputs")
        keyboard_scenario = None
        keyboard_scenario_path = None
        keyboard_scenario_sha256 = None
    else:
        if (
            not isinstance(keyboard_descriptor, dict)
            or set(keyboard_descriptor) != {"name", "path", "schema", "sha256"}
            or keyboard_descriptor.get("schema") != 2
            or not isinstance(keyboard_descriptor.get("name"), str)
            or not isinstance(keyboard_descriptor.get("path"), str)
            or not isinstance(keyboard_descriptor.get("sha256"), str)
            or re.fullmatch(r"[0-9a-f]{64}", keyboard_descriptor["sha256"])
            is None
        ):
            raise LabFailure("frozen keyboard scenario provenance is invalid")
        relative = PurePosixPath(keyboard_descriptor["path"])
        if (
            relative.is_absolute()
            or relative.as_posix() != keyboard_descriptor["path"]
            or len(relative.parts) != 4
            or relative.parts[0] != "cases"
            or relative.parts[2:] != ("tests", KEYBOARD_SCENARIO_BASENAME)
        ):
            raise LabFailure("frozen keyboard scenario source path is unsafe")
        ensure_private_regular_file(keyboard_path)
        keyboard_scenario_sha256 = keyboard_descriptor["sha256"]
        if sha256_file(keyboard_path) != keyboard_scenario_sha256:
            raise LabFailure("frozen keyboard scenario changed")
        keyboard_scenario = load_keyboard_scenario(keyboard_path)
        if (
            keyboard_scenario.get("schema") != keyboard_descriptor["schema"]
            or keyboard_scenario.get("name") != keyboard_descriptor["name"]
        ):
            raise LabFailure("frozen keyboard scenario identity is inconsistent")
        keyboard_scenario_path = keyboard_path
    return BoundInputs(
        client_context=_bound_context(inputs, "client", manifest),
        input_manifest_sha256=expected_manifest_sha256,
        input_tree_sha256=expected_tree_sha256,
        server_context=_bound_context(inputs, "server", manifest),
        snapshot=SourceSnapshot(
            archive_path=source_archive,
            archive_sha256=source_archive_sha256,
            commit=source_commit,
            commit_marker=source_commit_marker,
            revision=source_revision,
            workflow_sha256=source_workflow_sha256,
        ),
        keyboard_scenario=keyboard_scenario,
        keyboard_scenario_path=keyboard_scenario_path,
        keyboard_scenario_sha256=keyboard_scenario_sha256,
        zed_archive=zed_archive_path,
        zed_archive_sha256=zed_archive_sha256,
        zed_binary_sha256=zed_binary_sha256,
    )


def write_command_output(
    container: str,
    command: list[str],
    destination: Path,
    *,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    result = podman_exec(container, command, check=False)
    destination.write_text(result.stdout + result.stderr, encoding="utf-8")
    if check and result.returncode:
        raise LabFailure(
            f"diagnostic command failed in {container}: {format_command(command)}"
        )
    return result


def find_window(container: str, patterns: tuple[str, ...]) -> tuple[str, str] | None:
    script = r"""
set -u
export DISPLAY="$1"
for wid in $(xdotool search --onlyvisible --name '.*' 2>/dev/null || true); do
    name=$(xdotool getwindowname "$wid" 2>/dev/null || true)
    printf '%s\t%s\n' "$wid" "$name"
done
"""
    result = podman_exec(
        container,
        ["bash", "-c", script, "find-window", CLIENT_DISPLAY],
        check=False,
        announce=False,
    )
    lowered = tuple(pattern.casefold() for pattern in patterns)
    for line in result.stdout.splitlines():
        window_id, separator, title = line.partition("\t")
        if separator and any(pattern in title.casefold() for pattern in lowered):
            return window_id, title
    return None


def window_geometry(container: str, window_id: str) -> dict[str, int]:
    result = podman_exec(
        container,
        [
            "env",
            f"DISPLAY={CLIENT_DISPLAY}",
            "xdotool",
            "getwindowgeometry",
            "--shell",
            window_id,
        ],
    )
    values: dict[str, int] = {}
    for line in result.stdout.splitlines():
        key, separator, value = line.partition("=")
        if separator and key in {"X", "Y", "WIDTH", "HEIGHT", "SCREEN"}:
            values[key.lower()] = int(value)
    if not {"x", "y", "width", "height"}.issubset(values):
        raise LabFailure(f"incomplete X11 window geometry: {result.stdout!r}")
    return values


SWAY_CLICK = """set -e
DISPLAY="$1" xdotool windowactivate --sync "$2"
for action in "set $4.5 $5.5" "press button1" "release button1"; do
    XDG_RUNTIME_DIR=/tmp/client-runtime swaymsg -s "$3" seat seat0 cursor $action
done
"""


def click_window(client: str, window_id: str, geometry: dict[str, int], x: int, y: int, sway_socket: str | None) -> None:
    """Click at this place of the window, like a real mouse: through the compositor, when the client has one.

    An XTEST click does not get out of Xwayland 24.1.10 under Sway 1.11
    (Ubuntu 26.04), also without Xpra. The place is the middle of the pixel: the
    Sway of Debian 13 reports the pixel above for its upper edge.
    """
    if sway_socket:
        podman_exec(client, ["sh", "-c", SWAY_CLICK, "click", CLIENT_DISPLAY, window_id, sway_socket,
                             str(geometry["x"] + x), str(geometry["y"] + y)])
    else:
        podman_exec(client, ["env", f"DISPLAY={CLIENT_DISPLAY}", "xdotool", "windowactivate", "--sync", window_id,
                             "mousemove", "--sync", "--window", window_id, str(x), str(y), "click", "1"])


CAPTURE_ON_SCREEN = """set -eu
xwd -silent -id "$1" -out "$2.xwd"
eval "$(xdotool getwindowgeometry --shell "$1")"
exec grim -g "$X,$Y ${WIDTH}x$HEIGHT" "$2.screen.png"
"""


def capture_xwd(
    container: str,
    directory: Path,
    destination: str,
    *,
    window_id: str | None = None,
    screen: bool = False,
    announce: bool = True,
) -> None:
    selector = ["-id", window_id] if window_id else ["-root"]
    if screen:
        if window_id is None:
            raise ValueError("a window ID is required for a focused screen capture")
        selector.insert(0, "-screen")
    if window_id and not screen and container in SWAY_DISPLAYS:
        # Xwayland shows the OpenGL buffers of a window which has the depth of its parent without a copy, and then X11
        # can still hold an older picture. Only the screen has what the user sees, so `convert_xwd` takes its colours.
        stem = destination.removesuffix(".xwd")
        podman_exec(container, ["env", f"DISPLAY={CLIENT_DISPLAY}", "XDG_RUNTIME_DIR=/tmp/client-runtime",
                                f"WAYLAND_DISPLAY={SWAY_DISPLAYS[container]}",
                                "sh", "-c", CAPTURE_ON_SCREEN, "capture", window_id, f"/artifacts/{stem}"], announce=announce)
        pull_container_artifacts(container, directory, (destination, f"{stem}.screen.png"))
        return
    podman_exec(
        container,
        [
            "env",
            f"DISPLAY={CLIENT_DISPLAY}",
            "xwd",
            "-silent",
            *selector,
            "-out",
            f"/artifacts/{destination}",
        ],
        announce=announce,
    )
    pull_container_artifacts(container, directory, (destination,))


def capture_grim(
    container: str,
    directory: Path,
    stem: str,
    wayland_display: str,
) -> dict[str, Any]:
    podman_exec(
        container,
        [
            "env",
            "XDG_RUNTIME_DIR=/tmp/client-runtime",
            f"WAYLAND_DISPLAY={wayland_display}",
            "grim",
            f"/artifacts/{stem}.rgba.png",
        ],
    )
    pull_container_artifacts(container, directory, (f"{stem}.rgba.png",))
    rgba_path = directory / f"{stem}.rgba.png"
    with Image.open(rgba_path) as source:
        rgba = source.convert("RGBA")
    rgba.save(rgba_path, format="PNG")
    rgba.convert("RGB").save(directory / f"{stem}.rgb.png", format="PNG")
    save_alpha_visualization(rgba, directory / f"{stem}.alpha.png")
    return {
        "image": analyze_image(rgba),
        "xwd": {"capture": "grim", "wayland_display": wayland_display},
    }


def analyze_image(image: Image.Image) -> dict[str, Any]:
    rgba = image.convert("RGBA")
    rgb = rgba.convert("RGB")
    sample = rgb.copy()
    sample.thumbnail((320, 240))
    colors = sample.getcolors(maxcolors=sample.width * sample.height) or []
    dominant_count, dominant = max(colors, default=(0, (0, 0, 0)))
    stat = ImageStat.Stat(sample)
    alpha = rgba.getchannel("A")
    center = alpha.crop(
        (
            rgba.width // 10,
            rgba.height // 10,
            rgba.width - rgba.width // 10,
            rgba.height - rgba.height // 10,
        )
    )
    alpha_sample = center.resize((min(320, center.width), min(240, center.height)))
    alpha_values = list(alpha_sample.get_flattened_data())
    alpha_histogram = alpha.histogram()
    alpha_pixels = sum(alpha_histogram)
    alpha_minimum, alpha_maximum = alpha.getextrema()
    rgb_bytes = rgb.tobytes()
    return {
        "alpha_maximum": alpha_maximum,
        "alpha_minimum": alpha_minimum,
        "alpha_nonopaque_ratio": (
            sum(alpha_histogram[:255]) / alpha_pixels if alpha_pixels else 0.0
        ),
        "central_opaque_ratio": (
            sum(value == 255 for value in alpha_values) / len(alpha_values)
            if alpha_values
            else 0.0
        ),
        "dominant_rgb": list(dominant),
        "dominant_rgb_ratio": dominant_count / (sample.width * sample.height),
        "height": rgba.height,
        "quantized_rgb_colors": len(colors),
        "rgb_sha256": hashlib.sha256(rgb_bytes).hexdigest(),
        "rgb_channel_stddev": [round(value, 3) for value in stat.stddev],
        "width": rgba.width,
    }


def image_alpha_content_checks(
    image: Any,
    *,
    prefix: str,
) -> dict[str, bool]:
    """Require measured nonopaque and fully opaque pixels in one image."""
    alpha_minimum = image.get("alpha_minimum") if isinstance(image, dict) else None
    alpha_maximum = image.get("alpha_maximum") if isinstance(image, dict) else None
    nonopaque_ratio = (
        image.get("alpha_nonopaque_ratio") if isinstance(image, dict) else None
    )
    return {
        f"{prefix}_has_transparent_pixels": bool(
            isinstance(alpha_minimum, int)
            and not isinstance(alpha_minimum, bool)
            and alpha_minimum < 255
            and isinstance(nonopaque_ratio, (int, float))
            and not isinstance(nonopaque_ratio, bool)
            and 0 < nonopaque_ratio <= 1
        ),
        f"{prefix}_has_opaque_pixels": bool(
            isinstance(alpha_maximum, int)
            and not isinstance(alpha_maximum, bool)
            and alpha_maximum == 255
        ),
    }


def convert_xwd(directory: Path, stem: str) -> dict[str, Any]:
    image, xwd = decode_xwd(directory / f"{stem}.xwd")
    on_screen = directory / f"{stem}.screen.png"
    if on_screen.is_file():
        alpha = image.getchannel("A")
        with Image.open(on_screen) as source:
            image = source.convert("RGB")
        xwd.update({
            "unique_rgb_colors": len(image.getcolors(image.width * image.height) or ()),
            "rgb_sha256": hashlib.sha256(image.tobytes()).hexdigest(),
        })
        image.putalpha(alpha)
        xwd["rgba_sha256"] = hashlib.sha256(image.tobytes()).hexdigest()
    image.save(directory / f"{stem}.rgba.png", format="PNG")
    image.convert("RGB").save(directory / f"{stem}.rgb.png", format="PNG")
    save_alpha_visualization(image, directory / f"{stem}.alpha.png")
    return {"image": analyze_image(image), "xwd": xwd}


def analyze_png(path: Path) -> dict[str, Any]:
    with Image.open(path) as image:
        image.load()
        return analyze_image(image)


def compare_rgb_images(reference_path: Path, observed_path: Path) -> dict[str, Any]:
    with Image.open(reference_path) as reference_source:
        reference = reference_source.convert("RGB")
    with Image.open(observed_path) as observed_source:
        observed = observed_source.convert("RGB")
    return compare_rgb_image_values(reference, observed)


def compare_rgb_image_values(
    reference: Image.Image,
    observed: Image.Image,
) -> dict[str, Any]:
    """Compare two loaded images without creating another evidence file."""
    reference = reference.convert("RGB")
    observed = observed.convert("RGB")
    if reference.size != observed.size:
        return {
            "exact": False,
            "mean_absolute_error": None,
            "red_blue_swapped_mean_absolute_error": None,
            "same_size": False,
        }
    normal = ImageStat.Stat(ImageChops.difference(reference, observed)).mean
    red, green, blue = observed.split()
    swapped = Image.merge("RGB", (blue, green, red))
    swapped_error = ImageStat.Stat(ImageChops.difference(reference, swapped)).mean
    return {
        "exact": reference.tobytes() == observed.tobytes(),
        "mean_absolute_error": round(sum(normal) / 3, 6),
        "red_blue_swapped_mean_absolute_error": round(sum(swapped_error) / 3, 6),
        "same_size": True,
    }


# The direct window capture and the composited screen capture are taken one
# after the other. For a continuously animating application they show two
# frames of the same stream, so each is bound to its own server frame, in
# capture order and within this interval.
MOVING_CONTENT_CAPTURE_INTERVAL_MS = 2000


def _screenshot_time_ms(relative: str) -> int | None:
    """The millisecond bucket a server screenshot was saved in."""
    parts = Path(relative).parts
    if len(parts) >= 2 and parts[-2].isdigit():
        return int(parts[-2])
    return None


def pixel_pipeline_evidence(
    directory: Path,
    screenshots: list[str],
    direct_path: Path,
    focused_path: Path,
    maximum_error: float,
    *,
    moving_content: bool = False,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    comparisons: list[dict[str, Any]] = []
    for relative in screenshots:
        source_path = directory / relative
        direct = compare_rgb_images(source_path, direct_path)
        focused = compare_rgb_images(source_path, focused_path)
        comparisons.append(
            {
                "direct": direct,
                "focused_screen": focused,
                "source": relative,
            }
        )
    comparable = [
        comparison
        for comparison in comparisons
        if comparison["direct"]["same_size"]
        and comparison["focused_screen"]["same_size"]
    ]

    def within_limit(comparison: dict[str, Any]) -> bool:
        # The rounded mean is a diagnostic: a one-channel, one-pixel error in
        # a large image can round to 0.0 without the images being byte-equal.
        if maximum_error == 0:
            return comparison["exact"]
        return comparison["mean_absolute_error"] <= maximum_error

    matching = [
        comparison
        for comparison in comparable
        if within_limit(comparison["direct"])
        and within_limit(comparison["focused_screen"])
    ]
    selected = min(
        comparable,
        key=lambda comparison: (
            comparison["direct"]["mean_absolute_error"]
            + comparison["focused_screen"]["mean_absolute_error"]
        ),
        default=None,
    )
    ordered_frames = None
    if moving_content and not matching:
        timed = [
            (_screenshot_time_ms(comparison["source"]), comparison)
            for comparison in comparable
        ]
        direct_frames = [
            (time_ms, comparison) for time_ms, comparison in timed
            if time_ms is not None
            and within_limit(comparison["direct"])
        ]
        focused_frames = [
            (time_ms, comparison) for time_ms, comparison in timed
            if time_ms is not None
            and within_limit(comparison["focused_screen"])
        ]
        pairs = [
            (focused_time - direct_time, direct, focused)
            for direct_time, direct in direct_frames
            for focused_time, focused in focused_frames
            if 0 <= focused_time - direct_time <= MOVING_CONTENT_CAPTURE_INTERVAL_MS
        ]
        if pairs:
            gap, direct, focused = min(
                pairs,
                key=lambda pair: (
                    pair[0],
                    pair[1]["direct"]["mean_absolute_error"]
                    + pair[2]["focused_screen"]["mean_absolute_error"],
                ),
            )
            ordered_frames = {
                "direct": direct["source"],
                "focused_screen": focused["source"],
                "interval_ms": gap,
            }
    direct_focused = compare_rgb_images(direct_path, focused_path)
    red_blue_order_verified = bool(
        selected
        and selected["direct"]["red_blue_swapped_mean_absolute_error"]
        > selected["direct"]["mean_absolute_error"] + 0.1
    )
    evidence = {
        "comparisons": comparisons,
        "direct_focused": direct_focused,
        "maximum_mean_absolute_error": maximum_error,
        "matching_server_frame": bool(matching or ordered_frames),
        "capture_ordered_server_frames": ordered_frames,
        "red_blue_order_verified": red_blue_order_verified,
    }
    source_image = (
        analyze_png(directory / selected["source"]) if selected is not None else None
    )
    return evidence, source_image


def lz4_pixels(data: bytes) -> bytes:
    """Unpack the size and the LZ4 block which Xpra sends: https://github.com/lz4/lz4/blob/dev/doc/lz4_Block_format.md"""
    size, position, output = int.from_bytes(data[:4], "little"), 4, bytearray()

    def length(value: int) -> int:
        nonlocal position
        if value == 15:
            while (more := data[position]) == 255:
                value += more
                position += 1
            value += more
            position += 1
        return value

    try:
        while True:
            token = data[position]
            position += 1
            literals = length(token >> 4)
            output += data[position:position + literals]
            position += literals
            if position >= len(data):
                break
            offset = int.from_bytes(data[position:position + 2], "little")
            position += 2
            count = length(token & 15) + 4
            if not 0 < offset <= len(output) or len(output) + count > size:
                raise LabFailure("a saved RGB update is not a valid LZ4 block")
            # a match may overlap what it produces, then it repeats:
            match = output[-offset:][:count]
            output += (match * (count // len(match) + 1))[:count]
    except IndexError as error:
        raise LabFailure("a saved RGB update is truncated") from error
    if position != len(data) or len(output) != size:
        raise LabFailure("a saved RGB update has the wrong size")
    return bytes(output)


def sent_rgb_frames(directory: Path, updates: dict[str, Any]) -> Iterator[tuple[Path, Image.Image]]:
    """Paint the saved RGB updates of one window in order: every frame its client can show."""
    canvas: Image.Image | None = None
    ordered = sorted(
        updates["updates"],
        key=lambda update: tuple(
            int(part) for part in PurePosixPath(update["relative_info"]).with_suffix("").parts[-2:]
        ),
    )
    for update in ordered:
        options = update["options"]
        rgb_format = options.get("rgb_format")
        size = tuple(options.get("window-size", ()))
        if (
            update["encoding"] not in {"rgb24", "rgb32"}
            or update.get("compressed") not in {None, "lz4"}
            or (update.get("compressed") == "lz4") != ("lz4" in options)
            or rgb_format not in {"RGB", "BGR", "RGBX", "BGRX", "RGBA", "BGRA"}
            or len(size) != 2
        ):
            raise LabFailure(f"cannot render the RGB update {update['relative_info']}")
        info_path = directory / update["relative_info"]
        if canvas is None or canvas.size != size:
            canvas = Image.new("RGB", size)
        pixels = (info_path.parent / update["file"]).read_bytes()
        if "lz4" in options:
            pixels = lz4_pixels(pixels)
        area = Image.frombytes(
            "RGBA" if rgb_format.endswith("A") else "RGB",
            (update["w"], update["h"]),
            pixels,
            "raw", rgb_format, update["stride"],
        )
        canvas.paste(area.convert("RGB"), (update["x"], update["y"]))
        if options.get("flush", 0) == 0:
            yield info_path.parent, canvas


def sent_rgb_frame_evidence(
    directory: Path,
    updates: dict[str, Any],
    direct_path: Path,
    focused_path: Path,
) -> dict[str, str] | None:
    """Bind the client captures to a frame it was sent, when no server screenshot shows it.

    The server saves its screenshots from an idle callback, after the packets, so
    those of an animated window can skip a frame. The client pixels must then be
    exactly a frame which was sent, and the server's own pixels must be exactly
    those sent for that frame or a later one: an area which the server
    failed to update would still differ.
    """
    captures = []
    for path in (direct_path, focused_path):
        with Image.open(path) as capture:
            captures.append(capture.convert("RGB"))
    client_frame = None
    for source, frame in sent_rgb_frames(directory, updates):
        if client_frame is None:
            if any(frame.size != capture.size or frame.tobytes() != capture.tobytes() for capture in captures):
                continue
            client_frame = str(source.relative_to(directory))
        screenshot = source / "screenshot.png"
        if screenshot.is_file():
            with Image.open(screenshot) as saved:
                if saved.size == frame.size and saved.convert("RGB").tobytes() == frame.tobytes():
                    return {"client": client_frame, "server": str(screenshot.relative_to(directory))}
    return None


def pixel_pipeline_source_screenshots(
    application: str,
    screenshots: list[str],
) -> list[str]:
    """Exclude asynchronous captures from the gates which compare client pixels with the fixture's own."""
    if application in {"subsurface", "programs"}:
        return []
    return screenshots


def pixel_error_limit(application: str, encoding: str) -> float:
    """Return the exact per-profile client/server image tolerance."""
    if encoding == "h264":
        return 15.0
    # RGB is lossless: any difference is stale or misplaced content.
    return 0.0


def crop_composited_window(
    directory: Path,
    root_stem: str,
    geometry: dict[str, int],
    background_rgb: tuple[int, int, int],
) -> dict[str, Any]:
    root = Image.open(directory / f"{root_stem}.rgba.png").convert("RGBA")
    x = max(0, geometry["x"])
    y = max(0, geometry["y"])
    right = min(root.width, geometry["x"] + geometry["width"])
    bottom = min(root.height, geometry["y"] + geometry["height"])
    if right <= x or bottom <= y:
        raise LabFailure(f"window lies outside the captured root: {geometry}")
    crop = root.crop((x, y, right, bottom))
    crop.save(directory / "window-composited.png", format="PNG")
    evidence = analyze_image(crop)
    sample = crop.convert("RGB")
    sample.thumbnail((320, 240))
    pixels = list(sample.get_flattened_data())
    evidence["background_match_ratio"] = sum(
        max(abs(pixel[index] - background_rgb[index]) for index in range(3)) <= 3
        for pixel in pixels
    ) / len(pixels)
    evidence["reference_background_rgb"] = list(background_rgb)
    return evidence


def add_background_comparison(
    evidence: dict[str, Any],
    image_path: Path,
    background_rgb: tuple[int, int, int],
) -> None:
    with Image.open(image_path) as source:
        sample = source.convert("RGB")
    sample.thumbnail((320, 240))
    pixels = list(sample.get_flattened_data())
    evidence["image"]["background_match_ratio"] = sum(
        max(abs(pixel[index] - background_rgb[index]) for index in range(3)) <= 3
        for pixel in pixels
    ) / len(pixels)
    evidence["image"]["reference_background_rgb"] = list(background_rgb)


def crop_client_source_viewport(
    directory: Path,
    input_stem: str,
    output_stem: str,
    source_size: tuple[int, int],
) -> dict[str, Any]:
    """Crop the exact north-west Xpra source viewport from a larger backing."""
    source_width, source_height = source_size
    with Image.open(directory / f"{input_stem}.rgba.png") as source:
        backing = source.convert("RGBA")
    if (
        source_width <= 0
        or source_height <= 0
        or source_width > backing.width
        or source_height > backing.height
    ):
        raise LabFailure(
            f"source viewport {source_size!r} does not fit backing {backing.size!r}"
        )
    crop = backing.crop((0, 0, source_width, source_height))
    crop.save(directory / f"{output_stem}.rgba.png", format="PNG")
    crop.convert("RGB").save(directory / f"{output_stem}.rgb.png", format="PNG")
    save_alpha_visualization(crop, directory / f"{output_stem}.alpha.png")
    return {
        "image": analyze_image(crop),
        "viewport": {
            "backing_size": [backing.width, backing.height],
            "origin": [0, 0],
            "source_size": [source_width, source_height],
        },
    }


def client_source_viewport_logged(
    directory: Path,
    source_size: tuple[int, int],
    backing_size: tuple[int, int],
) -> bool:
    """Require the GL log to bind the source crop to the controlled backing."""
    source_width, source_height = source_size
    backing_width, backing_height = backing_size
    if source_width > backing_width or source_height > backing_height:
        return False
    expected = (
        f"viewport: (0, {backing_height - source_height}, "
        f"{source_width}, {source_height}) for backing size="
        f"({backing_width}, {backing_height})"
    )
    path = directory / "client.stdout"
    return path.is_file() and expected in path.read_text(
        encoding="utf-8",
        errors="replace",
    )


def read_os_release(container: str) -> dict[str, str]:
    result = podman_exec(
        container,
        ["cat", "/etc/os-release"],
        announce=False,
    )
    values: dict[str, str] = {}
    for line in result.stdout.splitlines():
        key, separator, value = line.partition("=")
        if separator:
            values[key] = value.strip().strip('"')
    return values


def compositor_probe(container: str, display: str = CLIENT_DISPLAY) -> dict[str, Any] | None:
    probe = (
        "import json\n"
        "import gi\n"
        "gi.require_version('Gdk', '3.0')\n"
        "from gi.repository import Gdk\n"
        "screen = Gdk.Screen.get_default()\n"
        "visual = screen.get_rgba_visual() if screen else None\n"
        "print(json.dumps({'composited': bool(screen and screen.is_composited()), "
        "'rgba_visual': bool(visual), 'rgba_depth': visual.get_depth() if visual else None}))\n"
    )
    result = podman_exec(
        container,
        ["env", f"DISPLAY={display}", "python3", "-c", probe],
        check=False,
        announce=False,
    )
    if result.returncode:
        return None
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return None


def render_node_argument(value: str) -> Path | None:
    return None if value == NO_RENDER_NODE else Path(value)


def render_node_name(render_node: Path | None) -> str:
    return NO_RENDER_NODE if render_node is None else str(render_node)


def render_node_options(render_node: Path | None) -> list[str]:
    """What gives one container the GPU."""
    if render_node is None:
        return []
    return ["--device", f"{render_node}:{render_node}", "--group-add", "keep-groups"]


def require_render_node(render_node: Path | None, encoding: str, policy: str = "strict") -> None:
    if render_node is None:
        if encoding == "h264":
            raise LabFailure("the H.264 profiles encode and decode on the GPU, they need a render node")
        if gpu_client(encoding, policy):
            raise LabFailure(f"the client of the {policy} profiles paints on the GPU, they need a render node")
        return
    if not render_node.is_char_device():
        raise LabFailure(f"render node is unavailable: {render_node}")
    if not os.access(render_node, os.R_OK | os.W_OK):
        raise LabFailure(f"render node is not readable and writable: {render_node}")


def client_gpu_checks(log_evidence: dict[str, Any], render_node: Path | str) -> dict[str, bool]:
    """GPU use reported by the hardened Xpra client process itself.

    Since upstream #4962 the Linux client disables ptrace (PR_SET_DUMPABLE=0),
    so a peer can no longer read its fd table or mappings.  Its own libva
    device selection and live OpenGL context identify the render node and the
    AMD driver instead.
    """
    devices = log_evidence.get("client_libva_devices") or []
    vendors = log_evidence.get("client_libva_vendors") or []
    renderer = str(log_evidence.get("opengl_renderer") or "")
    return {
        "client_render_node_selected": devices == [str(render_node)],
        # The GL context names the AMD device; the libva vendor names the
        # Mesa Gallium radeonsi driver loaded into the same process.
        "client_gpu_driver_active": "AMD" in renderer and bool(vendors)
        and all("radeonsi" in vendor for vendor in vendors),
    }


def process_gpu_evidence(container: str, pid: int) -> dict[str, Any]:
    script = r"""
set -u
pid="$1"
printf '%s\n' '[argv]'
tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true
printf '\n%s\n' '[render-nodes]'
for descriptor in "/proc/$pid/fd/"*; do
    target=$(readlink "$descriptor" 2>/dev/null || true)
    case "$target" in
        /dev/dri/*) printf '%s\n' "$target" ;;
    esac
done
printf '%s\n' '[gpu-mappings]'
grep -E 'libvulkan_radeon|libvulkan_lvp|libEGL_mesa|libGLX_mesa|radeonsi_dri|swrast_dri|libgallium|libva\.so' "/proc/$pid/maps" 2>/dev/null || true
"""
    result = podman_exec(
        container,
        ["bash", "-c", script, "gpu-evidence", str(pid)],
        check=False,
        announce=False,
    )
    section = ""
    argv = ""
    render_nodes: list[str] = []
    mappings: list[str] = []
    for line in result.stdout.splitlines():
        if line == "[argv]":
            section = "argv"
        elif line == "[render-nodes]":
            section = "nodes"
        elif line == "[gpu-mappings]":
            section = "maps"
        elif section == "argv" and line:
            argv = line
        elif section == "nodes" and line:
            render_nodes.append(line)
        elif section == "maps" and line:
            mappings.append(line)
    return {
        "argv": argv,
        "gpu_mappings": mappings,
        "pid": pid,
        "render_nodes": sorted(set(render_nodes)),
    }


def process_gpu_evidence_matches_identity(
    evidence: Any,
    identity: Any,
) -> bool:
    """Bind procfs GPU evidence to the exact process cmdline identity."""
    return bool(
        isinstance(evidence, dict)
        and valid_process_identity(identity)
        and evidence.get("pid") == identity["pid"]
        and evidence.get("argv") == " ".join(identity["argv"]) + " "
    )


def keyboard_process_connection_identity(
    container: str,
    pid: int,
    *,
    server_side: bool,
) -> dict[str, Any]:
    """Bind one Xpra process and its isolated namespace TCP identity.

    The server deliberately disables ptrace via ``PR_SET_DUMPABLE=0``, so an
    unprivileged peer cannot inspect its fd table.  The matching client/server
    tuples are cross-bound by :func:`keyboard_live_checks` instead.
    """
    probe = r"""
import hashlib
import json
import pathlib
import sys

pid = int(sys.argv[1])
port = int(sys.argv[2])
server_side = sys.argv[3] == 'server'

root = pathlib.Path('/proc') / str(pid)
stat_value = (root / 'stat').read_text(encoding='ascii')
end = stat_value.rfind(')')
if end < 0:
    raise SystemExit(70)
fields = stat_value[end + 2:].split()
if len(fields) < 20:
    raise SystemExit(70)
cmdline = (root / 'cmdline').read_bytes()
# a process title is filled up with NUL bytes:
cmdline = cmdline and cmdline.rstrip(b'\0') + b'\0'
if not cmdline or len(cmdline) > 1024 * 1024:
    raise SystemExit(70)
process = {
    'cmdline_sha256': hashlib.sha256(cmdline).hexdigest(),
    'pid': pid,
    'start_ticks': fields[19],
}
port_connections = []
for family, path in (('tcp4', pathlib.Path('/proc/net/tcp')), ('tcp6', pathlib.Path('/proc/net/tcp6'))):
    for line in path.read_text(encoding='ascii').splitlines()[1:]:
        values = line.split()
        if len(values) < 10 or values[3] != '01':
            continue
        local_address, local_port = values[1].split(':')
        remote_address, remote_port = values[2].split(':')
        local_port_value = int(local_port, 16)
        remote_port_value = int(remote_port, 16)
        if (server_side and local_port_value != port) or (not server_side and remote_port_value != port):
            continue
        connection = {
            'family': family,
            'inode': int(values[9]),
            'local_address': local_address,
            'local_port': local_port_value,
            'remote_address': remote_address,
            'remote_port': remote_port_value,
            'state': 'established',
        }
        port_connections.append(connection)
if len(port_connections) != 1:
    print(json.dumps({
        'port_connections': port_connections[:64],
    }, sort_keys=True), file=sys.stderr)
    raise SystemExit(71)
print(json.dumps({
    'connection': port_connections[0],
    'process': process,
}, sort_keys=True))
"""
    result = podman_exec(
        container,
        [
            "python3",
            "-c",
            probe,
            str(pid),
            str(SERVER_PORT),
            "server" if server_side else "client",
        ],
        check=False,
        announce=False,
    )
    if result.returncode:
        diagnostic = result.stderr.strip()[-4096:]
        suffix = f": {diagnostic}" if diagnostic else ""
        raise LabFailure(
            f"could not bind the {'server' if server_side else 'client'} Xpra TCP identity"
            f"{suffix}"
        )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise LabFailure("Xpra TCP identity probe returned invalid JSON") from error
    process = payload.get("process") if isinstance(payload, dict) else None
    if (
        not isinstance(payload, dict)
        or set(payload) != {"connection", "process"}
        or not isinstance(process, dict)
        or set(process) != {"cmdline_sha256", "pid", "start_ticks"}
        or process.get("pid") != pid
        or re.fullmatch(r"[0-9a-f]{64}", str(process.get("cmdline_sha256", "")))
        is None
        or re.fullmatch(r"[1-9][0-9]*", str(process.get("start_ticks", "")))
        is None
        or not isinstance(payload.get("connection"), dict)
    ):
        raise LabFailure("Xpra TCP identity probe returned invalid evidence")
    return payload


def keyboard_identity_snapshot(
    server: str,
    server_pid: int,
    client: str,
    client_pid: int,
) -> dict[str, Any]:
    return {
        "client": keyboard_process_connection_identity(
            client,
            client_pid,
            server_side=False,
        ),
        "server": keyboard_process_connection_identity(
            server,
            server_pid,
            server_side=True,
        ),
    }


def server_xpra_window_inventory(info_path: Path) -> dict[int, str]:
    """Return the exact server window-title inventory from ``xpra info``."""
    inventory: dict[int, str] = {}
    for line in info_path.read_text(encoding="utf-8", errors="replace").splitlines():
        key, separator, value = line.partition("=")
        match = re.fullmatch(r"windows\.([1-9][0-9]*)\.title", key)
        if separator and match:
            window_id = int(match.group(1))
            if window_id in inventory:
                raise LabFailure(f"xpra info repeats window title for ID {window_id}")
            inventory[window_id] = value
    return inventory


def server_xpra_window_id(info_path: Path, title_patterns: tuple[str, ...]) -> int:
    """Resolve one server window ID from its title in ``xpra info``."""
    expected = {pattern.casefold() for pattern in title_patterns}
    matches = [
        window_id
        for window_id, title in server_xpra_window_inventory(info_path).items()
        if any(pattern in title.casefold() for pattern in expected)
    ]
    if len(matches) != 1:
        raise LabFailure(
            f"xpra info identified {len(matches)} windows for titles "
            f"{sorted(title_patterns)!r}"
        )
    return matches[0]


def process_exit_status(directory: Path, name: str) -> int:
    path = directory / f"{name}.exit"
    try:
        value = path.read_text(encoding="ascii").strip()
        status = int(value)
    except (OSError, ValueError) as error:
        raise LabFailure(f"invalid {name} process exit status") from error
    if status < 0 or status > 255:
        raise LabFailure(f"invalid {name} process exit status: {status}")
    return status


def wait_for_process_exit(
    container: str,
    pid: int,
    directory: Path,
    name: str,
    *,
    timeout: float = 15,
) -> int:
    wait_for(
        f"{name} process exit",
        lambda: (
            not container_process_exists(container, pid)
            and container_artifact_exists(container, f"{name}.exit")
        ),
        timeout=timeout,
    )
    pull_container_artifacts(container, directory, (f"{name}.exit",))
    return process_exit_status(directory, name)


def capture_peer_descendants(container: str, directory: Path, role: str, pid: int) -> dict:
    observed = container_process_identity(container, pid)
    if observed is None:
        raise LabFailure(f"{role} exited before descendant capture")
    result = podman_exec(container, ["python3", PEER_PROCESSES_HELPER, "capture",
                                     str(pid), observed["start_ticks"]])
    snapshot = json.loads(result.stdout)
    peer_processes.validate_snapshot(snapshot)
    if snapshot["root"]["pid"] != pid or snapshot["root"]["start_ticks"] != observed["start_ticks"]:
        raise LabFailure(f"{role} descendant capture changed its root identity")
    replace_private_json(directory / f"{role}.processes-before.json", snapshot)
    return snapshot


def wait_for_peer_reaping(container: str, directory: Path, role: str, snapshot: dict, *, reap_direct: bool = True) -> dict:
    """Require peer-owned waits; only a deliberately aborted peer cannot reap.

    With ``reap_direct`` false every descendant must still have exited, but a
    child orphaned by its parent's abort may remain an init-owned zombie.
    """
    observation = {}

    def all_reaped() -> bool:
        nonlocal observation
        result = podman_exec(container, ["python3", PEER_PROCESSES_HELPER, "remaining",
                                         json.dumps(snapshot, sort_keys=True)], announce=False)
        remaining = json.loads(result.stdout)
        if not isinstance(remaining, list) or len(remaining) > 128:
            raise LabFailure(f"invalid {role} reaping observation")
        observation = {"remaining": remaining}
        replace_private_json(directory / f"{role}.processes-after.json", observation)
        if not reap_direct:
            return all(value["state"].upper() in {"Z", "X"} for value in remaining)
        return not peer_processes.blocking_remaining(snapshot, remaining)

    wait_for(f"{role} direct children reaped and descendants exited", all_reaped, timeout=15)
    return {"before": snapshot, "after": observation}


def capture_desktop_processes(client: str, directory: Path, *, hardware: bool) -> dict:
    snapshots = {}
    for role in (("sway",) if hardware else ("picom", "openbox", "xvfb")):
        path = wait_for_container_artifact(client, directory, f"{role}.pid", f"{role} PID publication")
        snapshots[role] = capture_peer_descendants(client, directory, role, int(path.read_text()))
    return snapshots


def stop_desktop_writers(client: str, directory: Path, snapshots: dict) -> dict:
    """Stop fixture writers before streaming logs; keep peer waits separate."""
    proof = {}
    for role, before in snapshots.items():
        peer_processes.validate_snapshot(before)
        observed = {}

        def observe() -> list[dict]:
            nonlocal observed
            result = podman_exec(client, ["python3", PEER_PROCESSES_HELPER, "remaining", json.dumps(before)], announce=False)
            values = json.loads(result.stdout)
            # Validate birth/ancestry even for a fixture's exited orphan. A
            # helper's writer exit is not the product's stricter child wait.
            peer_processes.blocking_remaining(before, values)
            observed = {"remaining": values}
            replace_private_json(directory / f"{role}.processes-after.json", observed)
            return values

        root = before["root"]
        current = next((value for value in observe() if value["pid"] == root["pid"]), None)
        if current and current["state"].upper() not in {"Z", "X"}:
            podman_exec(client, ["python3", PEER_PROCESSES_HELPER, "stop", str(root["pid"]), root["start_ticks"], "TERM"])
        wait_for(f"{role} fixture log writers exited", lambda: all(value["state"].upper() in {"Z", "X"} for value in observe()),
                 timeout=15)
        proof[role] = {"before": before, "after": observed}
    return proof


def launch_ssh_fixture(container: str, directory: Path, role: str, command: list[str]) -> int:
    script = (
        "umask 077; " + format_command(command)
        + f" >/artifacts/{role}.stdout 2>/artifacts/{role}.stderr & "
        + f"child=$!; printf '%s\\n' \"$child\" >/artifacts/{role}.pid; "
        + 'status=0; wait "$child" || status=$?; '
        + f"printf '%s\\n' \"$status\" >/artifacts/{role}.exit; exit \"$status\""
    )
    podman_exec(container, ["bash", "-lc", script], detach=True)
    path = wait_for_container_artifact(container, directory, f"{role}.pid", f"{role} PID publication")
    return int(path.read_text().strip())


def start_ssh_transport(server: str, client: str, directory: Path) -> dict:
    """Own an external mux; Xpra channels cannot fall back to fresh SSH."""
    client_key = json.loads(podman_exec(client, ["python3", SSH_FIXTURE_HELPER, "client-init"]).stdout)["public_key"]
    server_key = json.loads(podman_exec(server, ["python3", SSH_FIXTURE_HELPER, "server-init", client_key]).stdout)["public_key"]
    podman_exec(client, ["python3", SSH_FIXTURE_HELPER, "trust-server", server_key])
    daemon_pid = launch_ssh_fixture(server, directory, "server.sshd", ssh_fixture.daemon_command())

    def listener_ready() -> bool:
        if not container_process_exists(server, daemon_pid):
            pull_container_artifacts(server, directory, ("server.sshd.stderr",))
            raise LabFailure("fixture SSH daemon exited: " + (directory / "server.sshd.stderr").read_text()[-4096:])
        listeners = podman_exec(server, ["ss", "--listening", "--tcp", "--numeric"], announce=False)
        return f":{ssh_fixture.PORT} " in listeners.stdout

    wait_for("fixture SSH listener", listener_ready)
    master_pid = launch_ssh_fixture(client, directory, "client.ssh-master", ssh_fixture.master_command())
    check = None

    def mux_ready() -> bool:
        nonlocal check
        if not container_process_exists(client, master_pid):
            pull_container_artifacts(client, directory, ("client.ssh-master.stderr",))
            raise LabFailure("fixture SSH master exited: " + (directory / "client.ssh-master.stderr").read_text()[-4096:])
        check = podman_exec(client, [*ssh_fixture.ssh_command(), "-O", "check", ssh_fixture.HOST],
                            check=False, announce=False)
        return check.returncode == 0 and f"Master running (pid={master_pid})" in check.stderr

    wait_for("owned SSH mux readiness", mux_ready)
    return {
        "schema": 1, **ssh_endpoint_options(),
        "client_configuration": ssh_fixture.client_configuration(),
        "daemon_pid": daemon_pid, "master_pid": master_pid,
        "master_before": capture_peer_descendants(client, directory, "client.ssh-master", master_pid),
        "daemon_before": capture_peer_descendants(server, directory, "server.sshd", daemon_pid),
        "mux_check": {"returncode": check.returncode, "stdout": check.stdout, "stderr": check.stderr},
    }


def ssh_endpoint_options() -> dict:
    # Socket discovery uses the frozen server namespace, not host credentials.
    socket_options = [value for value in static_cli_options("server", "base")
                      if value.startswith(("--socket-dir=", "--socket-dirs="))]
    display = command_cli_options("server", "info")[0]
    return {
        "endpoint": f"ssh://lab@{ssh_fixture.HOST}:{ssh_fixture.PORT}/{display}",
        # sshd has no ~/bin in $PATH
        "options": ["--ssh=" + format_command(ssh_fixture.ssh_command()), "--exit-ssh=yes",
                    "--remote-xpra=~/bin/xpra", *socket_options],
    }


def stop_ssh_fixture(container: str, snapshot: dict, signame: str) -> None:
    root = snapshot["root"]
    podman_exec(container, ["python3", PEER_PROCESSES_HELPER, "stop", str(root["pid"]), root["start_ticks"], signame])


def group_server_diagnostic(server: str, directory: Path, phase: str) -> None:
    """Bounded failure evidence, also when full transfer must be skipped."""
    diagnostic = podman_exec(server, ["python3", SHUTDOWN_FIXTURE_HELPER, "diagnose"], announce=False)
    replace_private_json(directory / f"server.shutdown-diagnostic-{phase}.json", json.loads(diagnostic.stdout))


def end_group_lease_after_failure(server: str, client: str, directory: Path, lease_pid: int,
                                  lease_snapshot: dict | None) -> dict:
    """End the lease which owns the private group and keep its own output."""
    result: dict[str, Any] = {}
    try:
        group_server_diagnostic(server, directory, "before-cleanup")
    except BaseException as error:  # noqa: BLE001 - preserve the original failure
        result["diagnostic_error"] = str(error)
    if not lease_pid:
        return result
    try:
        if container_process_exists(client, lease_pid):
            if lease_snapshot is None:
                raise LabFailure("lease identity was not captured; it cannot be stopped safely")
            stop_ssh_fixture(client, lease_snapshot, "TERM")
        result["lease_exit_status"] = wait_for_process_exit(client, lease_pid, directory, "client.shutdown-lease",
                                                            timeout=20)
        # The lease writer has exited: its output is now immutable.
        pull_container_artifacts(client, directory, ("client.shutdown-lease.stdout", "client.shutdown-lease.stderr"))
    except BaseException as error:  # noqa: BLE001
        result["lease_error"] = str(error)
    return result


def group_server_quiescence(server: str) -> dict:
    result = podman_exec(server, ["python3", SHUTDOWN_FIXTURE_HELPER, "quiescent"], announce=False)
    value = json.loads(result.stdout)
    if not isinstance(value, dict) or type(value.get("quiescent")) is not bool:
        raise LabFailure("invalid private-group quiescence observation")
    return value


def quiesce_group_server_after_failure(server: str, directory: Path) -> dict:
    """Wait for the lease-owned supervisor to tear its group down.

    Lease and SSH cleanup end its channel. Only if it does not finish is the
    exact supervisor identity stopped; afterwards only init and exited zombies
    may remain before any full artifact transfer is attempted.
    """
    evidence: dict[str, Any] = {}
    try:
        deadline = time.monotonic() + 30
        observed = group_server_quiescence(server)
        while not observed["quiescent"] and time.monotonic() < deadline:
            time.sleep(0.5)
            observed = group_server_quiescence(server)
        if not observed["quiescent"] and container_artifact_exists(server, "server.shutdown-owner.json"):
            pull_container_artifacts(server, directory, ("server.shutdown-owner.json",))
            owner = json.loads((directory / "server.shutdown-owner.json").read_text())["supervisor"]
            if container_process_running(server, owner["pid"]):
                podman_exec(server, ["python3", PEER_PROCESSES_HELPER, "stop", str(owner["pid"]),
                                     owner["start_ticks"], "TERM"], check=False)
                evidence["supervisor_stopped"] = True
            deadline = time.monotonic() + 30
            while not observed["quiescent"] and time.monotonic() < deadline:
                time.sleep(0.5)
                observed = group_server_quiescence(server)
        evidence.update(observed)
        group_server_diagnostic(server, directory, "after-cleanup")
    except BaseException as error:  # noqa: BLE001 - fail closed: no full transfer
        evidence.update({"quiescent": False, "error": str(error)})
    return evidence


def finish_ssh_transport(server: str, client: str, directory: Path, transport: dict, lifecycle: str) -> dict:
    if lifecycle != "transport-loss":
        command = ssh_fixture.exit_command()
        stopped = podman_exec(client, command, check=False)
        transport["mux_exit"] = {"command": command, "returncode": stopped.returncode,
                                 "stdout": stopped.stdout, "stderr": stopped.stderr}
        for suffix, content in (("stdout", stopped.stdout), ("stderr", stopped.stderr),
                                ("exit", f"{stopped.returncode}\n")):
            (directory / f"client.ssh-master-stop.{suffix}").write_text(content, encoding="utf-8")
        if stopped.returncode:
            raise LabFailure(f"owned SSH mux exit controller failed: {stopped.returncode}")
    transport["master_exit_status"] = wait_for_process_exit(
        client, transport["master_pid"], directory, "client.ssh-master",
    )
    transport["master_processes"] = wait_for_peer_reaping(
        client, directory, "client.ssh-master", transport.pop("master_before"),
    )
    stop_ssh_fixture(server, transport["daemon_before"], "TERM")
    transport["daemon_exit_status"] = wait_for_process_exit(
        server, transport["daemon_pid"], directory, "server.sshd",
    )
    transport["daemon_processes"] = wait_for_peer_reaping(
        server, directory, "server.sshd", transport.pop("daemon_before"),
    )
    replace_private_json(directory / "ssh-transport.json", transport)
    return transport


def _packet_sequence_range_valid(
    packets: list[dict[str, Any]],
    *,
    first: int | None = None,
    last: int | None = None,
) -> bool:
    if not packets or any(not isinstance(packet, dict) for packet in packets):
        return False
    sequences = [_exact_int(packet.get("sequence"), positive=True) for packet in packets]
    if any(sequence is None for sequence in sequences):
        return False
    first = sequences[0] if first is None else first
    last = sequences[-1] if last is None else last
    if (
        _exact_int(first, positive=True) is None
        or _exact_int(last, positive=True) is None
        or first > last
    ):
        return False
    return len(sequences) == last - first + 1 and sequences == list(range(first, last + 1))


def _packet_sequence_updates_valid(updates: dict[str, Any]) -> bool:
    packets = updates.get("updates")
    window_id = _exact_int(updates.get("window_id"), positive=True)
    if not isinstance(packets, list) or window_id is None:
        return False
    return _packet_sequence_range_valid(packets)


def _packet_sequence_subset(
    updates: dict[str, Any], packets: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        **updates, "count": len(packets),
        "encodings": sorted({str(packet.get("encoding")) for packet in packets}),
        "updates": packets,
    }


def parse_saved_updates(directory: Path, xpra_wid: int) -> dict[str, Any]:
    updates: list[dict[str, Any]] = []
    window_directory = directory / "screen-updates" / str(xpra_wid)
    for info_path in sorted(window_directory.glob("*/[0-9]*.info")):
        info = json.loads(info_path.read_text(encoding="utf-8"))
        if not isinstance(info, dict):
            raise LabFailure(f"saved update metadata is not an object: {info_path}")
        payload_name = info.get("file")
        if (
            not isinstance(payload_name, str)
            or payload_name in {"", ".", ".."}
            or PurePosixPath(payload_name).name != payload_name
        ):
            raise LabFailure(f"saved update payload name is unsafe: {info_path}")
        payload = info_path.parent / payload_name
        info["payload_bytes"] = payload.stat().st_size if payload.is_file() else -1
        info["payload_sha256"] = sha256_file(payload) if payload.is_file() else ""
        info["relative_info"] = str(info_path.relative_to(directory))
        updates.append(info)
    updates.sort(key=lambda update: int(update.get("sequence", -1)))
    encodings = sorted({str(update.get("encoding")) for update in updates})
    formats = sorted(
        {
            str(update.get("options", {}).get("rgb_format"))
            for update in updates
            if update.get("options", {}).get("rgb_format")
        }
    )
    screenshots = sorted(window_directory.glob("*/screenshot.png"))
    return {
        "count": len(updates),
        "encodings": encodings,
        "rgb_formats": formats,
        "screenshots": [str(path.relative_to(directory)) for path in screenshots],
        "updates": updates,
        "window_id": xpra_wid,
    }


def synchronize_saved_updates(
    container: str,
    directory: Path,
    xpra_wid: int,
) -> dict[str, Any]:
    """Pull only completed immutable packet metadata and payloads for one window."""
    prefix = f"screen-updates/{xpra_wid}/"
    listed_info = tuple(
        relative
        for relative in container_artifact_files(
            container,
            "screen-updates",
            "*.info",
        )
        if relative.startswith(prefix)
    )
    window_info = f"{prefix}window.info"
    if window_info not in listed_info:
        raise LabFailure(f"saved window metadata is unavailable: {window_info}")
    remote_info = tuple(
        relative
        for relative in listed_info
        if re.fullmatch(
            rf"screen-updates/{xpra_wid}/(?:0|[1-9][0-9]*)/"
            r"(?:0|[1-9][0-9]*)\.info",
            relative,
        )
    )
    missing_info = tuple(
        relative
        for relative in (window_info, *remote_info)
        if not (directory / relative).is_file()
    )
    if missing_info:
        pull_container_artifacts(container, directory, missing_info)
    payloads: list[str] = []
    for relative in remote_info:
        info_path = directory / relative
        try:
            info = json.loads(info_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise LabFailure(f"invalid saved update metadata: {relative}") from error
        if not isinstance(info, dict):
            raise LabFailure(f"saved update metadata is not an object: {relative}")
        payload_name = info.get("file")
        if (
            not isinstance(payload_name, str)
            or payload_name in {"", ".", ".."}
            or PurePosixPath(payload_name).name != payload_name
        ):
            raise LabFailure(f"saved update payload name is unsafe: {relative}")
        payload = (PurePosixPath(relative).parent / payload_name).as_posix()
        if not (directory / payload).is_file():
            payloads.append(payload)
    if payloads:
        pull_container_artifacts(
            container,
            directory,
            tuple(sorted(set(payloads))),
        )
    updates = parse_saved_updates(directory, xpra_wid)
    updates["initial_pixel_format"] = saved_window_initial_pixel_format(
        directory,
        xpra_wid,
    )
    return updates


def saved_window_initial_pixel_format(directory: Path, xpra_wid: int) -> str:
    """Read the source pixel format saved with one window's first update."""
    info_path = directory / "screen-updates" / str(xpra_wid) / "window.info"
    try:
        info = json.loads(info_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise LabFailure(f"invalid saved window metadata: {info_path}") from error
    if not isinstance(info, dict):
        raise LabFailure(f"saved window metadata is not an object: {info_path}")
    pixel_format = info.get("pixel-format")
    if not isinstance(pixel_format, str) or not pixel_format:
        raise LabFailure(f"saved window metadata has no pixel format: {info_path}")
    return pixel_format


def only_positive_h264_packets(updates: dict[str, Any] | None) -> bool:
    """Return whether one exact window produced only non-empty H.264 updates."""
    if not isinstance(updates, dict):
        return False
    packets = updates.get("updates")
    count = _exact_int(updates.get("count"), positive=True)
    encodings = updates.get("encodings")
    return bool(
        isinstance(packets, list)
        and count == len(packets)
        and isinstance(encodings, list)
        and all(isinstance(encoding, str) for encoding in encodings)
        and set(encodings) == {"h264"}
        and all(
            isinstance(packet, dict)
            and packet.get("encoding") == "h264"
            and _exact_int(packet.get("payload_bytes"), positive=True) is not None
            for packet in packets
        )
    )


def only_positive_alpha_capable_packets(updates: dict[str, Any] | None) -> bool:
    """Validate one alpha window's exact non-empty WebP/RGB32 packet set."""
    if not isinstance(updates, dict):
        return False
    packets = updates.get("updates")
    count = _exact_int(updates.get("count"), positive=True)
    encodings = updates.get("encodings")
    if (
        not isinstance(packets, list)
        or count != len(packets)
        or not isinstance(encodings, list)
        or not all(isinstance(encoding, str) for encoding in encodings)
        or len(encodings) != len(set(encodings))
        or not all(isinstance(packet, dict) for packet in packets)
        or not all(isinstance(packet.get("encoding"), str) for packet in packets)
        or updates.get("initial_pixel_format") not in {"BGRA", "RGBA"}
    ):
        return False
    actual_encodings = {packet.get("encoding") for packet in packets}
    if (
        set(encodings) != actual_encodings
        or not actual_encodings
        or not actual_encodings <= {"webp", "rgb32"}
    ):
        return False
    window_id = _exact_int(updates.get("window_id"), positive=True)
    sequences = [
        _exact_int(packet.get("sequence"), positive=True) for packet in packets
    ]
    if window_id is None or any(sequence is None for sequence in sequences):
        return False
    if not _packet_sequence_updates_valid(updates):
        return False
    return _alpha_safe_warmup_groups_valid(
        packets, window_id,
    )


def _exact_int(value: Any, *, positive: bool = False) -> int | None:
    if not isinstance(value, int) or isinstance(value, bool):
        return None
    if positive and value <= 0:
        return None
    return value


def _bounded_utf8_string(
    value: Any,
    maximum_bytes: int,
    *,
    nonempty: bool = False,
) -> bool:
    if not isinstance(value, str) or (nonempty and not value):
        return False
    try:
        return len(value.encode("utf-8")) <= maximum_bytes
    except UnicodeEncodeError:
        return False


def _packet_window_size(update: dict[str, Any]) -> tuple[int, int] | None:
    options = update.get("options")
    if not isinstance(options, dict):
        return None
    size = options.get("window-size")
    if not isinstance(size, (tuple, list)) or len(size) != 2:
        return None
    width = _exact_int(size[0], positive=True)
    height = _exact_int(size[1], positive=True)
    if width is None or height is None:
        return None
    return width, height


def _packet_geometry(
    update: dict[str, Any],
) -> tuple[int, int, int, int] | None:
    x = _exact_int(update.get("x"))
    y = _exact_int(update.get("y"))
    width = _exact_int(update.get("w"), positive=True)
    height = _exact_int(update.get("h"), positive=True)
    if x is None or y is None or width is None or height is None or x < 0 or y < 0:
        return None
    return x, y, width, height


def _lossless_rgb_edge_kind(update: dict[str, Any]) -> str | None:
    if update.get("encoding") not in {"rgb24", "rgb32"}:
        return None
    if _exact_int(update.get("payload_bytes"), positive=True) is None:
        return None
    geometry = _packet_geometry(update)
    window_size = _packet_window_size(update)
    options = update.get("options")
    if geometry is None or window_size is None or not isinstance(options, dict):
        return None
    if options.get("rgb_format") not in {
        "BGR",
        "BGRX",
        "RGB",
        "RGBX",
        "XBGR",
        "XRGB",
    }:
        return None
    if _exact_int(options.get("flush"), positive=True) is None:
        return None
    x, y, width, height = geometry
    window_width, window_height = window_size
    if (x, y, width, height) == (0, window_height - 1, window_width, 1):
        return "bottom"
    if (x, y, width, height) == (window_width - 1, 0, 1, window_height):
        return "right"
    return None


def _h264_main_size(update: dict[str, Any]) -> tuple[int, int] | None:
    if update.get("encoding") != "h264":
        return None
    if _exact_int(update.get("payload_bytes"), positive=True) is None:
        return None
    geometry = _packet_geometry(update)
    window_size = _packet_window_size(update)
    if geometry is None or window_size is None:
        return None
    x, y, width, height = geometry
    window_width, window_height = window_size
    if (
        x
        or y
        or window_width - width not in {0, 1}
        or window_height - height
        not in {
            0,
            1,
        }
    ):
        return None
    return width, height


def _saved_update_group_location(
    update: dict[str, Any],
    window_id: int,
) -> tuple[str, int] | None:
    relative_info = update.get("relative_info")
    if not isinstance(relative_info, str) or not relative_info:
        return None
    path = PurePosixPath(relative_info)
    if path.is_absolute() or path.as_posix() != relative_info or len(path.parts) != 4:
        return None
    root, relative_window_id, group, filename = path.parts
    index_match = re.fullmatch(r"(0|[1-9][0-9]*)\.info", filename)
    if (
        root != "screen-updates"
        or relative_window_id != str(window_id)
        or re.fullmatch(r"(0|[1-9][0-9]*)", group) is None
        or index_match is None
    ):
        return None
    return group, int(index_match.group(1))


def _saved_packet_bucket_locations(
    packets: list[dict[str, Any]], window_id: int,
) -> list[tuple[str, int]] | None:
    """Validate storage indexes in wire order, not damage-time bucket order."""
    seen_groups: set[str] = set()
    previous_group = ""
    expected_index = 0
    locations = []
    for packet in packets:
        location = _saved_update_group_location(packet, window_id)
        sequence = _exact_int(packet.get("sequence"), positive=True)
        if location is None or sequence is None:
            return None
        group, index = location
        if group != previous_group:
            if group in seen_groups:
                return None
            # Video may publish after newer non-video damage. The directory
            # records the original damage time, not publication order.
            seen_groups.add(group)
            previous_group = group
            expected_index = 0
        if index != expected_index:
            return None
        expected_index += 1
        locations.append(location)
    return locations


def _edges_of_cancelled_video(group: list[dict[str, Any]]) -> bool:
    """
    The edges of a video frame which the server has cancelled after it has sent them, when the whole window is refreshed.
    They announce one more packet with their `flush`, so they never are a complete group.
    """
    return bool(group) and all(_lossless_rgb_edge_kind(packet) is not None for packet in group)


def _ordered_saved_damage_groups(
    packets: list[dict[str, Any]],
    window_id: int,
) -> list[list[dict[str, Any]]] | None:
    locations = _saved_packet_bucket_locations(packets, window_id)
    if locations is None:
        return None

    ordered_groups: list[list[dict[str, Any]]] = []
    offset = 0
    while offset < len(packets):
        first = packets[offset]
        first_options = first.get("options")
        first_flush = (
            _exact_int(first_options.get("flush"))
            if isinstance(first_options, dict)
            else None
        )
        if first_flush is None or first_flush < 0:
            return None
        group_length = first_flush + 1
        group_packets = packets[offset : offset + group_length]
        if len(group_packets) != group_length:
            return None
        directory = locations[offset][0]
        own = [packet for packet, location in zip(group_packets, locations[offset:offset + group_length])
               if location[0] == directory]
        if own != group_packets:
            if own != group_packets[:len(own)] or not _edges_of_cancelled_video(own):
                return None
            group_packets, group_length = own, len(own)
        if not _packet_sequence_range_valid(group_packets):
            return None
        flushes: list[int] = []
        for packet in group_packets:
            options = packet.get("options")
            flush = _exact_int(options.get("flush")) if isinstance(options, dict) else None
            if flush is None or flush < 0:
                return None
            flushes.append(flush)
        if flushes != list(range(first_flush, first_flush - len(group_packets), -1)):
            return None
        ordered_groups.append(group_packets)
        offset += group_length
    return ordered_groups


def _alpha_safe_warmup_groups_valid(
    packets: list[dict[str, Any]],
    window_id: int,
) -> bool:
    groups = _ordered_saved_damage_groups(packets, window_id)
    if groups is None:
        return False
    for group in groups:
        for packet in group:
            if not _alpha_safe_packet(packet):
                return False
    return True


def _alpha_safe_packet(packet: dict[str, Any]) -> bool:
    if _exact_int(packet.get("payload_bytes"), positive=True) is None:
        return False
    geometry = _packet_geometry(packet)
    window_size = _packet_window_size(packet)
    if geometry is None or window_size is None:
        return False
    x, y, width, height = geometry
    window_width, window_height = window_size
    if x + width > window_width or y + height > window_height:
        return False
    if packet.get("encoding") == "webp":
        return True
    options = packet.get("options")
    return bool(
        packet.get("encoding") == "rgb32"
        and isinstance(options, dict)
        and options.get("rgb_format") in {"BGRA", "RGBA"}
    )


def _safe_h264_context_gap(packet: dict[str, Any]) -> bool:
    """Accept a positive contained non-video region between one codec stream."""
    if _exact_int(packet.get("payload_bytes"), positive=True) is None:
        return False
    geometry = _packet_geometry(packet)
    window_size = _packet_window_size(packet)
    options = packet.get("options")
    if geometry is None or window_size is None or not isinstance(options, dict):
        return False
    x, y, width, height = geometry
    if x + width > window_size[0] or y + height > window_size[1]:
        return False
    if packet.get("encoding") == "webp":
        return True
    return bool(
        packet.get("encoding") in {"rgb24", "rgb32"}
        and options.get("rgb_format")
        in {
            "BGR",
            "BGRA",
            "BGRX",
            "RGB",
            "RGBA",
            "RGBX",
            "XBGR",
            "XRGB",
        }
    )


def _h264_packet_groups_valid(groups: list[list[dict[str, Any]]]) -> bool:
    cropped_signatures: set[tuple[tuple[int, int], tuple[int, int]]] = set()
    edge_complete_signatures: set[tuple[tuple[int, int], tuple[int, int]]] = set()
    for group_packets in groups:
        terminal = group_packets[-1]
        main_size = _h264_main_size(terminal)
        window_size = _packet_window_size(terminal)
        if main_size is None or window_size is None:
            return False
        if any(packet.get("encoding") == "h264" for packet in group_packets[:-1]):
            return False
        if any(_packet_window_size(packet) != window_size for packet in group_packets):
            return False
        main_width, main_height = main_size
        window_width, window_height = window_size
        required_edges = set()
        if main_width == window_width - 1:
            required_edges.add("right")
        if main_height == window_height - 1:
            required_edges.add("bottom")
        crop_signature = (window_size, main_size)
        if required_edges:
            cropped_signatures.add(crop_signature)

        edge_packets = group_packets[:-1]
        if not edge_packets:
            continue
        edge_kinds = [_lossless_rgb_edge_kind(packet) for packet in edge_packets]
        if (
            any(edge is None for edge in edge_kinds)
            or len(edge_kinds) != len(set(edge_kinds))
            or set(edge_kinds) != required_edges
        ):
            return False
        edge_complete_signatures.add(crop_signature)
    return cropped_signatures <= edge_complete_signatures


def _h264_readiness_group_valid(group_packets: list[dict[str, Any]]) -> bool:
    """Validate one safe early H.264 group without requiring its final edges."""
    terminal = group_packets[-1]
    main_size = _h264_main_size(terminal)
    window_size = _packet_window_size(terminal)
    options = terminal.get("options")
    if (
        main_size is None
        or window_size is None
        or not isinstance(options, dict)
        or (_exact_int(options.get("frame")) is None)
        or int(options["frame"]) < 0
        or not isinstance(options.get("type"), str)
        or not options["type"]
        or any(packet.get("encoding") == "h264" for packet in group_packets[:-1])
        or any(_packet_window_size(packet) != window_size for packet in group_packets)
    ):
        return False
    main_width, main_height = main_size
    window_width, window_height = window_size
    required_edges = set()
    if main_width == window_width - 1:
        required_edges.add("right")
    if main_height == window_height - 1:
        required_edges.add("bottom")
    edge_kinds = [
        _lossless_rgb_edge_kind(packet) for packet in group_packets[:-1]
    ]
    return bool(
        not any(edge is None for edge in edge_kinds)
        and len(edge_kinds) == len(set(edge_kinds))
        and set(edge_kinds) <= required_edges
    )


def adaptive_h264_frame_readiness_valid(
    application: str,
    updates: dict[str, Any] | None,
) -> bool:
    """Validate safe saved packets for the first decoded adaptive H.264 frame."""
    if application not in MULTIWINDOW_HARDWARE_APPLICATIONS | {"zed"}:
        return False
    allowed_initial_formats = (
        {"BGRX", "RGBX"}
        if application in MULTIWINDOW_HARDWARE_APPLICATIONS
        else {"BGRA", "BGRX", "RGBA", "RGBX"}
    )
    if (
        not isinstance(updates, dict)
        or updates.get("initial_pixel_format") not in allowed_initial_formats
    ):
        return False
    packets = updates.get("updates")
    count = _exact_int(updates.get("count"), positive=True)
    encodings = updates.get("encodings")
    window_id = _exact_int(updates.get("window_id"), positive=True)
    if (
        not isinstance(packets, list)
        or count != len(packets)
        or not isinstance(encodings, list)
        or not all(isinstance(encoding, str) for encoding in encodings)
        or len(encodings) != len(set(encodings))
        or not all(isinstance(packet, dict) for packet in packets)
        or not all(isinstance(packet.get("encoding"), str) for packet in packets)
        or window_id is None
    ):
        return False
    actual_encodings = {packet.get("encoding") for packet in packets}
    if set(encodings) != actual_encodings:
        return False
    sequences = [
        _exact_int(packet.get("sequence"), positive=True) for packet in packets
    ]
    if any(sequence is None for sequence in sequences):
        return False
    if not _packet_sequence_updates_valid(updates):
        return False
    groups = _ordered_saved_damage_groups(packets, window_id)
    if groups is None:
        return False
    h264_group_seen = edges_without_video = False
    for group in groups:
        group_encodings = {packet.get("encoding") for packet in group}
        if group_encodings <= {"webp", "rgb32"}:
            if not all(_alpha_safe_packet(packet) for packet in group):
                return False
            continue
        if _edges_of_cancelled_video(group):
            # the refresh which has cancelled the video still has to arrive:
            edges_without_video = True
            continue
        if not _h264_readiness_group_valid(group):
            return False
        h264_group_seen = True
        edges_without_video = False
    return h264_group_seen and not edges_without_video


def _h264_damage_groups_valid(updates: dict[str, Any]) -> bool:
    """Validate exact packet grouping and flush order for one H.264 window."""
    window_id = _exact_int(updates.get("window_id"), positive=True)
    packets = updates.get("updates")
    if window_id is None or not isinstance(packets, list) or not packets:
        return False
    if not all(isinstance(packet, dict) for packet in packets):
        return False
    groups = _ordered_saved_damage_groups(packets, window_id)
    return groups is not None and _h264_packet_groups_valid(groups)


def h264_with_lossless_rgb_edges(updates: dict[str, Any] | None) -> bool:
    """Validate H.264 regions and exact per-damage one-pixel RGB codec edges."""
    if not isinstance(updates, dict):
        return False
    packets = updates.get("updates")
    count = _exact_int(updates.get("count"), positive=True)
    encodings = updates.get("encodings")
    if (
        not isinstance(packets, list)
        or count != len(packets)
        or not isinstance(encodings, list)
        or not all(isinstance(encoding, str) for encoding in encodings)
        or not all(isinstance(packet, dict) for packet in packets)
    ):
        return False
    actual_encodings = {packet.get("encoding") for packet in packets}
    if set(encodings) != actual_encodings or "h264" not in actual_encodings:
        return False
    sequences = [
        _exact_int(packet.get("sequence"), positive=True) for packet in packets
    ]
    if any(sequence is None for sequence in sequences):
        return False
    if not _packet_sequence_updates_valid(updates):
        return False

    for packet in packets:
        if packet.get("encoding") == "h264":
            if _h264_main_size(packet) is None:
                return False
        else:
            if _lossless_rgb_edge_kind(packet) is None:
                return False
    return _h264_damage_groups_valid(updates)


def adaptive_h264_production_updates(
    updates: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Validate adaptive groups and return the final exact H.264 production phase."""
    if not isinstance(updates, dict) or updates.get("initial_pixel_format") not in {
        "BGRA",
        "BGRX",
        "RGBA",
        "RGBX",
    }:
        return None
    packets = updates.get("updates")
    count = _exact_int(updates.get("count"), positive=True)
    encodings = updates.get("encodings")
    window_id = _exact_int(updates.get("window_id"), positive=True)
    if (
        not isinstance(packets, list)
        or count != len(packets)
        or not isinstance(encodings, list)
        or not all(isinstance(encoding, str) for encoding in encodings)
        or len(encodings) != len(set(encodings))
        or not all(isinstance(packet, dict) for packet in packets)
        or not all(isinstance(packet.get("encoding"), str) for packet in packets)
        or window_id is None
    ):
        return None
    actual_encodings = {str(packet["encoding"]) for packet in packets}
    if set(encodings) != actual_encodings:
        return None
    sequences = [
        _exact_int(packet.get("sequence"), positive=True) for packet in packets
    ]
    if any(sequence is None for sequence in sequences):
        return None
    if not _packet_sequence_updates_valid(updates):
        return None
    groups = _ordered_saved_damage_groups(packets, window_id)
    if groups is None:
        return None
    h264_groups: list[list[dict[str, Any]]] = []
    for group in groups:
        group_encodings = {str(packet["encoding"]) for packet in group}
        if group_encodings <= {"webp", "rgb32"}:
            if not _alpha_safe_warmup_groups_valid(group, window_id):
                return None
            continue
        if not _h264_readiness_group_valid(group):
            return None
        h264_groups.append(group)
    production_groups: list[list[dict[str, Any]]] | None = None
    for start in range(len(h264_groups)):
        candidate = h264_groups[start:]
        if _h264_packet_groups_valid(candidate):
            production_groups = candidate
            break
    if not production_groups:
        return None
    production_packets = [
        packet for group in production_groups for packet in group
    ]
    return _packet_sequence_subset(updates, production_packets)


def zed_h264_stimulus_updates(
    updates: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Return the exact stable-geometry packet interval owned by Zed input."""
    if not isinstance(updates, dict):
        return None
    interval = updates.get("h264_stimulus")
    packets = updates.get("updates")
    window_id = _exact_int(updates.get("window_id"), positive=True)
    if (
        not isinstance(interval, dict)
        or not isinstance(packets, list)
        or not all(isinstance(packet, dict) for packet in packets)
        or window_id is None
    ):
        return None
    baseline = _exact_int(interval.get("baseline_sequence"))
    last_sequence = _exact_int(interval.get("last_sequence"), positive=True)
    window_size_value = interval.get("window_size")
    if (
        baseline is None
        or baseline < 0
        or last_sequence is None
        or last_sequence <= baseline
        or not isinstance(window_size_value, (tuple, list))
        or len(window_size_value) != 2
    ):
        return None
    window_width = _exact_int(window_size_value[0], positive=True)
    window_height = _exact_int(window_size_value[1], positive=True)
    if window_width is None or window_height is None:
        return None
    selected = [
        packet
        for packet in packets
        if (
            (sequence := _exact_int(packet.get("sequence"), positive=True))
            is not None
            and baseline < sequence <= last_sequence
        )
    ]
    if (
        not selected
        or not _packet_sequence_range_valid(
            selected, first=baseline + 1, last=last_sequence,
        )
        or any(
            _packet_window_size(packet) != (window_width, window_height)
            for packet in selected
        )
    ):
        return None
    return _packet_sequence_subset(updates, selected)


def hardware_h264_stimulus_updates(
    updates: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Return the exact stable primary interval recorded before auxiliary exit."""
    if not isinstance(updates, dict):
        return None
    interval = updates.get("h264_stimulus")
    packets = updates.get("updates")
    if (
        not isinstance(interval, dict)
        or not isinstance(packets, list)
        or not all(isinstance(packet, dict) for packet in packets)
    ):
        return None
    first_sequence = _exact_int(interval.get("first_sequence"), positive=True)
    baseline_sequence = _exact_int(
        interval.get("baseline_sequence"), positive=True
    )
    last_sequence = _exact_int(interval.get("last_sequence"), positive=True)
    window_size_value = interval.get("window_size")
    if (
        first_sequence is None
        or baseline_sequence is None
        or last_sequence is None
        or not first_sequence <= baseline_sequence < last_sequence
        or not isinstance(window_size_value, (tuple, list))
        or len(window_size_value) != 2
    ):
        return None
    window_width = _exact_int(window_size_value[0], positive=True)
    window_height = _exact_int(window_size_value[1], positive=True)
    if window_width is None or window_height is None:
        return None
    selected = [
        packet
        for packet in packets
        if (
            (sequence := _exact_int(packet.get("sequence"), positive=True))
            is not None
            and first_sequence <= sequence <= last_sequence
        )
    ]
    if (
        not selected
        or not _packet_sequence_range_valid(
            selected, first=first_sequence, last=last_sequence,
        )
        or any(
            _packet_window_size(packet) != (window_width, window_height)
            for packet in selected
        )
    ):
        return None
    return _packet_sequence_subset(updates, selected)


def _hardware_complete_packet_prefix(
    updates: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[list[dict[str, Any]]]] | None:
    """Exclude only a safe shutdown-truncated epilogue after the bound phase."""
    packets = updates.get("updates")
    interval = updates.get("h264_stimulus")
    window_id = _exact_int(updates.get("window_id"), positive=True)
    last_sequence = (
        _exact_int(interval.get("last_sequence"), positive=True)
        if isinstance(interval, dict)
        else None
    )
    if not isinstance(packets, list) or window_id is None or last_sequence is None:
        return None
    for end in range(len(packets), 0, -1):
        prefix = packets[:end]
        groups = _ordered_saved_damage_groups(prefix, window_id)
        if groups is None:
            continue
        tail = packets[end:]
        if any(
            (_exact_int(packet.get("sequence"), positive=True) or 0) <= last_sequence
            or packet.get("encoding") == "h264"
            or _exact_int(packet.get("payload_bytes"), positive=True) is None
            or _packet_geometry(packet) is None
            or _packet_window_size(packet) is None
            or not isinstance(packet.get("options"), dict)
            or _exact_int(packet["options"].get("flush"), positive=True) is None
            or (
                packet.get("encoding") in {"rgb24", "rgb32"}
                and packet["options"].get("rgb_format")
                not in {"BGR", "BGRX", "RGB", "RGBX", "XBGR", "XRGB"}
            )
            or packet.get("encoding") not in {"rgb24", "rgb32", "webp"}
            for packet in tail
        ):
            continue
        if any(
            (geometry := _packet_geometry(packet)) is None
            or (window_size := _packet_window_size(packet)) is None
            or geometry[0] + geometry[2] > window_size[0]
            or geometry[1] + geometry[3] > window_size[1]
            for packet in tail
        ):
            continue
        return prefix, groups
    return None


def hardware_h264_history_valid(updates: dict[str, Any] | None) -> bool:
    """Validate every primary packet, including safe prelude and resize epilogue."""
    if not isinstance(updates, dict):
        return False
    packets = updates.get("updates")
    count = _exact_int(updates.get("count"), positive=True)
    encodings = updates.get("encodings")
    interval = updates.get("h264_stimulus")
    window_id = _exact_int(updates.get("window_id"), positive=True)
    if (
        not isinstance(packets, list)
        or count != len(packets)
        or not isinstance(encodings, list)
        or not all(isinstance(encoding, str) for encoding in encodings)
        or len(encodings) != len(set(encodings))
        or not isinstance(interval, dict)
        or window_id is None
        or not all(isinstance(packet, dict) for packet in packets)
    ):
        return False
    first_sequence = _exact_int(interval.get("first_sequence"), positive=True)
    if first_sequence is None:
        return False
    sequences = [
        _exact_int(packet.get("sequence"), positive=True) for packet in packets
    ]
    if any(sequence is None for sequence in sequences):
        return False
    if (
        not _packet_sequence_updates_valid(updates)
        or set(encodings) != {str(packet.get("encoding")) for packet in packets}
    ):
        return False
    complete = _hardware_complete_packet_prefix(updates)
    if complete is None:
        return False
    _complete_packets, groups = complete
    for group in groups:
        for packet in group:
            geometry = _packet_geometry(packet)
            window_size = _packet_window_size(packet)
            if (
                geometry is None
                or window_size is None
                or _exact_int(packet.get("payload_bytes"), positive=True) is None
                or packet.get("encoding") not in {"h264", "rgb24", "rgb32", "webp"}
            ):
                return False
            x, y, width, height = geometry
            if x + width > window_size[0] or y + height > window_size[1]:
                return False
            if packet.get("encoding") in {"rgb24", "rgb32"}:
                options = packet.get("options")
                if (
                    not isinstance(options, dict)
                    or options.get("rgb_format")
                    not in {
                        "BGR",
                        "BGRA",
                        "BGRX",
                        "RGB",
                        "RGBA",
                        "RGBX",
                        "XBGR",
                        "XRGB",
                    }
                ):
                    return False
        if int(group[-1]["sequence"]) < first_sequence and not (
            all(_alpha_safe_packet(packet) for packet in group)
            or _edges_of_cancelled_video(group)
            or _h264_readiness_group_valid(group)
        ):
            return False
    return True


def hardware_h264_context_updates(
    updates: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Return all packets from the bound production IDR through final quiescence."""
    if not hardware_h264_history_valid(updates):
        return None
    assert isinstance(updates, dict)
    interval = updates.get("h264_stimulus")
    complete = _hardware_complete_packet_prefix(updates)
    packets = complete[0] if complete is not None else None
    if not isinstance(interval, dict) or not isinstance(packets, list):
        return None
    first_sequence = _exact_int(interval.get("first_sequence"), positive=True)
    if first_sequence is None or not all(isinstance(packet, dict) for packet in packets):
        return None
    selected = [
        packet
        for packet in packets
        if (
            (sequence := _exact_int(packet.get("sequence"), positive=True))
            is not None
            and sequence >= first_sequence
        )
    ]
    if (
        not selected
        or not _packet_sequence_range_valid(selected, first=first_sequence)
        or any(
            _exact_int(packet.get("payload_bytes"), positive=True) is None
            or _packet_geometry(packet) is None
            or _packet_window_size(packet) is None
            for packet in selected
        )
        or any(
            packet.get("encoding") not in {"h264", "rgb24", "rgb32", "webp"}
            for packet in selected
        )
    ):
        return None
    return _packet_sequence_subset(updates, selected)


def hardware_h264_production_updates(
    updates: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Validate and return the exact bound hardware H.264 production interval."""
    if not hardware_h264_history_valid(updates):
        return None
    exact_updates = hardware_h264_stimulus_updates(updates)
    if (
        not isinstance(exact_updates, dict)
        or exact_updates.get("initial_pixel_format") not in {
        "BGRX",
        "RGBX",
        }
    ):
        return None
    packets = exact_updates.get("updates")
    count = _exact_int(exact_updates.get("count"), positive=True)
    encodings = exact_updates.get("encodings")
    if (
        not isinstance(packets, list)
        or count != len(packets)
        or not isinstance(encodings, list)
        or not all(isinstance(encoding, str) for encoding in encodings)
        or len(encodings) != len(set(encodings))
        or not all(isinstance(packet, dict) for packet in packets)
        or not all(isinstance(packet.get("encoding"), str) for packet in packets)
    ):
        return None
    actual_encodings = {str(packet["encoding"]) for packet in packets}
    if set(encodings) != actual_encodings:
        return None
    sequences = [
        _exact_int(packet.get("sequence"), positive=True) for packet in packets
    ]
    if any(sequence is None for sequence in sequences):
        return None
    if not _packet_sequence_updates_valid(exact_updates):
        return None
    window_id = _exact_int(exact_updates.get("window_id"), positive=True)
    if window_id is None:
        return None
    groups = _ordered_saved_damage_groups(packets, window_id)
    if groups is None:
        return None
    first_h264_group = next(
        (
            index for index, group in enumerate(groups)
            if any(packet.get("encoding") == "h264" for packet in group)
        ),
        None,
    )
    if first_h264_group is None:
        return None
    warmup_packets = [
        packet for group in groups[:first_h264_group] for packet in group
    ]
    if not _alpha_safe_warmup_groups_valid(warmup_packets, window_id):
        return None
    production_packets = [
        packet for group in groups[first_h264_group:] for packet in group
    ]
    production = _packet_sequence_subset(exact_updates, production_packets)
    return production if h264_with_lossless_rgb_edges(production) else None


def hardware_h264_phase_start_sequence(
    updates: dict[str, Any] | None,
    window_size: tuple[int, int],
) -> int | None:
    """Find the active stable-geometry IDR group before recording a phase."""
    if not isinstance(updates, dict):
        return None
    packets = updates.get("updates")
    window_id = _exact_int(updates.get("window_id"), positive=True)
    if (
        not isinstance(packets, list)
        or not packets
        or not all(isinstance(packet, dict) for packet in packets)
        or window_id is None
    ):
        return None
    groups = _ordered_saved_damage_groups(packets, window_id)
    if groups is None:
        return None
    for index in range(len(groups) - 1, -1, -1):
        group = groups[index]
        terminal = group[-1]
        options = terminal.get("options")
        if (
            terminal.get("encoding") != "h264"
            or not isinstance(options, dict)
            or options.get("frame") != 0
            or options.get("type") != "IDR"
        ):
            continue
        production_groups = groups[index:]
        if (
            all(
                _packet_window_size(packet) == window_size
                for candidate in production_groups
                for packet in candidate
            )
            and _h264_packet_groups_valid(production_groups)
        ):
            return int(group[0]["sequence"])
    return None


def begin_hardware_h264_stimulus(
    server: str,
    directory: Path,
    xpra_wid: int,
) -> dict[str, Any]:
    """Bind the already-running stable primary stream before auxiliary input."""
    interval: dict[str, Any] | None = None
    snapshot_error = ""

    def stable_phase_ready() -> bool:
        nonlocal interval, snapshot_error
        try:
            updates = synchronize_saved_updates(server, directory, xpra_wid)
        except (LabFailure, OSError, ValueError) as error:
            snapshot_error = str(error)[:500]
            return False
        snapshot_error = ""
        packets = updates.get("updates")
        if (
            not isinstance(packets, list)
            or not packets
            or not isinstance(packets[-1], dict)
        ):
            return False
        window_size = _packet_window_size(packets[-1])
        if window_size is None:
            return False
        first_sequence = hardware_h264_phase_start_sequence(updates, window_size)
        sequences = [
            _exact_int(packet.get("sequence"), positive=True)
            for packet in packets
            if isinstance(packet, dict)
        ]
        if (
            first_sequence is None
            or not sequences
            or any(sequence is None for sequence in sequences)
        ):
            return False
        baseline_sequence = max(
            int(sequence) for sequence in sequences if sequence is not None
        )
        if baseline_sequence <= first_sequence:
            return False
        interval = {
            "baseline_sequence": baseline_sequence,
            "first_sequence": first_sequence,
            "window_size": list(window_size),
        }
        return True

    try:
        wait_for("stable hardware H.264 phase baseline", stable_phase_ready, timeout=15)
    except LabFailure as error:
        if snapshot_error:
            raise LabFailure(f"{error}; packet sequence snapshot: {snapshot_error}") from error
        raise
    assert interval is not None
    return interval


def finish_hardware_h264_stimulus(
    server: str,
    directory: Path,
    xpra_wid: int,
    interval: dict[str, Any],
) -> dict[str, Any]:
    """Close the exact primary interval while the auxiliary window is alive."""
    completed: dict[str, Any] | None = None
    snapshot_error = ""

    def sustained_phase_ready() -> bool:
        nonlocal completed, snapshot_error
        try:
            updates = synchronize_saved_updates(server, directory, xpra_wid)
        except (LabFailure, OSError, ValueError) as error:
            snapshot_error = str(error)[:500]
            return False
        snapshot_error = ""
        sequences = [
            _exact_int(packet.get("sequence"), positive=True)
            for packet in updates.get("updates", [])
            if isinstance(packet, dict)
        ]
        if not sequences or any(sequence is None for sequence in sequences):
            return False
        candidate = {
            **interval,
            "last_sequence": max(
                int(sequence) for sequence in sequences if sequence is not None
            ),
        }
        updates["h264_stimulus"] = candidate
        metrics = h264_production_metrics("hardware", updates)
        checks = h264_dominance_checks(metrics)
        if not all(checks.values()):
            return False
        completed = {
            **candidate,
            "dominance_checks": checks,
            "metrics": metrics,
        }
        return True

    try:
        wait_for("sustained dominant hardware H.264 phase", sustained_phase_ready, timeout=15)
    except LabFailure as error:
        if snapshot_error:
            raise LabFailure(f"{error}; packet sequence snapshot: {snapshot_error}") from error
        raise
    assert completed is not None
    return completed


def empty_h264_production_metrics() -> dict[str, Any]:
    return {
        "aggregate_encoded_pixels": 0,
        "aggregate_h264_pixel_ratio": 0.0,
        "h264_damage_span_ms": 0,
        "h264_main_frame_count": 0,
        "h264_main_pixels": 0,
        "minimum_frame_h264_pixels": 0,
        "minimum_frame_window_pixels": 0,
    }


def h264_production_metrics(
    application: str,
    updates: dict[str, Any] | None,
) -> dict[str, Any]:
    """Measure dominant H.264 regions over one validated adaptive sequence."""
    if application in MULTIWINDOW_HARDWARE_APPLICATIONS:
        exact_updates = hardware_h264_stimulus_updates(updates)
    elif application == "zed":
        exact_updates = zed_h264_stimulus_updates(updates)
    else:
        exact_updates = updates
    production = (
        hardware_h264_production_updates(exact_updates)
        if application in MULTIWINDOW_HARDWARE_APPLICATIONS
        else adaptive_h264_production_updates(exact_updates)
    )
    if production is None or not isinstance(exact_updates, dict):
        return empty_h264_production_metrics()
    coverage: list[tuple[int, int]] = []
    h264_damage_times: list[int] = []
    window_id = _exact_int(exact_updates.get("window_id"), positive=True)
    if window_id is None:
        return empty_h264_production_metrics()
    for packet in production["updates"]:
        if packet.get("encoding") != "h264":
            continue
        main_size = _h264_main_size(packet)
        window_size = _packet_window_size(packet)
        location = _saved_update_group_location(packet, window_id)
        if main_size is None or window_size is None or location is None:
            return empty_h264_production_metrics()
        coverage.append(
            (main_size[0] * main_size[1], window_size[0] * window_size[1])
        )
        h264_damage_times.append(int(location[0]))
    if not coverage:
        return empty_h264_production_metrics()
    aggregate_encoded_pixels = 0
    for packet in production["updates"]:
        geometry = _packet_geometry(packet)
        if geometry is None:
            return empty_h264_production_metrics()
        aggregate_encoded_pixels += geometry[2] * geometry[3]
    minimum_main, minimum_window = coverage[0]
    for main_pixels, window_pixels in coverage[1:]:
        if main_pixels * minimum_window < minimum_main * window_pixels:
            minimum_main, minimum_window = main_pixels, window_pixels
    h264_main_pixels = sum(main_pixels for main_pixels, _window_pixels in coverage)
    return {
        "aggregate_encoded_pixels": aggregate_encoded_pixels,
        "aggregate_h264_pixel_ratio": (
            h264_main_pixels / aggregate_encoded_pixels
            if aggregate_encoded_pixels
            else 0.0
        ),
        "h264_damage_span_ms": max(h264_damage_times) - min(h264_damage_times),
        "h264_main_frame_count": len(coverage),
        "h264_main_pixels": h264_main_pixels,
        "minimum_frame_h264_pixels": minimum_main,
        "minimum_frame_window_pixels": minimum_window,
    }


def h264_dominance_checks(metrics: dict[str, Any]) -> dict[str, bool]:
    """Require sustained, predominant H.264 coverage over the observed interval."""
    frames = _exact_int(metrics.get("h264_main_frame_count"), positive=True)
    main_pixels = _exact_int(metrics.get("minimum_frame_h264_pixels"), positive=True)
    window_pixels = _exact_int(
        metrics.get("minimum_frame_window_pixels"), positive=True
    )
    aggregate_h264_pixels = _exact_int(
        metrics.get("h264_main_pixels"), positive=True
    )
    aggregate_encoded_pixels = _exact_int(
        metrics.get("aggregate_encoded_pixels"), positive=True
    )
    damage_span_ms = _exact_int(metrics.get("h264_damage_span_ms"))
    return {
        "primary_h264_aggregate_pixels_dominant": bool(
            aggregate_h264_pixels is not None
            and aggregate_encoded_pixels is not None
            and aggregate_h264_pixels <= aggregate_encoded_pixels
            and aggregate_h264_pixels * 100
            >= aggregate_encoded_pixels * H264_MIN_AGGREGATE_PIXEL_PERCENT
        ),
        "primary_h264_damage_span_stable": bool(
            damage_span_ms is not None and damage_span_ms >= H264_MIN_DAMAGE_SPAN_MS
        ),
        "primary_h264_main_frames_stable": bool(
            frames is not None and frames >= H264_MIN_MAIN_FRAMES
        ),
        "primary_h264_per_frame_pixels_dominant": bool(
            main_pixels is not None
            and window_pixels is not None
            and main_pixels <= window_pixels
            and main_pixels * 100
            >= window_pixels * H264_MIN_FRAME_PIXEL_PERCENT
        ),
    }


def matched_h264_stream_stability_checks(
    production: dict[str, Any],
    metrics: dict[str, Any],
) -> dict[str, bool]:
    """Bind stability and dominance to the exact VA-matched H.264 stream."""
    matched = production.get("matched_stream")
    if not isinstance(matched, dict):
        matched = {}
    packet_count = _exact_int(matched.get("packet_count"), positive=True)
    damage_span_ms = _exact_int(matched.get("damage_span_ms"))
    matched_pixels = _exact_int(matched.get("pixel_count"), positive=True)
    total_h264_pixels = _exact_int(metrics.get("h264_main_pixels"), positive=True)
    return {
        "matched_h264_stream_damage_span_stable": bool(
            damage_span_ms is not None
            and (_exact_int(metrics.get("h264_damage_span_ms")) is not None)
            and damage_span_ms >= int(metrics["h264_damage_span_ms"])
        ),
        "matched_h264_stream_frames_stable": bool(
            packet_count is not None
            and (_exact_int(metrics.get("h264_main_frame_count"), positive=True)
                 is not None)
            and packet_count >= int(metrics["h264_main_frame_count"])
        ),
        "matched_h264_stream_pixels_dominant": bool(
            matched_pixels is not None
            and total_h264_pixels is not None
            and matched_pixels >= total_h264_pixels
        ),
    }


def primary_h264_packets_valid(
    application: str,
    h264_client_policy: str,
    updates: dict[str, Any] | None,
) -> bool:
    """Apply the exact primary-window codec contract for one live profile."""
    if h264_client_policy == "adaptive-alpha":
        metrics = h264_production_metrics(application, updates)
        return all(h264_dominance_checks(metrics).values())
    return only_positive_h264_packets(updates)


def primary_h264_frame_ready(
    application: str,
    h264_client_policy: str,
    updates: dict[str, Any] | None,
) -> bool:
    """Accept one structurally valid H.264 group for interaction readiness."""
    if h264_client_policy == "adaptive-alpha":
        return adaptive_h264_frame_readiness_valid(application, updates)
    return only_positive_h264_packets(updates)


def primary_h264_packet_contract_name(
    application: str,
    h264_client_policy: str,
) -> str:
    if application in MULTIWINDOW_HARDWARE_APPLICATIONS:
        return "alpha_safe_warmup_then_h264_with_only_lossless_rgb_edges"
    if h264_client_policy == "adaptive-alpha":
        return "adaptive_alpha_groups_with_dominant_h264_and_only_lossless_rgb_edges"
    return "only_h264_packets"


# What the server logs for every frame of a window: its pixels, then the alpha which it wants to send.
FRAME_IMAGE_RE = re.compile(
    r"(?:^|\s)new surface image for window (?P<window_id>[1-9][0-9]*): "
    r"[A-Za-z]+\((?P<pixel_format>0x[0-9a-fA-F]{8}|[A-Za-z0-9]+):\("
)
FRAME_ALPHA_RE = re.compile(
    r"(?:^|\s)update_encoding_options\((?:True|False)\) wid=0x(?P<window_id>[0-9a-fA-F]+), "
    r"want_alpha=(?P<want_alpha>True|False),"
)
# byte orders of copied pixels, and the DRM formats of GPU buffers:
OPAQUE_FRAME_FORMATS = frozenset({"BGRX", "RGBX", "XR24", "XB24", "XR30", "XB30", "XR4H", "XB4H"})
ALPHA_FRAME_FORMATS = frozenset({"BGRA", "RGBA", "AR24", "AB24", "AR30", "AB30", "AR4H", "AB4H"})
SAVED_PACKET_RE = re.compile(
    r"(?:^|\s)saved\s+(?P<encoding>[a-z0-9]+)\s*:\s*"
    r"[1-9][0-9]*\s+bytes to '/artifacts/"
    r"(?P<payload>screen-updates/(?P<window_id>[1-9][0-9]*)/"
    r"(?P<group>0|[1-9][0-9]*)/(?P<index>0|[1-9][0-9]*)\."
    r"(?P=encoding))'\s*$"
)


class FrameStates:
    """Follow the pixel format and the alpha of the current frame of every window.

    The alpha of a new frame is logged after its image, so a state only settles
    when something else happens to its window, or when the log ends.
    """

    def __init__(self) -> None:
        self.current: dict[int, dict[str, Any]] = {}
        self.settled: list[dict[str, Any]] = []
        self.last: dict[int, dict[str, Any]] = {}

    def settle(self, window_id: int) -> dict[str, Any]:
        state = self.current.get(window_id, {})
        if len(state) == 2 and self.last.get(window_id) != state:
            self.last[window_id] = dict(state)
            self.settled.append({**state, "window_id": window_id})
        return state

    def feed(self, line: str) -> None:
        image = FRAME_IMAGE_RE.search(line)
        if image is not None:
            window_id = int(image.group("window_id"))
            pixel_format = image.group("pixel_format")
            if pixel_format.startswith("0x"):
                pixel_format = int(pixel_format, 16).to_bytes(4, "little").decode("ascii", errors="replace")
            self.settle(window_id)
            self.current.setdefault(window_id, {})["pixel_format"] = pixel_format
            return
        alpha = FRAME_ALPHA_RE.search(line)
        if alpha is not None:
            self.current.setdefault(int(alpha.group("window_id"), 16), {})["want_alpha"] = (
                alpha.group("want_alpha") == "True"
            )


def parse_frame_alpha_states(server_log: str) -> list[dict[str, Any]]:
    """Parse the exact frame alpha transitions of every window from the server log."""
    states = FrameStates()
    for line in server_log.splitlines():
        states.feed(line)
    for window_id in sorted(states.current):
        states.settle(window_id)
    return states.settled


def parse_saved_packet_frame_states(server_log: str) -> list[dict[str, Any]]:
    """Bind each exact saved packet path to the latest state for its window."""
    states = FrameStates()
    packets: list[dict[str, Any]] = []
    for line in server_log.splitlines():
        packet_match = SAVED_PACKET_RE.search(line)
        if packet_match is None:
            states.feed(line)
            continue
        window_id = int(packet_match.group("window_id"))
        payload = PurePosixPath(packet_match.group("payload"))
        state = states.settle(window_id)
        packets.append(
            {
                "encoding": packet_match.group("encoding"),
                "pixel_format": state.get("pixel_format"),
                "relative_info": payload.with_suffix(".info").as_posix(),
                "want_alpha": state.get("want_alpha"),
                "window_id": window_id,
            }
        )
    return packets


def exact_window_frame_alpha_states(
    states: Any,
    window_id: Any,
    *,
    pixel_formats: frozenset[str],
    want_alpha: bool,
) -> bool:
    """Validate every recorded alpha transition for one exact Xpra window."""
    exact_window_id = _exact_int(window_id, positive=True)
    if not isinstance(states, list) or exact_window_id is None or not pixel_formats:
        return False
    matching: list[dict[str, Any]] = []
    for state in states:
        if not isinstance(state, dict):
            return False
        state_window_id = _exact_int(state.get("window_id"), positive=True)
        pixel_format = state.get("pixel_format")
        state_want_alpha = state.get("want_alpha")
        if (
            state_window_id is None
            or not isinstance(pixel_format, str)
            or not isinstance(state_want_alpha, bool)
        ):
            return False
        if state_window_id == exact_window_id:
            matching.append(state)
    return bool(matching) and all(
        state["pixel_format"] in pixel_formats
        and state["want_alpha"] is want_alpha
        for state in matching
    )


def hardware_frame_alpha_state_checks(
    log_evidence: dict[str, Any],
    updates: dict[str, Any],
    interaction_updates: dict[str, Any] | None,
) -> dict[str, bool]:
    """Bind opaque and alpha frame transitions to the two hardware windows."""
    interaction = interaction_updates if isinstance(interaction_updates, dict) else {}
    states = log_evidence.get("frame_alpha_states")
    return {
        "primary_window_opaque_frame_states": exact_window_frame_alpha_states(
            states,
            updates.get("window_id"),
            pixel_formats=OPAQUE_FRAME_FORMATS,
            want_alpha=False,
        ),
        "interaction_window_alpha_frame_states": exact_window_frame_alpha_states(
            states,
            interaction.get("window_id"),
            pixel_formats=ALPHA_FRAME_FORMATS,
            want_alpha=True,
        ),
    }


def adaptive_frame_alpha_state_checks(
    log_evidence: dict[str, Any],
    updates: dict[str, Any],
) -> dict[str, bool]:
    """Bind adaptive alpha codecs to consistent transitions for one exact window."""
    states = log_evidence.get("frame_alpha_states")
    window_id = _exact_int(updates.get("window_id"), positive=True)
    if not isinstance(states, list) or window_id is None:
        matching: list[dict[str, Any]] = []
        structurally_valid = False
    else:
        matching = []
        structurally_valid = True
        for state in states:
            if not isinstance(state, dict):
                structurally_valid = False
                break
            state_window_id = _exact_int(state.get("window_id"), positive=True)
            if (
                state_window_id is None
                or not isinstance(state.get("pixel_format"), str)
                or not isinstance(state.get("want_alpha"), bool)
            ):
                structurally_valid = False
                break
            if state_window_id == window_id:
                matching.append(state)
    transitions_consistent = bool(matching) and structurally_valid and all(
        (
            state["pixel_format"] in OPAQUE_FRAME_FORMATS
            and state["want_alpha"] is False
        )
        or (
            state["pixel_format"] in ALPHA_FRAME_FORMATS
            and state["want_alpha"] is True
        )
        for state in matching
    )
    packets = updates.get("updates")
    exact_packets = packets if isinstance(packets, list) else []
    state_records = log_evidence.get("saved_packet_frame_states")
    state_by_path: dict[str, dict[str, Any]] = {}
    records_valid = isinstance(state_records, list)
    if records_valid:
        for record in state_records:
            if not isinstance(record, dict):
                records_valid = False
                break
            relative = record.get("relative_info")
            record_window = _exact_int(record.get("window_id"), positive=True)
            if (
                not isinstance(relative, str)
                or not relative
                or record_window is None
                or relative in state_by_path
                or not isinstance(record.get("encoding"), str)
                or not isinstance(record.get("pixel_format"), str)
                or not isinstance(record.get("want_alpha"), bool)
            ):
                records_valid = False
                break
            state_by_path[relative] = record
    packets_bound = bool(exact_packets) and records_valid
    h264_states_valid = packets_bound
    alpha_rgb32_states_valid = packets_bound
    for packet in exact_packets:
        if not isinstance(packet, dict):
            packets_bound = False
            h264_states_valid = False
            alpha_rgb32_states_valid = False
            break
        relative = packet.get("relative_info")
        record = state_by_path.get(relative) if isinstance(relative, str) else None
        if (
            record is None
            or record.get("window_id") != window_id
            or record.get("encoding") != packet.get("encoding")
        ):
            packets_bound = False
            h264_states_valid = False
            alpha_rgb32_states_valid = False
            continue
        opaque = (
            record["pixel_format"] in OPAQUE_FRAME_FORMATS
            and record["want_alpha"] is False
        )
        alpha = (
            record["pixel_format"] in ALPHA_FRAME_FORMATS
            and record["want_alpha"] is True
        )
        encoding = packet.get("encoding")
        if encoding == "h264" and not opaque:
            h264_states_valid = False
            packets_bound = False
        if encoding == "rgb24" and not opaque:
            packets_bound = False
        if encoding == "rgb32":
            options = packet.get("options")
            rgb_format = options.get("rgb_format") if isinstance(options, dict) else None
            if (
                rgb_format in {"BGRA", "RGBA"} and not alpha
                or rgb_format not in {"BGRA", "RGBA"} and not opaque
            ):
                alpha_rgb32_states_valid = False
                packets_bound = False
    return {
        "primary_alpha_rgb32_packets_have_alpha_frame_state": bool(
            transitions_consistent and alpha_rgb32_states_valid
        ),
        "primary_h264_packets_have_opaque_frame_state": bool(
            transitions_consistent and h264_states_valid
        ),
        "primary_packets_bound_to_frame_state": bool(
            transitions_consistent and packets_bound
        ),
        "primary_window_frame_alpha_states_consistent": transitions_consistent,
    }


def wayland_commit_damage_pattern(
    *, empty: bool, wid: int | None = None, mapped: bool | None = None,
) -> str:
    """Match the logged damage value, independent of list/tuple storage.

    Native upstream commits use lists; normalized immutable surface-tree
    commits use tuples. Unknown or malformed values prove neither emptiness
    nor positive damage. Keep all matching inside one line and one field.
    """
    if wid is not None and _exact_int(wid, positive=True) is None:
        raise LabFailure(f"invalid Wayland commit window ID: {wid!r}")
    window = str(wid) if wid is not None else r"[1-9][0-9]*"
    prefix = rf"(?<!\S)commit wid {window}(?= )"
    if mapped is not None:
        prefix += f" mapped={mapped},"
    if empty:
        value = r"(?:\[\]|\(\))"
    else:
        rectangle = r"\(-?[0-9]+, -?[0-9]+, [1-9][0-9]*, [1-9][0-9]*\)"
        sequence = rf"{rectangle}(?:, {rectangle})*"
        value = rf"(?:\[{sequence}\]|\({rectangle},\)|\({rectangle}, {sequence}\))"
    return (
        prefix + rf"[^\n\r]*?(?<!\S)rects={value}"
        + r"(?=, [a-zA-Z_][a-zA-Z0-9_-]*=|[\r\n]|$)"
    )


def mapped_empty_wayland_commit_pattern(wid: int) -> str:
    return wayland_commit_damage_pattern(empty=True, wid=wid, mapped=True)


# (also a pattern for `grep`)
ZED_FRAME_RE = re.compile(r"set_window_geometry[(]|zxdg_toplevel_decoration_v1#[0-9]+[.]configure[(]")


def zed_frame(zed_log: str) -> dict[str, Any]:
    """Who draws the frame of the Zed window, as the server has told it, and where the window is in its surface."""
    lines = [line for line in zed_log.splitlines() if ZED_FRAME_RE.search(line)]
    modes = re.findall(r"decoration_v1#[0-9]+\.configure\(([0-9]+)\)", "\n".join(lines))
    offsets = re.findall(r"set_window_geometry\((-?[0-9]+), (-?[0-9]+),", "\n".join(lines))
    return {
        "drawn_by": {"1": "application", "2": "xpra"}.get(modes[-1], "") if modes else "",
        "offset": [int(value) for value in offsets[-1]] if offsets else [0, 0],
    }


def parse_wayland_native_captures(server_log: str) -> list[dict[str, Any]]:
    """Bind successful native read/publication/commit, not a packet generation."""
    surface_line = re.compile(r"(?<!\S)Surface\(([1-9][0-9]*) : [^\n]*\)\.(.+)$")
    dmabuf_line = re.compile(
        r"capture_pixels: dmabuf ([0-9]+)x([0-9]+) format=(0x[0-9a-f]+) "
        r"modifier=(0x[0-9a-f]+) planes=([0-9]+)$"
    )
    read_line = re.compile(
        r"capture_pixels: ([0-9]+),([0-9]+) ([0-9]+)x([0-9]+) \(([0-9]+) bytes\)$"
    )
    packed_line = re.compile(
        r"_emit\(surface-snapshot, \(([1-9][0-9]*), "
        r"ImageWrapper\(([A-Z0-9]+):\((-?[0-9]+), (-?[0-9]+), "
        r"([0-9]+), ([0-9]+), ([0-9]+)\):PACKED\)\)\) callbacks="
    )
    # the last value is the area of the window which the picture covers, all of it:
    legacy_line = re.compile(
        r"_emit\(surface-image, \(([1-9][0-9]*), "
        r"DMABufImageWrapper\((0x[0-9a-f]+):\((-?[0-9]+), (-?[0-9]+), "
        r"([0-9]+), ([0-9]+), ([0-9]+)\):(\([0-9, ]+\)):([0-9]+)\), "
        r"\(0, 0, \5, \6\)\)\) callbacks="
    )
    # without a GPU the application shares ordinary memory; the format is logged only when it changes:
    source_line = re.compile(
        r"(?<!\S)Surface\(([1-9][0-9]*) : [^\n]*\) source buffer format"
        r"(?:=(0x[0-9a-f]+) \(b'(shm|dmabuf)'\)| unavailable)$"
    )
    memory_line = re.compile(
        r"_emit\(surface-image, \(([1-9][0-9]*), "
        r"ImageWrapper\(([A-Z0-9]+):\((-?[0-9]+), (-?[0-9]+), "
        r"([0-9]+), ([0-9]+), ([0-9]+)\):PACKED\), "
        r"\(0, 0, \5, \6\)\)\) callbacks="
    )
    sources: dict[int, tuple[str | None, str | None]] = {}
    commit_line = re.compile(
        r"(?<!\S)commit wid ([1-9][0-9]*) mapped=(True|False), "
        r"size=\(([0-9]+), ([0-9]+)\),"
    )
    positive_commit = re.compile(wayland_commit_damage_pattern(empty=False, mapped=True))
    pending: dict[int, dict[str, Any]] = {}
    records: list[dict[str, Any]] = []
    for number, line in enumerate(server_log.splitlines(), 1):
        if failure := re.search(
            r"(?:Error: failed to read texture pixels|Error capturing logical root pixels) "
            r"for Surface\(([1-9][0-9]*) : [^\n]*\)$",
            line,
        ):
            pending.pop(int(failure[1]), None)
            continue
        if failure := re.search(
            r"(?:Error replacing Wayland root snapshot (0x[0-9a-f]+)"
            r"|surface-snapshot: unknown toplevel wid=(0x[0-9a-f]+), dropping)$",
            line,
        ):
            pending.pop(int(failure[1] or failure[2], 16), None)
            continue
        if failure := re.search(r"Warning: cannot update window ([1-9][0-9]*): not found!$", line):
            pending.pop(int(failure[1]), None)
            continue
        if commit := commit_line.search(line):
            wid = int(commit[1])
            state = pending.pop(wid, {})
            if (
                state.get("phase") == "published"
                and commit[2] == "True"
                and positive_commit.search(line)
                and state["logical_size"] == [int(commit[3]), int(commit[4])]
            ):
                del state["phase"]
                records.append({**state, "commit_line": number})
            continue
        if source := source_line.search(line):
            sources[int(source[1])] = (source[3], source[2])
            continue
        match = surface_line.search(line)
        if not match:
            continue
        wid, body = int(match[1]), match[2]
        if body.startswith(("_emit(unmap,", "_emit(destroy,")):
            pending.pop(wid, None)
            continue
        if body.startswith("capture_pixels:"):
            previous = pending.pop(wid, {})
            if native := dmabuf_line.fullmatch(body):
                width, height, planes = int(native[1]), int(native[2]), int(native[5])
                if width > 0 and height > 0 and 1 <= planes <= 4:
                    pending[wid] = {
                        "phase": "dmabuf", "native_line": number,
                        "native_size": [width, height], "native_fourcc": native[3],
                        "native_modifier": native[4], "native_planes": planes,
                    }
                continue
            if read := read_line.fullmatch(body):
                x, y, width, height, byte_count = map(int, read.groups())
                if width > 0 and height > 0 and byte_count == width * height * 4:
                    state = previous if previous.get("phase") == "dmabuf" else {}
                    pending[wid] = {
                        **state, "phase": "read", "window_id": wid,
                        "read_line": number, "read_origin": [x, y],
                        "read_size": [width, height], "read_bytes": byte_count,
                    }
            continue
        if not body.startswith(("_emit(surface-snapshot,", "_emit(surface-image,")):
            continue
        state = pending.pop(wid, {})
        if state.get("phase") != "read":
            continue
        publication = packed_line.match(body)
        kind = "normalized-texture"
        if publication:
            emitted_wid = int(publication[1])
            pixel_format: str | None = publication[2]
            x, y, width, height, depth = map(int, publication.groups()[2:])
            # This route deliberately does not acquire/export DMA-BUF metadata.
            if "native_fourcc" in state:
                continue
        elif publication := memory_line.match(body):
            source_type, source_fourcc = sources.get(wid, (None, None))
            if "native_fourcc" in state or source_type not in ("shm", "dmabuf"):
                continue
            # a part of a GPU buffer is always downloaded:
            kind = "memory" if source_type == "shm" else "downloaded-dmabuf"
            emitted_wid, pixel_format = int(publication[1]), publication[2]
            x, y, width, height, depth = map(int, publication.groups()[2:])
            state["source_fourcc"] = source_fourcc
        else:
            publication = legacy_line.match(body)
            if not publication:
                continue
            kind = "legacy-dmabuf"
            emitted_wid = int(publication[1])
            pixel_format = None  # DRM source order is not the downloaded byte order.
            x, y, width, height, depth = map(int, publication.groups()[2:7])
            try:
                strides = ast.literal_eval(publication[8])
            except (SyntaxError, ValueError):
                continue
            if (
                publication[2] != state.get("native_fourcc")
                or state.get("native_size") != [width, height]
                or state["read_origin"] != [0, 0]
                or state["read_size"] != [width, height]
                or not isinstance(strides, tuple)
                or len(strides) != state.get("native_planes")
                or not all(_exact_int(stride, positive=True) is not None for stride in strides)
                or int(publication[9]) != 0
            ):
                continue
            # may_download() has closed its duplicated FDs. Original native
            # strides describe modifier planes, not the packed CPU rowstride.
            state["native_strides"] = list(strides)
            state["published_fd_count"] = 0
        if (
            emitted_wid != wid or (x, y) != (0, 0) or depth != 32
            or width <= 0 or height <= 0
        ):
            continue
        pending[wid] = {
            **state, "phase": "published", "kind": kind,
            "publication_line": number, "logical_size": [width, height],
            "published_origin": [x, y], "depth": depth,
            "pixel_format": pixel_format,
        }
    return records


def decode_seccomp_evidence(client_log: str, *, hardware: bool) -> dict[str, Any]:
    """Require successful default-filter installation, not merely its intent log."""
    policies = list(re.finditer(r"installing decode thread seccomp policy with action=([^\s]+)", client_log))
    installed = list(re.finditer(r"seccomp installed=True", client_log))
    if (len(policies) != 1 or len(installed) != 1
            or policies[0][1] != "errno" or policies[0].start() >= installed[0].start()):
        raise LabFailure("client did not prove one installed default errno decode filter")
    tail = client_log[installed[0].end():]
    if any(message in client_log for message in (
        "seccomp module is not available", "Error installing decode thread seccomp filter",
        "seccomp installed=False",
    )):
        raise LabFailure("client decode filter was unavailable or failed")
    frames = len(re.findall(r"libva decoded h264\s+[1-9][0-9]* bytes into", tail))
    if hardware:
        created = re.search(r"paint_with_video_decoder: new libva\('h264'", tail)
        decoded = re.search(r"libva decoded h264\s+[1-9][0-9]* bytes into", tail)
        if not created or not decoded or created.start() >= decoded.start():
            raise LabFailure("libva did not create and decode H.264 after filter installation")
        if any(message in tail for message in ("invalid encoding:", "failed to create libva", "not_available")):
            raise LabFailure("filtered client lost a decoder or entered an invalid-encoding loop")
    return {"action": policies[0][1], "installed": True, "post_filter_libva_frames": frames}


def physical_libva_seccomp_probe(client: str, directory: Path, *, driver: str, render_node: Path) -> None:
    for action in ("errno", "log"):
        result = write_command_output(
            client,
            ["env", f"LIBVA_DRIVER_NAME={driver}", f"XPRA_LIBVA_DEVICE={render_node}",
             "strace", "-f", "-qq", "-o", f"/artifacts/client-libva-seccomp-{action}.strace",
             XPRA_PYTHON, "/opt/xpra-fork-maintenance/libva_seccomp_probe.py", action],
            directory / f"client-libva-seccomp-{action}.log",
        )
        records = [line.removeprefix("libva-seccomp-probe=")
                   for line in result.stdout.splitlines() if line.startswith("libva-seccomp-probe=")]
        if len(records) != 1:
            raise LabFailure("physical libva/seccomp probe returned no unique result")
        record = json.loads(records[0])
        if (record.get("schema") != 1 or record.get("action") != action
                or record.get("default_action") != "errno"
                or record.get("open_denied") is not (action == "errno")
                or record.get("decoded_frames", 0) < 10 or record.get("late_cleanup") is not True):
            raise LabFailure("physical libva/seccomp probe did not prove filtered decode/cleanup")


def inspect_logs(directory: Path) -> dict[str, Any]:
    for filename in ("server.stdout", "server.stderr", "client.stdout", "client.stderr",
                     "client.detach.stdout", "client.detach.stderr", "client.ssh-master.stdout",
                     "client.ssh-master.stderr", "server.sshd.stdout", "server.sshd.stderr"):
        path = directory / filename
        if path.is_file() and (problems := shutdown_fixture.unexpected_failures(
                directory.name, filename, path.read_bytes(), runtime_audit.failures)):
            raise LabFailure(f"unexpected runtime failure in {filename}: {','.join(problems)}")
    server_log = "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in (directory / "server.stdout", directory / "server.stderr")
        if path.is_file()
    )
    client_log = "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in (directory / "client.stdout", directory / "client.stderr")
        if path.is_file()
    )
    zed_log = (
        (directory / "zed.stderr").read_text(encoding="utf-8", errors="replace")
        if (directory / "zed.stderr").is_file()
        else ""
    )
    empty_commit_pattern = re.compile(wayland_commit_damage_pattern(empty=True))
    nonempty_commit_pattern = re.compile(wayland_commit_damage_pattern(empty=False))
    commit_lines = server_log.splitlines()
    rgb_error_lines = [
        line
        for line in server_log.splitlines()
        if "no compatible rgb format" in line
        or "failed to create data packet" in line
        or "rgb_reformat" in line
        and "Error" in line
    ]
    paint_error_lines = [
        line
        for line in client_log.splitlines()
        if "Error painting" in line or "decoding error" in line or "paint error" in line
    ]
    initial_data_error_lines = [
        line
        for line in server_log.splitlines()
        if "Error: in " in line and ".send_initial_data" in line
    ]
    h264_negotiation_match = re.search(
        r"^.*do_set_client_properties\(.*encoding\.full_csc_modes.*'h264'.*$",
        server_log,
        re.MULTILINE,
    )
    h264_steady_log = (
        server_log[h264_negotiation_match.start() :]
        if h264_negotiation_match
        else server_log
    )
    h264_pre_negotiation_log = (
        server_log[: h264_negotiation_match.start()] if h264_negotiation_match else ""
    )

    def h264_errors(log: str) -> list[str]:
        return [
            line
            for line in log.splitlines()
            if "client does not support any csc modes with h264" in line
            or "no common encodings found" in line
            or "no video pipeline options found" in line
            or "failed to create data packet" in line
            or "failed to encode h264 frame" in line
            or "h264 video compression failed" in line
        ]

    h264_error_lines = h264_errors(h264_steady_log)
    h264_pre_negotiation_error_lines = h264_errors(h264_pre_negotiation_log)
    renderer_match = re.search(r"OpenGL [^\n]+ enabled on '([^']+)'", client_log)
    # The hardened client (upstream #4962, PR_SET_DUMPABLE=0) hides its fd
    # table and mappings from peers: bind its GPU use to its own libva log.
    libva_selections = re.findall(r"libva decode: selected (/dev/dri/\S+) \(([^\n]*)\)", client_log)
    property_lines = [
        line
        for line in server_log.splitlines()
        if "do_set_client_properties(" in line
        and "encodings.rgb_formats" in line
        and "RGBX" in line
    ]
    return {
        "cairo_paints": client_log.count("cairo._do_paint_rgb"),
        "client_draw_packets": client_log.count("draw_region("),
        "client_draw_regions": len(
            re.findall(r"draw_region\([^\n]+(?:rgb24|rgb32)", client_log)
        ),
        "client_successful_paints": len(
            re.findall(r"record_decode_time\((?:True|1),", client_log)
        ),
        "dmabuf_fourcc": sorted(
            set(
                re.findall(
                    r"capture_pixels: dmabuf[^\n]+format=(0x[0-9a-fA-F]+)", server_log
                )
            )
        ),
        "empty_wayland_commits": sum(
            bool(empty_commit_pattern.search(line)) for line in commit_lines
        ),
        "native_wayland_captures": parse_wayland_native_captures(server_log),
        "zed_frame": zed_frame(zed_log),
        "frame_alpha_states": parse_frame_alpha_states(server_log),
        "saved_packet_frame_states": parse_saved_packet_frame_states(server_log),
        "gtk_cairo_draws": client_log.count("cairo_draw: window size="),
        "gtk_draw_widgets": client_log.count("draw_widget("),
        "h264_draw_regions": len(re.findall(r"draw_region\([^\n]+h264", client_log)),
        "h264_libva_decodes": client_log.count("libva decoded h264"),
        "h264_nv12_paints": client_log.count(
            "do_video_paint('h264', ImageWrapper(NV12"
        ),
        "h264_per_window_negotiation_applied": bool(h264_negotiation_match),
        "h264_pipeline_errors": h264_error_lines[-20:],
        "h264_pre_negotiation_errors": h264_pre_negotiation_error_lines[-20:],
        "opengl_renderer": renderer_match.group(1) if renderer_match else "",
        "client_libva_devices": sorted({device for device, _vendor in libva_selections}),
        "client_libva_vendors": sorted({vendor for _device, vendor in libva_selections}),
        "opengl_presentations": client_log.count("do_present_fbo("),
        "opengl_rgb_paints": len(
            re.findall(r"\.do_paint_rgb\(rgb,\s*(?:RGB|BGR)", client_log)
        ),
        "nonempty_wayland_commits": sum(
            bool(nonempty_commit_pattern.search(line)) for line in commit_lines
        ),
        "paint_errors": paint_error_lines[-20:],
        "rgb_encode_errors": rgb_error_lines[-20:],
        "rgb_encodes": server_log.count("rgb_encode using"),
        "mmap_windows": len(re.findall(r"encoding_totals for [^\n]*'mmap': \[[1-9]", server_log)),
        "rgbx_to_bgrx_conversions": server_log.count("argb_swap: rgbx_to_bgrx"),
        "rgbx_window_properties": property_lines,
        "server_initial_data_errors": initial_data_error_lines[-20:],
        "server_logging_errors": server_log.count("--- Logging error ---"),
        "rgbx_images": server_log.count("DMABufImageWrapper(0x34325258"),
        "transparency_false_mentions": server_log.count(
            "encoding.transparency': False"
        ),
        "transparency_true_mentions": server_log.count("encoding.transparency': True"),
        "wayland_protocol": {
            "ack_configure": zed_log.count("ack_configure"),
            "commits": zed_log.count(".commit("),
            # Mesa before 26 reports a completely new picture with the older request
            "damage": len(re.findall(r"wl_surface#\d+\.damage(?:_buffer)?\(", zed_log)),
        },
    }


VA_TRACE_LINE_RE = re.compile(
    r"^\[(?P<timestamp>\d+\.\d+)\]"
    r"\[ctx\s+(?P<context>none|0x[0-9a-fA-F]+)\](?P<body>.*)$"
)
VA_CONTEXT_PROFILE_RE = re.compile(
    r"profile\s*=\s*\d+,\s*(VAProfile\w+)\s+"
    r"entrypoint\s*=\s*\d+,\s*(VAEntrypoint\w+)"
)
VA_PICTURE_CALL_RE = re.compile(r"=+va_Trace(Begin|Render|End)Picture\b")
VA_PICTURE_RESULT_RE = re.compile(
    r"=+va(Begin|Render|End)Picture ret = (VA_STATUS_[A-Z_]+)"
)
H264_PROCESS_DRAW_RE = re.compile(
    r"(?m)^.*?process_draw:\s+(?P<payload_bytes>\d+)\s+"
    r"(?:<class '[^']+'>|bytes)\s+for window\s+(?P<window_id>\d+),\s+"
    r"sequence\s+(?P<sequence>\d+),\s+"
    r"(?P<width>\d+)x(?P<height>\d+)\s+at\s+"
    r"(?P<x>-?\d+),(?P<y>-?\d+)\s+using\s+"
    r"(?P<encoding>[\w-]+)\s+encoding with options="
    r"typedict\((?P<options>\{.*\})\)$"
)
H264_DRAW_REGION_RE = re.compile(
    r"(?m)^.*?draw_region\("
    r"(?P<x>-?\d+),\s*(?P<y>-?\d+),\s*"
    r"(?P<width>\d+),\s*(?P<height>\d+),\s*"
    r"(?P<encoding>[\w-]+),\s*(?P<payload_bytes>\d+) bytes,\s*"
    r"(?P<stride>\d+),\s*typedict\((?P<options>\{.*\})\),\s*"
    r"(?P<callbacks>\[[^\n]*\])\)$"
)
H264_DECODE_CALLBACK_RE = re.compile(
    r"(?:\[|,\s*)<function WindowDraw\._do_draw\.<locals>\.record_decode_time at "
    r"(?P<callback>0x[0-9a-fA-F]+)>(?=,|\])"
)
H264_ACK_RE = re.compile(
    r"(?m)^.*?sending ack: \('window-ack',\s*"
    r"(?P<window_id>\d+),\s*(?P<width>\d+),\s*(?P<height>\d+),\s*"
    r"(?P<sequence>\d+),"
)


def parse_va_contexts(directory: Path, prefix: str) -> dict[str, Any]:
    """Parse successful VA picture transactions without mixing trace files."""
    paths = sorted(directory.glob(f"{prefix}.*"))
    contexts: list[dict[str, Any]] = []
    for path in paths:
        active: dict[str, dict[str, Any]] = {}
        generations: dict[str, int] = {}
        transactions: dict[str, dict[str, Any]] = {}
        creating: dict[str, Any] | None = None
        pending_picture_call: tuple[str, str] | None = None
        trace = path.read_bytes().decode("utf-8", errors="ignore").replace("\0", "")
        for raw_line in trace.splitlines():
            line_match = VA_TRACE_LINE_RE.match(raw_line)
            if not line_match:
                continue
            context_id = line_match.group("context")
            body = line_match.group("body")
            if "va_TraceCreateContext" in body:
                generation = generations.get(context_id, 0) + 1
                generations[context_id] = generation
                creating = {
                    "begin_successes": 0,
                    "completed_frames": 0,
                    "context": context_id,
                    "created": False,
                    "end_successes": 0,
                    "entrypoint": "",
                    "file": path.name,
                    "generation": generation,
                    "height": 0,
                    "incomplete_frames": 0,
                    "profile": "",
                    "render_successes": 0,
                    "width": 0,
                }
                contexts.append(creating)
                active[context_id] = creating
            elif creating is not None:
                profile_match = VA_CONTEXT_PROFILE_RE.search(body)
                if profile_match:
                    creating["profile"], creating["entrypoint"] = profile_match.groups()
                width_match = re.match(r"\s*width\s*=\s*(\d+)", body)
                height_match = re.match(r"\s*height\s*=\s*(\d+)", body)
                if width_match:
                    creating["width"] = int(width_match.group(1))
                if height_match:
                    creating["height"] = int(height_match.group(1))
                if "vaCreateContext ret =" in body:
                    creating["created"] = "VA_STATUS_SUCCESS" in body
                    creating = None

            call_match = VA_PICTURE_CALL_RE.search(body)
            if call_match:
                operation = call_match.group(1).lower()
                pending_picture_call = (operation, context_id)
                if operation == "begin":
                    previous = transactions.get(context_id)
                    if previous and previous["begin"] and not previous["end"]:
                        active[context_id]["incomplete_frames"] += 1
                    transactions[context_id] = {
                        "begin": False,
                        "end": False,
                        "render_successes": 0,
                    }

            result_match = VA_PICTURE_RESULT_RE.search(body)
            if not result_match or pending_picture_call is None:
                continue
            operation = result_match.group(1).lower()
            status = result_match.group(2)
            pending_operation, pending_context = pending_picture_call
            pending_picture_call = None
            if operation != pending_operation:
                continue
            record = active.get(pending_context)
            transaction = transactions.get(pending_context)
            if record is None or transaction is None or status != "VA_STATUS_SUCCESS":
                continue
            record[f"{operation}_successes"] += 1
            if operation == "begin":
                transaction["begin"] = True
            elif operation == "render":
                transaction["render_successes"] += 1
            else:
                transaction["end"] = True
                if transaction["begin"] and transaction["render_successes"] > 0:
                    record["completed_frames"] += 1
                else:
                    record["incomplete_frames"] += 1
                transactions.pop(pending_context, None)

        for context_id, transaction in transactions.items():
            if transaction["begin"] and context_id in active:
                active[context_id]["incomplete_frames"] += 1
    return {
        "contexts": contexts,
        "files": [path.name for path in paths],
    }


def h264_packet_streams(
    updates: dict[str, Any],
    *,
    allow_alpha_gaps: bool = False,
    allow_lossless_rgb_edges: bool = False,
    allow_window_resize_gaps: bool = False,
) -> list[dict[str, Any]]:
    alpha_mode = allow_alpha_gaps
    edge_mode = allow_lossless_rgb_edges
    window_id = _exact_int(updates.get("window_id"), positive=True)
    packets_by_sequence = {
        int(update["sequence"]): update
        for update in updates["updates"]
        if _exact_int(update.get("sequence"), positive=True) is not None
    }

    def sequence_gap_is_edges(previous: dict[str, Any], packet: dict[str, Any]) -> bool:
        previous_sequence = int(previous["sequence"])
        sequence = int(packet["sequence"])
        if sequence == previous_sequence + 1:
            return True
        if sequence <= previous_sequence + 1:
            return False
        owned_intermediate = list(range(previous_sequence + 1, sequence))
        if not edge_mode:
            return False
        window_size = _packet_window_size(packet)
        if window_size is None:
            return False
        if (
            _packet_window_size(previous) != window_size
            and not allow_window_resize_gaps
        ):
            return False
        return all(
            intermediate in packets_by_sequence
            and (
                _lossless_rgb_edge_kind(packets_by_sequence[intermediate]) is not None
                or alpha_mode
                and _alpha_safe_packet(packets_by_sequence[intermediate])
                or allow_window_resize_gaps
                and _safe_h264_context_gap(packets_by_sequence[intermediate])
            )
            for intermediate in owned_intermediate
        )

    packets = sorted(
        (update for update in updates["updates"] if update.get("encoding") == "h264"),
        key=lambda update: int(update["sequence"]),
    )
    grouped: list[list[dict[str, Any]]] = []
    for packet in packets:
        options = packet.get("options", {})
        start_stream = not grouped
        if grouped:
            previous = grouped[-1][-1]
            previous_frame = previous.get("options", {}).get("frame")
            frame = options.get("frame")
            start_stream = (
                not sequence_gap_is_edges(previous, packet)
                or (int(packet["w"]), int(packet["h"]))
                != (int(previous["w"]), int(previous["h"]))
                or h264_encoded_size(packet) != h264_encoded_size(previous)
                or frame == 0
                or (
                    isinstance(frame, int)
                    and isinstance(previous_frame, int)
                    and frame != previous_frame + 1
                )
            )
        if start_stream:
            grouped.append([packet])
        else:
            grouped[-1].append(packet)

    streams: list[dict[str, Any]] = []
    for packets_in_stream in grouped:
        first = packets_in_stream[0]
        sequences = [int(packet["sequence"]) for packet in packets_in_stream]
        frames = [
            packet.get("options", {}).get("frame") for packet in packets_in_stream
        ]
        width = int(first["w"])
        height = int(first["h"])
        encoded_width, encoded_height = h264_encoded_size(first)
        damage_times: list[int] = []
        if window_id is not None:
            for packet in packets_in_stream:
                location = _saved_update_group_location(packet, window_id)
                if location is None:
                    damage_times = []
                    break
                damage_times.append(int(location[0]))
        transport_sequences = list(range(sequences[0], sequences[-1] + 1))
        interleaved_edge_sequences = [
            sequence
            for sequence in transport_sequences
            if sequence not in sequences
            and sequence in packets_by_sequence
            and _lossless_rgb_edge_kind(packets_by_sequence[sequence]) is not None
        ]
        interleaved_alpha_sequences = [
            sequence
            for sequence in transport_sequences
            if sequence not in sequences
            and sequence in packets_by_sequence
            and _alpha_safe_packet(packets_by_sequence[sequence])
        ]
        streams.append(
            {
                "coded_size": [width, height],
                "encoded_size": [encoded_width, encoded_height],
                "contiguous_frames": frames == list(range(len(frames))),
                "contiguous_sequences": all(
                    sequence_gap_is_edges(previous, packet)
                    for previous, packet in pairwise(packets_in_stream)
                ),
                "damage_span_ms": (
                    max(damage_times) - min(damage_times) if damage_times else 0
                ),
                "first_sequence": sequences[0],
                "interleaved_alpha_sequences": interleaved_alpha_sequences,
                "interleaved_edge_sequences": interleaved_edge_sequences,
                "last_sequence": sequences[-1],
                "packet_count": len(packets_in_stream),
                "pixel_count": len(packets_in_stream) * width * height,
                "packet_sequences": sequences,
                "positive_payloads": all(
                    int(packet.get("payload_bytes", -1)) > 0
                    for packet in packets_in_stream
                ),
                "starts_with_idr": (
                    first.get("options", {}).get("frame") == 0
                    and first.get("options", {}).get("type") == "IDR"
                ),
                "surface_size": [
                    (encoded_width + 15) // 16 * 16,
                    (encoded_height + 15) // 16 * 16,
                ],
                "transport_sequences": transport_sequences,
            }
        )
    return streams


def h264_encoded_size(packet: dict[str, Any]) -> tuple[int, int]:
    """Return the dimensions actually submitted to the video codec."""
    coded_size = (int(packet["w"]), int(packet["h"]))
    scaled_size = packet.get("options", {}).get("scaled_size")
    if not isinstance(scaled_size, (tuple, list)) or len(scaled_size) != 2:
        return coded_size
    if not all(
        isinstance(value, int) and not isinstance(value, bool) and value > 0
        for value in scaled_size
    ):
        return coded_size
    return int(scaled_size[0]), int(scaled_size[1])


def _context_key(context: dict[str, Any]) -> tuple[str, str, int]:
    return (
        str(context["file"]),
        str(context["context"]),
        int(context["generation"]),
    )


def _eligible_va_contexts(
    contexts: list[dict[str, Any]],
    surface_size: tuple[int, int],
    entrypoints: set[str],
) -> list[dict[str, Any]]:
    width, height = surface_size
    return [
        context
        for context in contexts
        if context["created"]
        and context["profile"].startswith("VAProfileH264")
        and context["entrypoint"] in entrypoints
        and [context["width"], context["height"]] == [width, height]
        and context["incomplete_frames"] == 0
    ]


def preceding_h264_streams(
    history: dict[str, Any] | None,
    production: dict[str, Any],
) -> list[dict[str, Any]]:
    """Return the window's H.264 streams which ended before the bound production packets.

    A later client configuration may clean the video context after the server has
    already sent a short stream (`cancel_damage` resets the encoder so that the
    refresh starts from a key frame). Those frames went through an earlier VA
    context of the same surface size, which the production interval excludes.
    """
    if not isinstance(history, dict) or history is production:
        return []
    production_sequences = [
        sequence
        for packet in production.get("updates", ())
        if isinstance(packet, dict)
        and (sequence := _exact_int(packet.get("sequence"), positive=True)) is not None
    ]
    if not production_sequences:
        return []
    first = min(production_sequences)
    earlier = [
        packet
        for packet in history.get("updates", ())
        if isinstance(packet, dict)
        and packet.get("encoding") == "h264"
        and (sequence := _exact_int(packet.get("sequence"), positive=True)) is not None
        and sequence < first
    ]
    if not earlier:
        return []
    return h264_packet_streams({"updates": earlier, "window_id": history.get("window_id")})


def _account_preceding_contexts(
    contexts: list[dict[str, Any]],
    preceding: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Assign every earlier stream its own context with exactly its frame count.

    This is all or nothing: an earlier stream which is not structurally complete,
    or has no distinct exact context, leaves every context in the production
    accounting, so the frame totals still fail closed.
    """
    remaining = list(contexts)
    accounted: list[dict[str, Any]] = []
    for stream in preceding:
        if not (
            stream["contiguous_frames"]
            and stream["contiguous_sequences"]
            and stream["positive_payloads"]
            and stream["starts_with_idr"]
        ):
            return list(contexts), []
        frames = int(stream["packet_count"])
        match = next(
            (context for context in remaining if int(context["completed_frames"]) == frames),
            None,
        )
        if match is None:
            return list(contexts), []
        remaining.remove(match)
        accounted.append(match)
    return remaining, accounted


def cancelled_h264_encoders(log: str) -> list[dict[str, Any]]:
    """Return the encoders of which the server log shows every frame as cancelled.

    `cancel_damage` may come while the first frame of a stream is still being encoded.
    That frame is never sent, and a new encoder starts from a key frame.
    The server may close the old encoder only after it has created the new one. One thread encodes, so every
    frame belongs to the encoder created last, and its number has to show that.
    """
    result: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    consecutive = True
    unclosed = 0

    def finish() -> None:
        if current and consecutive and current["frames"] and current["frames"] == current["cancelled"]:
            result.append(current)

    for line in log.splitlines():
        if match := re.search(r"libva H\.264 encoder create: \d+x\d+ surface=(\d+)x(\d+) ", line):
            finish()
            current = {"surface_size": (int(match[1]), int(match[2])), "frames": 0, "cancelled": 0}
            consecutive = True
            unclosed += 1
        elif "libva encoder close context " in line:
            unclosed = max(0, unclosed - 1)
            if not unclosed:
                finish()
                current = None
        elif current is None:
            continue
        elif match := re.search(r"libva encoded \d+x\d+ frame (\d+) as ", line):
            current["frames"] += 1
            consecutive = consecutive and int(match[1]) == current["frames"]
        elif re.search(r"make_data_packet: no data for window \d+ with sequence=\d+: cancelled after encoding$", line):
            current["cancelled"] += 1
    return result


def match_h264_production_stream(
    updates: dict[str, Any],
    server_trace: dict[str, Any],
    client_trace: dict[str, Any],
    *,
    allow_alpha_gaps: bool = False,
    allow_lossless_rgb_edges: bool = False,
    allow_terminal_server_frame: bool = False,
    allow_window_resize_gaps: bool = False,
    closed_window_sequence: int | None = None,
    preceding_streams: list[dict[str, Any]] | None = None,
    cancelled_encoders: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    streams = h264_packet_streams(
        updates,
        allow_alpha_gaps=allow_alpha_gaps,
        allow_lossless_rgb_edges=allow_lossless_rgb_edges,
        allow_window_resize_gaps=allow_window_resize_gaps,
    )
    candidates = [
        {
            **stream,
            "client_contexts": [],
            "complete": False,
            "server_contexts": [],
            "structurally_complete": bool(
                stream["contiguous_frames"]
                and stream["contiguous_sequences"]
                and stream["positive_payloads"]
                and stream["starts_with_idr"]
            ),
        }
        for stream in streams
    ]
    candidates_by_size: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for candidate in candidates:
        surface_size = tuple(int(value) for value in candidate["surface_size"])
        candidates_by_size.setdefault(surface_size, []).append(candidate)
    for surface_size, grouped_candidates in candidates_by_size.items():
        server_matches = _eligible_va_contexts(
            server_trace["contexts"],
            surface_size,
            {"VAEntrypointEncSlice", "VAEntrypointEncSliceLP"},
        )
        client_matches = _eligible_va_contexts(
            client_trace["contexts"],
            surface_size,
            {"VAEntrypointVLD"},
        )
        preceding = [
            stream
            for stream in preceding_streams or ()
            if tuple(int(value) for value in stream["surface_size"]) == surface_size
        ]
        server_matches, server_preceding = _account_preceding_contexts(server_matches, preceding)
        client_matches, client_preceding = _account_preceding_contexts(client_matches, preceding)
        if preceding and not (server_preceding and client_preceding):
            # account for both sides or neither: the totals below then fail closed
            server_matches = [*server_matches, *server_preceding]
            client_matches = [*client_matches, *client_preceding]
            server_preceding = client_preceding = []
        server_cancelled = []
        for encoder in cancelled_encoders or ():
            context = next((context for context in server_matches if encoder["surface_size"] == surface_size
                            and context["completed_frames"] == encoder["frames"]), None)
            if context is not None:
                server_matches.remove(context)
                server_cancelled.append(context)
        expected_frames = sum(
            int(candidate["packet_count"]) for candidate in grouped_candidates
        )
        server_frames = sum(
            int(context["completed_frames"]) for context in server_matches
        )
        client_frames = sum(
            int(context["completed_frames"]) for context in client_matches
        )
        server_frames_match = server_frames == expected_frames
        if allow_terminal_server_frame:
            server_frames_match = server_frames in {
                expected_frames,
                expected_frames + 1,
            }
        after_close = any(
            candidate["last_sequence"] == closed_window_sequence for candidate in grouped_candidates
        )
        client_frames_match = client_frames == expected_frames - int(after_close)
        group_complete = bool(
            all(candidate["structurally_complete"] for candidate in grouped_candidates)
            and server_matches
            # the client never made a decoder for a stream of which it refused the only frame:
            and (client_matches or (after_close and expected_frames == 1))
            and server_frames_match
            and client_frames_match
        )
        for candidate in grouped_candidates:
            candidate["client_contexts"] = client_matches
            candidate["client_completed_frames"] = client_frames
            candidate["complete"] = group_complete
            candidate["expected_packet_frames"] = expected_frames
            candidate["server_contexts"] = server_matches
            candidate["server_completed_frames"] = server_frames
            candidate["preceding_server_contexts"] = server_preceding
            candidate["preceding_client_contexts"] = client_preceding
            candidate["cancelled_server_contexts"] = server_cancelled
            candidate["terminal_server_frame_untransmitted"] = bool(
                allow_terminal_server_frame
                and server_frames == expected_frames + 1
            )
            candidate["client_frame_after_window_close"] = after_close and client_frames_match
    complete = [candidate for candidate in candidates if candidate["complete"]]
    selected = max(
        (candidate for candidate in complete if candidate["client_contexts"]),
        key=lambda candidate: (
            int(candidate["packet_count"]),
            -int(candidate["first_sequence"]),
        ),
        default=None,
    )
    production_keys = set()
    for candidate in complete:
        production_keys.update(
            _context_key(context)
            for context in (
                *candidate["server_contexts"],
                *candidate["client_contexts"],
                *candidate.get("preceding_server_contexts", ()),
                *candidate.get("preceding_client_contexts", ()),
                *candidate["cancelled_server_contexts"],
            )
        )
    all_contexts = [*server_trace["contexts"], *client_trace["contexts"]]
    selftest_contexts = [
        context
        for context in all_contexts
        if _context_key(context) not in production_keys
        and context["profile"].startswith("VAProfileH264")
        and [context["width"], context["height"]] == [128, 128]
        and context["completed_frames"] == 5
    ]
    unmatched_contexts = [
        context
        for context in all_contexts
        if _context_key(context) not in production_keys
        and context not in selftest_contexts
    ]
    return {
        "all_streams_proven": bool(candidates)
        and len(complete) == len(candidates),
        "candidates": candidates,
        "complete_streams": complete,
        "matched_stream": selected,
        "production_proven": selected is not None,
        "selftest_contexts": selftest_contexts,
        "unmatched_contexts": unmatched_contexts,
    }


def h264_frame_after_window_close(directory: Path, updates: dict[str, Any]) -> int | None:
    """Return the sequence of the last frame if the client had closed the window before it came.

    A program may close its window while the server encodes one more frame.
    The client refuses that frame with "window not found", so its decoder never sees it.
    """
    packets = updates.get("updates")
    window_id = _exact_int(updates.get("window_id"), positive=True)
    log_path = directory / "client.stdout"
    if not isinstance(packets, list) or not packets or window_id is None or not log_path.is_file():
        return None
    client_log = log_path.read_text(encoding="utf-8", errors="replace")
    closed = list(re.finditer(rf"(?m)^.*? destroy_window\({window_id}#x, ", client_log))
    if len(closed) != 1:
        return None
    late = [
        match for match in H264_PROCESS_DRAW_RE.finditer(client_log, closed[0].end())
        if int(match.group("window_id")) == window_id
    ]
    if [match.group("encoding") for match in late].count("h264") != 1:
        return None
    if late[-1].group("encoding") != "h264":
        return None
    sent = [(packet.get("sequence"), packet.get("encoding")) for packet in packets[-len(late):]]
    if sent != [(int(match.group("sequence")), match.group("encoding")) for match in late]:
        return None
    interval = updates.get("h264_stimulus")
    if isinstance(interval, dict) and int(late[0].group("sequence")) <= int(interval["last_sequence"]):
        return None
    for match in late:
        refusal = (
            f"sending ack: ('window-ack', {window_id}, {match.group('width')}, {match.group('height')}, "
            f"{match.group('sequence')}, -2, 'window not found')"
        )
        if client_log.count(refusal, match.end()) != 1:
            return None
    return int(late[-1].group("sequence"))


def _typedict_literal(value: str) -> dict[str, Any]:
    try:
        parsed = ast.literal_eval(value)
    except (SyntaxError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _normalise_log_value(value: Any) -> Any:
    if isinstance(value, (tuple, list)):
        return [_normalise_log_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _normalise_log_value(item) for key, item in value.items()}
    return value


def _h264_nonoverlapping_edge_ack(
    client_log: str,
    ack: re.Match[str],
    saved: dict[str, Any],
    updates: dict[str, Any],
) -> bool:
    """Admit only an exactly bound codec edge which cannot overwrite the IDR."""
    sequence = int(ack.group("sequence"))
    packets = [packet for packet in updates["updates"] if packet.get("sequence") == sequence]
    if len(packets) != 1:
        return False
    edge = packets[0]
    geometry = _packet_geometry(edge)
    main = _packet_geometry(saved)
    if (
        not _lossless_rgb_edge_kind(edge)
        or geometry is None or main is None
        or _packet_window_size(edge) != _packet_window_size(saved)
        or edge["options"].get("backing-epoch") != saved["options"].get("backing-epoch")
    ):
        return False
    x, y, width, height = geometry
    mx, my, mw, mh = main
    if x < mx + mw and mx < x + width and y < my + mh and my < y + height:
        return False
    processes = [
        match for match in H264_PROCESS_DRAW_RE.finditer(client_log, 0, ack.start())
        if int(match.group("window_id")) == int(ack.group("window_id"))
        and int(match.group("sequence")) == sequence
    ]
    if len(processes) != 1:
        return False
    process = processes[0]
    return bool(
        int(ack.group("width")) == width and int(ack.group("height")) == height
        and tuple(int(process.group(key)) for key in ("x", "y", "width", "height")) == geometry
        and process.group("encoding") == edge["encoding"]
        and int(process.group("payload_bytes")) == edge["payload_bytes"]
        and _normalise_log_value(_typedict_literal(process.group("options")))
        == _normalise_log_value(edge["options"])
    )


def _h264_presentation_before_overwrite(
    client_log: str,
    ack: re.Match[str],
    saved: dict[str, Any],
    updates: dict[str, Any],
    backing_size: tuple[int, int] | None,
) -> tuple[bool, list[int]]:
    """Bind a complete GL swap to the acknowledged pixels, not just its window."""
    window_id = int(ack.group("window_id"))
    geometry = _packet_geometry(saved)
    if backing_size is None or geometry is None:
        return False, []
    # A GL presentation is synchronous on the UI thread. Do not borrow a swap
    # or completion from another presentation (including another window).
    headers = list(re.finditer(
        r"(?m)^.*?do_present_fbo\([^\n]+\) will blit (?P<rectangles>\[[^\n]*\])$",
        client_log[ack.end():],
    ))
    for index, header in enumerate(headers):
        start = ack.end() + header.end()
        end = ack.end() + headers[index + 1].start() if index + 1 < len(headers) else len(client_log)
        swaps = list(re.finditer(
            r"(?m)^.*?\b(?P<count>\d+)\.do_gl_show\("
            r"(?P<backing>GLDrawingArea\((?P<window_id>\d+), \((?P<w>\d+), (?P<h>\d+)\)\))"
            r"\) swapping buffers now$",
            client_log[start:end],
        ))
        if not any(int(swap.group("window_id")) == window_id for swap in swaps):
            continue
        if len(swaps) != 1:
            return False, []
        swap = swaps[0]
        # The numeric prefix is the rectangle count, NOT the Xpra window ID.
        if (int(swap.group("w")), int(swap.group("h"))) != backing_size:
            return False, []
        completions = list(re.finditer(
            rf"(?m)^.*?{re.escape(swap.group('backing'))}\.do_present_fbo\(\) done$",
            client_log[start + swap.end():end],
        ))
        if len(completions) != 1:
            return False, []
        try:
            rectangles = ast.literal_eval(header.group("rectangles"))
        except (SyntaxError, ValueError):
            return False, []
        if (
            not isinstance(rectangles, list) or not rectangles
            or len(rectangles) != int(swap.group("count"))
            or any(
                not isinstance(rect, (tuple, list)) or len(rect) != 4
                or any(_exact_int(value) is None for value in rect)
                or min(rect[:2]) < 0 or min(rect[2:]) <= 0
                or rect[0] + rect[2] > backing_size[0] or rect[1] + rect[3] > backing_size[1]
                for rect in rectangles
            )
        ):
            return False, []
        x, y, width, height = geometry
        # render_planar_update uses a bottom-origin GL viewport. The backing
        # can be larger than the source viewport in a tiled client window.
        y = backing_size[1] - y - height
        if y < 0 or x + width > backing_size[0]:
            return False, []
        if not any(
            rx <= x and ry <= y and rx + rw >= x + width and ry + rh >= y + height
            for rx, ry, rw, rh in rectangles
        ):
            return False, []
        done = start + swap.end() + completions[0].end()
        edges = []
        for later_ack in H264_ACK_RE.finditer(client_log, ack.end(), done):
            if int(later_ack.group("window_id")) != window_id:
                continue
            # An ACK follows the actual UI paint. A queued process_draw alone
            # is not an overwrite. Only exact nonoverlapping lossless edges
            # may paint before this swap; unknown, repeated or overlapping ACKs
            # fail closed even if a later screenshot happens to look correct.
            sequence = int(later_ack.group("sequence"))
            if sequence in edges or not _h264_nonoverlapping_edge_ack(client_log, later_ack, saved, updates):
                return False, edges
            edges.append(sequence)
        return True, edges
    return False, []


# how many exact frames of the matched stream may be painted over before one of
# them reaches a GL presentation: the first decode includes the hardware decoder
# setup, so the frames queued behind it are painted in the same UI iteration
H264_PRESENTATION_SUPERSEDE_LIMIT = 8


def _h264_packet_chain_fields(
    client_log: str,
    saved: dict[str, Any],
    window_id: int,
    *,
    first_in_stream: bool,
) -> dict[str, Any]:
    """Bind one saved H.264 packet to its client draw, decode, paint and ACK."""
    sequence = int(saved["sequence"])
    process_matches = [
        match
        for match in H264_PROCESS_DRAW_RE.finditer(client_log)
        if int(match.group("window_id")) == window_id
        and int(match.group("sequence")) == sequence
        and match.group("encoding") == "h264"
    ]
    if len(process_matches) != 1:
        return {
            "process_draw_matches": len(process_matches),
            "reason": "production packet does not have one client process_draw event",
            "sequence": sequence,
        }
    process_match = process_matches[0]
    next_process = next(
        (
            match
            for match in H264_PROCESS_DRAW_RE.finditer(
                client_log,
                process_match.end(),
            )
            if int(match.group("window_id")) == window_id
        ),
        None,
    )
    draw_matches = [
        match
        for match in H264_DRAW_REGION_RE.finditer(
            client_log,
            process_match.end(),
            next_process.start() if next_process else len(client_log),
        )
        if match.group("encoding") == "h264"
    ]
    draw_match = draw_matches[0] if len(draw_matches) == 1 else None
    saved_options = _normalise_log_value(saved.get("options", {}))
    process_options = _normalise_log_value(
        _typedict_literal(process_match.group("options"))
    )
    packet_fields_match = bool(
        int(process_match.group("payload_bytes")) == int(saved["payload_bytes"])
        and int(process_match.group("width")) == int(saved["w"])
        and int(process_match.group("height")) == int(saved["h"])
        and int(process_match.group("x")) == int(saved["x"])
        and int(process_match.group("y")) == int(saved["y"])
        and all(
            process_options.get(key) == value for key, value in saved_options.items()
        )
    )
    draw_fields_match = False
    callback = ""
    if draw_match:
        # The complete client stack brackets the ACK callback with backing-
        # lifetime callbacks. Its position is not identity; require exactly one
        # real decode callback and retain its address through paint and ACK.
        decode_callbacks = H264_DECODE_CALLBACK_RE.findall(draw_match.group("callbacks"))
        if len(decode_callbacks) == 1:
            callback = decode_callbacks[0]
        draw_options = _normalise_log_value(
            _typedict_literal(draw_match.group("options"))
        )
        draw_fields_match = bool(
            callback
            and int(draw_match.group("payload_bytes")) == int(saved["payload_bytes"])
            and int(draw_match.group("width")) == int(saved["w"])
            and int(draw_match.group("height")) == int(saved["h"])
            and int(draw_match.group("x")) == int(saved["x"])
            and int(draw_match.group("y")) == int(saved["y"])
            and all(
                draw_options.get(key) == value for key, value in saved_options.items()
            )
        )

    width = int(saved["w"])
    height = int(saved["h"])
    encoded_width, encoded_height = h264_encoded_size(saved)
    payload_bytes = int(saved["payload_bytes"])
    search_start = draw_match.end() if draw_match else process_match.end()
    paint_match = (
        re.search(
            rf"(?m)^.*?do_video_paint\('h264',\s*"
            rf"ImageWrapper\(NV12:\(0, 0, {encoded_width}, {encoded_height},[^\n]+"
            rf"record_decode_time at {re.escape(callback)}>",
            client_log[search_start:],
        )
        if callback
        else None
    )
    paint_position = search_start + paint_match.start() if paint_match else -1
    paint_end = search_start + paint_match.end() if paint_match else search_start
    decoder_choice_match = re.search(
        r"choose_decoder\([^\n]*\)=libva\(YUV420P - h264\)",
        client_log[search_start:paint_position] if paint_position >= 0 else "",
    )
    decoder_instance_match = re.search(
        rf"paint_with_video_decoder: new libva\('h264',\s*"
        rf"{encoded_width},\s*{encoded_height},\s*'YUV420P'\)",
        client_log[search_start:paint_position] if paint_position >= 0 else "",
    )
    libva_decode_match = re.search(
        rf"libva decoded h264\s+{payload_bytes} bytes into "
        rf"{encoded_width}x{encoded_height} NV12\b",
        client_log[search_start:paint_position] if paint_position >= 0 else "",
    )
    # The UI thread runs one paint callback at a time, and each one logs its GL
    # render, its decode success and its ACK in that order; other threads only
    # interleave lines. Several frames can be decoded before the first of them
    # is painted, so the first decode success after this packet's decode may
    # belong to an earlier frame. Bind backwards from this packet's own ACK,
    # whose decode time the decode success line repeats.
    ack_matches = [
        match
        for match in H264_ACK_RE.finditer(client_log, paint_end)
        if int(match.group("window_id")) == window_id
        and int(match.group("sequence")) == sequence
        and int(match.group("width")) == width
        and int(match.group("height")) == height
    ] if paint_match else []
    ack_match = ack_matches[0] if len(ack_matches) == 1 else None
    ack_position = ack_match.start() if ack_match else -1
    decode_success_match = None
    decode_success_start = decode_success_end = paint_end
    if ack_match:
        ack_decode_time = re.match(r"\s*(\d+),", client_log[ack_match.end():])
        records = list(re.finditer(
            r"(?m)^.*?record_decode_time\([^\n]*$",
            client_log[paint_end:ack_position],
        ))
        if ack_decode_time and records:
            # draw.py logs the decode time truncated to 0.1 ms:
            decode_ms = int(int(ack_decode_time.group(1)) / 100) / 10.0
            decode_success_match = re.search(
                rf"record_decode_time\((?:True|1),[^\n]*\) "
                rf"wid=0x{window_id:x}, h264: {width}x{height}, {re.escape(str(decode_ms))}ms$",
                records[-1].group(0),
            )
            if decode_success_match:
                decode_success_start = paint_end + records[-1].start()
                decode_success_end = paint_end + records[-1].end()
    # the render of the same callback: the last one before the decode success,
    # with no other callback's decode success in between
    renders = list(re.finditer(
        rf"(?m)^.*?GLDrawingArea\({window_id}, \(\d+, \d+\)\)\.render_planar_update\([^\n]*$",
        client_log[paint_end:decode_success_start],
    )) if decode_success_match else []
    render_match = (
        re.search(
            rf"GLDrawingArea\({window_id}, \((?P<w>\d+), (?P<h>\d+)\)\)"
            rf"\.render_planar_update\({int(saved['x'])}, {int(saved['y'])}, "
            # the shader name carries the colour range the decoder signalled:
            rf"{encoded_width}, {encoded_height}, {width}, {height}, 'NV12_to_RGB(?:_FULL)?'\) pixel_format=NV12$",
            renders[-1].group(0),
        )
        if renders
        and "record_decode_time(" not in client_log[paint_end + renders[-1].end():decode_success_start]
        else None
    )
    backing_size = (
        (int(render_match.group("w")), int(render_match.group("h")))
        if render_match else None
    )
    intervening_decode = (
        "record_decode_time(" in client_log[decode_success_end:ack_position]
        if ack_position >= 0
        else True
    )
    # only the first packet of a stream selects and creates the decoder:
    decoder_selected = bool(
        (decoder_choice_match and decoder_instance_match) if first_in_stream else True
    )
    return {
        "ack_match": ack_match,
        "backing_size": backing_size,
        "callback": callback,
        "chain_ok": bool(
            packet_fields_match
            and draw_fields_match
            and decoder_selected
            and paint_match
            and decode_success_match
            and ack_match
            and not intervening_decode
        ),
        "decoder_selected": bool(decoder_choice_match and decoder_instance_match),
        "draw_fields_match": draw_fields_match,
        "encoded_size": [encoded_width, encoded_height],
        "intervening_decode": intervening_decode,
        "libva_decode_match": bool(libva_decode_match),
        "packet_fields_match": packet_fields_match,
        "paint_match": bool(paint_match),
        "payload_bytes": payload_bytes,
        "sequence": sequence,
        "size": [width, height],
    }


def _h264_superseded_before_presentation(
    client_log: str,
    earlier_ack: re.Match[str],
    later_ack: re.Match[str],
    window_id: int,
) -> bool:
    """The earlier frame was painted over by the later one before any presentation."""
    if later_ack.start() <= earlier_ack.end():
        return False
    between = client_log[earlier_ack.end():later_ack.start()]
    return not re.search(
        rf"GLDrawingArea\({window_id}, \(\d+, \d+\)\)\.do_present_fbo\(\) done",
        between,
    )


def h264_client_packet_chain(
    directory: Path,
    updates: dict[str, Any],
    matched_stream: dict[str, Any] | None,
) -> dict[str, Any]:
    if not matched_stream:
        return {"complete": False, "reason": "no matched production stream"}
    sequence = int(matched_stream["first_sequence"])
    window_id = int(updates["window_id"])

    def saved_packet(packet_sequence: int) -> dict[str, Any] | None:
        return next(
            (
                update
                for update in updates["updates"]
                if int(update.get("sequence", -1)) == packet_sequence
                and update.get("encoding") == "h264"
            ),
            None,
        )

    saved = saved_packet(sequence)
    if saved is None:
        return {"complete": False, "reason": "production packet was not saved"}
    log_path = directory / "client.stdout"
    client_log = (
        log_path.read_text(encoding="utf-8", errors="replace")
        if log_path.is_file()
        else ""
    )
    first = _h264_packet_chain_fields(client_log, saved, window_id, first_in_stream=True)
    if "reason" in first:
        return {
            "complete": False,
            "process_draw_matches": first["process_draw_matches"],
            "reason": first["reason"],
            "sequence": sequence,
            "window_id": window_id,
        }

    def presentation(fields: dict[str, Any], packet: dict[str, Any]) -> tuple[bool, list[int]]:
        if not fields["ack_match"]:
            return False, []
        return _h264_presentation_before_overwrite(
            client_log, fields["ack_match"], packet, updates, fields["backing_size"],
        )

    presentation_complete, intervening_edges = presentation(first, saved)
    # A frame may be painted over by its exact successor in the same stream before
    # GTK's frame clock presents anything: follow the stream to the first frame
    # which is presented, requiring the same exact chain for every frame on the way.
    stream_sequences = [int(value) for value in matched_stream.get("packet_sequences", ())]
    superseded: list[int] = []
    followed_chains_ok = True
    current, current_saved = first, saved
    while (
        not presentation_complete
        and current["chain_ok"]
        and current["libva_decode_match"]
        and len(superseded) < H264_PRESENTATION_SUPERSEDE_LIMIT
        and current["sequence"] in stream_sequences
    ):
        index = stream_sequences.index(current["sequence"]) + 1
        if index >= len(stream_sequences):
            break
        next_saved = saved_packet(stream_sequences[index])
        if next_saved is None:
            break
        following = _h264_packet_chain_fields(
            client_log, next_saved, window_id, first_in_stream=False,
        )
        if (
            "reason" in following
            or not following["chain_ok"]
            or not following["libva_decode_match"]
            or following["backing_size"] != first["backing_size"]
            or not _h264_superseded_before_presentation(
                client_log, current["ack_match"], following["ack_match"], window_id,
            )
        ):
            followed_chains_ok = False
            break
        superseded.append(current["sequence"])
        current, current_saved = following, next_saved
        presentation_complete, intervening_edges = presentation(current, current_saved)
    base_chain_complete = bool(
        first["chain_ok"]
        and first["decoder_selected"]
        and followed_chains_ok
        and presentation_complete
    )
    return {
        "acknowledged": bool(first["ack_match"] and not first["intervening_decode"]),
        "base_chain_complete": base_chain_complete,
        "callback": first["callback"],
        "complete": bool(base_chain_complete and first["libva_decode_match"]),
        "decoder_selected": first["decoder_selected"],
        "draw_region_matches_saved_packet": first["draw_fields_match"],
        "encoded_size": first["encoded_size"],
        "libva_decode_log_matches_saved_packet": first["libva_decode_match"],
        "nv12_painted": bool(first["paint_match"] and first["backing_size"]),
        "paint_backing_size": list(first["backing_size"]) if first["backing_size"] else None,
        "payload_bytes": first["payload_bytes"],
        "payload_sha256": saved.get("payload_sha256", ""),
        "presented_before_overwrite": presentation_complete,
        "presented_sequence": current["sequence"] if presentation_complete else None,
        "superseded_sequences": superseded,
        "intervening_edge_sequences": intervening_edges,
        "process_draw_matches_saved_packet": first["packet_fields_match"],
        "sequence": sequence,
        "size": first["size"],
        "window_id": window_id,
    }


def h264_hardware_evidence(
    directory: Path,
    updates: dict[str, Any],
    *,
    allow_alpha_gaps: bool = False,
    allow_lossless_rgb_edges: bool = False,
    allow_terminal_server_frame: bool = False,
    allow_window_resize_gaps: bool = False,
    history: dict[str, Any] | None = None,
) -> dict[str, Any]:
    server_trace = parse_va_contexts(directory, "server-va")
    client_trace = parse_va_contexts(directory, "client-va")
    production = match_h264_production_stream(
        updates,
        server_trace,
        client_trace,
        allow_alpha_gaps=allow_alpha_gaps,
        allow_lossless_rgb_edges=allow_lossless_rgb_edges,
        allow_terminal_server_frame=allow_terminal_server_frame,
        allow_window_resize_gaps=allow_window_resize_gaps,
        closed_window_sequence=h264_frame_after_window_close(directory, updates),
        preceding_streams=preceding_h264_streams(history, updates),
        cancelled_encoders=cancelled_h264_encoders(
            (directory / "server.stderr").read_text(encoding="utf-8", errors="replace")
            if (directory / "server.stderr").is_file() else ""),
    )
    matched = production["matched_stream"]
    packet_chain = h264_client_packet_chain(directory, updates, matched)

    def side_summary(
        trace: dict[str, Any],
        side: str,
    ) -> dict[str, Any]:
        contexts = matched[f"{side}_contexts"] if matched else []
        context = contexts[0] if len(contexts) == 1 else None
        return {
            "contexts": trace["contexts"],
            "entrypoint_present": bool(contexts),
            "files": trace["files"],
            "h264_profile_present": bool(
                contexts
                and all(
                    item["profile"].startswith("VAProfileH264")
                    for item in contexts
                )
            ),
            "production_context": context,
            "production_contexts": contexts,
            "production_dimensions": [
                list(size)
                for size in sorted(
                    {
                        (int(item["width"]), int(item["height"]))
                        for item in contexts
                    }
                )
            ],
            "submitted_frames": sum(
                int(item["completed_frames"]) for item in contexts
            ),
        }

    return {
        "client": side_summary(client_trace, "client"),
        "packet_chain": packet_chain,
        "production": production,
        "server": side_summary(server_trace, "server"),
    }


def application_contract(application: str, scenario: str = "", encoding: str = "") -> tuple[str, tuple[str, ...], str]:
    if application == "zed":
        # video needs an opaque window, whose frame Zed leaves to Xpra:
        frame = " server" if encoding == "h264" else ""
        return f"/opt/xpra-fork-maintenance/start_zed.sh{frame}", ("empty project", "zed"), "zed.pid"
    if application == "keyboard":
        return (
            "/opt/xpra-fork-maintenance/start_wayland_keyboard_fixture.sh",
            (KEYBOARD_FIXTURE_TITLE,),
            "keyboard-fixture.pid",
        )
    if application == "clipboard":
        return (
            "/opt/xpra-fork-maintenance/start_wayland_clipboard_fixture.sh",
            (CLIPBOARD_FIXTURE_TITLE,),
            "clipboard-fixture.pid",
        )
    if application == "subsurface":
        return (
            "/opt/xpra-fork-maintenance/start_wayland_subsurface_fixture.sh",
            (SUBSURFACE_FIXTURE_TITLE,),
            "subsurface-fixture.pid",
        )
    if application == "programs":
        program = programs.SCENARIOS[scenario].program
        return (
            f"python3 {PROGRAM_FIXTURE_SCRIPT} {program}",
            (programs.fixture.TITLE.lower(),),
            programs.fixture.PID_ARTIFACT.name,
        )
    if application in MULTIWINDOW_HARDWARE_APPLICATIONS:
        fixture = hardware_fixture_spec(application)
        return fixture.command, fixture.title_patterns, fixture.pid_file
    if application == "vkcube":
        return (
            "vkcube --wsi wayland --width 640 --height 480 --suppress_popups",
            ("vkcube",),
            "",
        )
    return (
        f"python3 {INTERACTION_FIXTURE_SCRIPT}",
        ("xpra hardware interaction ready",),
        INTERACTION_IDENTITY_ARTIFACT,
    )


def start_x11_clipboard_owner(client: str) -> None:
    """Start the pre-existing local X11 owner used by the clipboard profile."""
    script = (
        "umask 077; "
        f"env DISPLAY={CLIENT_DISPLAY} GDK_BACKEND=x11 NO_AT_BRIDGE=1 "
        "python3 /opt/xpra-fork-maintenance/x11_clipboard_fixture.py "
        f"owner one --command-file={CLIPBOARD_OWNER_COMMAND} "
        ">/artifacts/clipboard-owner.stdout "
        "2>/artifacts/clipboard-owner.stderr & "
        "child=$!; printf '%s\\n' \"$child\" >/artifacts/clipboard-owner.pid; "
        "status=0; wait \"$child\" || status=$?; "
        "printf '%s\\n' \"$status\" >/artifacts/clipboard-owner.exit; "
        "exit \"$status\""
    )
    podman_exec(client, ["bash", "-lc", script], detach=True)
    wait_for_clipboard_event_count(
        client,
        "clipboard-owner.stdout",
        "owner-ready",
        1,
        "local X11 clipboard owner",
    )


def start_x11_clipboard_monitor(client: str) -> None:
    """Start an independent root XFixes subscription for timestamp evidence."""
    script = (
        "umask 077; "
        f"env DISPLAY={CLIENT_DISPLAY} "
        "python3 /opt/xpra-fork-maintenance/x11_clipboard_fixture.py "
        f"monitor --root --timeout={CLIPBOARD_MONITOR_SECONDS} "
        f"--stop-file={CLIPBOARD_MONITOR_COMMAND} "
        ">/artifacts/clipboard-monitor.stdout "
        "2>/artifacts/clipboard-monitor.stderr & "
        "child=$!; printf '%s\\n' \"$child\" >/artifacts/clipboard-monitor.pid; "
        "status=0; wait \"$child\" || status=$?; "
        "printf '%s\\n' \"$status\" >/artifacts/clipboard-monitor.exit; "
        "exit \"$status\""
    )
    podman_exec(client, ["bash", "-lc", script], detach=True)
    wait_for_clipboard_event_count(
        client,
        "clipboard-monitor.stdout",
        "monitor-ready",
        1,
        "independent XFixes clipboard monitor",
    )


def stop_x11_clipboard_monitor(client: str) -> None:
    """Stop the XFixes monitor only after the reverse clipboard boundary."""
    write_clipboard_command(client, CLIPBOARD_MONITOR_COMMAND, "stop")
    wait_for(
        "independent XFixes clipboard monitor exit",
        lambda: container_artifact_exists(client, "clipboard-monitor.exit"),
    )


def run_x11_clipboard_consumer(
    client: str,
    marker_id: str,
    name: str,
) -> None:
    """Run one ordinary raw X11 TARGETS and UTF8 conversion."""
    if name not in {"initial", "updated", "repeat", "reverse"}:
        raise LabFailure(f"invalid clipboard consumer name: {name}")
    if marker_id not in clipboard_fixture_common.marker_ids():
        raise LabFailure(f"invalid clipboard marker ID: {marker_id}")
    script = (
        "umask 077; status=0; "
        f"env DISPLAY={CLIENT_DISPLAY} "
        "python3 /opt/xpra-fork-maintenance/x11_clipboard_fixture.py "
        f"convert {marker_id} --timeout=5 "
        f">/artifacts/clipboard-consumer-{name}.stdout "
        f"2>/artifacts/clipboard-consumer-{name}.stderr || status=$?; "
        f"printf '%s\\n' \"$status\" >/artifacts/clipboard-consumer-{name}.exit; "
        "exit 0"
    )
    podman_exec(client, ["bash", "-lc", script])


def request_wayland_clipboard_paste(
    server: str,
    marker_id: str,
    count: int,
    client: str,
    window_id: str,
    *,
    menu: bool = False,
    native: bool = True,
) -> None:
    write_clipboard_command(
        server,
        WAYLAND_CLIPBOARD_COMMAND,
        f"{'paste' if native else 'read'}:{marker_id}",
    )
    if not native:
        wait_for_clipboard_event_count(
            server, "clipboard-fixture.stdout", "paste-result", count,
            f"disabled clipboard conversion {count}",
        )
        return
    wait_for_clipboard_event_count(
        server, "clipboard-fixture.stdout", "paste-requested", count,
        f"native GTK paste arm {count}",
    )
    command = ["env", f"DISPLAY={CLIENT_DISPLAY}", "xdotool", "windowactivate",
               "--sync", window_id, "key"]
    if menu:
        podman_exec(client, [*command, "shift+F10"])
        wait_for_clipboard_event_count(
            server, "native-paste-input.jsonl", "menu-populated", 1,
            "native GTK context menu",
        )
        podman_exec(client, [*command, "p"])
    else:
        podman_exec(client, [*command, "ctrl+v"])
    wait_for_clipboard_event_count(
        server,
        "clipboard-fixture.stdout",
        "paste-result",
        count,
        f"native-Wayland clipboard paste {count}",
    )


def update_x11_clipboard_owner(
    client: str,
    marker_id: str,
    count: int,
) -> None:
    write_clipboard_command(
        client,
        CLIPBOARD_OWNER_COMMAND,
        f"set:{marker_id}",
    )
    wait_for_clipboard_event_count(
        client,
        "clipboard-owner.stdout",
        "owner-updated",
        count,
        f"local X11 clipboard owner update {count}",
    )


def exercise_x11_clipboard(
    server: str,
    client: str,
    client_pid: int,
    window_id: str,
    policy: str,
    directory: Path,
) -> dict[str, Any]:
    """Exercise initial, repeated, directional, and raw X11 boundaries."""
    if policy not in CLIPBOARD_POLICIES:
        raise LabFailure(f"invalid clipboard policy: {policy}")
    phases: list[dict[str, Any]] = []

    def source_barrier(name: str, *, capture: bool = True) -> None:
        start = phases[-1]["log_range"][1] if phases else 0
        patterns = (r"emit\('selection', [1-9][0-9]*\) callbacks=",)
        if name == "reverse":
            patterns += (CLIPBOARD_F8_RE.pattern,)
        if policy != "off" or name == "reverse":
            wait_for(
                f"compositor clipboard source publication for {name}",
                lambda: container_artifact_suffix_matches(server, "server.stderr", start, patterns),
            )
        if capture:
            end = container_artifact_size(server, "server.stderr")
            phases.append({"name": name, "log_range": [start, end],
                           "observed_ns": time.monotonic_ns()})
    wait_for_clipboard_event_count(
        server,
        "clipboard-fixture.stdout",
        "ready",
        1,
        "native-Wayland clipboard fixture",
    )
    source_barrier("initial")
    request_wayland_clipboard_paste(server, "one", 1, client, window_id, native=policy != "off")

    client_before_changes = container_process_identity(client, client_pid)
    if client_before_changes is None:
        raise LabFailure("Xpra client exited before clipboard owner changes")
    start_x11_clipboard_monitor(client)
    update_x11_clipboard_owner(client, "two", 1)
    source_barrier("updated")
    wait_for_clipboard_event_count(
        client, "clipboard-monitor.stdout", "xfixes-selection-notify", 1,
        "first same-owner XFixes update",
    )
    run_x11_clipboard_consumer(client, "two", "updated")
    request_wayland_clipboard_paste(server, "two", 2, client, window_id, menu=policy != "off", native=policy != "off")

    update_x11_clipboard_owner(client, "one", 2)
    source_barrier("repeat")
    wait_for_clipboard_event_count(
        client, "clipboard-monitor.stdout", "xfixes-selection-notify", 2,
        "second same-owner XFixes update",
    )
    run_x11_clipboard_consumer(client, "one", "repeat")
    request_wayland_clipboard_paste(server, "one", 3, client, window_id, native=policy != "off")
    if policy != "off":
        write_clipboard_command(server, WAYLAND_CLIPBOARD_COMMAND, "select")
        wait_for_clipboard_event_count(server, "native-paste-input.jsonl", "selection-armed", 1,
                                       "native GTK selection arm")
        podman_exec(client, ["env", f"DISPLAY={CLIENT_DISPLAY}", "xdotool", "windowactivate", "--sync",
                             window_id, "key", "Home", "shift+End", *("shift+Left" for _ in range(28))])
        write_clipboard_command(server, WAYLAND_CLIPBOARD_COMMAND, "select-end")
        records = wait_for_clipboard_event_count(server, "native-paste-input.jsonl", "selection-finished", 1,
                                                "native GTK selection completion")
        completed = next(record for record in records if record["event"] == "selection-finished")
        if completed.get("characters") != 29 or completed.get("selection") != [0, 1]:
            raise LabFailure("native GTK selection did not reach its exact character boundary")
        if policy == "both":
            wait_for("final native PRIMARY value on X11", lambda: any(
                clipboard_primary_final_record(record, completed["last_key_ns"])
                for record in read_container_clipboard_records(client, "native-primary-consumer.jsonl")
            ))
    client_after_changes = require_process_identity(
        client,
        client_before_changes,
        role="Xpra client after clipboard owner changes",
    )
    replace_private_json(
        directory / CLIPBOARD_CLIENT_SURVIVAL_ARTIFACT,
        {
            "after": client_after_changes,
            "before": client_before_changes,
            "schema": 1,
        },
    )

    write_clipboard_command(
        server,
        WAYLAND_CLIPBOARD_COMMAND,
        "own:three",
    )
    wait_for_clipboard_event_count(
        server,
        "clipboard-fixture.stdout",
        "owner-armed",
        1,
        "native-Wayland clipboard owner arm",
    )
    podman_exec(
        client,
        [
            "env",
            f"DISPLAY={CLIENT_DISPLAY}",
            "xdotool",
            "windowactivate",
            "--sync",
            window_id,
            "key",
            "F8",
        ],
    )
    wait_for_clipboard_event_count(
        server,
        "clipboard-fixture.stdout",
        "owner-set",
        1,
        "native-Wayland clipboard owner request",
    )
    wait_for_clipboard_event_count(
        server,
        "clipboard-fixture.stdout",
        "owner-confirmed",
        1,
        "native-Wayland clipboard compositor confirmation",
    )
    source_barrier("reverse", capture=False)
    if policy == "both":
        wait_for_clipboard_event_count(
            client,
            "clipboard-monitor.stdout",
            "xfixes-selection-notify",
            3,
            "reverse X11 clipboard ownership",
        )
    reverse_marker = "three" if policy == "both" else "one"
    run_x11_clipboard_consumer(client, reverse_marker, "reverse")
    source_barrier("reverse")
    return {
        "attempted": True,
        "policy": policy,
        "transitions": {"schema": 1, "phases": phases},
    }


def stop_x11_clipboard_owner(client: str) -> None:
    """Stop the auxiliary owner and require its normal completion artifact."""
    write_clipboard_command(client, CLIPBOARD_OWNER_COMMAND, "quit")
    wait_for(
        "local X11 clipboard owner exit",
        lambda: container_artifact_exists(client, "clipboard-owner.exit"),
    )


def wait_for_frame_boundary(
    server: str,
    server_pid: int,
    client: str,
    client_pid: int,
    directory: Path,
    encoding: str,
    h264_client_policy: str,
    *,
    application: str,
    expected_xpra_wid: int,
    decoder_loss: bool = False,
) -> str:
    if _exact_int(expected_xpra_wid, positive=True) is None:
        raise LabFailure(f"invalid expected Xpra window ID: {expected_xpra_wid!r}")
    outcome = "pending"
    h264_failure_seen_at: float | None = None
    server_offsets = {"server.stderr": 0}
    client_offsets = {"client.stdout": 0, "client.stderr": 0}
    frame_logs = {name: "" for name in (*server_offsets, *client_offsets)}
    frame_log_bytes = dict.fromkeys(frame_logs, 0)
    incomplete_update_info: set[str] = set()
    incomplete_screenshots: set[str] = set()
    sequence_snapshot_error = ""

    def update_logs(container: str, offsets: dict[str, int]) -> None:
        for name, (next_offset, delta) in read_container_log_deltas(
            container,
            offsets,
        ).items():
            delta_bytes = len(delta.encode())
            if frame_log_bytes[name] + delta_bytes > FRAME_LOG_TOTAL_BYTES:
                raise LabFailure(f"container log exceeds frame-poll limit: {name}")
            offsets[name] = next_offset
            frame_log_bytes[name] += delta_bytes
            frame_logs[name] += delta

    def reached() -> bool:
        nonlocal outcome, h264_failure_seen_at, sequence_snapshot_error
        update_logs(server, server_offsets)
        update_logs(client, client_offsets)
        server_log = frame_logs["server.stderr"]
        client_log = frame_logs["client.stdout"] + frame_logs["client.stderr"]
        nonempty_commit = bool(
            re.search(
                wayland_commit_damage_pattern(empty=False, wid=expected_xpra_wid),
                server_log,
            )
        )
        if encoding == "rgb":
            failed = (
                nonempty_commit
                and "no compatible rgb format for 'RGBX'!" in server_log
                and "only: ('BGRX', 'BGRA')" in server_log
            )
            window_prefix = f"screen-updates/{expected_xpra_wid}/"
            screenshots = tuple(
                relative
                for relative in container_artifact_files(
                    server, "screen-updates", "screenshot.png"
                )
                if relative.startswith(window_prefix)
            )
            screenshots_to_pull = tuple(
                relative
                for relative in screenshots
                if not (directory / relative).is_file()
                or relative in incomplete_screenshots
            )
            if screenshots_to_pull:
                pull_container_artifacts(server, directory, screenshots_to_pull)
            source_ready = False
            incomplete_screenshots.clear()
            for screenshot in directory.glob(
                f"screen-updates/{expected_xpra_wid}/*/screenshot.png"
            ):
                try:
                    if analyze_png(screenshot)["quantized_rgb_colors"] > 32:
                        source_ready = True
                        break
                except (OSError, ValueError):
                    incomplete_screenshots.add(
                        screenshot.relative_to(directory).as_posix()
                    )
                    continue
            painted = (
                nonempty_commit
                and source_ready
                and "rgb_encode using" in server_log
                and "cairo._do_paint_rgb" in client_log
                and re.search(r"record_decode_time\((?:True|1),", client_log)
                and "draw_widget(" in client_log
                and "cairo_draw: window size=" in client_log
            )
            if failed:
                outcome = "failure"
                return True
            if painted:
                outcome = "success"
                return True
        else:
            negotiation_match = re.search(
                r"^.*do_set_client_properties\(.*encoding\.full_csc_modes.*'h264'.*$",
                server_log,
                re.MULTILINE,
            )
            steady_log = (
                server_log[negotiation_match.start() :]
                if negotiation_match
                else server_log
            )
            failure_present = nonempty_commit and any(
                marker in server_log
                for marker in (
                    "client does not support any csc modes with h264",
                    "no common encodings found",
                    "no video pipeline options found",
                    "failed to create data packet",
                )
            )
            if negotiation_match:
                failed = any(
                    marker in steady_log
                    for marker in (
                        "no video pipeline options found",
                        "failed to create data packet",
                        "failed to encode h264 frame",
                        "h264 video compression failed",
                    )
                )
                if not failed:
                    h264_failure_seen_at = None
            elif failure_present:
                if h264_failure_seen_at is None:
                    h264_failure_seen_at = time.monotonic()
                failed = time.monotonic() - h264_failure_seen_at >= 1.0
            else:
                h264_failure_seen_at = None
                failed = False
            window_prefix = f"screen-updates/{expected_xpra_wid}/"
            remote_update_info = tuple(
                relative
                for relative in container_artifact_files(
                    server, "screen-updates", "*.info"
                )
                if relative.startswith(window_prefix)
            )
            update_info_to_pull = tuple(
                relative
                for relative in remote_update_info
                if not (directory / relative).is_file()
                or relative in incomplete_update_info
            )
            if update_info_to_pull:
                pull_container_artifacts(server, directory, update_info_to_pull)
            incomplete_update_info.clear()
            update_payloads: list[str] = []
            for info_path in directory.glob(
                f"screen-updates/{expected_xpra_wid}/*/[0-9]*.info"
            ):
                try:
                    info = json.loads(info_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    incomplete_update_info.add(
                        info_path.relative_to(directory).as_posix()
                    )
                    continue
                if not isinstance(info, dict):
                    raise LabFailure(
                        f"saved update metadata is not an object: {info_path}"
                    )
                payload_name = info.get("file")
                if (
                    not isinstance(payload_name, str)
                    or payload_name in {"", ".", ".."}
                    or PurePosixPath(payload_name).name != payload_name
                ):
                    raise LabFailure(f"saved update payload name is unsafe: {info_path}")
                payload_relative = (
                    info_path.parent / payload_name
                ).relative_to(directory).as_posix()
                if not (directory / payload_relative).is_file():
                    update_payloads.append(payload_relative)
            if update_payloads:
                pull_container_artifacts(
                    server,
                    directory,
                    tuple(sorted(set(update_payloads))),
                )
            try:
                updates = parse_saved_updates(directory, expected_xpra_wid)
                updates["initial_pixel_format"] = saved_window_initial_pixel_format(
                    directory, expected_xpra_wid
                )
                sequence_snapshot_error = ""
            except (LabFailure, OSError, ValueError, json.JSONDecodeError) as error:
                sequence_snapshot_error = str(error)[:500]
                incomplete_update_info.add(
                    f"screen-updates/{expected_xpra_wid}/window.info"
                )
                updates = {"count": 0, "encodings": [], "updates": []}
            if h264_client_policy in H264_FALLBACK_POLICIES and updates["count"] > 0:
                actual_encodings = set(updates["encodings"])
                if actual_encodings and actual_encodings <= {"rgb24", "rgb32"}:
                    outcome = "picture-fallback"
                else:
                    outcome = "unexpected-h264"
                return True
            if decoder_loss:
                if decoder_recovery.MARKER in client_log and re.search(
                    rf"record_decode_time\((?:True|1),[^\n]*\) wid=0x{expected_xpra_wid:x}, (?:rgb24|rgb32|webp):", client_log,
                ):
                    info = write_command_output(server, ["xpra", "info", *command_cli_options("server", "info")],
                                                directory / "server-info-recovery.txt")
                    proof = decoder_recovery.evaluate(
                        client_log=client_log, server_log=server_log, server_info=info.stdout,
                        packets=updates["updates"], window_id=expected_xpra_wid, client_pid=client_pid,
                    )
                    if all(proof["checks"].values()):
                        outcome = "decoder-recovered"
                        return True
                if not container_process_exists(server, server_pid) or not container_process_exists(client, client_pid):
                    raise LabFailure("Xpra peer exited before decoder-loss recovery")
                return False
            production_marker = (
                f"register_window(..) window(0x{expected_xpra_wid:x})="
            )
            production_log = (
                client_log[client_log.find(production_marker) :]
                if production_marker in client_log
                else ""
            )
            draw_match = re.search(r"draw_region\([^\n]+h264", production_log)
            after_draw = production_log[draw_match.start() :] if draw_match else ""
            decoder_selected = bool(
                re.search(
                    r"(?:choose_decoder\([^\n]*\)=libva|"
                    r"paint_with_video_decoder: new libva\('h264')",
                    after_draw,
                )
            )
            decode_acknowledged = bool(
                re.search(
                    rf"record_decode_time\((?:True|1),[^\n]*\) "
                    rf"wid=0x{expected_xpra_wid:x}, h264:",
                    after_draw,
                )
            )
            presented = bool(
                nonempty_commit
                and primary_h264_frame_ready(
                    application, h264_client_policy, updates
                )
                and draw_match
                and decoder_selected
                and "do_video_paint('h264', ImageWrapper(NV12" in after_draw
                and decode_acknowledged
                and "do_present_fbo(" in after_draw
            )
            if presented:
                outcome = "success"
                return True
            if failed:
                if h264_failure_seen_at is None:
                    h264_failure_seen_at = time.monotonic()
                if time.monotonic() - h264_failure_seen_at >= 2.0:
                    outcome = "failure"
                    return True
        if not container_process_exists(server, server_pid):
            raise LabFailure("Xpra server exited before the first frame boundary")
        if not container_process_exists(client, client_pid):
            raise LabFailure("Xpra client exited before the first frame boundary")
        return False

    profile = (
        encoding.upper()
        if encoding != "h264" or h264_client_policy in H264_ACCEPTANCE_POLICIES
        else f"H264 {h264_client_policy}"
    )
    try:
        wait_for(f"{profile} frame outcome", reached)
    except LabFailure as error:
        if sequence_snapshot_error:
            raise LabFailure(f"{error}; packet sequence snapshot: {sequence_snapshot_error}") from error
        raise
    return outcome


def capture_window_when_ready(
    container: str,
    window_id: str,
    directory: Path,
    *,
    application: str,
    expect_content: bool,
) -> dict[str, Any]:
    evidence: dict[str, Any] | None = None

    def capture() -> bool:
        nonlocal evidence
        capture_xwd(
            container,
            directory,
            "window-direct.xwd",
            window_id=window_id,
            announce=False,
        )
        evidence = convert_xwd(directory, "window-direct")
        return client_window_content_ready(application, evidence)

    if expect_content:
        wait_for("nonuniform source-appropriate client pixels", capture)
    else:
        capture()
    assert evidence is not None
    return evidence


def capture_static_window_pair(
    container: str,
    window_id: str,
    directory: Path,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Wait for one byte-exact opaque window/screen pair, not two UI frames."""
    evidence: tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None = None
    attempts = 0

    def capture() -> bool:
        nonlocal evidence, attempts
        attempts += 1
        # Keep both XWD requests adjacent. Host transfer/conversion/analysis
        # between them otherwise lets even a status spinner change the frame.
        podman_exec(
            container,
            [
                "sh", "-eu", "-c",
                'export DISPLAY="$1"\n'
                'xwd -silent -id "$2" -out /artifacts/window-direct.xwd\n'
                'xwd -silent -screen -id "$2" -out /artifacts/window-focused-screen.xwd\n'
                'xwd -silent -root -out /artifacts/root-after.xwd\n',
                "capture-static-window-pair", CLIENT_DISPLAY, window_id,
            ],
            announce=False,
        )
        pull_container_artifacts(
            container, directory,
            ("window-direct.xwd", "window-focused-screen.xwd", "root-after.xwd"),
        )
        direct = convert_xwd(directory, "window-direct")
        focused = convert_xwd(directory, "window-focused-screen")
        root = convert_xwd(directory, "root-after")
        evidence = direct, focused, root
        return bool(
            client_window_content_ready("zed", direct)
            and compare_rgb_images(
                directory / "window-direct.rgb.png",
                directory / "window-focused-screen.rgb.png",
            )["exact"]
        )

    wait_for("byte-exact static client capture pair", capture)
    assert evidence is not None
    print(f"Static capture pair attempts: {attempts}", flush=True)
    return evidence


def client_window_content_ready(
    application: str,
    evidence: dict[str, Any],
) -> bool:
    """Apply the reviewed opaque or real-alpha readiness rule."""
    xwd = evidence.get("xwd")
    image = evidence.get("image")
    if not isinstance(xwd, dict) or not isinstance(image, dict):
        return False
    if xwd.get("unique_rgb_colors", 0) <= 100:
        return False
    if application == "gtk":
        return all(image_alpha_content_checks(image, prefix="window").values())
    return image.get("central_opaque_ratio", 0) >= 0.99


def detect_zed_system_theme_control(image: Image.Image) -> dict[str, Any]:
    """Locate Zed's selected System theme pill without fixed coordinates."""
    rgb = image.convert("RGB")
    width, height = rgb.size
    search_bottom = min(400, height // 2)
    pixels = rgb.load()
    visited: set[tuple[int, int]] = set()
    components: list[dict[str, Any]] = []

    def is_selected_accent(x: int, y: int) -> bool:
        red, green, blue = pixels[x, y]
        return red >= 185 and green >= 185 and blue - red >= 7 and blue - green >= 7

    for y in range(search_bottom):
        for x in range(width):
            point = (x, y)
            if point in visited or not is_selected_accent(x, y):
                continue
            visited.add(point)
            stack = [point]
            xs: list[int] = []
            ys: list[int] = []
            while stack:
                current_x, current_y = stack.pop()
                xs.append(current_x)
                ys.append(current_y)
                for adjacent in (
                    (current_x - 1, current_y),
                    (current_x + 1, current_y),
                    (current_x, current_y - 1),
                    (current_x, current_y + 1),
                ):
                    adjacent_x, adjacent_y = adjacent
                    if (
                        adjacent_x < 0
                        or adjacent_x >= width
                        or adjacent_y < 0
                        or adjacent_y >= search_bottom
                        or adjacent in visited
                        or not is_selected_accent(adjacent_x, adjacent_y)
                    ):
                        continue
                    visited.add(adjacent)
                    stack.append(adjacent)
            if len(xs) < 400:
                continue
            bounds = [min(xs), min(ys), max(xs) + 1, max(ys) + 1]
            component_width = bounds[2] - bounds[0]
            component_height = bounds[3] - bounds[1]
            components.append(
                {
                    "bounds": bounds,
                    "fill_ratio": round(
                        len(xs) / (component_width * component_height), 6
                    ),
                    "pixels": len(xs),
                }
            )

    pill_candidates = [
        component
        for component in components
        if 45 <= component["bounds"][2] - component["bounds"][0] <= 90
        and 20 <= component["bounds"][3] - component["bounds"][1] <= 40
        and component["fill_ratio"] >= 0.65
    ]
    if len(pill_candidates) != 1:
        raise LabFailure(
            "Zed System theme pill detection was ambiguous: "
            f"found {len(pill_candidates)} candidates"
        )
    system = pill_candidates[0]
    system_bounds = system["bounds"]
    pill_width = system_bounds[2] - system_bounds[0]
    pill_height = system_bounds[3] - system_bounds[1]
    card_candidates = [
        component
        for component in components
        if 2.5 * pill_width
        <= component["bounds"][2] - component["bounds"][0]
        <= 5 * pill_width
        and 2.5 * pill_height
        <= component["bounds"][3] - component["bounds"][1]
        <= 5 * pill_height
        and 0 < component["bounds"][1] - system_bounds[3] <= 40
    ]
    if len(card_candidates) != 1:
        raise LabFailure(
            "Zed selected theme-card validation was ambiguous: "
            f"found {len(card_candidates)} candidates"
        )
    control_left = system_bounds[2] - 3 * pill_width
    dark_bounds = [
        system_bounds[2] - 2 * pill_width,
        system_bounds[1],
        system_bounds[2] - pill_width,
        system_bounds[3],
    ]
    if control_left < 0 or dark_bounds[0] >= dark_bounds[2]:
        raise LabFailure("detected Zed theme control lies outside the window")
    click_position = [
        (dark_bounds[0] + dark_bounds[2]) // 2,
        (dark_bounds[1] + dark_bounds[3]) // 2,
    ]
    return {
        "click_position": click_position,
        "control_bounds": [
            control_left,
            system_bounds[1],
            system_bounds[2],
            system_bounds[3],
        ],
        "dark_bounds": dark_bounds,
        "detector": "selected-light-accent-connected-component",
        "search_bounds": [0, 0, width, search_bottom],
        "selected_theme_card": card_candidates[0],
        "system_bounds": system_bounds,
        "system_component": system,
    }


def theme_segment_contrast(
    image: Image.Image,
    bounds: list[int],
    background_rgb: list[int],
) -> float:
    left, top, right, bottom = bounds
    if right - left <= 4 or bottom - top <= 4:
        raise LabFailure(f"invalid Zed theme segment bounds: {bounds}")
    segment = image.convert("RGB").crop((left + 2, top + 2, right - 2, bottom - 2))
    pixels = list(segment.get_flattened_data())
    contrasting = sum(
        max(abs(pixel[channel] - background_rgb[channel]) for channel in range(3)) >= 10
        for pixel in pixels
    )
    return round(contrasting / len(pixels), 6)


def rgb_luminance(rgb: list[int]) -> float:
    return round(0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2], 3)


def exercise_zed_mouse(
    server: str,
    client: str,
    window_id: str,
    geometry: dict[str, int],
    directory: Path,
    initial: dict[str, Any],
    sway_socket: str | None = None,
) -> dict[str, Any]:
    before_path = directory / "window-before-pointer.rgb.png"
    with Image.open(directory / "window-direct.rgb.png") as source:
        before = source.convert("RGB")
    before.save(before_path, format="PNG")
    target = detect_zed_system_theme_control(before)
    click_x, click_y = target["click_position"]
    if click_x >= geometry["width"] or click_y >= geometry["height"]:
        raise LabFailure("detected Zed Dark theme target lies outside the Xpra window")

    before_background = initial["image"]["dominant_rgb"]
    before_selection = {
        "dark_contrast_ratio": theme_segment_contrast(
            before, target["dark_bounds"], before_background
        ),
        "system_contrast_ratio": theme_segment_contrast(
            before, target["system_bounds"], before_background
        ),
    }
    if (
        before_selection["system_contrast_ratio"] < 0.8
        or before_selection["dark_contrast_ratio"] > 0.35
        or rgb_luminance(before_background) < 180
    ):
        raise LabFailure(
            "detected Zed theme control does not show the expected light System state"
        )

    log_offsets = {
        "client": container_artifact_size(client, "client.stdout"),
        "server": container_artifact_size(server, "server.stderr"),
        "zed": container_artifact_size(server, "zed.stderr"),
    }
    before_screenshots = {
        Path(value)
        for value in container_artifact_files(
            server,
            "screen-updates",
            "screenshot.png",
        )
    }
    # the shadow which Zed draws around its own frame is a part of its surface, but not of its window:
    left, top = zed_frame(podman_exec(
        server, ["grep", "-E", ZED_FRAME_RE.pattern, "/artifacts/zed.stderr"], check=False, announce=False).stdout)["offset"]
    click_window(client, window_id, geometry, click_x, click_y, sway_socket)

    input_path: dict[str, bool] = {}

    def pointer_path_complete() -> bool:
        nonlocal input_path
        input_path = {
            "client_coordinates": container_artifact_suffix_matches(
                client,
                "client.stdout",
                log_offsets["client"],
                (re.escape(f", {click_x}, {click_y}"),),
            ),
            "client_press_release": container_artifact_suffix_matches(
                client,
                "client.stdout",
                log_offsets["client"],
                (
                    r"_button_action\(1,[^\n]+, True\)",
                    r"_button_action\(1,[^\n]+, False\)",
                ),
            ),
            "server_coordinates": container_artifact_suffix_matches(
                server,
                "server.stderr",
                log_offsets["server"],
                (re.escape(f"move_pointer({click_x}, {click_y},"),),
            ),
            "server_press_release": container_artifact_suffix_matches(
                server,
                "server.stderr",
                log_offsets["server"],
                (
                    re.escape("click(1, True"),
                    re.escape("click(1, False"),
                ),
            ),
            "zed_coordinates": container_artifact_suffix_matches(
                server,
                "zed.stderr",
                log_offsets["zed"],
                (
                    (
                        rf"wl_pointer#\d+\.(?:enter|motion)\([^\n]*"
                        rf"{left + click_x}\.0+,\s*{top + click_y}\.0+"
                    ),
                ),
            ),
            "zed_press_release": container_artifact_suffix_matches(
                server,
                "zed.stderr",
                log_offsets["zed"],
                (
                    r"wl_pointer#\d+\.button\([^\n]+,\s*272,\s*1\)",
                    r"wl_pointer#\d+\.button\([^\n]+,\s*272,\s*0\)",
                ),
            ),
        }
        return all(input_path.values())

    wait_for("pointer path from Xpra client to Zed", pointer_path_complete, timeout=10)
    after: dict[str, Any] | None = None

    def theme_changed() -> bool:
        nonlocal after
        capture_xwd(
            client,
            directory,
            "window-after-pointer.xwd",
            window_id=window_id,
            announce=False,
        )
        after = convert_xwd(directory, "window-after-pointer")
        dominant = after["image"]["dominant_rgb"]
        return bool(
            after["image"]["rgb_sha256"] != initial["image"]["rgb_sha256"]
            and max(dominant) < 100
            and after["xwd"]["unique_rgb_colors"] > 100
        )

    wait_for("Zed response to the forwarded pointer click", theme_changed)
    assert after is not None
    after_path = directory / "window-after-pointer.rgb.png"
    with Image.open(after_path) as source:
        after_image = source.convert("RGB")
    if before.size != after_image.size:
        raise LabFailure("Zed window size changed during the pointer proof")

    after_background = after["image"]["dominant_rgb"]
    after_selection = {
        "dark_contrast_ratio": theme_segment_contrast(
            after_image, target["dark_bounds"], after_background
        ),
        "system_contrast_ratio": theme_segment_contrast(
            after_image, target["system_bounds"], after_background
        ),
    }
    difference = ImageChops.difference(before, after_image)
    difference_path = directory / "window-pointer-diff.rgb.png"
    difference.save(difference_path, format="PNG")
    difference_pixels = list(difference.get_flattened_data())
    changed_pixel_ratio = sum(max(pixel) >= 10 for pixel in difference_pixels) / len(
        difference_pixels
    )
    mean_absolute_difference = sum(ImageStat.Stat(difference).mean) / 3
    before_luminance = rgb_luminance(before_background)
    after_luminance = rgb_luminance(after_background)
    if (
        after_selection["dark_contrast_ratio"] < 0.8
        or after_selection["system_contrast_ratio"] > 0.35
        or after_luminance >= 100
        or before_luminance - after_luminance < 80
        or changed_pixel_ratio < 0.75
        or mean_absolute_difference < 50
    ):
        raise LabFailure("Zed did not visibly change from System light to Dark")

    matching_updates: list[dict[str, Any]] = []

    def post_click_server_frame() -> bool:
        nonlocal matching_updates
        listed = {
            Path(value) for value in container_artifact_files(
                server, "screen-updates", "screenshot.png"
            )
        }
        new_screenshots = listed - before_screenshots
        if new_screenshots:
            pull_container_artifacts(
                server,
                directory,
                tuple(path.as_posix() for path in sorted(new_screenshots)),
            )
        comparisons: list[dict[str, Any]] = []
        for relative_path in sorted(new_screenshots):
            try:
                comparison = compare_rgb_images(
                    directory / relative_path,
                    after_path,
                )
            except OSError:
                continue
            comparison["source"] = str(relative_path)
            comparisons.append(comparison)
        matching_updates = [
            comparison
            for comparison in comparisons
            if comparison["same_size"]
            and comparison["mean_absolute_error"] is not None
            and comparison["mean_absolute_error"] <= 15
        ]
        return bool(matching_updates)

    wait_for(
        "post-click Zed frame saved by the Xpra server",
        post_click_server_frame,
    )
    return {
        "after": after,
        "artifacts": {
            "after": after_path.name,
            "before": before_path.name,
            "difference": difference_path.name,
        },
        "before_selection": before_selection,
        "changed_pixel_ratio": round(changed_pixel_ratio, 6),
        "clicked_relative_position": [click_x, click_y],
        "dark_theme_selected": True,
        "after_selection": after_selection,
        "dominant_luminance": {
            "after": after_luminance,
            "before": before_luminance,
        },
        "input_path": input_path,
        "mean_absolute_difference": round(mean_absolute_difference, 6),
        "pixels_changed": (
            after["image"]["rgb_sha256"] != initial["image"]["rgb_sha256"]
        ),
        "post_click_server_frames": matching_updates,
        "target": target,
    }


def exercise_zed_h264_stability(
    server: str,
    client: str,
    window_id: str,
    xpra_wid: int,
    geometry: dict[str, int],
    directory: Path,
    interaction: dict[str, Any],
    sway_socket: str | None = None,
) -> dict[str, Any]:
    """Alternate the real Zed theme controls and prove sustained H.264."""

    def target_center(name: str) -> tuple[int, int]:
        target = interaction.get("target")
        bounds = target.get(name) if isinstance(target, dict) else None
        if (
            not isinstance(bounds, list)
            or len(bounds) != 4
            or any(_exact_int(value) is None for value in bounds)
        ):
            raise LabFailure(f"Zed H.264 stimulus has invalid {name}")
        left, top, right, bottom = (int(value) for value in bounds)
        if not (0 <= left < right <= geometry["width"]):
            raise LabFailure(f"Zed H.264 stimulus {name} is outside the window")
        if not (0 <= top < bottom <= geometry["height"]):
            raise LabFailure(f"Zed H.264 stimulus {name} is outside the window")
        return (left + right) // 2, (top + bottom) // 2

    system_position = target_center("system_bounds")
    dark_position = target_center("dark_bounds")
    # Let the initial dark-theme transition and its lossless refresh finish before
    # recording the exact owned production interval.
    time.sleep(2.0)
    baseline_updates = synchronize_saved_updates(server, directory, xpra_wid)
    baseline_sequences = [
        _exact_int(packet.get("sequence"), positive=True)
        for packet in baseline_updates["updates"]
    ]
    if not baseline_sequences or any(value is None for value in baseline_sequences):
        raise LabFailure("Zed H.264 stimulus has no valid baseline sequence")
    baseline_sequence = max(int(value) for value in baseline_sequences if value)
    window_size = [geometry["width"], geometry["height"]]

    capture_xwd(
        client,
        directory,
        "window-h264-theme-baseline.xwd",
        window_id=window_id,
        announce=False,
    )
    baseline = convert_xwd(directory, "window-h264-theme-baseline")
    attempts: list[dict[str, Any]] = []
    final_updates: dict[str, Any] | None = None
    final_metrics: dict[str, Any] | None = None
    final_checks: dict[str, bool] | None = None
    for attempt in range(1, 4):
        light: dict[str, Any] | None = None
        for cycle in range(ZED_THEME_TOGGLE_CYCLES):
            for state, position in (
                ("system", system_position),
                ("dark", dark_position),
            ):
                click_window(client, window_id, geometry, *position, sway_socket)
                time.sleep(ZED_THEME_TOGGLE_DELAY)
                if cycle == 0 and state == "system":
                    stem = f"window-h264-theme-{attempt}-light"
                    capture_xwd(
                        client,
                        directory,
                        f"{stem}.xwd",
                        window_id=window_id,
                        announce=False,
                    )
                    light = convert_xwd(directory, stem)
        if light is None:
            raise LabFailure("Zed H.264 stimulus did not capture its light phase")
        dark_stem = f"window-h264-theme-{attempt}-dark"
        capture_xwd(
            client,
            directory,
            f"{dark_stem}.xwd",
            window_id=window_id,
            announce=False,
        )
        dark = convert_xwd(directory, dark_stem)
        updates = synchronize_saved_updates(server, directory, xpra_wid)
        sequences = [
            _exact_int(packet.get("sequence"), positive=True)
            for packet in updates["updates"]
        ]
        if not sequences or any(value is None for value in sequences):
            raise LabFailure("Zed H.264 stimulus produced invalid packet sequences")
        last_sequence = max(int(value) for value in sequences if value)
        updates["h264_stimulus"] = {
            "baseline_sequence": baseline_sequence,
            "last_sequence": last_sequence,
            "window_size": window_size,
        }
        metrics = h264_production_metrics("zed", updates)
        checks = h264_dominance_checks(metrics)
        changed = (
            light["image"]["rgb_sha256"]
            != baseline["image"]["rgb_sha256"]
        )
        attempts.append(
            {
                "checks": checks,
                "client_frame_changed": changed,
                "last_sequence": last_sequence,
                "metrics": metrics,
            }
        )
        if changed and all(checks.values()):
            final_updates = updates
            final_metrics = metrics
            final_checks = checks
            break
    if final_updates is None or final_metrics is None or final_checks is None:
        raise LabFailure("Zed theme toggles did not produce sustained dominant H.264")
    stimulus = final_updates["h264_stimulus"]
    return {
        **stimulus,
        "attempts": attempts,
        "client_frames": {
            "baseline": baseline["image"]["rgb_sha256"],
            "dark": dark["image"]["rgb_sha256"],
            "light": light["image"]["rgb_sha256"],
        },
        "dominance_checks": final_checks,
        "metrics": final_metrics,
        "theme_toggle_cycles_per_attempt": ZED_THEME_TOGGLE_CYCLES,
    }


def load_opengl_evidence(path: Path) -> dict[str, Any]:
    """Parse immutable renderer metadata from quiesced ``glmark2-wayland`` output."""
    ensure_private_regular_file(path)
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise LabFailure("OpenGL fixture renderer evidence is invalid") from error
    if not raw or len(raw) > 8 * 1024 * 1024 or b"\0" in raw:
        raise LabFailure("OpenGL fixture renderer evidence has an invalid size")
    try:
        output = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise LabFailure("OpenGL fixture renderer evidence is not UTF-8") from error
    payload = {"api": "OpenGL", "source": "glmark2-wayland"}
    for key, label in (
        ("renderer", "GL_RENDERER"),
        ("vendor", "GL_VENDOR"),
        ("version", "GL_VERSION"),
    ):
        values = {
            match.strip()
            for match in re.findall(rf"^\s*{label}:\s*(.+?)\s*$", output, re.MULTILINE)
        }
        if len(values) != 1:
            raise LabFailure(f"OpenGL fixture renderer evidence has an invalid {key}")
        value = values.pop()
        if not value or len(value) > 512 or any(ord(character) < 32 for character in value):
            raise LabFailure(f"OpenGL fixture renderer evidence has an invalid {key}")
        payload[key] = value
    return payload


def capture_graphics_motion(
    container: str,
    window_id: str,
    directory: Path,
    initial: dict[str, Any],
) -> dict[str, Any]:
    """Prove that the forwarded primary graphics window contains changing frames."""
    later: dict[str, Any] | None = None

    def changed() -> bool:
        nonlocal later
        capture_xwd(
            container,
            directory,
            "window-motion.xwd",
            window_id=window_id,
            announce=False,
        )
        later = convert_xwd(directory, "window-motion")
        return bool(
            initial["xwd"]["unique_rgb_colors"] > 100
            and later["xwd"]["unique_rgb_colors"] > 100
            and initial["image"]["rgb_sha256"] != later["image"]["rgb_sha256"]
        )

    time.sleep(0.5)
    wait_for("changing nonuniform primary graphics frames", changed, timeout=15)
    assert later is not None
    return {
        "changed": True,
        "first_rgb_sha256": initial["image"]["rgb_sha256"],
        "second": later,
        "second_rgb_sha256": later["image"]["rgb_sha256"],
    }


def parse_setxkbmap_query(output: str) -> dict[str, Any]:
    values: dict[str, str] = {}
    for line in output.splitlines():
        key, separator, value = line.partition(":")
        if not separator:
            continue
        name = key.strip()
        if name in values:
            raise LabFailure(f"setxkbmap query repeats {name}")
        values[name] = value.strip()
    if not {"rules", "model", "layout"}.issubset(values):
        raise LabFailure("setxkbmap query has incomplete RMLVO data")
    layouts = values["layout"].split(",") if values["layout"] else []
    variants = values.get("variant", "").split(",")
    if variants == [""] and len(layouts) > 1:
        variants = [""] * len(layouts)
    if len(variants) < len(layouts):
        variants.extend([""] * (len(layouts) - len(variants)))
    return {
        "rules": values["rules"],
        "model": values["model"],
        "layouts": layouts,
        "variants": variants,
        "options": values.get("options", ""),
    }


def configure_client_xkb(
    client: str,
    rmlvo: dict[str, Any],
    display: str = CLIENT_DISPLAY,
) -> dict[str, Any]:
    command = [
        "setxkbmap",
        "-display",
        display,
        "-rules",
        rmlvo["rules"],
        "-model",
        rmlvo["model"],
        "-layout",
        ",".join(rmlvo["layouts"]),
        "-variant",
        ",".join(rmlvo["variants"]),
        "-option",
        "",
    ]
    for option in filter(None, rmlvo["options"].split(",")):
        command.extend(("-option", option))
    podman_exec(client, command)
    query = podman_exec(
        client,
        ["setxkbmap", "-display", display, "-query"],
    )
    observed = parse_setxkbmap_query(query.stdout)
    if observed != rmlvo:
        raise LabFailure(
            "client XKB query does not match the requested scenario configuration: "
            f"expected {json.dumps(rmlvo, ensure_ascii=False, sort_keys=True)}, "
            f"observed {json.dumps(observed, ensure_ascii=False, sort_keys=True)}"
        )
    return observed


def read_keyboard_fixture_events(container: str) -> list[dict[str, Any]]:
    probe = r"""
import json
import os
import stat
import sys

path = sys.argv[1]
limit = int(sys.argv[2])
try:
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
except FileNotFoundError:
    raise SystemExit(75)
try:
    details = os.fstat(descriptor)
    if not stat.S_ISREG(details.st_mode) or details.st_size > limit:
        raise SystemExit(70)
    payload = b''
    remaining = details.st_size
    while remaining:
        block = os.read(descriptor, remaining)
        if not block:
            raise SystemExit(71)
        payload += block
        remaining -= len(block)
    current = os.fstat(descriptor)
    if current.st_dev != details.st_dev or current.st_ino != details.st_ino:
        raise SystemExit(72)
finally:
    os.close(descriptor)
newline = payload.rfind(b'\n')
payload = payload[:newline + 1] if newline >= 0 else b''
text = payload.decode('utf-8', errors='strict')
lines = text.splitlines()
events = [json.loads(line) for line in lines if line]
print(json.dumps(events, ensure_ascii=True, separators=(',', ':')))
"""
    result = podman_exec(
        container,
        [
            "python3",
            "-c",
            probe,
            "/artifacts/keyboard-fixture.stdout",
            str(128 * 1024),
        ],
        check=False,
        announce=False,
    )
    if result.returncode:
        if result.returncode == 75:
            return []
        raise LabFailure("keyboard fixture event stream is unavailable or unsafe")
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise LabFailure("keyboard fixture event probe returned invalid JSON") from error
    if not isinstance(payload, list) or any(not isinstance(item, dict) for item in payload):
        raise LabFailure("keyboard fixture event probe returned invalid events")
    return payload


def load_keyboard_fixture_events(path: Path) -> list[dict[str, Any]]:
    ensure_private_regular_file(path)
    raw = path.read_bytes()
    if not raw or len(raw) > 128 * 1024 or b"\0" in raw:
        raise LabFailure("keyboard fixture event stream has an invalid size")
    try:
        lines = raw.decode("utf-8", errors="strict").splitlines()
    except UnicodeDecodeError as error:
        raise LabFailure("keyboard fixture event stream is not UTF-8") from error
    events: list[dict[str, Any]] = []
    for line in lines:
        try:
            event = json.loads(line, object_pairs_hook=_json_object_without_duplicates)
        except json.JSONDecodeError as error:
            raise LabFailure("keyboard fixture event stream is not JSON") from error
        if not isinstance(event, dict):
            raise LabFailure("keyboard fixture event is not an object")
        events.append(event)
    return events


def keyboard_expected_texts(scenario: dict[str, Any]) -> list[str]:
    value = ""
    expected: list[str] = []
    for phase in scenario["phases"]:
        for item in phase["inputs"]:
            value += item["expected_text"]
            expected.append(value)
    return expected


KEYBOARD_LIVE_CHECK_NAMES = (
    "evidence_shape",
    "scenario_digest_bound",
    "scenario_content_bound",
    "input_keycodes_bound",
    "phase_configurations_bound",
    "client_xkb_queries_bound",
    "client_press_release_observed",
    "server_press_release_stable",
    "fixture_event_sequence_exact",
    "application_text_authoritative",
    "fixture_clean_exit",
    "process_identity_unchanged",
    "connection_identity_unchanged",
    "runtime_replacement_proven",
)
KEYBOARD_DEVICE_RE = re.compile(
    r"wlr_seat_keyboard_notify_key\([^,]+, [0-9]+, "
    r"(?P<keycode>[0-9]+), (?P<state>[01])\)"
)
KEYBOARD_CLIENT_SEND_RE = re.compile(
    r"(?m)^[^\r\n]*\bdo_send_keyboard\((?P<arguments>[^\r\n]*)\)\s*$"
)


def keyboard_keymap_installed_pattern(rmlvo: dict[str, Any]) -> str:
    """Synchronise on the server installing the client's layouts and model.

    The server may append groups after the client's own layouts, so only the
    prefix of the installed layout list is bound.  This is not acceptance
    evidence: the typed text of each phase is.
    """
    layouts = re.escape(",".join(rmlvo["layouts"]))
    model = re.escape(rmlvo["model"])
    return rf"set_layout\('{layouts}(?:,[^'\n]*)?', '{model}', [^\n]*\) keymap installed"


def parse_keyboard_client_trace(
    path: Path,
    start: int,
    end: int,
) -> dict[str, Any]:
    """Parse actual client key packets from one bounded log interval."""
    raw = path.read_bytes()
    if (
        not isinstance(start, int)
        or isinstance(start, bool)
        or not isinstance(end, int)
        or isinstance(end, bool)
        or start < 0
        or end <= start
        or end > len(raw)
        or end - start > FRAME_LOG_TOTAL_BYTES
    ):
        raise LabFailure("keyboard client trace range is invalid")
    payload = raw[start:end]
    try:
        text_value = payload.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise LabFailure("keyboard client trace is not UTF-8") from error
    events: list[dict[str, Any]] = []
    for match in KEYBOARD_CLIENT_SEND_RE.finditer(text_value):
        try:
            values = ast.literal_eval(f"({match.group('arguments')})")
        except (SyntaxError, ValueError) as error:
            raise LabFailure("keyboard client trace has invalid packet arguments") from error
        if not isinstance(values, tuple) or len(values) != 5:
            raise LabFailure("keyboard client trace has an invalid packet shape")
        packet, window, keyname, pressed, attrs = values
        if not isinstance(attrs, dict) or set(attrs) != {"modifiers", "keyval", "string", "keycode", "group"}:
            raise LabFailure("keyboard client trace has invalid packet attributes")
        modifiers, keyval, keystr, keycode, group = (
            attrs[name] for name in ("modifiers", "keyval", "string", "keycode", "group")
        )
        if (
            packet != "keyboard-event"
            or _exact_int(window, positive=True) is None
            or not _bounded_utf8_string(keyname, 256, nonempty=True)
            or not isinstance(pressed, bool)
            or not isinstance(modifiers, (tuple, list))
            or len(modifiers) > 32
            or any(
                not _bounded_utf8_string(modifier, 256)
                for modifier in modifiers
            )
            or _exact_int(keyval) is None
            or not _bounded_utf8_string(keystr, 256)
            or _exact_int(keycode, positive=True) is None
            or keycode < 8
            or keycode > 255
            or _exact_int(group) is None
            or group < 0
            or group > 3
        ):
            raise LabFailure("keyboard client trace has invalid packet values")
        events.append(
            {
                "group": group,
                "keycode": keycode,
                "keyname": keyname,
                "keysym": keyval,
                "modifiers": list(modifiers),
                "pressed": pressed,
                "string": keystr,
                "window": window,
            }
        )
    return {
        "events": events,
        "sha256": hashlib.sha256(payload).hexdigest(),
    }


def keyboard_client_packet_patterns(
    window: int, keysym: int, keycode: int, group: int, text_value: str,
) -> tuple[str, str]:
    """Wait for the exact current helper shape; retained parsing proves values."""
    keyname = r"(?:'(?:\\.|[^'\\\r\n])*'|\"(?:\\.|[^\"\\\r\n])*\")"
    prefix = rf"do_send_keyboard\('keyboard-event', {window}, " + keyname
    suffix = (
        rf", \{{'modifiers': \[[^\]\r\n]*\], 'keyval': {keysym}, "
        + r"'string': " + re.escape(repr(text_value))
        + rf", 'keycode': {keycode}, 'group': {group}\}}\)"
    )
    return prefix + r", True" + suffix, prefix + r", False" + suffix


def parse_keyboard_server_trace(
    path: Path,
    start: int,
    end: int,
) -> dict[str, Any]:
    """Parse the server's seat key notifications from one bounded log interval."""
    raw = path.read_bytes()
    if (
        not isinstance(start, int)
        or isinstance(start, bool)
        or not isinstance(end, int)
        or isinstance(end, bool)
        or start < 0
        or end <= start
        or end > len(raw)
        or end - start > FRAME_LOG_TOTAL_BYTES
    ):
        raise LabFailure("keyboard server trace range is invalid")
    try:
        text_value = raw[start:end].decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise LabFailure("keyboard server trace is not UTF-8") from error
    device = [
        {
            "keycode": int(match.group("keycode")),
            "pressed": match.group("state") == "1",
        }
        for match in KEYBOARD_DEVICE_RE.finditer(text_value)
    ]
    return {
        "device": device,
        "sha256": hashlib.sha256(raw[start:end]).hexdigest(),
    }


def keyboard_live_checks(
    evidence: dict[str, Any],
    scenario: dict[str, Any],
    scenario_sha256: str,
) -> dict[str, bool]:
    """Validate every authority required by the keyboard live regression."""
    checks = dict.fromkeys(KEYBOARD_LIVE_CHECK_NAMES, False)
    try:
        if not isinstance(evidence, dict) or set(evidence) not in (
            {
                "application",
                "identity_snapshots",
                "phases",
                "runtime_replacement",
                "scenario",
                "schema",
                "window_id",
                "xpra_window_id",
            },
            {
                "application",
                "checks",
                "identity_snapshots",
                "phases",
                "runtime_replacement",
                "scenario",
                "schema",
                "window_id",
                "xpra_window_id",
            },
        ):
            return checks
        checks["evidence_shape"] = _exact_int(evidence.get("schema")) == 2
        scenario_binding = evidence.get("scenario")
        if not isinstance(scenario_binding, dict) or set(scenario_binding) != {
            "data",
            "sha256",
        }:
            return checks
        checks["scenario_digest_bound"] = bool(
            re.fullmatch(r"[0-9a-f]{64}", scenario_sha256)
            and scenario_binding.get("sha256") == scenario_sha256
        )
        checks["scenario_content_bound"] = scenario_binding.get("data") == scenario

        window_id = _exact_int(evidence.get("window_id"), positive=True)
        xpra_window_id = _exact_int(evidence.get("xpra_window_id"), positive=True)

        phases = evidence.get("phases")
        scenario_phases = scenario.get("phases")
        if not isinstance(phases, list) or not isinstance(scenario_phases, list):
            return checks
        if len(phases) != len(scenario_phases) or len(phases) < 2:
            return checks
        input_keycodes_bound = window_id is not None and xpra_window_id is not None
        phase_configurations_bound = True
        client_queries_bound = True
        client_input_observed = True
        server_press_release_stable = True
        expected_texts: list[str] = []
        expected_event_inputs: list[dict[str, Any]] = []
        expected_configurations: list[str] = []
        cumulative_text = ""
        last_client_log_end = 0
        last_server_log_end = 0
        for phase, expected_phase in zip(phases, scenario_phases, strict=True):
            expected_rmlvo = expected_phase.get("rmlvo")
            expected_inputs = expected_phase.get("inputs")
            expected_configurations.append(
                json.dumps(
                    expected_rmlvo,
                    ensure_ascii=True,
                    separators=(",", ":"),
                    sort_keys=True,
                )
            )
            if not isinstance(phase, dict) or set(phase) != {
                "client_query",
                "inputs",
                "name",
                "rmlvo",
            }:
                phase_configurations_bound = False
                continue
            phase_configurations_bound &= bool(
                phase.get("name") == expected_phase.get("name")
                and phase.get("rmlvo") == expected_rmlvo
            )
            client_queries_bound &= phase.get("client_query") == expected_rmlvo
            inputs = phase.get("inputs")
            if (
                not isinstance(inputs, list)
                or not isinstance(expected_inputs, list)
                or len(inputs) != len(expected_inputs)
            ):
                input_keycodes_bound = False
                client_input_observed = False
                server_press_release_stable = False
                continue
            for item, expected_item in zip(inputs, expected_inputs, strict=True):
                if not isinstance(item, dict) or set(item) != {
                    "application_text",
                    "client",
                    "client_log_range",
                    "client_trace",
                    "expected_text",
                    "group",
                    "keycode",
                    "server_log_range",
                    "server_trace",
                }:
                    input_keycodes_bound = False
                    client_input_observed = False
                    server_press_release_stable = False
                    continue
                expected_character = expected_item.get("expected_text")
                cumulative_text += expected_character
                expected_texts.append(cumulative_text)
                group = expected_item.get("group")
                keycode = _exact_int(expected_item.get("keycode"), positive=True)
                client_record = item.get("client")
                client_trace = item.get("client_trace")
                client_log_range = item.get("client_log_range")
                trace = item.get("server_trace")
                log_range = item.get("server_log_range")
                if not isinstance(client_record, dict) or set(client_record) != {
                    "display",
                    "focus_before",
                    "group_after",
                    "group_before",
                    "group_requested",
                    "keysym",
                    "keysym_name",
                    "physical_keycode",
                    "press",
                    "release",
                    "schema",
                    "window",
                }:
                    client_input_observed = False
                    client_record = {}
                input_keycodes_bound &= bool(
                    keycode is not None
                    and 8 <= keycode <= 255
                    and _exact_int(item.get("keycode"), positive=True) == keycode
                    # The XTEST driver reports the X11 keycode it pressed.
                    and _exact_int(client_record.get("physical_keycode"), positive=True)
                    == keycode
                )
                keysym = _exact_int(client_record.get("keysym"), positive=True)
                client_input_observed &= bool(
                    keycode is not None
                    and _exact_int(item.get("group")) == group
                    and item.get("expected_text") == expected_character
                    and item.get("application_text") == cumulative_text
                    and _exact_int(client_record.get("schema")) == 1
                    and client_record.get("display") == CLIENT_DISPLAY
                    and client_record.get("window") == window_id
                    and client_record.get("focus_before") == window_id
                    and _exact_int(client_record.get("group_requested")) == group
                    and _exact_int(client_record.get("group_before")) == group
                    and _exact_int(client_record.get("group_after")) == group
                    and client_record.get("press") is True
                    and client_record.get("release") is True
                    and keysym is not None
                    and isinstance(client_record.get("keysym_name"), str)
                    and re.fullmatch(
                        r"[A-Za-z0-9_]+", client_record.get("keysym_name", "")
                    )
                    is not None
                )
                if not isinstance(client_trace, dict) or set(client_trace) != {
                    "events",
                    "sha256",
                }:
                    client_input_observed = False
                    client_trace = {}
                client_events = client_trace.get("events")
                client_event_shape = bool(
                    isinstance(client_events, list)
                    and len(client_events) == 2
                    and all(
                        isinstance(value, dict)
                        and set(value)
                        == {
                            "group",
                            "keycode",
                            "keyname",
                            "keysym",
                            "modifiers",
                            "pressed",
                            "string",
                            "window",
                        }
                        for value in client_events
                    )
                )
                if client_event_shape:
                    client_press, client_release = client_events
                    client_range_ordered = bool(
                        isinstance(client_log_range, list)
                        and len(client_log_range) == 2
                        and _exact_int(client_log_range[0]) is not None
                        and _exact_int(client_log_range[1], positive=True) is not None
                        and client_log_range[1] > client_log_range[0]
                        and client_log_range[0] >= last_client_log_end
                    )
                    client_input_observed &= bool(
                        client_press.get("pressed") is True
                        and client_release.get("pressed") is False
                        and client_press.get("window") == xpra_window_id
                        and client_release.get("window") == xpra_window_id
                        and client_press.get("group") == group
                        and client_release.get("group") == group
                        and client_press.get("keycode") == keycode
                        and client_release.get("keycode") == keycode
                        and client_press.get("keysym") == keysym
                        and client_release.get("keysym") == keysym
                        and _bounded_utf8_string(
                            client_press.get("keyname"), 256, nonempty=True
                        )
                        and client_release.get("keyname")
                        == client_press.get("keyname")
                        and client_press.get("string") == expected_character
                        and client_release.get("string") == expected_character
                        and isinstance(client_press.get("modifiers"), list)
                        and client_release.get("modifiers")
                        == client_press.get("modifiers")
                        and all(
                            isinstance(modifier, str)
                            for modifier in client_press.get("modifiers", ())
                        )
                        and client_range_ordered
                        and re.fullmatch(
                            r"[0-9a-f]{64}", str(client_trace.get("sha256", ""))
                        )
                    )
                    if client_range_ordered:
                        last_client_log_end = client_log_range[1]
                else:
                    client_input_observed = False
                if not isinstance(trace, dict) or set(trace) != {"device", "sha256"}:
                    server_press_release_stable = False
                    trace = {}
                device = trace.get("device")
                # Which physical server key carries the symbol is the server's
                # choice: only one press and one release of the same key count.
                device_shape = bool(
                    isinstance(device, list)
                    and len(device) == 2
                    and all(
                        isinstance(value, dict)
                        and set(value) == {"keycode", "pressed"}
                        for value in device
                    )
                    and device[0].get("pressed") is True
                    and device[1].get("pressed") is False
                )
                server_keycode = (
                    _exact_int(device[0].get("keycode"), positive=True)
                    if device_shape
                    else None
                )
                server_range_ordered = bool(
                    isinstance(log_range, list)
                    and len(log_range) == 2
                    and _exact_int(log_range[0]) is not None
                    and _exact_int(log_range[1], positive=True) is not None
                    and log_range[1] > log_range[0]
                    and log_range[0] >= last_server_log_end
                )
                server_press_release_stable &= bool(
                    device_shape
                    and server_keycode is not None
                    and 8 <= server_keycode <= 255
                    and _exact_int(device[1].get("keycode"), positive=True)
                    == server_keycode
                    and server_range_ordered
                    and re.fullmatch(r"[0-9a-f]{64}", str(trace.get("sha256", "")))
                )
                if server_range_ordered:
                    last_server_log_end = log_range[1]
                expected_event_inputs.append(
                    {
                        "after": cumulative_text,
                        "before": cumulative_text[: -len(expected_character)],
                        "hardware_keycode": server_keycode,
                        "keyval": keysym,
                    }
                )
        checks["input_keycodes_bound"] = bool(input_keycodes_bound)
        checks["phase_configurations_bound"] = bool(
            phase_configurations_bound
            and len(set(expected_configurations)) == len(expected_configurations)
        )
        checks["client_xkb_queries_bound"] = client_queries_bound
        checks["client_press_release_observed"] = client_input_observed
        checks["server_press_release_stable"] = server_press_release_stable

        application = evidence.get("application")
        if not isinstance(application, dict) or set(application) != {
            "events",
            "exit_status",
            "final_text",
            "observed_texts",
        }:
            return checks
        events = application.get("events")
        event_sequence_exact = isinstance(events, list) and len(events) == (
            2 + 3 * len(expected_event_inputs)
        )
        event_texts: list[str] = []
        if event_sequence_exact:
            ready = events[0]
            closed = events[-1]
            event_sequence_exact = bool(
                isinstance(ready, dict)
                and set(ready)
                == {
                    "backend",
                    "event",
                    "monotonic_ns",
                    "schema",
                    "sequence",
                    "text",
                    "title",
                }
                and ready.get("event") == "ready"
                and ready.get("backend")
                and "wayland" in str(ready.get("backend")).casefold()
                and ready.get("text") == ""
                and ready.get("title") == KEYBOARD_FIXTURE_TITLE
                and isinstance(closed, dict)
                and set(closed)
                == {"event", "monotonic_ns", "schema", "sequence", "text"}
                and closed.get("event") == "closed"
                and closed.get("text") == (expected_texts[-1] if expected_texts else "")
            )
            monotonic_values: list[int] = []
            for index, expected in enumerate(expected_event_inputs):
                press, changed, release = events[1 + index * 3 : 4 + index * 3]
                event_sequence_exact &= bool(
                    isinstance(press, dict)
                    and isinstance(changed, dict)
                    and isinstance(release, dict)
                    and set(press)
                    == {
                        "event",
                        "hardware_keycode",
                        "keyname",
                        "keyval",
                        "monotonic_ns",
                        "schema",
                        "sequence",
                        "text",
                    }
                    and set(release) == set(press)
                    and set(changed)
                    == {"event", "monotonic_ns", "schema", "sequence", "text"}
                    and press.get("event") == "key-press"
                    and changed.get("event") == "changed"
                    and release.get("event") == "key-release"
                    and press.get("hardware_keycode") == expected["hardware_keycode"]
                    and release.get("hardware_keycode") == expected["hardware_keycode"]
                    and press.get("keyval") == expected["keyval"]
                    and release.get("keyval") == expected["keyval"]
                    and _bounded_utf8_string(
                        press.get("keyname"), 256, nonempty=True
                    )
                    and release.get("keyname") == press.get("keyname")
                    and press.get("text") == expected["before"]
                    and changed.get("text") == expected["after"]
                    and release.get("text") == expected["after"]
                )
                event_texts.append(changed.get("text") if isinstance(changed, dict) else "")
            for sequence, event in enumerate(events):
                if not isinstance(event, dict):
                    event_sequence_exact = False
                    continue
                monotonic = _exact_int(event.get("monotonic_ns"), positive=True)
                event_sequence_exact &= bool(
                    _exact_int(event.get("schema")) == 1
                    and _exact_int(event.get("sequence")) == sequence
                    and monotonic is not None
                )
                if monotonic is not None:
                    monotonic_values.append(monotonic)
            event_sequence_exact &= bool(
                len(monotonic_values) == len(events)
                and all(left < right for left, right in pairwise(monotonic_values))
            )
        checks["fixture_event_sequence_exact"] = bool(event_sequence_exact)
        checks["application_text_authoritative"] = bool(
            event_sequence_exact
            and application.get("observed_texts") == expected_texts
            and event_texts == expected_texts
            and application.get("final_text")
            == (expected_texts[-1] if expected_texts else "")
        )
        checks["fixture_clean_exit"] = bool(
            _exact_int(application.get("exit_status")) == 0
            and isinstance(events, list)
            and events
            and isinstance(events[-1], dict)
            and events[-1].get("event") == "closed"
        )

        identities = evidence.get("identity_snapshots")
        identity_shape = isinstance(identities, list) and len(identities) == len(phases) + 1

        def valid_identity(value: Any) -> bool:
            if not isinstance(value, dict) or set(value) != {
                "connection",
                "process",
            }:
                return False
            connection = value.get("connection")
            process = value.get("process")

            def valid_process(candidate: Any) -> bool:
                return bool(
                    isinstance(candidate, dict)
                    and set(candidate) == {"cmdline_sha256", "pid", "start_ticks"}
                    and _exact_int(candidate.get("pid"), positive=True) is not None
                    and re.fullmatch(r"[1-9][0-9]*", str(candidate.get("start_ticks", "")))
                    and re.fullmatch(
                        r"[0-9a-f]{64}", str(candidate.get("cmdline_sha256", ""))
                    )
                )

            return bool(
                valid_process(process)
                and isinstance(connection, dict)
                and set(connection)
                == {
                    "family",
                    "inode",
                    "local_address",
                    "local_port",
                    "remote_address",
                    "remote_port",
                    "state",
                }
                and connection.get("family") in {"tcp4", "tcp6"}
                and _exact_int(connection.get("inode"), positive=True) is not None
                and _exact_int(connection.get("local_port"), positive=True) is not None
                and _exact_int(connection.get("remote_port"), positive=True) is not None
                and connection.get("state") == "established"
                and re.fullmatch(r"[0-9A-F]+", str(connection.get("local_address", "")))
                and re.fullmatch(r"[0-9A-F]+", str(connection.get("remote_address", "")))
            )

        if identity_shape:
            identity_shape = all(
                isinstance(snapshot, dict)
                and set(snapshot) == {"client", "server"}
                and valid_identity(snapshot.get("client"))
                and valid_identity(snapshot.get("server"))
                for snapshot in identities
            )
        if identity_shape:
            identity_shape = all(
                snapshot["client"]["connection"]["family"]
                == snapshot["server"]["connection"]["family"]
                and snapshot["client"]["connection"]["local_address"]
                == snapshot["server"]["connection"]["remote_address"]
                and snapshot["client"]["connection"]["remote_address"]
                == snapshot["server"]["connection"]["local_address"]
                and snapshot["client"]["connection"]["local_port"]
                == snapshot["server"]["connection"]["remote_port"]
                and snapshot["client"]["connection"]["remote_port"] == SERVER_PORT
                and snapshot["server"]["connection"]["local_port"] == SERVER_PORT
                for snapshot in identities
            )
        process_unchanged = False
        connection_unchanged = False
        if identity_shape:
            first = identities[0]
            process_unchanged = all(
                snapshot[role]["process"] == first[role]["process"]
                for snapshot in identities[1:]
                for role in ("client", "server")
            )
            connection_unchanged = all(
                snapshot[role]["connection"] == first[role]["connection"]
                for snapshot in identities[1:]
                for role in ("client", "server")
            )
        checks["process_identity_unchanged"] = process_unchanged
        checks["connection_identity_unchanged"] = connection_unchanged

        replacement = evidence.get("runtime_replacement")
        before_rmlvo = scenario_phases[0].get("rmlvo")
        after_rmlvo = scenario_phases[-1].get("rmlvo")
        checks["runtime_replacement_proven"] = bool(
            isinstance(replacement, dict)
            and set(replacement)
            == {
                "after_rmlvo",
                "application_observed_after_replacement",
                "before_rmlvo",
                "configuration_changed",
                "connection_unchanged",
                "processes_unchanged",
            }
            and isinstance(before_rmlvo, dict)
            and isinstance(after_rmlvo, dict)
            and replacement.get("before_rmlvo") == before_rmlvo
            and replacement.get("after_rmlvo") == after_rmlvo
            and replacement.get("configuration_changed") is True
            and before_rmlvo != after_rmlvo
            and replacement.get("processes_unchanged") is True
            and replacement.get("connection_unchanged") is True
            and process_unchanged
            and connection_unchanged
            and replacement.get("application_observed_after_replacement") is True
            and bool(expected_texts)
            and application.get("final_text") == expected_texts[-1]
        )
    except (KeyError, TypeError, ValueError, UnicodeError):
        return checks
    return checks


def keyboard_embedded_checks_match(
    evidence: dict[str, Any],
    scenario: dict[str, Any],
    scenario_sha256: str,
) -> bool:
    """Recompute finalized checks and reject missing, extra, or forged entries."""
    recorded = evidence.get("checks") if isinstance(evidence, dict) else None
    if (
        not isinstance(recorded, dict)
        or set(recorded) != set(KEYBOARD_LIVE_CHECK_NAMES)
        or any(value is not True for value in recorded.values())
    ):
        return False
    candidate = dict(evidence)
    candidate.pop("checks", None)
    computed = keyboard_live_checks(candidate, scenario, scenario_sha256)
    return recorded == computed and all(computed.values())


def keyboard_artifact_evidence_matches(
    evidence: dict[str, Any],
    directory: Path,
) -> bool:
    """Reparse retained authority artifacts and cross-bind their report records."""
    try:
        server_log = directory / "server.stderr"
        client_log = directory / "client.stdout"
        ensure_private_regular_file(server_log)
        ensure_private_regular_file(client_log)
        phases = evidence.get("phases")
        if not isinstance(phases, list) or not phases:
            return False
        for phase in phases:
            if not isinstance(phase, dict):
                return False
            inputs = phase.get("inputs")
            if not isinstance(inputs, list):
                return False
            for item in inputs:
                if not isinstance(item, dict):
                    return False
                client_trace = item.get("client_trace")
                client_log_range = item.get("client_log_range")
                trace = item.get("server_trace")
                log_range = item.get("server_log_range")
                if (
                    not isinstance(client_trace, dict)
                    or not isinstance(client_log_range, list)
                    or len(client_log_range) != 2
                    or parse_keyboard_client_trace(
                        client_log, client_log_range[0], client_log_range[1]
                    )
                    != client_trace
                    or not isinstance(trace, dict)
                    or not isinstance(log_range, list)
                    or len(log_range) != 2
                    or parse_keyboard_server_trace(
                        server_log, log_range[0], log_range[1]
                    )
                    != trace
                ):
                    return False
        application = evidence.get("application")
        return bool(
            isinstance(application, dict)
            and load_keyboard_fixture_events(directory / "keyboard-fixture.stdout")
            == application.get("events")
            and process_exit_status(directory, "keyboard-fixture")
            == application.get("exit_status")
        )
    except (LabFailure, OSError, TypeError, ValueError):
        return False


def exercise_wayland_keyboard(
    server: str,
    server_pid: int,
    client: str,
    client_pid: int,
    window_id: str,
    xpra_window_id: int,
    directory: Path,
    scenario: dict[str, Any],
    scenario_sha256: str,
) -> dict[str, Any]:
    """Drive the real client XKB/XTEST path and retain bounded live evidence."""
    expected_window_id = int(window_id, 0)
    expected_texts = keyboard_expected_texts(scenario)

    def fixture_ready() -> bool:
        events = read_keyboard_fixture_events(server)
        if not events:
            return False
        first = events[0]
        if (
            first.get("event") != "ready"
            or first.get("title") != KEYBOARD_FIXTURE_TITLE
            or first.get("text") != ""
        ):
            raise LabFailure("keyboard fixture published invalid readiness evidence")
        return True

    wait_for("native Wayland keyboard fixture readiness", fixture_ready)
    podman_exec(
        client,
        [
            "env",
            f"DISPLAY={CLIENT_DISPLAY}",
            "xdotool",
            "windowactivate",
            "--sync",
            window_id,
        ],
    )
    identity_snapshots = [
        keyboard_identity_snapshot(server, server_pid, client, client_pid)
    ]
    # The client was seeded with the last phase's map before it attached.
    baseline_pattern = keyboard_keymap_installed_pattern(scenario["phases"][-1]["rmlvo"])
    wait_for(
        "initial client keymap installation on the server",
        lambda: container_artifact_suffix_matches(
            server,
            "server.stderr",
            0,
            (baseline_pattern,),
        ),
    )
    phases: list[dict[str, Any]] = []
    observed_texts: list[str] = []
    input_index = 0
    for phase in scenario["phases"]:
        rmlvo = phase["rmlvo"]
        phase_log_start = container_artifact_size(server, "server.stderr")
        query = configure_client_xkb(client, rmlvo)
        keymap_pattern = keyboard_keymap_installed_pattern(rmlvo)

        def server_installed_phase_keymap(
            offset: int = phase_log_start,
            pattern: str = keymap_pattern,
        ) -> bool:
            return container_artifact_suffix_matches(
                server,
                "server.stderr",
                offset,
                (pattern,),
            )

        # Synchronisation only: the phase's typed text is the acceptance evidence.
        wait_for(
            f"server keymap installation for phase {phase['name']}",
            server_installed_phase_keymap,
        )
        phase_inputs: list[dict[str, Any]] = []
        for item in phase["inputs"]:
            group = item["group"]
            keycode = item["keycode"]
            client_log_start = container_artifact_size(client, "client.stdout")
            log_start = container_artifact_size(server, "server.stderr")
            driver = podman_exec(
                client,
                [
                    "/usr/local/bin/xpra-xkb-xtest-driver",
                    CLIENT_DISPLAY,
                    window_id,
                    str(group),
                    str(keycode),
                ],
            )
            try:
                client_record = json.loads(
                    driver.stdout,
                    object_pairs_hook=_json_object_without_duplicates,
                )
            except json.JSONDecodeError as error:
                raise LabFailure("keyboard XTEST driver returned invalid JSON") from error
            if not isinstance(client_record, dict):
                raise LabFailure("keyboard XTEST driver returned invalid evidence")
            client_keysym = _exact_int(client_record.get("keysym"), positive=True)
            client_keyname = client_record.get("keysym_name")
            if client_keysym is None or not isinstance(client_keyname, str):
                raise LabFailure("keyboard XTEST driver returned invalid symbol evidence")
            client_patterns = keyboard_client_packet_patterns(
                xpra_window_id, client_keysym, keycode, group, item["expected_text"],
            )
            wait_for(
                f"full-stack Xpra client press/release trace for input {input_index + 1}",
                lambda offset=client_log_start, patterns=client_patterns: (
                    container_artifact_suffix_matches(
                        client,
                        "client.stdout",
                        offset,
                        patterns,
                    )
                ),
            )
            client_log_end = container_artifact_size(client, "client.stdout")
            input_index += 1
            expected_count = input_index

            def application_observed_input(count: int = expected_count) -> bool:
                events = read_keyboard_fixture_events(server)
                changed = [
                    event.get("text")
                    for event in events
                    if event.get("event") == "changed"
                ]
                if changed != expected_texts[: len(changed)]:
                    raise LabFailure(
                        "keyboard fixture observed missing, extra, or reordered text"
                    )
                releases = sum(
                    event.get("event") == "key-release" for event in events
                )
                return changed == expected_texts[:count] and releases == count

            wait_for(
                f"application text after keyboard input {input_index}",
                application_observed_input,
            )
            changed_texts = [
                event.get("text")
                for event in read_keyboard_fixture_events(server)
                if event.get("event") == "changed"
            ]
            if changed_texts != expected_texts[:expected_count]:
                raise LabFailure("keyboard fixture observation changed after acceptance")
            observed_text = changed_texts[-1]
            # The server may use any key that produces the client's symbol.
            trace_patterns = (
                r"wlr_seat_keyboard_notify_key\([^,\n]+, [0-9]+, [0-9]+, 1\)",
                r"wlr_seat_keyboard_notify_key\([^,\n]+, [0-9]+, [0-9]+, 0\)",
            )

            def server_observed_input(
                offset: int = log_start,
                patterns: tuple[str, ...] = trace_patterns,
            ) -> bool:
                return container_artifact_suffix_matches(
                    server,
                    "server.stderr",
                    offset,
                    patterns,
                )

            wait_for(
                f"server keyboard trace for input {input_index}",
                server_observed_input,
            )
            log_end = container_artifact_size(server, "server.stderr")
            observed_texts.append(observed_text)
            phase_inputs.append(
                {
                    "application_text": observed_text,
                    "client": client_record,
                    "client_log_range": [client_log_start, client_log_end],
                    "expected_text": item["expected_text"],
                    "group": group,
                    "keycode": keycode,
                    "server_log_range": [log_start, log_end],
                }
            )
        phases.append(
            {
                "client_query": query,
                "inputs": phase_inputs,
                "name": phase["name"],
                "rmlvo": rmlvo,
            }
        )
        identity_snapshots.append(
            keyboard_identity_snapshot(server, server_pid, client, client_pid)
        )
    return {
        "attempted": True,
        "evidence": {
            "identity_snapshots": identity_snapshots,
            "phases": phases,
            "scenario": {"data": scenario, "sha256": scenario_sha256},
            "schema": 2,
            "window_id": expected_window_id,
            "xpra_window_id": xpra_window_id,
        },
        "observed_texts": observed_texts,
    }


def finalize_wayland_keyboard_evidence(
    interaction: dict[str, Any],
    directory: Path,
    scenario: dict[str, Any],
    scenario_sha256: str,
) -> dict[str, Any]:
    evidence = interaction.get("evidence")
    if not isinstance(evidence, dict):
        raise LabFailure("keyboard live evidence is unavailable")
    server_log = directory / "server.stderr"
    client_log = directory / "client.stdout"
    for phase in evidence.get("phases", ()):
        for item in phase.get("inputs", ()):
            client_log_range = item.get("client_log_range")
            if not isinstance(client_log_range, list) or len(client_log_range) != 2:
                raise LabFailure("keyboard client trace range is unavailable")
            item["client_trace"] = parse_keyboard_client_trace(
                client_log,
                client_log_range[0],
                client_log_range[1],
            )
            log_range = item.get("server_log_range")
            if not isinstance(log_range, list) or len(log_range) != 2:
                raise LabFailure("keyboard input trace range is unavailable")
            item["server_trace"] = parse_keyboard_server_trace(
                server_log,
                log_range[0],
                log_range[1],
            )
    events = load_keyboard_fixture_events(directory / "keyboard-fixture.stdout")
    expected_texts = keyboard_expected_texts(scenario)
    evidence["application"] = {
        "events": events,
        "exit_status": process_exit_status(directory, "keyboard-fixture"),
        "final_text": events[-1].get("text") if events else "",
        "observed_texts": [
            event.get("text") for event in events if event.get("event") == "changed"
        ],
    }
    identities = evidence.get("identity_snapshots", ())
    process_unchanged = bool(
        identities
        and all(
            snapshot[role]["process"] == identities[0][role]["process"]
            for snapshot in identities[1:]
            for role in ("client", "server")
        )
    )
    connection_unchanged = bool(
        identities
        and all(
            snapshot[role]["connection"] == identities[0][role]["connection"]
            for snapshot in identities[1:]
            for role in ("client", "server")
        )
    )
    phase_configurations = [phase["rmlvo"] for phase in evidence.get("phases", ())]
    evidence["runtime_replacement"] = {
        "after_rmlvo": phase_configurations[-1] if phase_configurations else {},
        "application_observed_after_replacement": bool(
            len(phase_configurations) >= 2
            and evidence["application"]["final_text"] == expected_texts[-1]
        ),
        "before_rmlvo": phase_configurations[0] if phase_configurations else {},
        "configuration_changed": bool(
            len(phase_configurations) >= 2
            and all(
                left != right
                for left, right in pairwise(phase_configurations)
            )
        ),
        "connection_unchanged": connection_unchanged,
        "processes_unchanged": process_unchanged,
    }
    evidence["checks"] = keyboard_live_checks(
        evidence,
        scenario,
        scenario_sha256,
    )
    if not keyboard_embedded_checks_match(evidence, scenario, scenario_sha256):
        failed = sorted(name for name, passed in evidence["checks"].items() if not passed)
        detail = ", ".join(failed) if failed else "embedded check schema mismatch"
        raise LabFailure(f"keyboard live evidence failed: {detail}")
    if not keyboard_artifact_evidence_matches(evidence, directory):
        raise LabFailure("keyboard live evidence does not match retained artifacts")
    interaction["observed_texts"] = evidence["application"]["observed_texts"]
    return interaction


def parse_interaction_scroll_events(text: str) -> list[dict[str, Any]]:
    if len(text.encode("utf-8")) > 16 * 1024 or (text and not text.endswith("\n")):
        raise LabFailure("scroll fixture stream is oversized or incomplete")
    events = []
    position = [0.0, 0.0]
    previous_time = 0
    for line in text.splitlines():
        try:
            event = json.loads(line, object_pairs_hook=_json_object_without_duplicates)
        except (ValueError, TypeError) as error:
            raise LabFailure("scroll fixture event is not JSON") from error
        if (
            type(event) is not dict
            or set(event) != {"schema", "seq", "monotonic_ns", "delta", "position"}
            or type(event["schema"]) is not int or event["schema"] != 1
            or type(event["seq"]) is not int or event["seq"] != len(events)
            or type(event["monotonic_ns"]) is not int or event["monotonic_ns"] <= previous_time
            or len(events) >= 64
        ):
            raise LabFailure("scroll fixture event identity is invalid")
        for key in ("delta", "position"):
            values = event[key]
            if type(values) is not list or len(values) != 2 or any(
                type(value) not in (int, float) or abs(value) > 1_000_000
                or not math.isfinite(value) for value in values
            ):
                raise LabFailure("scroll fixture coordinates are invalid")
        if event["delta"] == [0, 0]:
            raise LabFailure("scroll fixture recorded an empty event")
        position = [value + delta for value, delta in zip(position, event["delta"])]
        if event["position"] != position:
            raise LabFailure("scroll fixture cumulative displacement is inconsistent")
        previous_time = event["monotonic_ns"]
        events.append(event)
    return events


def interaction_scroll_checks(evidence: Any) -> dict[str, bool]:
    expected_deltas = [[0, 1.5], [0, 1.5], [0, -1.5], [0, -1.5], [1.5, 0], [-1.5, 0]]
    if type(evidence) is not dict:
        evidence = {}
    driver = evidence.get("driver")
    expected_axes = [[0, 15.0, 120], [0, 15.0, 120], [0, -15.0, -120],
                     [0, -15.0, -120], [1, 15.0, 120], [1, -15.0, -120]]
    events = evidence.get("events")
    hashes = evidence.get("pixel_hashes")
    try:
        valid_events = type(events) is list and parse_interaction_scroll_events(
            "".join(json.dumps(event, allow_nan=False) + "\n" for event in events)
        ) == events
    except (LabFailure, ValueError, TypeError, OverflowError):
        valid_events = False

    def exact(actual: Any, expected: Any) -> bool:
        # JSON type equality: bool must not stand in for a button or delta.
        try:
            return json.dumps(actual, allow_nan=False) == json.dumps(expected, allow_nan=False)
        except (ValueError, TypeError, OverflowError):
            return False

    # One stimulus may use either wire representation, never both. In
    # particular, initializing an X11 scroll valuator may leave only a discrete
    # event for the first step. Do not require a particular client filter or
    # allow a second same-direction operation to disappear from the accounting.
    packets = evidence.get("packets")
    valid_packets = type(packets) is list
    offset = 0
    if valid_packets:
        for button, distance in zip(INTERACTION_SCROLL_BUTTONS, (-1000, -1000, 1000, 1000, 1000, -1000)):
            if driver == "sway-axis" and exact(packets[offset:offset + 1], [["wheel", button, distance]]):
                offset += 1
            elif exact(packets[offset:offset + 2], [["button", button, True], ["button", button, False]]):
                offset += 2
            else:
                valid_packets = False
                break
        valid_packets = valid_packets and offset == len(packets)

    return {
        "scroll_driver_exact": type(driver) is str and driver in {"sway-axis", "x11-discrete"},
        "scroll_client_packets_exact": valid_packets,
        "scroll_native_axis_exact": exact(evidence.get("axes"), expected_axes),
        "scroll_stimuli_exact": exact(
            evidence.get("stimuli"),
            [[index, button] for index, button in enumerate(INTERACTION_SCROLL_BUTTONS, 1)]
            if driver == "sway-axis" else [],
        ),
        "scroll_application_displacement_exact": (
            valid_events and len(events) == 6
            and [event.get("delta") for event in events] == expected_deltas
        ),
        "scroll_visible_response": (
            type(hashes) is list and len(hashes) == 7
            and all(type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) for value in hashes)
            and all(left != right for left, right in pairwise(hashes))
        ),
    }


def interaction_scroll_evidence(directory: Path, record: dict[str, Any]) -> dict[str, Any]:
    """Rebuild the complete scroll stream after both workloads have exited."""
    if type(record) is not dict:
        raise LabFailure("scroll input record is missing")
    keys = ("driver", "wid", "client_log_start", "server_log_start")
    if not all(key in record for key in keys) or any(
        type(record[key]) is not int or record[key] < (1 if key == "wid" else 0)
        for key in keys[1:]
    ):
        raise LabFailure("scroll input identity is invalid")
    evidence = {key: record[key] for key in keys}
    if type(record["driver"]) is not str or record["driver"] not in {"sway-axis", "x11-discrete"}:
        raise LabFailure("scroll input driver is invalid")
    info_name = "server-info-interaction.txt" if record["driver"] == "sway-axis" else "server-info.txt"
    info = directory / info_name
    ensure_private_regular_file(info)
    if record["wid"] != server_xpra_window_id(info, (INTERACTION_READY_TITLE,)):
        raise LabFailure("scroll input does not target the title-bound fixture")
    stream = directory / INTERACTION_SCROLL_ARTIFACT
    ensure_private_regular_file(stream)
    if stream.stat().st_size > 16 * 1024:
        raise LabFailure("scroll fixture stream is oversized")
    evidence["events"] = parse_interaction_scroll_events(stream.read_text(encoding="utf-8"))
    logs = {}
    for role, filename in (("client", "client.stdout"), ("server", "server.stderr")):
        path = directory / filename
        ensure_private_regular_file(path)
        offset = record[f"{role}_log_start"]
        size = path.stat().st_size
        if offset > size or size - offset > FRAME_LOG_SCAN_BYTES:
            raise LabFailure("scroll log interval is invalid or oversized")
        with path.open("rb") as handle:
            handle.seek(offset)
            logs[role] = handle.read().decode("utf-8", errors="strict")
    packets = []
    for line in logs["client"].splitlines():
        match = re.search(r"(?:button packet: |send_wheel_delta\(\.\.\) )(\[.*\])$", line)
        if not match:
            continue
        try:
            packet = ast.literal_eval(match.group(1))
        except (ValueError, SyntaxError) as error:
            raise LabFailure("scroll packet log is malformed") from error
        if type(packet) is not list or not packet:
            raise LabFailure("scroll packet log is malformed")
        if packet[0] in ("wheel-motion", "pointer-wheel"):
            if len(packet) != 8 or any(type(packet[index]) is not int for index in (1, 2, 3)):
                raise LabFailure("scroll wheel packet fields are malformed")
            if packet[1] != record["wid"]:
                raise LabFailure("scroll wheel packet targets another window")
            packets.append(["wheel", packet[2], packet[3]])
        elif packet[0] == "pointer-button":
            if len(packet) != 8 or type(packet[4]) is not int or type(packet[5]) is not bool:
                raise LabFailure("scroll button packet fields are malformed")
            if packet[4] in (4, 5, 6, 7):
                if type(packet[3]) is not int or packet[3] != record["wid"]:
                    raise LabFailure("scroll button packet targets another window")
                packets.append(["button", packet[4], packet[5]])
        else:
            raise LabFailure("unexpected pointer packet in scroll interval")
    evidence["packets"] = packets
    evidence["axes"] = [[int(axis), float(distance), int(discrete)] for axis, distance, discrete in re.findall(
        r"do_wheel_motion\(\d+, (\d+), (-?[\d.]+), (-?\d+)\)", logs["server"]
    )]
    evidence["stimuli"] = []
    if record["driver"] == "sway-axis":
        path = directory / "sway-pointer.stdout"
        ensure_private_regular_file(path)
        if path.stat().st_size > 1024:
            raise LabFailure("virtual pointer stimulus stream is oversized")
        text = path.read_text(encoding="utf-8")
        if not text.endswith("\n"):
            raise LabFailure("virtual pointer stimulus stream is incomplete")
        error_path = directory / "sway-pointer.stderr"
        ensure_private_regular_file(error_path)
        if error_path.stat().st_size:
            raise LabFailure("virtual pointer device reported an error")
        lines = text.splitlines()
        if not lines or lines[0] != "pointer-capability-ready" or any(
            re.fullmatch(r"wheel [1-6] [4-7]", line) is None for line in lines[1:]
        ):
            raise LabFailure("virtual pointer stimulus stream is malformed")
        evidence["stimuli"] = [list(map(int, line.split()[1:])) for line in lines[1:]]
    pixel_hashes = []
    for name in ("interaction-after", *(f"interaction-scroll-{index}" for index in range(1, 7))):
        path = directory / f"{name}.rgb.png"
        ensure_private_regular_file(path)
        with Image.open(path) as image:
            pixel_hashes.append(hashlib.sha256(image.convert("RGB").tobytes()).hexdigest())
    evidence["pixel_hashes"] = pixel_hashes
    evidence["checks"] = interaction_scroll_checks(evidence)
    return evidence


def exercise_interaction_scroll(
    server: str, client: str, window_id: str, wid: int, directory: Path,
    geometry: dict[str, int], sway_socket: str | None,
) -> dict[str, Any]:
    record = {
        "driver": "sway-axis" if sway_socket else "x11-discrete", "wid": wid,
        "client_log_start": container_artifact_size(client, "client.stdout"),
        "server_log_start": container_artifact_size(server, "server.stderr"),
    }
    if sway_socket:
        sway_base = ["env", "XDG_RUNTIME_DIR=/tmp/client-runtime", "swaymsg", "-s", sway_socket]
        podman_exec(client, [*sway_base, "seat", "seat0", "cursor", "set",
                            str(geometry["x"] + geometry["width"] // 2),
                            str(geometry["y"] + geometry["height"] // 2)])
    previous = (directory / "interaction-after.rgb.png").read_bytes()
    for index, button in enumerate(INTERACTION_SCROLL_BUTTONS, 1):
        if sway_socket:
            # The persistent virtual device emits a protocol wheel step through
            # Sway. Do not use `swaymsg cursor press`: Sway 1.10.1 sends value120=1.
            podman_exec(client, ["python3", "-c", (
                "import socket, sys\n"
                "with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as control:\n"
                "    control.sendto(sys.argv[1].encode('ascii'), '/tmp/xpra-virtual-pointer-control')\n"
            ), f"{index} {button}"])
        else:
            podman_exec(client, ["env", f"DISPLAY={CLIENT_DISPLAY}", "xdotool", "click", str(button)])

        def received() -> bool:
            _offset, text = read_container_log_deltas(
                server, {INTERACTION_SCROLL_ARTIFACT: 0},
                markers={INTERACTION_SCROLL_ARTIFACT: ('"schema"',)},
            )[INTERACTION_SCROLL_ARTIFACT]
            events = parse_interaction_scroll_events(text)
            if len(events) > index:
                raise LabFailure(f"scroll step {index}: {len(events)} application events after {index} stimuli")
            return len(events) == index

        wait_for(f"remote scroll step {index}", received, timeout=5)

        def changed() -> bool:
            name = f"interaction-scroll-{index}"
            capture_xwd(client, directory, f"{name}.xwd", window_id=window_id, announce=False)
            convert_xwd(directory, name)
            return (directory / f"{name}.rgb.png").read_bytes() != previous

        wait_for(f"visible scroll step {index}", changed, timeout=5)
        previous = (directory / f"interaction-scroll-{index}.rgb.png").read_bytes()
    return record


def press_escape(client: str, window_id: str, compositor: dict[str, Any]) -> None:
    """Like a real keyboard: through the compositor, when the desktop of the client has one."""
    activate = ["env", f"DISPLAY={CLIENT_DISPLAY}", "xdotool", "windowactivate", "--sync", window_id]
    if not compositor.get("sway_socket"):
        podman_exec(client, [*activate, "key", "Escape"])
        return
    podman_exec(client, activate)
    # the keymap of this new virtual keyboard has to reach Xwayland before its key
    podman_exec(client, ["env", "XDG_RUNTIME_DIR=/tmp/client-runtime", f"WAYLAND_DISPLAY={compositor['wayland_display']}",
                         "wtype", "-s", "300", "-k", "Escape", "-s", "300"])


def exercise_interaction_fixture(
    server: str,
    client: str,
    window_id: str,
    directory: Path,
    *,
    close_with_keyboard: bool,
    xpra_wid: int,
    sway: dict[str, Any],
) -> dict[str, Any]:
    """Forward pointer and optional keyboard input through the real Xpra client."""
    sway_socket = sway.get("sway_socket")
    geometry = window_geometry(client, window_id)
    click_x = geometry["width"] // 2
    click_y = geometry["height"] // 2
    capture_xwd(
        client,
        directory,
        "interaction-before.xwd",
        window_id=window_id,
        announce=False,
    )
    before = convert_xwd(directory, "interaction-before")
    click_window(client, window_id, geometry, click_x, click_y, sway_socket)
    wait_for(
        "GTK pointer marker",
        lambda: (
            podman_exec(
                server,
                ["test", "-f", INTERACTION_CLICK_MARKER],
                check=False,
                announce=False,
            ).returncode
            == 0
        ),
    )
    after: dict[str, Any] | None = None

    def pointer_changed_frame() -> bool:
        nonlocal after
        capture_xwd(
            client,
            directory,
            "interaction-after.xwd",
            window_id=window_id,
            announce=False,
        )
        after = convert_xwd(directory, "interaction-after")
        return bool(
            after["xwd"]["unique_rgb_colors"] > 10
            and after["image"]["rgb_sha256"] != before["image"]["rgb_sha256"]
        )

    wait_for("visible GTK pointer response", pointer_changed_frame)
    assert after is not None
    scroll = exercise_interaction_scroll(server, client, window_id, xpra_wid, directory, geometry, sway_socket)
    keyboard = False
    if close_with_keyboard:
        press_escape(client, window_id, sway)
        wait_for(
            "GTK keyboard marker",
            lambda: (
                podman_exec(
                    server,
                    ["test", "-f", INTERACTION_KEY_MARKER],
                    check=False,
                    announce=False,
                ).returncode
                == 0
            ),
        )
        keyboard = True
    return {
        "attempted": True,
        "clicked_relative_position": [click_x, click_y],
        "keyboard_escape_received": keyboard,
        "pointer_changed_pixels": True,
        "pointer_marker_present": True,
        "scroll": scroll,
        "before": before,
        "after": after,
    }


def load_empty_damage_fixture_events(path: Path) -> list[dict[str, Any]]:
    """Parse the bounded JSON event stream emitted by the native fixture."""
    ensure_private_regular_file(path)
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise LabFailure("empty-damage fixture event stream is unavailable") from error
    if not raw or len(raw) > 64 * 1024 or b"\0" in raw:
        raise LabFailure("empty-damage fixture event stream has an invalid size")
    try:
        lines = raw.decode("utf-8", errors="strict").splitlines()
    except UnicodeDecodeError as error:
        raise LabFailure("empty-damage fixture event stream is not UTF-8") from error
    events: list[dict[str, Any]] = []
    for line in lines:
        try:
            event = json.loads(
                line,
                object_pairs_hook=_json_object_without_duplicates,
            )
        except json.JSONDecodeError as error:
            raise LabFailure("empty-damage fixture event stream is not JSON") from error
        if not isinstance(event, dict) or not isinstance(event.get("event"), str):
            raise LabFailure("empty-damage fixture event is invalid")
        events.append(event)
    return events


def subsurface_client_rgb_artifact(parent_role: str, phase: str) -> str:
    """Return the fixed client-window capture name for one compositing phase."""
    if (
        parent_role not in SUBSURFACE_PARENT_ROLES
        or phase not in (
            *SUBSURFACE_PHASES,
            SUBSURFACE_CONTINUOUS_FINAL_PHASE,
            *SUBSURFACE_CONTINUOUS_ACTIVE_CAPTURES,
        )
    ):
        raise LabFailure("invalid subsurface client capture identity")
    return f"subsurface-client-{parent_role}-{phase}.rgb.png"


def parse_subsurface_fixture_jsonl_text(
    data: str,
    label: str,
) -> list[dict[str, Any]]:
    """Parse one bounded, duplicate-key-safe subsurface fixture stream."""
    encoded = data.encode("utf-8")
    if not encoded or len(encoded) > 256 * 1024 or "\0" in data:
        raise LabFailure(f"subsurface fixture event stream has an invalid size: {label}")
    events: list[dict[str, Any]] = []
    for line in data.splitlines():
        try:
            event = json.loads(
                line,
                object_pairs_hook=_json_object_without_duplicates,
            )
        except json.JSONDecodeError as error:
            raise LabFailure(
                f"subsurface fixture event stream is not valid JSON: {label}"
            ) from error
        if type(event) is not dict:
            raise LabFailure(f"subsurface fixture event is not an object: {label}")
        events.append(event)
    if not events or len(events) > SUBSURFACE_CONTINUOUS_MAX_GENERATIONS + 15:
        raise LabFailure(f"subsurface fixture event count is invalid: {label}")
    return events


def read_container_subsurface_events(
    container: str,
    relative: str = "subsurface-fixture.stdout",
) -> list[dict[str, Any]]:
    """Read only the bounded live fixture authority while its process is active."""
    relative = _artifact_relative(relative)
    probe = r"""
import os
import stat
import sys

descriptor = os.open(sys.argv[1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
with os.fdopen(descriptor, 'rb') as stream:
    if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
        raise SystemExit('subsurface fixture event stream is not a regular file')
    data = stream.read(256 * 1024 + 1)
if len(data) > 256 * 1024:
    raise SystemExit('subsurface fixture event stream is too large')
sys.stdout.buffer.write(data)
"""
    result = podman_exec(
        container,
        ["python3", "-c", probe, f"/artifacts/{relative}"],
        announce=False,
    )
    return parse_subsurface_fixture_jsonl_text(result.stdout, relative)


def load_subsurface_fixture_events(path: Path) -> list[dict[str, Any]]:
    """Load the collected subsurface fixture authority."""
    ensure_private_regular_file(path)
    try:
        data = path.read_text(encoding="utf-8", errors="strict")
    except (OSError, UnicodeDecodeError) as error:
        raise LabFailure("subsurface fixture event stream is unavailable") from error
    return parse_subsurface_fixture_jsonl_text(data, path.name)


def validate_subsurface_pointer_timing(
    value: Any,
    fixture_event_monotonic_ns: int,
) -> dict[str, int]:
    """Validate the retained end-to-end deadline around the real pointer event."""
    expected_keys = {
        "completed_monotonic_ns",
        "deadline_ns",
        "elapsed_ns",
        "fixture_event_monotonic_ns",
        "schema",
        "started_monotonic_ns",
    }
    if type(value) is not dict or set(value) != expected_keys:
        raise LabFailure("subsurface pointer timing fields are invalid")
    started = _exact_int(value.get("started_monotonic_ns"), positive=True)
    fixture = _exact_int(value.get("fixture_event_monotonic_ns"), positive=True)
    completed = _exact_int(value.get("completed_monotonic_ns"), positive=True)
    elapsed = _exact_int(value.get("elapsed_ns"))
    deadline = _exact_int(value.get("deadline_ns"), positive=True)
    if (
        value.get("schema") != 1
        or started is None
        or fixture is None
        or completed is None
        or elapsed is None
        or deadline != SUBSURFACE_INPUT_DEADLINE_NS
        or fixture != fixture_event_monotonic_ns
        or not started <= fixture <= completed
        or elapsed != completed - started
        or not 0 <= elapsed <= deadline
    ):
        raise LabFailure("subsurface pointer timing authority is invalid")
    return {
        "completed_monotonic_ns": completed,
        "deadline_ns": deadline,
        "elapsed_ns": elapsed,
        "fixture_event_monotonic_ns": fixture,
        "schema": 1,
        "started_monotonic_ns": started,
    }


def load_subsurface_pointer_timing(
    path: Path,
    fixture_event_monotonic_ns: int,
) -> dict[str, int]:
    """Load the private bounded pointer deadline authority."""
    ensure_private_regular_file(path)
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise LabFailure("subsurface pointer timing artifact is unavailable") from error
    if not raw or len(raw) > 4096 or b"\0" in raw:
        raise LabFailure("subsurface pointer timing artifact has an invalid size")
    try:
        value = json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=_json_object_without_duplicates,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise LabFailure("subsurface pointer timing artifact is invalid JSON") from error
    return validate_subsurface_pointer_timing(value, fixture_event_monotonic_ns)


def _subsurface_exact_pair(
    value: Any,
    *,
    dimensions: bool,
) -> list[int] | None:
    if (
        type(value) is not list
        or len(value) != 2
        or any(
            _exact_int(item) is None
            or (dimensions and item <= 0)
            or (not dimensions and not -(2**31) <= item < 2**31)
            for item in value
        )
    ):
        return None
    return value


def validate_subsurface_fixture_events(
    events: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Validate the fixture's complete buffer, stack, input, and role sequence."""
    if type(events) is not list or any(type(event) is not dict for event in events):
        raise LabFailure("subsurface fixture events are not an exact object list")
    continuous_generation_count = len(events) - 15
    if not (
        SUBSURFACE_CONTINUOUS_MIN_GENERATIONS
        <= continuous_generation_count
        <= SUBSURFACE_CONTINUOUS_MAX_GENERATIONS
    ):
        raise LabFailure("subsurface continuous generation count is invalid")
    names = (
        "ready",
        "lower-state",
        "lower-state",
        "lower-moved",
        "sibling-created",
        "lower-updated-under-upper",
        "lower-frame-generation",
        "lower-frame-generation",
        "continuous-start",
        *("continuous-generation" for _ in range(continuous_generation_count)),
        "continuous-stop",
        "sibling-click",
        "lower-destroyed",
        "upper-detached",
        "upper-reparented",
        "exit",
    )
    if len(events) != len(names) or tuple(event.get("event") for event in events) != names:
        raise LabFailure("subsurface fixture events are missing, extra, or reordered")
    expected_keys = (
        {
            "event",
            "lower_attach_count",
            "lower_buffer_dimensions",
            "lower_buffer_id",
            "lower_buffer_scale",
            "lower_commit_count",
            "lower_dimensions",
            "lower_offset",
            "lower_state_id",
            "lower_surface_id",
            "monotonic_ns",
            "parent_dimensions",
            "parents_alive",
            "schema",
            "secondary_parent_dimensions",
            "sequence",
        },
        {
            "event",
            "lower_attach_count",
            "lower_buffer_id",
            "lower_buffer_scale",
            "lower_commit_count",
            "lower_state_id",
            "lower_surface_id",
            "monotonic_ns",
            "schema",
            "sequence",
            "update_index",
            "upper_attach_count",
            "upper_commit_count",
        },
        {
            "event",
            "lower_attach_count",
            "lower_buffer_id",
            "lower_buffer_scale",
            "lower_commit_count",
            "lower_state_id",
            "lower_surface_id",
            "monotonic_ns",
            "schema",
            "sequence",
            "update_index",
            "upper_attach_count",
            "upper_commit_count",
        },
        {
            "event",
            "from_offset",
            "lower_attach_count",
            "lower_buffer_scale",
            "lower_commit_count",
            "lower_surface_id",
            "monotonic_ns",
            "schema",
            "sequence",
            "to_offset",
        },
        {
            "event",
            "lower_offset",
            "monotonic_ns",
            "overlap",
            "schema",
            "sequence",
            "stacking",
            "upper_attach_count",
            "upper_buffer_id",
            "upper_buffer_transform",
            "upper_commit_count",
            "upper_dimensions",
            "upper_offset",
            "upper_precommitted_before_role",
            "upper_surface_id",
        },
        {
            "event",
            "lower_attach_count",
            "lower_buffer_id",
            "lower_buffer_scale",
            "lower_commit_count",
            "lower_state_id",
            "lower_surface_id",
            "monotonic_ns",
            "schema",
            "sequence",
            "update_index",
            "upper_attach_count",
            "upper_commit_count",
        },
        *(
            {
                "event",
                "frame_callback_data",
                "frame_callback_id",
                "frame_done_count",
                "generation_id",
                "lower_attach_count",
                "lower_buffer_id",
                "lower_buffer_scale",
                "lower_commit_count",
                "lower_state_id",
                "lower_surface_id",
                "monotonic_ns",
                "schema",
                "sequence",
                "update_index",
                "upper_attach_count",
                "upper_commit_count",
            }
            for _phase in SUBSURFACE_FRAME_PHASES
        ),
        {
            "continuous_buffer_ids",
            "continuous_generation_count",
            "event",
            "frame_callback_pending",
            "frame_callback_ready",
            "frame_done_count",
            "lower_attach_count",
            "lower_buffer_id",
            "lower_commit_count",
            "lower_state_id",
            "lower_surface_id",
            "lower_update_count",
            "monotonic_ns",
            "producer_active",
            "schema",
            "sequence",
            "upper_attach_count",
            "upper_commit_count",
        },
        *(
            {
                "continuous_generation_id",
                "event",
                "frame_callback_data",
                "frame_callback_id",
                "frame_done_count",
                "lower_attach_count",
                "lower_buffer_id",
                "lower_buffer_scale",
                "lower_commit_count",
                "lower_state_id",
                "lower_surface_id",
                "lower_update_count",
                "monotonic_ns",
                "producer_active",
                "schema",
                "sequence",
                "upper_attach_count",
                "upper_commit_count",
            }
            for _ in range(continuous_generation_count)
        ),
        {
            "continuous_buffer_ids",
            "continuous_generation_count",
            "event",
            "frame_done_count",
            "lower_attach_count",
            "lower_buffer_id",
            "lower_commit_count",
            "lower_state_id",
            "lower_surface_id",
            "lower_update_count",
            "monotonic_ns",
            "pending_callback_cancelled",
            "producer_active",
            "schema",
            "sequence",
            "terminal_callback_completed",
            "terminal_callback_data",
            "terminal_callback_id",
            "upper_attach_count",
            "upper_commit_count",
        },
        {
            "event",
            "monotonic_ns",
            "parent_coordinates",
            "schema",
            "sequence",
            "surface_coordinates",
            "target",
        },
        {
            "event",
            "lower_update_count",
            "monotonic_ns",
            "parents_alive",
            "schema",
            "sequence",
            "upper_alive",
        },
        {
            "event",
            "lower_destroyed",
            "monotonic_ns",
            "old_parent",
            "parents_alive",
            "schema",
            "sequence",
            "upper_attach_count",
            "upper_buffer_id",
            "upper_buffer_transform",
            "upper_commit_count",
            "upper_precommitted_before_role",
            "upper_surface_id",
        },
        {
            "event",
            "monotonic_ns",
            "new_offset",
            "new_parent",
            "parents_alive",
            "schema",
            "sequence",
            "upper_attach_count",
            "upper_buffer_id",
            "upper_buffer_transform",
            "upper_commit_count",
            "upper_precommitted_before_role",
            "upper_reattach_parent_committed",
            "upper_reattach_without_child_commit",
            "upper_surface_id",
        },
        {
            "click_count",
            "event",
            "lower_destroyed",
            "lower_update_count",
            "monotonic_ns",
            "parents_alive",
            "schema",
            "sequence",
            "upper_reparented",
        },
    )
    if any(set(event) != keys for event, keys in zip(events, expected_keys, strict=True)):
        raise LabFailure("subsurface fixture event fields are invalid")
    scalar_integer_fields = {
        "lower_buffer_scale",
        "monotonic_ns",
        "parents_alive",
        "schema",
        "sequence",
    }
    integer_suffixes = ("_count", "_data", "_id", "_index")
    if any(
        _exact_int(value) is None
        for event in events
        for key, value in event.items()
        if key in scalar_integer_fields or key.endswith(integer_suffixes)
    ):
        raise LabFailure("subsurface fixture integer fields are invalid")
    if any(event.get("schema") != SUBSURFACE_FIXTURE_SCHEMA for event in events):
        raise LabFailure("subsurface fixture event schema is invalid")
    sequences = tuple(_exact_int(event.get("sequence")) for event in events)
    timestamps = tuple(
        _exact_int(event.get("monotonic_ns"), positive=True) for event in events
    )
    if sequences != tuple(range(len(events))):
        raise LabFailure("subsurface fixture event sequence is invalid")
    if (
        any(value is None for value in timestamps)
        or tuple(sorted(timestamps)) != timestamps
        or len(set(timestamps)) != len(timestamps)
    ):
        raise LabFailure("subsurface fixture timestamps are not strictly ordered")

    ready = events[0]
    if (
        _subsurface_exact_pair(ready.get("parent_dimensions"), dimensions=True)
        != list(SUBSURFACE_PARENT_DIMENSIONS["primary"])
        or _subsurface_exact_pair(
            ready.get("secondary_parent_dimensions"), dimensions=True
        )
        != list(SUBSURFACE_PARENT_DIMENSIONS["secondary"])
        or _subsurface_exact_pair(ready.get("lower_dimensions"), dimensions=True)
        != list(SUBSURFACE_LOWER_DIMENSIONS)
        or _subsurface_exact_pair(
            ready.get("lower_buffer_dimensions"), dimensions=True
        )
        != list(SUBSURFACE_LOWER_BUFFER_DIMENSIONS)
        or _subsurface_exact_pair(ready.get("lower_offset"), dimensions=False)
        != list(SUBSURFACE_INITIAL_OFFSET)
        or ready.get("lower_buffer_scale") != SUBSURFACE_LOWER_BUFFER_SCALE
        or ready.get("parents_alive") != 2
        or ready.get("lower_state_id") != 1
        or ready.get("lower_attach_count") != 1
        or ready.get("lower_commit_count") != 1
    ):
        raise LabFailure("subsurface fixture initial state is invalid")
    lower_surface_id = _exact_int(ready.get("lower_surface_id"), positive=True)
    lower_buffer_id = _exact_int(ready.get("lower_buffer_id"), positive=True)
    if lower_surface_id is None or lower_buffer_id is None or lower_surface_id == lower_buffer_id:
        raise LabFailure("subsurface fixture lower proxy identities are invalid")

    lower_buffer_ids = [lower_buffer_id]
    for event, state, update_index, attach_count, commit_count in (
        (events[1], 2, 1, 2, 2),
        (events[2], 1, 2, 3, 3),
        (events[5], 2, 3, 4, 4),
    ):
        buffer_id = _exact_int(event.get("lower_buffer_id"), positive=True)
        if (
            event.get("lower_surface_id") != lower_surface_id
            or buffer_id is None
            or buffer_id in lower_buffer_ids
            or event.get("lower_buffer_scale") != SUBSURFACE_LOWER_BUFFER_SCALE
            or event.get("lower_state_id") != state
            or event.get("update_index") != update_index
            or event.get("lower_attach_count") != attach_count
            or event.get("lower_commit_count") != commit_count
        ):
            raise LabFailure("subsurface fixture lower update state is invalid")
        lower_buffer_ids.append(buffer_id)
    if (
        events[1].get("upper_attach_count") != 0
        or events[1].get("upper_commit_count") != 0
        or events[2].get("upper_attach_count") != 0
        or events[2].get("upper_commit_count") != 0
        or events[5].get("upper_attach_count") != 1
        or events[5].get("upper_commit_count") != 1
    ):
        raise LabFailure("subsurface fixture sibling update counters are invalid")

    frame_generations = events[6:8]
    for generation, (event, state, update_index, attach_count, commit_count) in enumerate(
        zip(
            frame_generations,
            (3, 4),
            (4, 5),
            (5, 6),
            (5, 6),
            strict=True,
        ),
        start=1,
    ):
        buffer_id = _exact_int(event.get("lower_buffer_id"), positive=True)
        if (
            event.get("lower_surface_id") != lower_surface_id
            or buffer_id is None
            or buffer_id in lower_buffer_ids
            or event.get("lower_buffer_scale") != SUBSURFACE_LOWER_BUFFER_SCALE
            or event.get("lower_state_id") != state
            or event.get("update_index") != update_index
            or event.get("lower_attach_count") != attach_count
            or event.get("lower_commit_count") != commit_count
            or event.get("frame_done_count") != generation
            or event.get("generation_id") != generation
            or _exact_int(event.get("frame_callback_id"), positive=True) is None
            or _exact_int(event.get("frame_callback_data")) is None
            or event["frame_callback_data"] < 0
            or event.get("upper_attach_count") != 1
            or event.get("upper_commit_count") != 1
        ):
            raise LabFailure("subsurface child frame generation is invalid")
        lower_buffer_ids.append(buffer_id)

    continuous_start = events[8]
    continuous_generations = events[9 : 9 + continuous_generation_count]
    _validate_subsurface_continuous_cadence(continuous_generations)
    continuous_stop = events[9 + continuous_generation_count]
    start_buffer_ids = continuous_start.get("continuous_buffer_ids")
    stop_buffer_ids = continuous_stop.get("continuous_buffer_ids")
    start_callback_pending = continuous_start.get("frame_callback_pending")
    start_callback_ready = continuous_start.get("frame_callback_ready")
    start_frame_done = continuous_start.get("frame_done_count")
    if (
        type(start_buffer_ids) is not list
        or len(start_buffer_ids) != 2
        or any(_exact_int(value, positive=True) is None for value in start_buffer_ids)
        or start_buffer_ids[0] in lower_buffer_ids
        or start_buffer_ids[0] == lower_surface_id
        or start_buffer_ids[1] != frame_generations[1]["lower_buffer_id"]
        or continuous_start.get("continuous_generation_count") != 0
        or start_callback_pending is start_callback_ready
        or type(start_callback_pending) is not bool
        or type(start_callback_ready) is not bool
        or start_frame_done != 2 + int(start_callback_ready)
        or continuous_start.get("lower_attach_count") != 6
        or continuous_start.get("lower_buffer_id") != start_buffer_ids[1]
        or continuous_start.get("lower_commit_count") != 6
        or continuous_start.get("lower_state_id") != 4
        or continuous_start.get("lower_surface_id") != lower_surface_id
        or continuous_start.get("lower_update_count") != 5
        or continuous_start.get("producer_active") is not True
        or continuous_start.get("upper_attach_count") != 1
        or continuous_start.get("upper_commit_count") != 1
    ):
        raise LabFailure("subsurface continuous start state is invalid")
    continuous_buffer_ids = start_buffer_ids
    lower_buffer_ids.append(continuous_buffer_ids[0])
    for generation, event in enumerate(continuous_generations, start=1):
        expected_buffer_id = continuous_buffer_ids[(generation - 1) % 2]
        expected_state = 3 if generation % 2 else 4
        callback_id = _exact_int(event.get("frame_callback_id"), positive=True)
        callback_data = _exact_int(event.get("frame_callback_data"))
        if (
            event.get("continuous_generation_id") != generation
            or callback_id is None
            or callback_data is None
            or callback_data < 0
            or event.get("frame_done_count") != 2 + generation
            or event.get("lower_attach_count") != 6 + generation
            or event.get("lower_buffer_id") != expected_buffer_id
            or event.get("lower_buffer_scale") != SUBSURFACE_LOWER_BUFFER_SCALE
            or event.get("lower_commit_count") != 6 + generation
            or event.get("lower_state_id") != expected_state
            or event.get("lower_surface_id") != lower_surface_id
            or event.get("lower_update_count") != 5 + generation
            or event.get("producer_active") is not True
            or event.get("upper_attach_count") != 1
            or event.get("upper_commit_count") != 1
        ):
            raise LabFailure("subsurface continuous generation is invalid")
    terminal_completed = continuous_stop.get("terminal_callback_completed")
    pending_cancelled = continuous_stop.get("pending_callback_cancelled")
    terminal_callback_id = _exact_int(continuous_stop.get("terminal_callback_id"))
    terminal_callback_data = _exact_int(continuous_stop.get("terminal_callback_data"))
    final_buffer_id = continuous_buffer_ids[(continuous_generation_count - 1) % 2]
    final_state = 3 if continuous_generation_count % 2 else 4
    if (
        stop_buffer_ids != continuous_buffer_ids
        or type(stop_buffer_ids) is not list
        or any(_exact_int(value, positive=True) is None for value in stop_buffer_ids)
        or continuous_stop.get("continuous_generation_count")
        != continuous_generation_count
        or type(terminal_completed) is not bool
        or type(pending_cancelled) is not bool
        or terminal_completed is pending_cancelled
        or terminal_callback_id is None
        or terminal_callback_data is None
        or (
            terminal_completed
            and (
                terminal_callback_id <= 0
                or terminal_callback_data < 0
                or continuous_stop.get("frame_done_count")
                != 3 + continuous_generation_count
            )
        )
        or (
            pending_cancelled
            and (
                terminal_callback_id <= 0
                or terminal_callback_data != 0
                or continuous_stop.get("frame_done_count")
                != 2 + continuous_generation_count
            )
        )
        or continuous_stop.get("lower_attach_count")
        != 6 + continuous_generation_count
        or continuous_stop.get("lower_buffer_id") != final_buffer_id
        or continuous_stop.get("lower_commit_count")
        != 6 + continuous_generation_count
        or continuous_stop.get("lower_state_id") != final_state
        or continuous_stop.get("lower_surface_id") != lower_surface_id
        or continuous_stop.get("lower_update_count")
        != 5 + continuous_generation_count
        or continuous_stop.get("producer_active") is not False
        or continuous_stop.get("upper_attach_count") != 1
        or continuous_stop.get("upper_commit_count") != 1
    ):
        raise LabFailure("subsurface continuous stop state is invalid")

    moved = events[3]
    if (
        moved.get("lower_surface_id") != lower_surface_id
        or moved.get("lower_attach_count") != 3
        or moved.get("lower_buffer_scale") != SUBSURFACE_LOWER_BUFFER_SCALE
        or moved.get("lower_commit_count") != 3
        or _subsurface_exact_pair(moved.get("from_offset"), dimensions=False)
        != list(SUBSURFACE_INITIAL_OFFSET)
        or _subsurface_exact_pair(moved.get("to_offset"), dimensions=False)
        != list(SUBSURFACE_MOVED_OFFSET)
    ):
        raise LabFailure("subsurface fixture move did not preserve the child buffer")

    stacked = events[4]
    if (
        _subsurface_exact_pair(stacked.get("lower_offset"), dimensions=False)
        != list(SUBSURFACE_MOVED_OFFSET)
        or _subsurface_exact_pair(stacked.get("upper_dimensions"), dimensions=True)
        != list(SUBSURFACE_UPPER_DIMENSIONS)
        or _subsurface_exact_pair(stacked.get("upper_offset"), dimensions=False)
        != list(SUBSURFACE_UPPER_OFFSET)
        or stacked.get("overlap") != list(SUBSURFACE_OVERLAP_GEOMETRY)
        or stacked.get("stacking") != ["lower", "upper"]
        or stacked.get("upper_attach_count") != 1
        or stacked.get("upper_buffer_transform")
        != SUBSURFACE_UPPER_BUFFER_TRANSFORM
        or stacked.get("upper_commit_count") != 1
        or stacked.get("upper_precommitted_before_role") is not True
    ):
        raise LabFailure("subsurface fixture sibling stack is invalid")
    upper_surface_id = _exact_int(stacked.get("upper_surface_id"), positive=True)
    upper_buffer_id = _exact_int(stacked.get("upper_buffer_id"), positive=True)
    if (
        upper_surface_id is None
        or upper_buffer_id is None
        or upper_surface_id in lower_buffer_ids
        or upper_buffer_id in lower_buffer_ids
        or len(
            {
                lower_surface_id,
                *lower_buffer_ids,
                upper_surface_id,
                upper_buffer_id,
            }
        )
        != 3 + len(lower_buffer_ids)
    ):
        raise LabFailure("subsurface fixture sibling proxy identities are invalid")

    click_index = 10 + continuous_generation_count
    click = events[click_index]
    surface_coordinates = click.get("surface_coordinates")
    if (
        click.get("target") != "upper"
        or click.get("parent_coordinates")
        != list(SUBSURFACE_POINTER_PARENT_COORDINATES)
        or type(surface_coordinates) is not list
        or len(surface_coordinates) != 2
        or any(type(value) is not float for value in surface_coordinates)
        or abs(surface_coordinates[0] - SUBSURFACE_POINTER_SURFACE_COORDINATES[0])
        > 2.0
        or abs(surface_coordinates[1] - SUBSURFACE_POINTER_SURFACE_COORDINATES[1])
        > 2.0
    ):
        raise LabFailure("subsurface fixture upper-sibling input is invalid")
    if (
        events[click_index + 1].get("lower_update_count")
        != 5 + continuous_generation_count
        or events[click_index + 1].get("parents_alive") != 2
        or events[click_index + 1].get("upper_alive") is not True
    ):
        raise LabFailure("subsurface fixture lower destruction is invalid")

    detached = events[click_index + 2]
    reparented = events[click_index + 3]
    stable_upper = {
        "upper_attach_count": 1,
        "upper_buffer_id": upper_buffer_id,
        "upper_surface_id": upper_surface_id,
    }
    if (
        any(detached.get(key) != value for key, value in stable_upper.items())
        or detached.get("upper_commit_count") != 1
        or detached.get("upper_buffer_transform")
        != SUBSURFACE_UPPER_BUFFER_TRANSFORM
        or detached.get("upper_precommitted_before_role") is not True
        or detached.get("lower_destroyed") is not True
        or detached.get("old_parent") != "primary"
        or detached.get("parents_alive") != 2
        or any(reparented.get(key) != value for key, value in stable_upper.items())
        or reparented.get("upper_commit_count") != 1
        or reparented.get("upper_buffer_transform")
        != SUBSURFACE_UPPER_BUFFER_TRANSFORM
        or reparented.get("upper_precommitted_before_role") is not True
        or reparented.get("upper_reattach_parent_committed") is not True
        or reparented.get("upper_reattach_without_child_commit") is not True
        or reparented.get("new_parent") != "secondary"
        or reparented.get("new_offset") != list(SUBSURFACE_REPARENT_OFFSET)
        or reparented.get("parents_alive") != 2
    ):
        raise LabFailure("subsurface fixture reparent state is invalid")
    final = events[click_index + 4]
    if (
        final.get("click_count") != 1
        or final.get("lower_destroyed") is not True
        or final.get("lower_update_count") != 5 + continuous_generation_count
        or final.get("parents_alive") != 2
        or final.get("upper_reparented") is not True
    ):
        raise LabFailure("subsurface fixture exit event is invalid")
    return {
        "ready": ready,
        "changed": events[1],
        "restored": events[2],
        "moved": moved,
        "stacked": stacked,
        "lower-updated": events[5],
        "lower-frame-one": frame_generations[0],
        "lower-frame-two": frame_generations[1],
        "continuous-start": continuous_start,
        "continuous-generations": continuous_generations,
        "continuous-stop": continuous_stop,
        "sibling-click": click,
        "lower-destroyed": events[click_index + 1],
        "upper-detached": detached,
        "reparented": reparented,
        "exit": final,
    }


def _subsurface_info_lines(path: Path) -> dict[str, str]:
    ensure_private_regular_file(path)
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise LabFailure(f"subsurface server info is unavailable: {path}") from error
    if not raw or len(raw) > 4 * 1024 * 1024 or b"\0" in raw:
        raise LabFailure(f"subsurface server info has an invalid size: {path}")
    try:
        lines = raw.decode("utf-8", errors="strict").splitlines()
    except UnicodeDecodeError as error:
        raise LabFailure(f"subsurface server info is not UTF-8: {path}") from error
    values: dict[str, str] = {}
    for line in lines:
        key, separator, value = line.partition("=")
        if not separator or not key:
            raise LabFailure(f"subsurface server info line is invalid: {path}")
        if key in values:
            raise LabFailure(f"subsurface server info repeats key {key!r}")
        values[key] = value
    return values


def parse_subsurface_server_info(
    path: Path,
    parent_wids: dict[str, int],
) -> dict[str, Any]:
    """Extract the pending work of the two parent windows of the one client connection."""
    if (
        type(parent_wids) is not dict
        or set(parent_wids) != set(SUBSURFACE_PARENT_ROLES)
        or any(_exact_int(wid, positive=True) is None for wid in parent_wids.values())
        or len(set(parent_wids.values())) != 2
    ):
        raise LabFailure("subsurface server info parent identities are invalid")
    values = _subsurface_info_lines(path)
    connection_indexes = {
        int(match.group(1))
        for key in values
        if (
            match := re.fullmatch(
                r"client\.([0-9]+)\.window\.windows\.([1-9][0-9]*)\.damage\.packets_sent",
                key,
            )
        )
        and int(match.group(2)) in parent_wids.values()
    }
    if len(connection_indexes) != 1:
        raise LabFailure("subsurface server info has an ambiguous client connection")
    connection_index = next(iter(connection_indexes))

    def exact_int(key: str) -> int:
        raw = values.get(key)
        if raw is None or re.fullmatch(r"[0-9]+", raw) is None:
            raise LabFailure(f"subsurface server info field is unavailable: {key}")
        return int(raw)

    return {
        "client_index": connection_index,
        "parents": {
            role: {
                name: exact_int(f"client.{connection_index}.window.windows.{wid}.damage.{field}")
                for name, field in (
                    ("ack_pending", "ack-pending"), ("encoding_pending", "encoding-pending"),
                    ("packets_sent", "packets_sent"),
                )
            }
            for role, wid in parent_wids.items()
        },
    }


def subsurface_expected_composites(
    phase: str,
    lower_state_id: int | None = None,
) -> dict[str, Image.Image]:
    """The visible contents of both parents, composited from the fixture's own pixels."""
    if phase not in (*SUBSURFACE_PHASES, SUBSURFACE_CONTINUOUS_FINAL_PHASE):
        raise LabFailure(f"invalid subsurface phase: {phase}")
    continuous = phase == SUBSURFACE_CONTINUOUS_FINAL_PHASE
    if continuous and lower_state_id not in (3, 4):
        raise LabFailure("invalid subsurface continuous lower state")
    images = {role: _subsurface_fixture_image(role) for role in SUBSURFACE_PARENT_ROLES}
    for role, parent_role, offset in SUBSURFACE_PHASE_CHILD_LAYOUTS[
        SUBSURFACE_FRAME_PHASES[-1] if continuous else phase
    ]:
        pattern = "upper"
        if role == "lower":
            pattern = (
                ("lower-continuous-one" if lower_state_id == 3 else "lower-four")
                if continuous else SUBSURFACE_LOWER_PATTERNS[phase]
            )
        images[parent_role] = _subsurface_source_over(
            images[parent_role], _subsurface_fixture_image(pattern), offset,
        )
    return images


def _capture_subsurface_parent(
    client: str,
    directory: Path,
    stem: str,
    window_id: str,
    dimensions: list[int],
) -> Image.Image:
    capture_xwd(client, directory, f"{stem}.xwd", window_id=window_id, announce=False)
    return _read_subsurface_parent(directory, stem, dimensions)


def _read_subsurface_parent(directory: Path, stem: str, dimensions: list[int]) -> Image.Image:
    capture = convert_xwd(directory, stem)
    if [capture["image"]["width"], capture["image"]["height"]] != list(dimensions):
        raise LabFailure(f"subsurface client capture {stem} has invalid dimensions")
    with Image.open(directory / f"{stem}.rgb.png") as image:
        return image.convert("RGB")


def _wait_subsurface_composites(
    client: str,
    directory: Path,
    *,
    phase: str,
    windows: dict[str, str],
    dimensions: dict[str, list[int]],
    expected: dict[str, Image.Image],
) -> None:
    """Capture both client windows until they show exactly the expected pixels."""
    def reached() -> bool:
        return all(
            _capture_subsurface_parent(
                client,
                directory,
                f"subsurface-client-{role}-{phase}",
                windows[role],
                dimensions[role],
            ).tobytes() == expected[role].convert("RGB").tobytes()
            for role in SUBSURFACE_PARENT_ROLES
        )

    wait_for(f"subsurface {phase} client composites", reached)


def _subsurface_parent_queues_drained(info: dict[str, Any], counts: dict[str, int] | None = None) -> bool:
    parents = info.get("parents")
    return bool(
        isinstance(parents, dict) and set(parents) == set(SUBSURFACE_PARENT_ROLES)
        and all(
            isinstance(value, dict) and set(value) == {"ack_pending", "encoding_pending", "packets_sent"}
            and _exact_int(value.get("ack_pending")) == 0
            and _exact_int(value.get("encoding_pending")) == 0
            and _exact_int(value.get("packets_sent")) is not None and value["packets_sent"] >= 0
            and (counts is None or value["packets_sent"] == counts[role])
            for role, value in parents.items()
        )
    )


def _subsurface_source_over(
    parent: Image.Image,
    child: Image.Image,
    offset: tuple[int, int],
) -> Image.Image:
    """Apply one premultiplied source-over stage without straight-alpha conversion."""
    composited = parent.convert("RGBA")
    source_image = child.convert("RGBA")
    width, height = composited.size
    child_width, child_height = source_image.size
    destination_x, destination_y = offset
    if (
        destination_x < 0
        or destination_y < 0
        or destination_x + child_width > width
        or destination_y + child_height > height
    ):
        raise LabFailure("subsurface compositing layer exceeds its parent")
    output = bytearray(composited.tobytes())
    pixels = source_image.tobytes()
    for child_y in range(child_height):
        output_row = ((destination_y + child_y) * width + destination_x) * 4
        child_row = child_y * child_width * 4
        for child_x in range(child_width):
            source = child_row + child_x * 4
            target = output_row + child_x * 4
            alpha = pixels[source + 3]
            inverse = 255 - alpha
            for channel in range(3):
                premultiplied = pixels[source + channel]
                if premultiplied > alpha:
                    raise LabFailure("subsurface source pixels are not premultiplied")
                output[target + channel] = min(
                    255,
                    premultiplied + (output[target + channel] * inverse + 127) // 255,
                )
            output[target + 3] = min(
                255,
                alpha + (output[target + 3] * inverse + 127) // 255,
            )
    return Image.frombytes("RGBA", (width, height), bytes(output))


def _subsurface_fixture_image(pattern: str) -> Image.Image:
    """Independent logical-pixel oracle for the C fixture, before Xpra capture.

    The fixture stores scale-2 and inverse-transformed pixels in its buffers;
    this oracle describes their logical surface contents, never packet output.
    """
    specifications = {
        "primary": (SUBSURFACE_PARENT_DIMENSIONS["primary"], 255,
                    ((24, 5, 3, 72), (42, 2, 7, 88), (76, 3, 5, 112))),
        "secondary": (SUBSURFACE_PARENT_DIMENSIONS["secondary"], 255,
                      ((78, 2, 5, 96), (22, 7, 3, 80), (118, 5, 2, 110))),
        "lower-one": (SUBSURFACE_LOWER_DIMENSIONS, 144,
                      ((132, 3, 5, 112), (20, 7, 2, 92), (64, 2, 3, 128))),
        "lower-two": (SUBSURFACE_LOWER_DIMENSIONS, 144,
                      ((18, 5, 2, 84), (126, 3, 7, 118), (32, 7, 5, 96))),
        "lower-three": (SUBSURFACE_LOWER_DIMENSIONS, 144,
                        ((42, 7, 3, 108), (54, 2, 5, 112), (136, 5, 7, 108))),
        "lower-four": (SUBSURFACE_LOWER_DIMENSIONS, 144,
                       ((118, 2, 7, 126), (36, 5, 3, 102), (26, 7, 2, 96))),
        "upper": (SUBSURFACE_UPPER_DIMENSIONS, 176,
                  ((220, 2, 3, 35), (138, 5, 2, 80), (8, 3, 7, 64))),
    }
    if pattern == "lower-continuous-one":
        output = _subsurface_fixture_image("lower-four")
        x, y = SUBSURFACE_CONTINUOUS_SOURCE_ORIGINS["lower"]
        width, height = SUBSURFACE_CONTINUOUS_GEOMETRY[2:]
        output.paste(
            _subsurface_fixture_image("lower-three").crop((x, y, x + width, y + height)),
            (x, y),
        )
        return output
    if pattern not in specifications:
        raise LabFailure(f"unknown subsurface fixture pixel pattern: {pattern}")
    dimensions, alpha, channels = specifications[pattern]
    output = Image.new("RGBA", dimensions)
    output.putdata([
        (*tuple(
            ((base + (x * dx + y * dy) % modulus) * alpha + 127) // 255
            for base, dx, dy, modulus in channels
        ), alpha)
        for y in range(dimensions[1])
        for x in range(dimensions[0])
    ])
    return output


def subsurface_artifact_observations(
    directory: Path,
    *,
    parent_wids: dict[str, int],
    fixture_pid: int,
) -> dict[str, Any]:
    """Recompute the subsurface evidence from the retained authority files."""
    event_path = directory / "subsurface-fixture.stdout"
    stderr_path = directory / "subsurface-fixture.stderr"
    pid_path = directory / "subsurface-fixture.pid"
    exit_path = directory / "subsurface-fixture.exit"
    for path in (event_path, stderr_path, pid_path, exit_path):
        ensure_private_regular_file(path)
    try:
        pid_payload = pid_path.read_bytes()
        stderr_payload = stderr_path.read_bytes()
    except OSError as error:
        raise LabFailure("subsurface fixture process artifacts are unavailable") from error
    if re.fullmatch(rb"[1-9][0-9]{0,9}\n", pid_payload) is None:
        raise LabFailure("subsurface fixture PID artifact is invalid")
    if int(pid_payload) != fixture_pid:
        raise LabFailure("subsurface fixture PID artifact does not match the process")
    events = validate_subsurface_fixture_events(load_subsurface_fixture_events(event_path))
    pointer_timing = load_subsurface_pointer_timing(
        directory / SUBSURFACE_POINTER_TIMING_ARTIFACT,
        events["sibling-click"]["monotonic_ns"],
    )
    liveness_path = directory / SUBSURFACE_CONTINUOUS_LIVENESS_ARTIFACT
    ensure_private_regular_file(liveness_path)
    liveness = json.loads(liveness_path.read_text(encoding="utf-8"))
    if not isinstance(liveness, dict) or liveness.get("schema") != 4:
        raise LabFailure("subsurface continuous liveness artifact is invalid")

    def exact(path: Path, expected: Image.Image) -> bool:
        ensure_private_regular_file(path)
        with Image.open(path) as observed:
            return compare_rgb_image_values(expected, observed)["exact"] is True

    composites = {}
    for phase in (*SUBSURFACE_PHASES, SUBSURFACE_CONTINUOUS_FINAL_PHASE):
        expected = subsurface_expected_composites(
            phase, events["continuous-stop"].get("lower_state_id"),
        )
        composites[phase] = all(
            exact(directory / subsurface_client_rgb_artifact(role, phase), expected[role])
            for role in SUBSURFACE_PARENT_ROLES
        )
    active_states = {}
    for state in (3, 4):
        path = directory / subsurface_client_rgb_artifact("primary", f"continuous-lower-{state}")
        active_states[str(state)] = path.exists() and exact(
            path,
            subsurface_expected_composites(SUBSURFACE_CONTINUOUS_FINAL_PHASE, state)["primary"],
        )
    drained = {}
    inventories = {}
    for phase in (*SUBSURFACE_PHASES, SUBSURFACE_CONTINUOUS_FINAL_PHASE):
        info_path = directory / (
            SUBSURFACE_CONTINUOUS_INFO_ARTIFACT
            if phase == SUBSURFACE_CONTINUOUS_FINAL_PHASE
            else SUBSURFACE_INFO_ARTIFACTS[phase]
        )
        drained[phase] = _subsurface_parent_queues_drained(
            parse_subsurface_server_info(info_path, parent_wids)
        )
        inventories[phase] = (
            server_xpra_window_inventory(info_path) == _subsurface_expected_inventory(parent_wids)
        )
    return {
        "active_states": active_states,
        "composites": composites,
        "continuous_active": liveness.get("active"),
        "drained": drained,
        "events": events,
        "fixture_exit_status": process_exit_status(directory, "subsurface-fixture"),
        "fixture_stderr_empty": stderr_payload == b"",
        "inventories": inventories,
        "pointer_timing": pointer_timing,
        "stop_requested_monotonic_ns": liveness.get("stop_requested_monotonic_ns"),
    }


def _subsurface_interaction_checks(interaction: Any) -> dict[str, bool]:
    evidence = interaction["evidence"]
    events = evidence["events"]
    composites = evidence["composites"]
    active = evidence["continuous_active"]
    start = events["continuous-start"]
    stop = events["continuous-stop"]
    generations = len(events["continuous-generations"])
    observed = active["observed_monotonic_ns"]
    click = events["sibling-click"]
    timing = evidence["pointer_timing"]
    checks = {
        "fixture_event_stream_exact": True,
        "two_parent_wire_windows": all(evidence["inventories"].values()),
        "parent_queues_drained": all(evidence["drained"].values()),
        "same_lower_updated_repeatedly": bool(composites["changed"] and composites["restored"]),
        "lower_moved_without_buffer_attach": bool(
            events["moved"]["lower_attach_count"] == events["restored"]["lower_attach_count"]
            and events["moved"]["lower_commit_count"] == events["restored"]["lower_commit_count"]
            and composites["moved"]
        ),
        "overlapping_sibling_stack_exact": bool(
            events["stacked"]["stacking"] == ["lower", "upper"]
            and events["stacked"]["overlap"] == list(SUBSURFACE_OVERLAP_GEOMETRY)
            and composites["stacked"]
        ),
        "initial_alpha_composite_exact": composites["initial"],
        "changed_alpha_composite_exact": composites["changed"],
        "restored_alpha_composite_exact": composites["restored"],
        "moved_alpha_composite_exact": composites["moved"],
        "lower_update_preserves_upper": composites["lower-updated"],
        "child_frame_generations_exact": all(
            composites[phase] for phase in SUBSURFACE_FRAME_PHASES
        ),
        "continuous_child_active_liveness": bool(
            all(evidence["active_states"].values())
            and active["fixture_process_alive"] is True
            and set(observed) == {"3", "4"}
            and all(
                start["monotonic_ns"] < value <= active["deadline_monotonic_ns"]
                and value < evidence["stop_requested_monotonic_ns"]
                for value in observed.values()
            )
        ),
        "continuous_callback_accounting_exact": bool(
            stop["lower_attach_count"] == start["lower_attach_count"] + generations
            and stop["lower_commit_count"] == start["lower_commit_count"] + generations
            and stop["lower_update_count"] == start["lower_update_count"] + generations
            and stop["frame_done_count"]
            == 2 + generations + int(stop["terminal_callback_completed"])
            and stop["frame_done_count"] + int(stop["pending_callback_cancelled"])
            == 3 + generations
        ),
        "continuous_final_composite_exact": composites[SUBSURFACE_CONTINUOUS_FINAL_PHASE],
        "sibling_destroy_restores_parent_and_upper": composites["lower-destroyed"],
        "upper_detach_restores_primary": composites["upper-detached"],
        "reparent_preserves_surface_and_buffer": bool(
            events["upper-detached"]["upper_surface_id"] == events["reparented"]["upper_surface_id"]
            and events["upper-detached"]["upper_buffer_id"] == events["reparented"]["upper_buffer_id"]
            and events["upper-detached"]["upper_attach_count"]
            == events["reparented"]["upper_attach_count"] == 1
            and events["reparented"]["upper_commit_count"]
            == events["upper-detached"]["upper_commit_count"] == 1
            and events["reparented"]["upper_reattach_without_child_commit"] is True
        ),
        "reparent_composite_exact": composites["reparented"],
        "client_pointer_path": timing["elapsed_ns"] <= timing["deadline_ns"],
        "fixture_pointer_path": bool(
            click.get("target") == "upper"
            and click.get("parent_coordinates") == list(SUBSURFACE_POINTER_PARENT_COORDINATES)
        ),
        "parents_live_until_exit": all(
            events[name].get("parents_alive") == 2
            for name in ("ready", "lower-destroyed", "upper-detached", "reparented", "exit")
        ),
        "fixture_clean_exit": bool(
            evidence["fixture_exit_status"] == 0 and evidence["fixture_stderr_empty"] is True
        ),
    }
    return {name: checks[name] is True for name in SUBSURFACE_LIVE_CHECK_NAMES}


def subsurface_interaction_checks(interaction: Any) -> dict[str, bool]:
    """Fail closed while classifying the subsurface scenario."""
    try:
        return _subsurface_interaction_checks(interaction)
    except (AttributeError, KeyError, LabFailure, TypeError, ValueError):
        return dict.fromkeys(SUBSURFACE_LIVE_CHECK_NAMES, False)


def subsurface_artifact_evidence_matches(
    interaction: Any,
    directory: Path,
) -> bool:
    """Bind reported subsurface evidence to exact retained authorities."""
    if not isinstance(interaction, dict):
        return False
    try:
        observed = subsurface_artifact_observations(
            directory,
            parent_wids=interaction["parent_wids"],
            fixture_pid=interaction["fixture_pid"],
        )
    except (AttributeError, KeyError, LabFailure, OSError, TypeError, ValueError):
        return False
    return observed == interaction.get("evidence")


def _publish_subsurface_marker(server: str, marker: str) -> None:
    if marker not in {
        SUBSURFACE_UPDATE_MARKER,
        SUBSURFACE_RESTORE_MARKER,
        SUBSURFACE_MOVE_MARKER,
        SUBSURFACE_STACK_MARKER,
        SUBSURFACE_LOWER_UPDATE_MARKER,
        *SUBSURFACE_FRAME_GENERATION_MARKERS,
        SUBSURFACE_CONTINUOUS_START_MARKER,
        SUBSURFACE_CONTINUOUS_STOP_MARKER,
        SUBSURFACE_DESTROY_LOWER_MARKER,
        SUBSURFACE_DETACH_UPPER_MARKER,
        SUBSURFACE_REPARENT_UPPER_MARKER,
        SUBSURFACE_EXIT_MARKER,
    }:
        raise LabFailure(f"unsupported subsurface fixture marker: {marker}")
    result = podman_exec(
        server,
        [
            "sh",
            "-c",
            'umask 077; test ! -e "$1"; : > "$1"',
            "subsurface-marker",
            marker,
        ],
        check=False,
    )
    if result.returncode:
        raise LabFailure(f"could not publish subsurface fixture marker: {marker}")


def _wait_subsurface_event_prefix(
    server: str,
    fixture_pid: int,
    expected: tuple[str, ...],
    *,
    timeout: float = WAIT_SECONDS,
) -> list[dict[str, Any]]:
    observed: list[dict[str, Any]] = []

    def reached() -> bool:
        nonlocal observed
        if not container_process_exists(server, fixture_pid):
            raise LabFailure("subsurface fixture exited before completing its event stream")
        try:
            records = read_container_subsurface_events(server)
        except LabFailure:
            return False
        if len(records) != len(expected):
            return False
        if tuple(record.get("event") for record in records) != expected:
            raise LabFailure("subsurface fixture event prefix is invalid")
        previous_timestamp = 0
        for sequence, record in enumerate(records):
            timestamp = _exact_int(record.get("monotonic_ns"), positive=True)
            if (
                _exact_int(record.get("schema")) != SUBSURFACE_FIXTURE_SCHEMA
                or _exact_int(record.get("sequence")) != sequence
                or timestamp is None
                or timestamp <= previous_timestamp
            ):
                raise LabFailure("subsurface fixture event prefix has invalid authority fields")
            previous_timestamp = timestamp
        observed = records
        return True

    wait_for(f"subsurface fixture event {expected[-1]}", reached, timeout=timeout)
    return observed


def _write_subsurface_server_info(
    server: str,
    destination: Path,
) -> bool:
    result = podman_exec(
        server,
        ["xpra", "info", *command_cli_options("server", "info")],
        check=False,
        announce=False,
    )
    if result.returncode:
        return False
    destination.write_text(result.stdout, encoding="utf-8")
    destination.chmod(0o600)
    return True


def _subsurface_expected_inventory(parent_wids: dict[str, int]) -> dict[int, str]:
    return {
        parent_wids["primary"]: SUBSURFACE_FIXTURE_TITLE,
        parent_wids["secondary"]: SUBSURFACE_REPARENT_TARGET_TITLE,
    }


def _wait_subsurface_info_phase(
    server: str,
    server_pid: int,
    directory: Path,
    *,
    phase: str,
    parent_wids: dict[str, int],
) -> None:
    """Wait for the two wire windows to have no packet left to encode or acknowledge."""
    if phase not in (*SUBSURFACE_PHASES, SUBSURFACE_CONTINUOUS_FINAL_PHASE):
        raise LabFailure(f"invalid subsurface info phase: {phase}")
    destination = directory / (
        SUBSURFACE_CONTINUOUS_INFO_ARTIFACT
        if phase == SUBSURFACE_CONTINUOUS_FINAL_PHASE
        else SUBSURFACE_INFO_ARTIFACTS[phase]
    )

    def reached() -> bool:
        if not container_process_exists(server, server_pid):
            raise LabFailure("Xpra server exited before subsurface state publication")
        if not _write_subsurface_server_info(server, destination):
            return False
        try:
            value = parse_subsurface_server_info(destination, parent_wids)
            inventory = server_xpra_window_inventory(destination)
        except LabFailure:
            return False
        return (
            inventory == _subsurface_expected_inventory(parent_wids)
            and _subsurface_parent_queues_drained(value)
        )

    wait_for(f"subsurface {phase} parent queues drained", reached)


def _validate_subsurface_continuous_cadence(generations: list[dict[str, Any]]) -> None:
    for previous, current in pairwise(generations):
        before = _exact_int(previous.get("monotonic_ns"), positive=True)
        after = _exact_int(current.get("monotonic_ns"), positive=True)
        if (before is None or after is None
                or after - before < SUBSURFACE_CONTINUOUS_MIN_INTERVAL_NS):
            raise LabFailure("subsurface continuous producer cadence is invalid")


def _subsurface_continuous_event_prefix(
    records: list[dict[str, Any]],
    *,
    stopped: bool,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Validate the strict variable-length fixture prefix around active production."""
    fixed = (
        "ready",
        "lower-state",
        "lower-state",
        "lower-moved",
        "sibling-created",
        "lower-updated-under-upper",
        "lower-frame-generation",
        "lower-frame-generation",
        "continuous-start",
    )
    if len(records) < len(fixed) + (1 if stopped else 0):
        raise LabFailure("subsurface continuous fixture prefix is incomplete")
    if tuple(record.get("event") for record in records[: len(fixed)]) != fixed:
        raise LabFailure("subsurface continuous fixture prefix is invalid")
    tail = records[len(fixed) :]
    stop: dict[str, Any] | None = None
    if stopped:
        if not tail or tail[-1].get("event") != "continuous-stop":
            raise LabFailure("subsurface continuous stop event is unavailable")
        stop = tail[-1]
        tail = tail[:-1]
    if (
        any(record.get("event") != "continuous-generation" for record in tail)
        or len(tail) > SUBSURFACE_CONTINUOUS_MAX_GENERATIONS
    ):
        raise LabFailure("subsurface continuous generation prefix is invalid")
    previous_timestamp = 0
    for sequence, record in enumerate(records):
        timestamp = _exact_int(record.get("monotonic_ns"), positive=True)
        if (
            _exact_int(record.get("schema")) != SUBSURFACE_FIXTURE_SCHEMA
            or _exact_int(record.get("sequence")) != sequence
            or timestamp is None
            or timestamp <= previous_timestamp
        ):
            raise LabFailure("subsurface continuous prefix authority is invalid")
        previous_timestamp = timestamp
    for generation, record in enumerate(tail, start=1):
        if (
            _exact_int(record.get("continuous_generation_id"), positive=True)
            != generation
            or record.get("producer_active") is not True
        ):
            raise LabFailure("subsurface continuous active event is invalid")
    _validate_subsurface_continuous_cadence(tail)
    if stopped and (
        len(tail) < SUBSURFACE_CONTINUOUS_MIN_GENERATIONS
        or stop is None
        or stop.get("producer_active") is not False
        or _exact_int(stop.get("continuous_generation_count")) != len(tail)
    ):
        raise LabFailure("subsurface continuous stop accounting is invalid")
    return tail, stop


def _wait_subsurface_continuous_active(
    server: str,
    client: str,
    fixture_pid: int,
    directory: Path,
    *,
    window_id: str,
    dimensions: list[int],
) -> dict[str, Any]:
    """Observe both continuous lower states on the client while the producer is active."""
    records: list[dict[str, Any]] = []

    def started() -> bool:
        nonlocal records
        if not container_process_exists(server, fixture_pid):
            raise LabFailure("subsurface fixture exited before continuous start")
        try:
            records = read_container_subsurface_events(server)
            _subsurface_continuous_event_prefix(records, stopped=False)
        except LabFailure:
            return False
        return True

    wait_for("callback-driven subsurface producer start", started)
    start = records[SUBSURFACE_CONTINUOUS_START_INDEX]
    deadline_ns = start["monotonic_ns"] + SUBSURFACE_CONTINUOUS_ACTIVE_DEADLINE_NS
    expected = {
        state: subsurface_expected_composites(
            SUBSURFACE_CONTINUOUS_FINAL_PHASE, state,
        )["primary"].convert("RGB").tobytes()
        for state in (3, 4)
    }
    observed: dict[int, int] = {}
    stem = "subsurface-client-primary-continuous-active"
    read: set[str] = set()
    while time.monotonic_ns() < deadline_ns and len(observed) < len(expected):
        listing = podman_exec(client, [
            "env", f"DISPLAY={CLIENT_DISPLAY}", "sh", "-c", SUBSURFACE_CONTINUOUS_CAPTURES, "captures",
            window_id, f"/artifacts/{stem}",
        ], announce=False).stdout
        # the last capture of the series is not younger than this:
        observed_ns = time.monotonic_ns()
        captures = {digest: Path(path).stem for digest, path in map(str.split, listing.splitlines()) if digest not in read}
        read.update(captures)
        pull_container_artifacts(client, directory, tuple(f"{name}.xwd" for name in captures.values()))
        for name in captures.values():
            capture = _read_subsurface_parent(directory, name, dimensions).tobytes()
            for state, pixels in expected.items():
                if state not in observed and capture == pixels:
                    (directory / f"{name}.rgb.png").replace(
                        directory / subsurface_client_rgb_artifact(
                            "primary", f"continuous-lower-{state}",
                        )
                    )
                    observed[state] = observed_ns
    records = read_container_subsurface_events(server)
    generations, _stop = _subsurface_continuous_event_prefix(records, stopped=False)
    return {
        "deadline_monotonic_ns": deadline_ns,
        "fixture_process_alive": container_process_exists(server, fixture_pid),
        "generations": len(generations),
        "observed_monotonic_ns": {str(state): value for state, value in sorted(observed.items())},
        "start_monotonic_ns": start["monotonic_ns"],
    }


def _wait_subsurface_continuous_stop(
    server: str,
    fixture_pid: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    observed: tuple[list[dict[str, Any]], dict[str, Any]] | None = None

    def reached() -> bool:
        nonlocal observed
        if not container_process_exists(server, fixture_pid):
            raise LabFailure("subsurface fixture exited before continuous stop")
        try:
            records = read_container_subsurface_events(server)
            generations, stop = _subsurface_continuous_event_prefix(
                records,
                stopped=True,
            )
        except LabFailure:
            return False
        assert stop is not None
        observed = generations, stop
        return True

    wait_for("callback-driven subsurface producer stop", reached)
    assert observed is not None
    return observed


def _log_subsurface_client_parent_identities(
    phase: str,
    observed: dict[str, tuple[str, str] | None],
    expected: dict[str, tuple[str, str]] | None = None,
) -> None:
    record: dict[str, Any] = {"phase": phase}
    for label, identities in (("observed", observed), ("expected", expected)):
        if identities is not None:
            # Bound diagnostics only; identity comparisons use the full values.
            record[label] = {role: [value[0][:32], value[1][:256]] if value is not None else None
                             for role, value in identities.items()}
    print("SUBSURFACE_CLIENT_PARENT_IDENTITIES " + json.dumps(record, sort_keys=True), flush=True)


def _require_subsurface_client_parent_identities(
    client: str,
    expected: dict[str, tuple[str, str]],
) -> None:
    titles = {"primary": SUBSURFACE_FIXTURE_TITLE, "secondary": SUBSURFACE_REPARENT_TARGET_TITLE}
    observed = {role: find_window(client, (title,)) for role, title in titles.items()}
    _log_subsurface_client_parent_identities("final", observed, expected)
    if observed != expected:
        raise LabFailure("subsurface client mapped XID or WM title changed during the fixture")


def exercise_wayland_subsurface(
    server: str,
    server_pid: int,
    client: str,
    client_pid: int,
    fixture_pid: int,
    window_id: str,
    primary_wid: int,
    directory: Path,
) -> dict[str, Any]:
    """Exercise alpha, moves, stacking, destruction and reparenting of subsurfaces."""
    del client_pid
    prefix: tuple[str, ...] = ("ready",)
    ready = _wait_subsurface_event_prefix(server, fixture_pid, prefix)[0]
    if (
        ready.get("parent_dimensions") != list(SUBSURFACE_PARENT_DIMENSIONS["primary"])
        or ready.get("secondary_parent_dimensions")
        != list(SUBSURFACE_PARENT_DIMENSIONS["secondary"])
        or window_geometry(client, window_id)["width"]
        != SUBSURFACE_PARENT_DIMENSIONS["primary"][0]
        or window_geometry(client, window_id)["height"]
        != SUBSURFACE_PARENT_DIMENSIONS["primary"][1]
    ):
        raise LabFailure("subsurface fixture primary geometry is invalid")
    primary_found = find_window(client, (SUBSURFACE_FIXTURE_TITLE,))
    if primary_found is None or primary_found[0] != window_id:
        raise LabFailure("subsurface initial client primary XID does not match discovery")
    secondary_found: tuple[str, str] | None = None

    def secondary_ready() -> bool:
        nonlocal secondary_found
        secondary_found = find_window(client, (SUBSURFACE_REPARENT_TARGET_TITLE,))
        return secondary_found is not None

    wait_for("forwarded subsurface reparent target", secondary_ready)
    assert secondary_found is not None
    initial_client_windows = {"primary": primary_found, "secondary": secondary_found}
    _log_subsurface_client_parent_identities("initial", initial_client_windows)
    windows = {"primary": window_id, "secondary": secondary_found[0]}
    dimensions = {
        role: list(SUBSURFACE_PARENT_DIMENSIONS[role]) for role in SUBSURFACE_PARENT_ROLES
    }

    discovery_path = directory / SUBSURFACE_INFO_ARTIFACTS["initial"]

    def parents_ready() -> bool:
        if not _write_subsurface_server_info(server, discovery_path):
            return False
        try:
            inventory = server_xpra_window_inventory(discovery_path)
        except LabFailure:
            return False
        return (
            inventory.get(primary_wid) == SUBSURFACE_FIXTURE_TITLE
            and len(inventory) == 2
            and list(inventory.values()).count(SUBSURFACE_REPARENT_TARGET_TITLE) == 1
        )

    wait_for("two subsurface parent wire windows", parents_ready)
    secondary_wids = [
        wid for wid, title in server_xpra_window_inventory(discovery_path).items()
        if title == SUBSURFACE_REPARENT_TARGET_TITLE
    ]
    parent_wids = {"primary": primary_wid, "secondary": secondary_wids[0]}

    def phase_reached(phase: str, lower_state_id: int | None = None) -> None:
        _wait_subsurface_composites(
            client, directory, phase=phase, windows=windows, dimensions=dimensions,
            expected=subsurface_expected_composites(phase, lower_state_id),
        )
        _wait_subsurface_info_phase(
            server, server_pid, directory, phase=phase, parent_wids=parent_wids,
        )

    def transition(marker: str, event: str, phase: str) -> None:
        nonlocal prefix
        _publish_subsurface_marker(server, marker)
        prefix += (event,)
        _wait_subsurface_event_prefix(server, fixture_pid, prefix)
        phase_reached(phase)

    phase_reached("initial")
    transition(SUBSURFACE_UPDATE_MARKER, "lower-state", "changed")
    transition(SUBSURFACE_RESTORE_MARKER, "lower-state", "restored")
    transition(SUBSURFACE_MOVE_MARKER, "lower-moved", "moved")
    transition(SUBSURFACE_STACK_MARKER, "sibling-created", "stacked")
    transition(SUBSURFACE_LOWER_UPDATE_MARKER, "lower-updated-under-upper", "lower-updated")
    for phase, marker in zip(
        SUBSURFACE_FRAME_PHASES, SUBSURFACE_FRAME_GENERATION_MARKERS, strict=True,
    ):
        transition(marker, "lower-frame-generation", phase)

    _publish_subsurface_marker(server, SUBSURFACE_CONTINUOUS_START_MARKER)
    continuous_active = _wait_subsurface_continuous_active(
        server, client, fixture_pid, directory,
        window_id=window_id, dimensions=dimensions["primary"],
    )
    stop_requested_ns = time.monotonic_ns()
    _publish_subsurface_marker(server, SUBSURFACE_CONTINUOUS_STOP_MARKER)
    continuous_generations, continuous_stop = _wait_subsurface_continuous_stop(
        server, fixture_pid,
    )
    prefix += (
        "continuous-start",
        *("continuous-generation" for _ in continuous_generations),
        "continuous-stop",
    )
    phase_reached(SUBSURFACE_CONTINUOUS_FINAL_PHASE, continuous_stop["lower_state_id"])
    replace_private_json(
        directory / SUBSURFACE_CONTINUOUS_LIVENESS_ARTIFACT,
        {
            "active": continuous_active,
            "schema": 4,
            "stop_requested_monotonic_ns": stop_requested_ns,
        },
    )

    click_started_ns = time.monotonic_ns()
    podman_exec(
        client,
        [
            "env",
            f"DISPLAY={CLIENT_DISPLAY}",
            "xdotool",
            "windowactivate",
            "--sync",
            window_id,
            "mousemove",
            "--sync",
            "--window",
            window_id,
            str(SUBSURFACE_POINTER_PARENT_COORDINATES[0]),
            str(SUBSURFACE_POINTER_PARENT_COORDINATES[1]),
            "click",
            "1",
        ],
        timeout=SUBSURFACE_INPUT_DEADLINE_SECONDS,
    )
    remaining_ns = SUBSURFACE_INPUT_DEADLINE_NS - (time.monotonic_ns() - click_started_ns)
    if remaining_ns <= 0:
        raise LabFailure("subsurface pointer input exceeded its deadline")
    wait_for(
        "subsurface upper sibling pointer release",
        lambda: (
            podman_exec(
                server,
                ["test", "-f", SUBSURFACE_CLICK_MARKER],
                check=False,
                announce=False,
            ).returncode
            == 0
        ),
        timeout=remaining_ns / 1_000_000_000,
    )
    prefix += ("sibling-click",)
    remaining_ns = SUBSURFACE_INPUT_DEADLINE_NS - (time.monotonic_ns() - click_started_ns)
    if remaining_ns <= 0:
        raise LabFailure("subsurface pointer event exceeded its deadline")
    click = _wait_subsurface_event_prefix(
        server, fixture_pid, prefix, timeout=remaining_ns / 1_000_000_000,
    )[-1]
    click_completed_ns = time.monotonic_ns()
    replace_private_json(
        directory / SUBSURFACE_POINTER_TIMING_ARTIFACT,
        validate_subsurface_pointer_timing(
            {
                "completed_monotonic_ns": click_completed_ns,
                "deadline_ns": SUBSURFACE_INPUT_DEADLINE_NS,
                "elapsed_ns": click_completed_ns - click_started_ns,
                "fixture_event_monotonic_ns": click["monotonic_ns"],
                "schema": 1,
                "started_monotonic_ns": click_started_ns,
            },
            click["monotonic_ns"],
        ),
    )

    transition(SUBSURFACE_DESTROY_LOWER_MARKER, "lower-destroyed", "lower-destroyed")
    transition(SUBSURFACE_DETACH_UPPER_MARKER, "upper-detached", "upper-detached")
    transition(SUBSURFACE_REPARENT_UPPER_MARKER, "upper-reparented", "reparented")
    _require_subsurface_client_parent_identities(client, initial_client_windows)

    _publish_subsurface_marker(server, SUBSURFACE_EXIT_MARKER)
    if wait_for_process_exit(server, fixture_pid, directory, "subsurface-fixture", timeout=15) != 0:
        raise LabFailure("subsurface fixture exited unsuccessfully")
    return {
        "attempted": True,
        "checks": dict.fromkeys(SUBSURFACE_LIVE_CHECK_NAMES, False),
        "evidence": {},
        "fixture_pid": fixture_pid,
        "parent_wids": parent_wids,
    }


def finalize_wayland_subsurface_evidence(
    interaction: dict[str, Any],
    directory: Path,
) -> dict[str, Any]:
    """Recompute the evidence after endpoint collection."""
    finalized = {
        **interaction,
        "evidence": subsurface_artifact_observations(
            directory,
            parent_wids=interaction["parent_wids"],
            fixture_pid=interaction["fixture_pid"],
        ),
    }
    finalized["checks"] = subsurface_interaction_checks(finalized)
    if not subsurface_artifact_evidence_matches(finalized, directory):
        raise LabFailure("subsurface retained artifacts do not reproduce their evidence")
    return finalized


def read_program_events(server: str) -> list[dict[str, Any]]:
    """What the running program has recorded until now.

    It appends at any moment, so this is no artifact yet: `pull_container_artifacts` refuses a file which changes.
    """
    if not container_artifact_exists(server, programs.EVENTS_ARTIFACT):
        return []
    text = podman_exec(server, ["cat", f"/artifacts/{programs.EVENTS_ARTIFACT}"], announce=False).stdout
    complete = text[:text.rfind("\n") + 1]
    return programs.parse_events(complete.encode("utf-8")) if complete else []


def wait_for_program(server: str, description: str, reached: Callable[[dict[str, Any]], bool]) -> None:
    """Let the program get this far before the client attaches."""
    wait_for(description, lambda: any(map(reached, read_program_events(server))))


def attach_second_client(
    processes: OwnedProcesses,
    client: str,
    directory: Path,
    client_command: list[str],
    *options: str,
    prepare: Callable[[], None] = lambda: None,
) -> None:
    """Attach another user, on a display of its own which has a window manager and no compositor."""
    processes.start(client, "client.second-xvfb", second_display_command())
    wait_for_second_display(client)
    prepare()
    processes.start(client, "client.second-openbox", ["env", f"DISPLAY={SECOND_DISPLAY}", "openbox", "--sm-disable"])
    pid, _snapshot = processes.start(client, programs.SECOND_CLIENT, [
        # both clients run in one container, only another user has another id:
        "env", f"DISPLAY={SECOND_DISPLAY}", "XPRA_USER_UUID=second-client", *XPRA_DIAGNOSTICS, *client_command, *options,
    ])
    wait_for_log(client, pid, directory / f"{programs.SECOND_CLIENT}.stdout", "Attached to", "second client")


def exercise_frames(
    client: str,
    directory: Path,
    client_command: list[str],
    press: Callable[..., None],
    events: Callable[[], list[dict[str, Any]]],
    capture_until: Callable[..., None],
) -> None:
    """See who draws the frames of the windows, and close them with the key of the window manager."""
    displays = {"first": CLIENT_DISPLAY, "second": SECOND_DISPLAY}
    processes = OwnedProcesses(directory)

    def on_display(who: str, *command: str) -> str:
        return podman_exec(client, ["env", f"DISPLAY={displays[who]}", *command], check=False, announce=False).stdout

    def window_id(who: str, name: str) -> str:
        title = programs.fixture.TITLE if name == "gtk" else programs.fixture.FRAME_TITLE + name
        # the client adds the name of the server to the title:
        return (on_display(who, "xdotool", "search", "--onlyvisible", "--name", f"^{title}( |$)").split() or [""])[-1]

    def look(who: str, *names: str) -> dict[str, Any]:
        windows = {}
        for name in names:
            if window := window_id(who, name):
                extents = re.search(r"_NET_FRAME_EXTENTS\(CARDINAL\) = ([0-9, ]+)", on_display(who, "xprop", "-id", window))
                size = dict(re.findall(r"^(WIDTH|HEIGHT)=([0-9]+)$", on_display(
                    who, "xdotool", "getwindowgeometry", "--shell", window), re.MULTILINE))
                if len(size) == 2:
                    windows[name] = {"extents": [int(value) for value in extents[1].split(",")] if extents else [0] * 4,
                                     "size": [int(size["WIDTH"]), int(size["HEIGHT"])]}
        return {"observed_ns": time.monotonic_ns(), "windows": windows}

    def settle(description: str, reached: Callable[[], bool]) -> None:
        try:
            wait_for(description, reached, timeout=5)
        except LabFailure as error:
            # `programs.evaluate` decides, and the following steps still say how far it goes:
            print(f"KEPT: {error}", flush=True)
        # what is reached must also last:
        time.sleep(1)

    def framed(seen: dict[str, Any], name: str) -> bool:
        heights = programs.picture_heights(events(), seen["observed_ns"], 0)
        return programs.frames_shown({name: seen["windows"][name]}, heights)[name] if name in seen["windows"] else False

    def as_negotiated(who: str, **changed: bool) -> bool:
        # (the height of the window which GTK decorates is in the log of the server, only the verdict reads it)
        expected = {name: frame for name, frame in {**programs.FRAMED, **changed}.items() if name != "gtk"}
        seen = look(who, *programs.FRAMED)
        return set(seen["windows"]) == set(programs.FRAMED) and all(
            framed(seen, name) == frame for name, frame in expected.items())

    def buttons() -> int:
        return sum(event["event"] == "button" for event in events())

    def requests(name: str) -> int:
        return programs.close_requests(events(), name, time.monotonic_ns())

    try:
        settle("the frames of the first client", lambda: as_negotiated("first"))
        observed: dict[str, Any] = {"first": look("first", *programs.FRAMED), "steps": [], "closes": []}
        for key, mode, frame in programs.FRAME_STEPS:
            press(key)
            settle(f"the frame after {key}", lambda mode=mode, frame=frame: (
                programs.told_mode(events(), time.monotonic_ns()) == mode
                and framed(look("first", "undecided"), "undecided") == frame))
            observed["steps"].append({"key": key, **look("first", "undecided")})
        window = window_id("first", "server")
        size = [event["size"] for event in events() if event["event"] == "drawn" and event["window"] == "server"][-1]
        picture = programs.frame_picture("server", tuple(size))
        capture_until("server", lambda path: programs.picture_offset(picture, path) is not None, window)
        left, top = programs.picture_offset(picture, directory / f"{programs.capture_name('server')}.rgb.png") or (0, 0)
        for count, (x, y) in enumerate(programs.FRAME_CLICKS, start=1):
            on_display("first", "xdotool", "windowactivate", "--sync", window,
                       "mousemove", "--window", window, str(left + x), str(top + y),
                       "sleep", "0.3", "click", "1")
            settle(f"click {count}", lambda count=count: buttons() >= count)
        attach_second_client(processes, client, directory, client_command, "--readonly=yes")
        settle("the frames of the second client", lambda: as_negotiated("second", undecided=False))
        observed["second"] = look("second", *programs.FRAMED)
        for who, name, count in programs.FRAME_CLOSES:
            if window := window_id(who, name):
                on_display(who, "xdotool", "windowactivate", "--sync", window, "key", "alt+F4")
            settle(f"close request {count} for {name}", lambda name=name, count=count: requests(name) >= count)
            observed["closes"].append({"client": who, "window": name, "observed_ns": time.monotonic_ns(),
                                       "shown": bool(window_id(who, name))})
        (directory / programs.FRAMES_ARTIFACT).write_text(
            json.dumps(observed, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    finally:
        processes.stop()


def float_windows(client: str, sway_socket: str) -> None:
    """Let the windows have the size which they ask for, like on any desktop; Sway would tile them."""
    sway = ["env", "XDG_RUNTIME_DIR=/tmp/client-runtime", "swaymsg", "-s", sway_socket]
    podman_exec(client, [*sway, "default_floating_border none"])
    podman_exec(client, [*sway, 'for_window [shell="xwayland"] floating enable'])


def client_windows(client: str) -> dict[str, tuple[str, tuple[int, int]]]:
    """The title and the size of every visible window; a menu has no title."""
    listing = podman_exec(client, ["bash", "-c", r"""
export DISPLAY="$1"
xwininfo -root -children | grep -oE '^ +0x[0-9a-f]+ .*' | while read -r window rest; do
    if xwininfo -id "$window" 2>/dev/null | grep -q 'Map State: IsViewable'; then printf '%s %s\n' "$window" "$rest"; fi
done
""", "client-windows", CLIENT_DISPLAY], announce=False).stdout
    windows = {}
    for match in re.finditer(r'^(0x[0-9a-f]+) (?:"(.*)"|\(has no name\)): .*?\s([0-9]+)x([0-9]+)\+', listing, re.MULTILINE):
        windows[match[1]] = (match[2] or "", (int(match[3]), int(match[4])))
    return windows


def exercise_windows(
    client: str,
    window_id: str,
    directory: Path,
    compositor: dict[str, Any],
    wait_for_event: Callable[..., dict[str, Any]],
    capture_until: Callable[..., None],
) -> None:
    """Arrange, change and resize several windows, and choose from a menu, on a desktop which composites on the GPU."""
    fixture = programs.fixture
    sway = ["env", "XDG_RUNTIME_DIR=/tmp/client-runtime", "swaymsg", "-s", compositor["sway_socket"]]
    windows: dict[str, str] = {}
    menu: list[str] = []

    def all_windows_shown() -> bool:
        for window, (title, _size) in client_windows(client).items():
            for name, expected in fixture.WINDOW_TITLES.items():
                # the client adds the name of the server to the title:
                if title == expected or title.startswith(f"{expected} "):
                    windows[name] = window
        return set(windows) == set(fixture.WINDOW_TITLES)

    def manage(name: str, *command: str) -> None:
        podman_exec(client, [*sway, f"[id={int(windows[name], 16)}] {' '.join(command)}"])

    def point(x: int, y: int, *, click: bool = False) -> None:
        for action in (f"set {x}.5 {y}.5", *(("press button1", "release button1") if click else ())):
            podman_exec(client, [*sway, "seat", "seat0", "cursor", *action.split()])

    def away() -> None:
        # the headless desktop draws its cursor into the picture:
        point(1550, 1150)

    def exact(step: str, window: str, expected: Image.Image) -> None:
        capture_until(step, lambda path: programs.same_picture(expected, path), window)

    def menu_shown() -> bool:
        size = programs.menu_picture().size
        menu[:] = [window for window, (_title, there) in client_windows(client).items()
                   if window not in windows.values() and there == size]
        return bool(menu)

    wait_for("the windows of the program", all_windows_shown)
    if int(windows["main"], 16) != int(window_id):
        raise LabFailure("the main window of the program is not the one which was found first")

    def move(name: str, place: tuple[int, int]) -> None:
        manage(name, "move absolute position", *map(str, place))

    for name, place in programs.WINDOW_PLACES.items():
        move(name, place)
    away()
    for name in windows:
        exact(f"{name}0", windows[name], programs.window_picture(name))
    for step, place in programs.GLASS_OVER_MAIN.items():
        move("glass", place)
        manage("glass", "focus")
        exact(step, windows["glass"], programs.glass_over_main(place))
    move("glass", programs.WINDOW_PLACES["glass"])
    manage("main", "focus")
    left, top = programs.WINDOW_PLACES["main"]
    box_x, above, box_width, box_height = fixture.MAIN_BOX
    point(left + box_x + box_width // 2, top + fixture.WINDOW_SIZES["main"][1] - above + box_height // 2, click=True)
    wait_for_event("count")
    away()
    for name in ("main", "second"):
        exact(f"{name}1", windows[name], programs.window_picture(name, 1))
    point(left + programs.MENU_PLACE[0], top + programs.MENU_PLACE[1], click=True)
    wait_for("the menu", menu_shown)
    away()
    exact("menu", menu[0], programs.menu_picture())
    there = window_geometry(client, menu[0])
    width, height = fixture.MENU_ITEM_SIZE
    point(there["x"] + width // 2, there["y"] + programs.MENU_CHOICE * height + height // 2, click=True)
    wait_for_event("chosen")
    wait_for("the end of the menu", lambda: not menu_shown())
    away()
    manage("main", "focus")
    exact("main2", windows["main"], programs.window_picture("main", 1))
    for index, size in enumerate(programs.WINDOW_RESIZES):
        manage("main", "resize set", *map(str, size))
        exact(f"size{index}", windows["main"], programs.window_picture("main", 1, size))
    exact("second2", windows["second"], programs.window_picture("second", 1))
    exact("glass2", windows["glass"], programs.window_picture("glass"))


def exercise_typing(
    server: str,
    client: str,
    window_id: str,
    directory: Path,
    client_command: list[str],
) -> None:
    """Type on two clients which have layouts of their own, one key at a time."""
    processes = OwnedProcesses(directory)
    windows = {"first": (CLIENT_DISPLAY, window_id)}

    def configure(name: str, display: str) -> None:
        layouts = programs.CLIENT_LAYOUTS[name]
        configure_client_xkb(client, {
            "rules": "evdev", "model": "pc105", "layouts": list(layouts), "variants": [""] * len(layouts), "options": "",
        }, display)

    def typed() -> str:
        return programs.typed_text(read_program_events(server), time.monotonic_ns())

    def attach_second_user() -> tuple[str, str]:
        # the user of this client has chosen the layouts before attaching, the other one does it later:
        attach_second_client(processes, client, directory, client_command, prepare=lambda: configure("second", SECOND_DISPLAY))
        found: list[str] = []

        def shown() -> bool:
            found[:] = podman_exec(client, [
                "env", f"DISPLAY={SECOND_DISPLAY}", "xdotool", "search", "--onlyvisible", "--name", programs.fixture.TITLE,
            ], check=False, announce=False).stdout.split()
            return bool(found)
        wait_for("window of the second client", shown)
        return SECOND_DISPLAY, found[-1]

    try:
        configure("first", CLIENT_DISPLAY)
        # the client waits for more changes before it tells the server:
        time.sleep(2)
        observed_ns = []
        for name, layout, keycode, letter in programs.TYPING_STEPS:
            if name not in windows:
                windows[name] = attach_second_user()
                time.sleep(2)
            before = typed()
            display, window = windows[name]
            podman_exec(client, ["/usr/local/bin/xpra-xkb-xtest-driver", display, window,
                                 str(programs.CLIENT_LAYOUTS[name].index(layout)), str(keycode)])
            try:
                wait_for(f"letter {letter} of the {name} client", lambda text=before: typed() != text, timeout=5)
            except LabFailure as error:
                # `programs.evaluate` decides, and the following keys still say how far it goes:
                print(f"KEPT: {error}", flush=True)
            observed_ns.append(time.monotonic_ns())
        (directory / programs.TYPED_ARTIFACT).write_text(json.dumps(observed_ns) + "\n", encoding="utf-8")
    finally:
        processes.stop()


def exercise_program(
    server: str,
    client: str,
    window_id: str,
    xpra_wid: int,
    directory: Path,
    scenario: str,
    client_command: list[str],
    client_pid: int,
    compositor: dict[str, Any],
) -> dict[str, Any]:
    """Drive one ordinary program with real input and capture what the client shows of it."""
    program = programs.SCENARIOS[scenario].program

    def key(*names: str) -> None:
        command = [argument for name in names for argument in ("key", name)]
        podman_exec(client, ["env", f"DISPLAY={CLIENT_DISPLAY}", "xdotool",
                             "windowactivate", "--sync", window_id, *command])

    def events() -> list[dict[str, Any]]:
        return read_program_events(server)

    def wait_for_event(name: str, count: int = 1) -> dict[str, Any]:
        found: list[dict[str, Any]] = []

        def recorded() -> bool:
            found[:] = [event for event in events() if event["event"] == name]
            return len(found) >= count
        wait_for(f"program event {name} {count}", recorded)
        return found[count - 1]

    def capture_until(step: str, matches: Callable[[Path], bool], window: str = window_id) -> bool:
        """Keep the last capture as evidence, also when it never shows the expected picture."""
        stem = programs.capture_name(step)

        def shown() -> bool:
            capture_xwd(client, directory, f"{stem}.xwd", window_id=window, announce=False)
            convert_xwd(directory, stem)
            return matches(directory / f"{stem}.rgb.png")
        try:
            wait_for(f"client picture {step} of {program}", shown)
        except LabFailure as error:
            # the verdict on the last capture is `programs.evaluate`, the other scenarios still run:
            print(f"KEPT: {error}", flush=True)
            return False
        return True

    def observe(seconds: float) -> dict[str, list[int]]:
        start = container_artifact_size(client, "client.stdout"), time.monotonic_ns()
        time.sleep(seconds)
        end = container_artifact_size(client, "client.stdout"), time.monotonic_ns()
        return {"log_range": [start[0], end[0]], "observed_ns": [start[1], end[1]]}

    def window_state() -> str:
        return programs.client_window_state(podman_exec(
            client, ["env", f"DISPLAY={CLIENT_DISPLAY}", "xprop", "-id", window_id, "WM_STATE", "_NET_WM_STATE"],
            announce=False).stdout)

    def iconic() -> bool:
        return window_state() == "minimized"

    def restore_window() -> None:
        podman_exec(client, ["env", f"DISPLAY={CLIENT_DISPLAY}", "xdotool", "windowactivate", "--sync", window_id])

    wait_for_event("ready")
    if program == "animation":
        intervals = {"shown": observe(2)}
        podman_exec(client, ["env", f"DISPLAY={CLIENT_DISPLAY}", "xdotool", "windowminimize", window_id])
        wait_for("minimized client window", iconic)
        # the client tells the server after a short delay, and packets can still be in flight:
        time.sleep(2)
        intervals["minimized"] = observe(3)
        restore_window()
        wait_for("restored client window", lambda: not iconic())
        time.sleep(1)
        intervals["restored"] = observe(2)
        (directory / programs.INTERVALS_ARTIFACT).write_text(
            json.dumps(intervals, indent=2, sort_keys=True) + "\n", encoding="utf-8",
        )
        key("p")
        frame = wait_for_event("paused")["frame"]
        expected = programs.gtk_picture(program, frame, 0)
        capture_until("final", lambda path: programs.same_picture(expected, path))
    elif program == "states":
        steps: list[dict[str, Any]] = []

        def window() -> dict[str, Any]:
            size = podman_exec(client, ["env", f"DISPLAY={CLIENT_DISPLAY}", "xdotool", "getwindowgeometry", "--shell",
                                        window_id], announce=False).stdout
            values = dict(line.split("=", 1) for line in size.splitlines())
            return {"state": window_state(), "size": [int(values["WIDTH"]), int(values["HEIGHT"])]}

        def manage_window(action: str) -> None:
            podman_exec(client, ["env", f"DISPLAY={CLIENT_DISPLAY}", "GDK_BACKEND=x11",
                                 "python3", PROGRAM_FIXTURE_SCRIPT, action, window_id])

        for group, (by, action, expected) in (
            (group, step) for group, group_steps in programs.STATE_STEPS.items() for step in group_steps
        ):
            if steps and steps[-1]["group"] != group:
                # nothing changes, unless the previous group has gone wrong:
                manage_window("unfullscreen")
                manage_window("unmaximize")
                time.sleep(1)
            if action == "restore":
                restore_window()
            elif by == "user":
                manage_window(action)
            elif action != "start":
                key(action)

            def settled(state: str = expected) -> bool:
                return programs.state_step_right(
                    state, window(), programs.program_window_state(events(), time.monotonic_ns()))
            try:
                wait_for(f"{expected} window after {action} by the {by}", settled, timeout=5)
            except LabFailure as error:
                # `programs.evaluate` decides, and the following steps still say how far it goes:
                print(f"KEPT: {error}", flush=True)
            # a state which is reached must also last:
            time.sleep(1)
            step = {"group": group, "action": action, "window": window(), "observed_ns": time.monotonic_ns()}
            if action == "restore":
                step["restored"] = observe(2)
            steps.append(step)
        (directory / programs.STATES_ARTIFACT).write_text(
            json.dumps(steps, indent=2, sort_keys=True) + "\n", encoding="utf-8",
        )
    elif program == "editor":
        # `xclip` keeps the selection from the background, until another program takes it:
        podman_exec(client, ["bash", "-c", (
            f"python3 {PROGRAM_FIXTURE_SCRIPT} large-text > /tmp/large-text && "
            f"DISPLAY={CLIENT_DISPLAY} xclip -selection clipboard -i /tmp/large-text > /dev/null 2>&1"
        )])
        # the time it takes a person to move to the other window:
        time.sleep(2)
        key("ctrl+v")
        wait_for_event("pasted")
    elif program == "typing":
        exercise_typing(server, client, window_id, directory, client_command)
    elif program == "frames":
        exercise_frames(client, directory, client_command, key, events, capture_until)
    elif program == "windows":
        exercise_windows(client, window_id, directory, compositor, wait_for_event, capture_until)
    elif program == "movie":
        start = time.monotonic_ns()
        captures = podman_exec(client, ["bash", "-c", (
            f"end=$((SECONDS + {programs.PICTURES_SECONDS})); while [ $SECONDS -lt $end ]; do "
            f"DISPLAY={CLIENT_DISPLAY} xwd -silent -id {window_id} | sha256sum; done"
        )], announce=False).stdout
        (directory / programs.PICTURES_ARTIFACT).write_text(json.dumps({
            "observed_ns": [start, time.monotonic_ns()], "sha256": [line.split()[0] for line in captures.splitlines()],
        }) + "\n", encoding="utf-8")
        key("p")
        frame = wait_for_event("paused")["frame"]
        expected = programs.gtk_picture(program, frame, 0)
        capture_until("final", lambda path: programs.same_picture(expected, path))
    elif program == "player":
        key("p")
        wait_for_event("playing")
        time.sleep(4)
        key("p")
        frame = wait_for_event("paused")["frame"]
        for line in range(1, programs.THIN_LINES + 1):
            key("l")
            wait_for_event("line", line)
        expected = programs.gtk_picture(program, frame, programs.THIN_LINES)
        capture_until("lines", lambda path: programs.same_lower_part(expected, path))
    elif program == "odd":
        def control(*command: str) -> None:
            podman_exec(server, ["xpra", "control", *command_cli_options("server", "info"), *command, "*"])
            # an update which follows from it:
            time.sleep(2)

        ends = []
        for phase in programs.ODD_PHASES:
            if phase == "stream":
                control("encoding", "stream")
            elif phase == "step":
                # the server does not use H.264 for a window which has to be exact,
                # but a WebP with losses blurs the colour of an edge:
                if scenario != "program-odd-webp":
                    control("quality", "80")
                key("s")
                wait_for_event("step")
            expected = programs.gtk_picture(program, int(phase == "step"), 0)
            capture_until(phase, lambda path, image=expected: programs.same_edges(image, path))
            ends.append(container_artifact_size(client, "client.stdout"))
        (directory / programs.PHASES_ARTIFACT).write_text(json.dumps(ends) + "\n", encoding="utf-8")
    elif program == "burst":
        stalls: list[dict[str, Any]] = []
        program_pid = podman_exec(server, ["cat", str(programs.fixture.PID_ARTIFACT)], announce=False).stdout.strip()
        key("p")
        wait_for_event("playing")
        stopped, continued = programs.HICCUP_SECONDS
        podman_exec(client, ["bash", "-c", (
            f"for _ in {{1..{programs.HICCUPS}}}; do kill -STOP {client_pid}; sleep {stopped}; "
            f"kill -CONT {client_pid}; sleep {continued}; done"
        )])
        key("p")
        expected = programs.gtk_picture(program, wait_for_event("paused")["frame"], 0)
        capture_until("hiccups", lambda path: programs.same_picture(expected, path))
        for index, seconds in enumerate(programs.STALLS[scenario], 1):
            key("p")
            wait_for_event("playing", index + 1)
            time.sleep(programs.STALL_DRAWING_SECONDS)
            podman_exec(client, ["kill", "-STOP", str(client_pid)])
            stopped = time.monotonic_ns()
            time.sleep(programs.STALL_DRAWING_SECONDS)
            podman_exec(server, ["kill", "-USR1", program_pid])
            frame = wait_for_event("paused", index + 1)["frame"]
            time.sleep(max(0.0, seconds - (time.monotonic_ns() - stopped) / 10 ** 9))
            state = podman_exec(client, ["ps", "-o", "state=", "-p", str(client_pid)], announce=False).stdout.strip()
            stalls.append({"state": state, "stopped_ns": [stopped, time.monotonic_ns()]})
            podman_exec(client, ["kill", "-CONT", str(client_pid)])
            expected = programs.gtk_picture(program, frame, 0)
            if not capture_until(f"stall{index}", lambda path, image=expected: programs.same_picture(image, path)):
                # a window which has frozen would only repeat this:
                break
        for index in range(programs.fixture.OTHER_WINDOWS):
            behind = find_window(client, (f"{programs.fixture.BEHIND_TITLE}{index}".lower(), ))
            if behind is None:
                raise LabFailure(f"window {index} behind the program is missing")
            capture_until(f"behind{index}", lambda path, image=expected: programs.same_picture(image, path), behind[0])
        (directory / programs.STALLS_ARTIFACT).write_text(json.dumps(stalls, indent=2) + "\n", encoding="utf-8")
    elif program == "large":
        expected = programs.gtk_picture(program, 0, 0)
        capture_until("0", lambda path: programs.same_picture(expected, path))
    else:
        for count in range(programs.GAME_UPDATES + 1):
            if count:
                key("space")
                wait_for_event("count", count)
            expected = programs.game_picture(count)
            if program == "game":
                capture_until(str(count), lambda path, image=expected: programs.same_picture(image, path))
                continue
            capture_until(str(count), lambda path, image=expected: programs.same_scaled_picture(image, path))
    return {"attempted": True, "program": program}


def validate_empty_damage_fixture_events(
    events: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Validate the fixture's complete ordered application observation stream."""
    if type(events) is not list or any(type(event) is not dict for event in events):
        raise LabFailure("empty-damage fixture events are not an exact object list")
    event_names = ("ready", "pressure-ready", "child-click", "exit")
    if len(events) != len(event_names) or tuple(
        event.get("event") for event in events
    ) != event_names:
        raise LabFailure("empty-damage fixture events are missing, extra, or reordered")
    frame_keys = {"child_frames", "event", "monotonic_seconds", "parent_frames"}
    click_keys = {"event", "monotonic_seconds", "x", "y"}
    if any(set(event) != frame_keys for event in (events[0], events[1], events[3])):
        raise LabFailure("empty-damage fixture frame event fields are invalid")
    if set(events[2]) != click_keys:
        raise LabFailure("empty-damage fixture click event fields are invalid")

    def exact_finite_float(value: Any, *, nonnegative: bool = True) -> float | None:
        if type(value) is not float or not -float("inf") < value < float("inf"):
            return None
        if nonnegative and value < 0:
            return None
        return value

    timestamps = tuple(
        exact_finite_float(event.get("monotonic_seconds"))
        for event in events
    )
    if any(value is None for value in timestamps) or tuple(sorted(timestamps)) != timestamps:
        raise LabFailure("empty-damage fixture event timestamps are invalid")
    ready_parent = _exact_int(events[0].get("parent_frames"))
    ready_child = _exact_int(events[0].get("child_frames"))
    pressure_parent = _exact_int(events[1].get("parent_frames"), positive=True)
    pressure_child = _exact_int(events[1].get("child_frames"), positive=True)
    exit_parent = _exact_int(events[3].get("parent_frames"), positive=True)
    exit_child = _exact_int(events[3].get("child_frames"), positive=True)
    if ready_parent != 0 or ready_child != 0:
        raise LabFailure("empty-damage fixture recycled callbacks before pressure start")
    if (
        pressure_parent is None
        or pressure_child is None
        or pressure_parent < 60
        or pressure_child < 60
    ):
        raise LabFailure("empty-damage fixture pressure counts are invalid")
    if (
        exit_parent is None
        or exit_child is None
        or exit_parent < pressure_parent
        or exit_child < pressure_child
    ):
        raise LabFailure("empty-damage fixture exit counts regressed")
    if (
        exact_finite_float(events[2].get("x")) is None
        or exact_finite_float(events[2].get("y")) is None
    ):
        raise LabFailure("empty-damage fixture click coordinates are invalid")
    return dict(zip(event_names, events, strict=True))


def empty_damage_fixture_checks(evidence: dict[str, Any]) -> dict[str, bool]:
    """Classify the generic second-toplevel live regression evidence."""
    windows = evidence.get("windows") if isinstance(evidence, dict) else None
    pressure = evidence.get("pressure") if isinstance(evidence, dict) else None
    input_path = evidence.get("input_path") if isinstance(evidence, dict) else None
    teardown = evidence.get("teardown") if isinstance(evidence, dict) else None
    windows = windows if isinstance(windows, dict) else {}
    pressure = pressure if isinstance(pressure, dict) else {}
    input_path = input_path if isinstance(input_path, dict) else {}
    teardown = teardown if isinstance(teardown, dict) else {}
    parent_frames = _exact_int(pressure.get("parent_frames_at_marker"), positive=True)
    child_frames = _exact_int(pressure.get("child_frames_at_marker"), positive=True)
    validated_events: dict[str, dict[str, Any]] = {}
    events = evidence.get("events")
    if type(events) is list:
        try:
            validated_events = validate_empty_damage_fixture_events(events)
        except LabFailure:
            pass
    pressure_event = validated_events.get("pressure-ready", {})
    click_event = validated_events.get("child-click", {})
    click_position = evidence.get("click_position")
    click_position_valid = bool(
        type(click_position) is list
        and len(click_position) == 2
        and all(_exact_int(value) is not None and value >= 0 for value in click_position)
    )
    event_stream_exact = bool(
        validated_events
        and parent_frames == _exact_int(pressure_event.get("parent_frames"), positive=True)
        and child_frames == _exact_int(pressure_event.get("child_frames"), positive=True)
        and click_position_valid
        and abs(click_event["x"] - click_position[0]) <= 1
        and abs(click_event["y"] - click_position[1]) <= 1
    )
    click_elapsed = evidence.get("click_observed_after_seconds")
    click_elapsed_valid = bool(
        type(click_elapsed) is float
        and 0 <= click_elapsed < float("inf")
        and click_elapsed <= EMPTY_DAMAGE_INPUT_DEADLINE_SECONDS
    )
    return {
        "secondary_toplevels_discovered": bool(
            windows.get("client_ids_distinct") is True
            and windows.get("server_ids_distinct") is True
        ),
        "secondary_toplevels_visible": windows.get("visible_content") is True,
        "empty_damage_pressure_active": bool(
            pressure.get("marker") is True
            and pressure.get("parent_mapped_empty_commit") is True
            and pressure.get("child_mapped_empty_commit") is True
            and parent_frames is not None
            and child_frames is not None
            and parent_frames >= 60
            and child_frames >= 60
        ),
        "secondary_client_pointer_path": bool(
            input_path.get("client_press_release") is True
        ),
        "secondary_server_pointer_path": bool(
            input_path.get("server_child_focus") is True
            and input_path.get("server_coordinates") is True
            and input_path.get("server_press_release") is True
        ),
        "secondary_surface_pointer_path": bool(
            input_path.get("fixture_child_release") is True
            and input_path.get("fixture_coordinates") is True
        ),
        "secondary_pointer_response_bounded": bool(
            evidence.get("clicked_within_deadline") is True
            and "click_failure" in evidence
            and evidence["click_failure"] is None
            and click_elapsed_valid
        ),
        "secondary_toplevel_teardown": all(
            teardown.get(name) is True
            for name in (
                "client_destroy_logged",
                "client_windows_absent",
                "complete",
                "server_destroy_logged",
                "server_inventory_available",
                "server_windows_absent",
            )
        ),
        "secondary_fixture_event_stream_exact": event_stream_exact,
        "secondary_fixture_clean_exit": _exact_int(evidence.get("fixture_exit_status")) == 0,
    }


def exercise_empty_damage_fixture(
    server: str,
    client: str,
    directory: Path,
) -> dict[str, Any]:
    """Exercise a child toplevel while both fixture surfaces recycle empty commits."""
    if find_window(client, (EMPTY_DAMAGE_PARENT_TITLE,)) is not None:
        raise LabFailure("stale empty-damage parent window is visible")
    if find_window(client, (EMPTY_DAMAGE_CHILD_TITLE,)) is not None:
        raise LabFailure("stale empty-damage child window is visible")
    server_log_start = container_artifact_size(server, "server.stderr")
    marker_paths = " ".join(
        shlex.quote(value)
        for value in (
            EMPTY_DAMAGE_READY_MARKER,
            EMPTY_DAMAGE_START_MARKER,
            EMPTY_DAMAGE_PRESSURE_MARKER,
            EMPTY_DAMAGE_CLICK_MARKER,
        )
    )
    launcher = (
        f"umask 077; rm -f {marker_paths}; "
        "/usr/local/bin/xpra-empty-damage-fixture "
        ">/artifacts/empty-damage.stdout "
        "2>/artifacts/empty-damage.stderr & "
        "child=$!; printf '%s\\n' \"$child\" >/artifacts/empty-damage.pid; "
        "wait \"$child\"; status=$?; "
        "printf '%s\\n' \"$status\" >/artifacts/empty-damage.exit; "
        "exit \"$status\""
    )
    podman_exec(server, ["bash", "-lc", launcher], detach=True)
    pid_path = wait_for_container_artifact(
        server,
        directory,
        "empty-damage.pid",
        "empty-damage fixture PID publication",
    )
    pid_text = pid_path.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[1-9][0-9]*", pid_text):
        raise LabFailure("empty-damage fixture published an invalid PID")
    fixture_pid = int(pid_text)

    def fixture_ready() -> bool:
        if not container_process_exists(server, fixture_pid):
            raise LabFailure("empty-damage fixture exited before readiness")
        return (
            podman_exec(
                server,
                ["test", "-f", EMPTY_DAMAGE_READY_MARKER],
                check=False,
                announce=False,
            ).returncode
            == 0
        )

    wait_for("mapped empty-damage fixture toplevels", fixture_ready)
    parent_window: tuple[str, str] | None = None
    child_window: tuple[str, str] | None = None

    def client_windows_ready() -> bool:
        nonlocal parent_window, child_window
        parent_window = find_window(client, (EMPTY_DAMAGE_PARENT_TITLE,))
        child_window = find_window(client, (EMPTY_DAMAGE_CHILD_TITLE,))
        return bool(
            parent_window is not None
            and child_window is not None
            and parent_window[0] != child_window[0]
        )

    wait_for("forwarded empty-damage parent and child windows", client_windows_ready)
    assert parent_window is not None and child_window is not None
    parent_geometry = window_geometry(client, parent_window[0])
    child_geometry = window_geometry(client, child_window[0])
    capture_xwd(
        client,
        directory,
        "empty-damage-parent.xwd",
        window_id=parent_window[0],
        announce=False,
    )
    parent_image = convert_xwd(directory, "empty-damage-parent")
    capture_xwd(
        client,
        directory,
        "empty-damage-child.xwd",
        window_id=child_window[0],
        announce=False,
    )
    child_image = convert_xwd(directory, "empty-damage-child")
    server_info_before = directory / "server-info-empty-damage-before.txt"
    write_command_output(
        server,
        ["xpra", "info", *command_cli_options("server", "info")],
        server_info_before,
    )
    parent_wid = server_xpra_window_id(
        server_info_before,
        (EMPTY_DAMAGE_PARENT_TITLE,),
    )
    child_wid = server_xpra_window_id(
        server_info_before,
        (EMPTY_DAMAGE_CHILD_TITLE,),
    )
    if parent_wid == child_wid:
        raise LabFailure("empty-damage fixture toplevels share one server window ID")

    podman_exec(
        server,
        [
            "sh",
            "-c",
            'umask 077; : > "$1"',
            "empty-damage-pressure-start",
            EMPTY_DAMAGE_START_MARKER,
        ],
    )

    def pressure_ready() -> bool:
        if not container_process_exists(server, fixture_pid):
            raise LabFailure("empty-damage fixture exited before pressure readiness")
        return (
            podman_exec(
                server,
                ["test", "-f", EMPTY_DAMAGE_PRESSURE_MARKER],
                check=False,
                announce=False,
            ).returncode
            == 0
        )

    wait_for("sustained empty-damage frame callbacks", pressure_ready, timeout=5)
    empty_commit_patterns = {
        "parent": mapped_empty_wayland_commit_pattern(parent_wid),
        "child": mapped_empty_wayland_commit_pattern(child_wid),
    }
    mapped_empty_commits = {
        name: container_artifact_suffix_matches(
            server,
            "server.stderr",
            server_log_start,
            (pattern,),
        )
        for name, pattern in empty_commit_patterns.items()
    }
    if not all(mapped_empty_commits.values()):
        raise LabFailure("empty-damage fixture did not reach mapped empty commits")

    click_x = child_geometry["width"] // 2
    click_y = child_geometry["height"] // 2
    client_click_offset = container_artifact_size(client, "client.stdout")
    server_click_offset = container_artifact_size(server, "server.stderr")
    click_started = time.monotonic()
    click_deadline = click_started + EMPTY_DAMAGE_INPUT_DEADLINE_SECONDS
    click_observed = click_started
    clicked = False
    click_failure: str | None = None
    try:
        remaining = click_deadline - time.monotonic()
        if remaining <= 0:
            raise LabFailure("empty-damage input deadline expired before injection")
        podman_exec(
            client,
            [
                "env",
                f"DISPLAY={CLIENT_DISPLAY}",
                "xdotool",
                "windowactivate",
                "--sync",
                child_window[0],
                "mousemove",
                "--sync",
                "--window",
                child_window[0],
                str(click_x),
                str(click_y),
                "click",
                "1",
            ],
            timeout=remaining,
        )

        def child_pointer_release_observed() -> bool:
            probe_remaining = click_deadline - time.monotonic()
            if probe_remaining <= 0:
                return False
            return (
                podman_exec(
                    server,
                    ["test", "-f", EMPTY_DAMAGE_CLICK_MARKER],
                    check=False,
                    announce=False,
                    timeout=probe_remaining,
                ).returncode
                == 0
            )

        remaining = click_deadline - time.monotonic()
        if remaining <= 0:
            raise LabFailure("empty-damage input deadline expired after injection")
        wait_for(
            "empty-damage child pointer release",
            child_pointer_release_observed,
            timeout=remaining,
        )
        click_observed = time.monotonic()
        clicked = click_observed <= click_deadline
        if not clicked:
            click_failure = "empty-damage pointer release exceeded the input deadline"
    except subprocess.TimeoutExpired:
        click_observed = time.monotonic()
        click_failure = (
            "empty-damage input command exceeded the "
            f"{EMPTY_DAMAGE_INPUT_DEADLINE_SECONDS:g}s deadline"
        )
    except LabFailure as error:
        click_observed = time.monotonic()
        click_failure = str(error)
    click_observed_after = round(click_observed - click_started, 6)
    if not clicked:
        podman_exec(
            server,
            ["kill", "-TERM", str(fixture_pid)],
            check=False,
            announce=False,
        )
    fixture_exit_status = wait_for_process_exit(
        server,
        fixture_pid,
        directory,
        "empty-damage",
        timeout=15,
    )

    def client_windows_absent() -> bool:
        return (
            find_window(client, (EMPTY_DAMAGE_PARENT_TITLE,)) is None
            and find_window(client, (EMPTY_DAMAGE_CHILD_TITLE,)) is None
        )

    wait_for("empty-damage fixture window removal", client_windows_absent, timeout=15)
    server_info_after = directory / "server-info-empty-damage-after.txt"
    server_info_after_result = write_command_output(
        server,
        ["xpra", "info", *command_cli_options("server", "info")],
        server_info_after,
        check=False,
    )
    server_inventory_available = server_info_after_result.returncode == 0
    after_inventory = (
        server_xpra_window_inventory(server_info_after)
        if server_inventory_available
        else {}
    )
    input_path = {
        "client_press_release": container_artifact_suffix_matches(
            client,
            "client.stdout",
            client_click_offset,
            (
                rf"_button_action\(1,[^\n]+, True\) wid=0x{child_wid:x}",
                rf"_button_action\(1,[^\n]+, False\) wid=0x{child_wid:x}",
            ),
        ),
        "server_child_focus": container_artifact_suffix_matches(
            server,
            "server.stderr",
            server_click_offset,
            (re.escape(f"set_pointer_focus({child_wid},"),),
        ),
        "server_coordinates": container_artifact_suffix_matches(
            server,
            "server.stderr",
            server_click_offset,
            (re.escape(f"move_pointer({click_x}, {click_y},"),),
        ),
        "server_press_release": container_artifact_suffix_matches(
            server,
            "server.stderr",
            server_click_offset,
            (re.escape("click(1, True"), re.escape("click(1, False")),
        ),
    }
    teardown = {
        "client_windows_absent": client_windows_absent(),
        "server_inventory_available": server_inventory_available,
        "server_windows_absent": bool(
            server_inventory_available
            and parent_wid not in after_inventory
            and child_wid not in after_inventory
        ),
        "client_destroy_logged": container_artifact_suffix_matches(
            client,
            "client.stdout",
            client_click_offset,
            (
                re.escape(f"destroy_window({parent_wid}#x,"),
                re.escape(f"destroy_window({child_wid}#x,"),
            ),
        ),
        "server_destroy_logged": container_artifact_suffix_matches(
            server,
            "server.stderr",
            server_click_offset,
            (
                re.escape(f"_emit(destroy, ({parent_wid},))"),
                re.escape(f"_emit(destroy, ({child_wid},))"),
            ),
        ),
    }
    teardown["complete"] = all(teardown.values())
    pull_container_artifacts(
        server,
        directory,
        ("empty-damage.stdout", "empty-damage.stderr"),
    )
    event_list = load_empty_damage_fixture_events(directory / "empty-damage.stdout")
    validated_events: dict[str, dict[str, Any]] = {}
    try:
        validated_events = validate_empty_damage_fixture_events(event_list)
    except LabFailure:
        # Preserve the bounded raw observations in the failure report. The
        # classifier below requires an exact complete stream, so partial or
        # malformed semantics cannot become acceptance evidence.
        pass
    pressure_event = validated_events.get("pressure-ready", {})
    click_event = validated_events.get("child-click", {})
    click_event_x = click_event.get("x")
    click_event_y = click_event.get("y")
    input_path.update(
        {
            "fixture_child_release": bool(click_event),
            "fixture_coordinates": bool(
                type(click_event_x) is float
                and type(click_event_y) is float
                and abs(click_event_x - click_x) <= 1
                and abs(click_event_y - click_y) <= 1
            ),
        }
    )
    evidence = {
        "attempted": True,
        "artifacts": {
            "child_screenshot": "empty-damage-child.rgb.png",
            "events": "empty-damage.stdout",
            "parent_screenshot": "empty-damage-parent.rgb.png",
            "server_info_after": server_info_after.name,
            "server_info_after_returncode": server_info_after_result.returncode,
            "server_info_before": server_info_before.name,
            "stderr": "empty-damage.stderr",
        },
        "clicked_within_deadline": clicked,
        "click_failure": click_failure,
        "click_observed_after_seconds": click_observed_after,
        "click_position": [click_x, click_y],
        "events": event_list,
        "fixture_exit_status": fixture_exit_status,
        "input_path": input_path,
        "pid": fixture_pid,
        "pressure": {
            "marker": bool(pressure_event),
            "parent_frames_at_marker": pressure_event.get("parent_frames", 0),
            "child_frames_at_marker": pressure_event.get("child_frames", 0),
            "parent_mapped_empty_commit": mapped_empty_commits["parent"],
            "child_mapped_empty_commit": mapped_empty_commits["child"],
        },
        "teardown": teardown,
        "windows": {
            "child": {
                "client_geometry": child_geometry,
                "client_id": child_window[0],
                "client_title": child_window[1],
                "server_id": child_wid,
            },
            "client_ids_distinct": parent_window[0] != child_window[0],
            "parent": {
                "client_geometry": parent_geometry,
                "client_id": parent_window[0],
                "client_title": parent_window[1],
                "server_id": parent_wid,
            },
            "server_ids_distinct": parent_wid != child_wid,
            "visible_content": bool(
                parent_image["xwd"]["unique_rgb_colors"] > 1
                and child_image["xwd"]["unique_rgb_colors"] > 1
            ),
        },
    }
    evidence["checks"] = empty_damage_fixture_checks(evidence)
    return evidence


def interaction_alpha_content_checks(
    interaction: dict[str, Any],
) -> dict[str, bool]:
    """Prove source alpha and visible composited GTK frames before and after input."""
    source = interaction.get("source_alpha")
    checks = {
        "interaction_source_screenshots_present": bool(
            isinstance(source, dict)
            and _exact_int(source.get("count"), positive=True) is not None
        ),
        "interaction_source_has_transparent_pixels": bool(
            isinstance(source, dict) and source.get("all_have_transparent_pixels")
        ),
        "interaction_source_has_opaque_pixels": bool(
            isinstance(source, dict) and source.get("all_have_opaque_pixels")
        ),
    }
    for phase in ("before", "after"):
        capture = interaction.get(phase)
        xwd = capture.get("xwd") if isinstance(capture, dict) else None
        checks[f"interaction_{phase}_visible_content"] = bool(
            isinstance(xwd, dict)
            and _exact_int(xwd.get("unique_rgb_colors"), positive=True) is not None
            and int(xwd["unique_rgb_colors"]) > 10
        )
    return checks


def saved_source_alpha_evidence(
    directory: Path,
    updates: dict[str, Any] | None,
) -> dict[str, Any]:
    """Measure alpha in collected screenshots scoped to one exact source window."""
    if not isinstance(updates, dict):
        raise LabFailure("interaction source updates are unavailable")
    window_id = _exact_int(updates.get("window_id"), positive=True)
    screenshots = updates.get("screenshots")
    if window_id is None or not isinstance(screenshots, list) or not screenshots:
        raise LabFailure("interaction source screenshots are unavailable")
    metrics: list[dict[str, Any]] = []
    for relative in screenshots:
        if not isinstance(relative, str):
            raise LabFailure("interaction source screenshot path is invalid")
        path = PurePosixPath(relative)
        if (
            path.is_absolute()
            or path.as_posix() != relative
            or len(path.parts) != 4
            or path.parts[0] != "screen-updates"
            or path.parts[1] != str(window_id)
            or re.fullmatch(r"(?:0|[1-9][0-9]*)", path.parts[2]) is None
            or path.parts[3] != "screenshot.png"
        ):
            raise LabFailure(f"interaction source screenshot path is unsafe: {relative}")
        local = directory / relative
        try:
            with Image.open(local) as image:
                metrics.append(analyze_image(image.convert("RGBA")))
        except OSError as error:
            raise LabFailure(
                f"interaction source screenshot is invalid: {relative}"
            ) from error
    return {
        "all_have_opaque_pixels": all(
            metric["alpha_maximum"] == 255 for metric in metrics
        ),
        "all_have_transparent_pixels": all(
            metric["alpha_minimum"] < 255 for metric in metrics
        ),
        "count": len(metrics),
    }


def capture_black_sway_background(
    container: str, directory: Path, wayland_display: str, sway_base: list[str],
) -> dict[str, Any]:
    background: dict[str, Any] = {}

    def ready() -> bool:
        nonlocal background
        background = capture_grim(container, directory, "root-before", wayland_display)
        return (background["image"]["quantized_rgb_colors"] == 1
                and background["image"]["dominant_rgb"] == [0, 0, 0])

    # Headless Sway's new virtual device also creates a software cursor. Hide
    # it only for this pre-Xpra capture: Sway hiding also clears pointer focus.
    podman_exec(container, [*sway_base, "seat", "seat0", "hide_cursor", "100"])
    try:
        podman_exec(container, [*sway_base, "seat", "seat0", "cursor", "set", "100", "100"])
        wait_for("controlled black Sway background", ready, timeout=5)
    finally:
        podman_exec(container, [*sway_base, "seat", "seat0", "hide_cursor", "0"])
    return background


def start_sway_desktop(
    container: str,
    directory: Path,
    render_node: Path,
) -> dict[str, Any]:
    sway_script = (
        "umask 022; printf '%s\\n' \"$$\" > /artifacts/sway.pid; "
        "exec env XDG_RUNTIME_DIR=/tmp/client-runtime "
        "WLR_BACKENDS=headless WLR_RENDERER=gles2 "
        f"WLR_RENDER_DRM_DEVICE={shlex.quote(str(render_node))} "
        "WLR_LIBINPUT_NO_DEVICES=1 WLR_HEADLESS_OUTPUTS=1 "
        "sway -d -c /dev/null "
        ">/artifacts/sway.stdout 2>/artifacts/sway.stderr"
    )
    podman_exec(container, ["bash", "-lc", sway_script], detach=True)
    sway_socket = ""

    def sway_ready() -> bool:
        nonlocal sway_socket
        result = podman_exec(
            container,
            [
                "bash",
                "-lc",
                (
                    "find /tmp/client-runtime -maxdepth 1 -type s "
                    "-name 'sway-ipc.*.sock' -print -quit"
                ),
            ],
            check=False,
            announce=False,
        )
        sway_socket = result.stdout.strip()
        if not sway_socket:
            return False
        return (
            podman_exec(
                container,
                [
                    "env",
                    "XDG_RUNTIME_DIR=/tmp/client-runtime",
                    "swaymsg",
                    "-s",
                    sway_socket,
                    "-t",
                    "get_outputs",
                ],
                check=False,
                announce=False,
            ).returncode
            == 0
        )

    wait_for("headless Sway compositor", sway_ready)
    sway_base = [
        "env",
        "XDG_RUNTIME_DIR=/tmp/client-runtime",
        "swaymsg",
        "-s",
        sway_socket,
    ]
    podman_exec(
        container,
        [*sway_base, "output", "HEADLESS-1", "mode", "1600x1200"],
    )
    podman_exec(
        container,
        [*sway_base, "output", "HEADLESS-1", "bg", "#000000", "solid_color"],
    )
    # Headless Sway has no pointer capability. Plug in one persistent virtual
    # device before Xwayland/client startup; XTEST alone does not establish a
    # Wayland pointer, so cursor axis commands would otherwise go nowhere.
    podman_exec(container, [
        *sway_base, "exec",
        "exec /usr/local/bin/xpra-virtual-pointer-device "
        ">/artifacts/sway-pointer.stdout 2>/artifacts/sway-pointer.stderr",
    ])
    wait_for("Sway pointer capability", lambda: container_artifact_contains(
        container, "sway-pointer.stdout", "pointer-capability-ready",
    ))
    podman_exec(
        container,
        [
            *sway_base,
            "exec",
            (
                "sh -c 'env | sort > /artifacts/sway-child.env; "
                "xdpyinfo > /artifacts/xwayland-xdpyinfo.txt 2>&1'"
            ),
        ],
    )

    def xwayland_ready() -> bool:
        return bool(
            container_artifact_contains(
                container,
                "sway-child.env",
                f"DISPLAY={CLIENT_DISPLAY}",
            )
            and container_artifact_contains(
                container,
                "xwayland-xdpyinfo.txt",
                "name of display:",
            )
        )

    wait_for("Sway Xwayland display", xwayland_ready)
    pull_container_artifacts(
        container,
        directory,
        ("sway-child.env", "xwayland-xdpyinfo.txt"),
    )
    child_environment = {}
    for line in (
        (directory / "sway-child.env")
        .read_text(encoding="utf-8", errors="replace")
        .splitlines()
    ):
        key, separator, value = line.partition("=")
        if separator:
            child_environment[key] = value
    wayland_display = child_environment.get("WAYLAND_DISPLAY", "")
    if not wayland_display:
        raise LabFailure("Sway did not publish WAYLAND_DISPLAY")

    renderer = ""

    def hardware_renderer_ready() -> bool:
        nonlocal renderer
        result = podman_exec(
            container,
            ["grep", "--fixed-strings", "GL renderer:", "/artifacts/sway.stderr"],
            check=False,
            announce=False,
        )
        if result.returncode:
            return False
        match = re.search(r"GL renderer: ([^\n]+)", result.stdout)
        renderer = match.group(1).strip() if match else ""
        return bool(
            container_artifact_contains(
                container,
                "sway.stderr",
                str(render_node),
            )
            and renderer
            and not any(
                name in renderer.lower()
                for name in ("llvmpipe", "softpipe", "swrast", "software rasterizer")
            )
        )

    wait_for("Sway AMD hardware renderer", hardware_renderer_ready)
    probe = compositor_probe(container) or {}
    evidence: dict[str, Any] = {
        "backend": "sway-xwayland",
        "display": CLIENT_DISPLAY,
        "hardware_renderer": True,
        "render_node": str(render_node),
        "renderer": renderer,
        "rgba_visual": bool(probe.get("rgba_visual")),
        "sway_socket": sway_socket,
        "wayland_display": wayland_display,
    }
    SWAY_DISPLAYS[container] = wayland_display
    evidence["background_capture"] = capture_black_sway_background(
        container, directory, wayland_display, sway_base,
    )
    evidence["background_expected_rgb"] = [0, 0, 0]
    (directory / "compositor.json").write_text(
        json.dumps(evidence, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return evidence


def start_client_desktop(
    container: str,
    directory: Path,
    *,
    hardware: bool,
    render_node: Path,
    screen: str = CLIENT_SCREEN,
) -> dict[str, Any]:
    if hardware:
        return start_sway_desktop(container, directory, render_node)
    xvfb_script = (
        "umask 022; printf '%s\\n' \"$$\" > /artifacts/xvfb.pid; "
        f"exec Xvfb {CLIENT_DISPLAY} -screen 0 {screen}x24 "
        "+extension Composite -nolisten tcp -noreset "
        ">/artifacts/xvfb.stdout 2>/artifacts/xvfb.stderr"
    )
    podman_exec(container, ["bash", "-lc", xvfb_script], detach=True)
    wait_for(
        "client X11 display",
        lambda: (
            podman_exec(
                container,
                ["xdpyinfo", "-display", CLIENT_DISPLAY],
                check=False,
                announce=False,
            ).returncode
            == 0
        ),
    )
    openbox_script = (
        "umask 022; printf '%s\\n' \"$$\" > /artifacts/openbox.pid; "
        f"exec env DISPLAY={CLIENT_DISPLAY} openbox --sm-disable "
        ">/artifacts/openbox.stdout 2>/artifacts/openbox.stderr"
    )
    podman_exec(container, ["bash", "-lc", openbox_script], detach=True)
    picom_script = (
        "umask 022; printf '%s\\n' \"$$\" > /artifacts/picom.pid; "
        f"exec env DISPLAY={CLIENT_DISPLAY} picom --backend xrender "
        "--config /dev/null --log-level debug "
        ">/artifacts/picom.stdout 2>/artifacts/picom.stderr"
    )
    podman_exec(container, ["bash", "-lc", picom_script], detach=True)
    probe: dict[str, Any] | None = None

    def composited() -> bool:
        nonlocal probe
        probe = compositor_probe(container)
        return bool(probe and probe.get("composited") and probe.get("rgba_visual"))

    wait_for("composited X11 display with an RGBA visual", composited)
    assert probe is not None
    podman_exec(
        container,
        [
            "env",
            f"DISPLAY={CLIENT_DISPLAY}",
            "xsetroot",
            "-solid",
            "#000000",
        ],
    )
    (directory / "compositor.json").write_text(
        json.dumps(probe, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    capture_xwd(container, directory, "root-before.xwd")
    probe["background_capture"] = convert_xwd(directory, "root-before")
    background = probe["background_capture"]
    if background["xwd"]["unique_rgb_colors"] != 1 or background["image"][
        "dominant_rgb"
    ] != [0, 0, 0]:
        raise LabFailure("the controlled black client background was not established")
    probe["background_expected_rgb"] = [0, 0, 0]
    return probe


def classify_h264_picture_fallback(
    *,
    policy: str,
    render_node: Path,
    log_evidence: dict[str, Any],
    updates: dict[str, Any],
    codec_hardware: dict[str, Any],
) -> tuple[
    dict[str, bool],
    dict[str, bool],
    dict[str, bool],
    dict[str, bool],
    dict[str, bool],
]:
    """Classify the maintainer-suggested picture-fallback diagnostic profile."""
    client_desktop = codec_hardware.get("client_desktop", {})
    renderer = log_evidence["opengl_renderer"]
    software_renderer = any(
        name in renderer.lower()
        for name in ("llvmpipe", "softpipe", "swrast", "software rasterizer")
    )
    actual_encodings = set(updates["encodings"])
    positive_payloads = updates["count"] > 0 and all(
        update["payload_bytes"] > 0 for update in updates["updates"]
    )
    startup_checks = {
        "fallback_policy_selected": policy in {"fallback-auto", "fallback-h264"},
        "per_window_h264_capabilities_applied": bool(
            log_evidence["h264_per_window_negotiation_applied"]
        ),
        "no_pre_negotiation_h264_error": not log_evidence[
            "h264_pre_negotiation_errors"
        ],
        "no_server_initial_data_error": not log_evidence["server_initial_data_errors"],
        "no_server_logging_error": log_evidence["server_logging_errors"] == 0,
    }
    encoding_checks = {
        "only_picture_packets": bool(actual_encodings)
        and actual_encodings <= {"rgb24", "rgb32"},
        "h264_not_reached": "h264" not in actual_encodings,
        "positive_saved_payload": positive_payloads,
        "rgb_encoder_ran": log_evidence["rgb_encodes"] > 0,
        "no_h264_pipeline_error": not log_evidence["h264_pipeline_errors"],
    }
    transport_checks = {
        "client_received_picture_packets": log_evidence["client_draw_regions"] > 0,
        "client_received_no_h264_packet": log_evidence["h264_draw_regions"] == 0,
    }
    paint_checks = {
        "opengl_painted_rgb": log_evidence["opengl_rgb_paints"] > 0,
        "paint_acknowledged": log_evidence["client_successful_paints"] > 0,
        "no_paint_error": not log_evidence["paint_errors"],
    }
    presentation_checks = {
        "opengl_presented": log_evidence["opengl_presentations"] > 0,
        "hardware_opengl_renderer": bool(renderer) and not software_renderer,
        "hardware_desktop_renderer": bool(client_desktop.get("hardware_renderer")),
        **client_gpu_checks(log_evidence, render_node),
    }
    return (
        startup_checks,
        encoding_checks,
        transport_checks,
        paint_checks,
        presentation_checks,
    )


def churn_session_bus_address(server: str) -> str:
    """The session bus Xpra launched for itself (its own session file)."""
    sessions = [value.split("=", 1)[1] for value in static_cli_options("server", "base")
                if value.startswith("--sessions-dir=")]
    if len(sessions) != 1:
        raise LabFailure("the live server must have exactly one sessions directory")
    display = command_cli_options("server", "info")[0]
    content = podman_exec(server, ["cat", f"{sessions[0]}/{display}/dbus.env"], announce=False).stdout
    addresses = [line.split("=", 1)[1] for line in content.splitlines()
                 if line.startswith("DBUS_SESSION_BUS_ADDRESS=")]
    if len(addresses) != 1 or not re.fullmatch(r"unix:[a-z]+=[^\s'\";]+", addresses[0]):
        raise LabFailure("Xpra did not publish one valid session bus address")
    return addresses[0]


def churn_progress(path: Path, mode: str) -> list[dict[str, Any]]:
    records = []
    for line in path.read_text(encoding="utf-8", errors="strict").splitlines()[:4096]:
        record = json.loads(line)
        if not isinstance(record, dict) or record.get("mode") != mode:
            raise LabFailure(f"invalid {mode} churn progress record")
        records.append(record)
    return records


class OwnedProcesses:
    """Processes beside the main peers, each one stopped by its exact identity, also after a failure."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.running: list[tuple[str, str, int, dict]] = []

    def start(self, container: str, role: str, command: list[str]) -> tuple[int, dict]:
        pid = launch_ssh_fixture(container, self.directory, role, command)
        snapshot = capture_peer_descendants(container, self.directory, role, pid)
        self.running.append((container, role, pid, snapshot))
        return pid, snapshot

    def finish(self, container: str, role: str, pid: int, snapshot: dict, *, stop: bool,
               reap_direct: bool = True) -> dict[str, Any]:
        if stop and container_process_running(container, pid):
            stop_ssh_fixture(container, snapshot, "TERM")
        status = wait_for_process_exit(container, pid, self.directory, role, timeout=20)
        # Xpra clients must reap their own children (ie: ssh); GTK fixtures and
        # the desktop only need every descendant gone: image-loader sandboxes
        # they spawn exit as orphans of the non-reaping container init.
        reaping = wait_for_peer_reaping(container, self.directory, role, snapshot, reap_direct=reap_direct)
        # its writer has exited, so its output is now immutable:
        pull_container_artifacts(container, self.directory, (f"{role}.stdout", f"{role}.stderr"))
        self.running[:] = [value for value in self.running if value[1] != role]
        return {"exit_status": status, "processes": reaping}

    def stop(self) -> list[dict[str, str]]:
        """Never leave a writer behind for the artifact transfer, whatever failed."""
        errors = []
        for container, role, pid, snapshot in reversed(list(self.running)):
            try:
                if container_process_running(container, pid):
                    stop_ssh_fixture(container, snapshot, "TERM")
                wait_for_process_exit(container, pid, self.directory, role, timeout=20)
            except BaseException as error:  # noqa: BLE001 - keep the original failure
                errors.append({"role": role, "error": str(error)})
        return errors


def second_display_command() -> list[str]:
    return ["Xvfb", SECOND_DISPLAY, "-screen", "0", f"{CLIENT_SCREEN}x24", "+extension", "Composite", "-nolisten", "tcp", "-noreset"]


def wait_for_second_display(client: str) -> None:
    wait_for("second X11 display", lambda: podman_exec(
        client, ["xdpyinfo", "-display", SECOND_DISPLAY], check=False, announce=False,
    ).returncode == 0)


def exercise_detach_churn(
    server: str,
    client: str,
    directory: Path,
    ssh_transport: dict,
    server_identity: dict,
    client_options: list[str],
) -> dict[str, Any]:
    """Repeated attach/detach through the owned mux while the session churns.

    The session keeps creating and destroying translucent windows and sending
    notifications; the cycle clients use a real window manager without a
    compositor and the pointer keeps moving while `xpra detach` runs. The
    detach command and the attached client keep separate statuses and output.
    Every process started here is stopped by its exact identity, also on failure.
    """
    processes = OwnedProcesses(directory)
    start, finish = processes.start, processes.finish
    evidence: dict[str, Any] = {"schema": 1, "cycles": []}

    try:
        xvfb_pid, xvfb = start(client, "client.churn-xvfb", second_display_command())
        wait_for_second_display(client)
        openbox_pid, openbox = start(client, "client.churn-openbox",
                                     ["env", f"DISPLAY={SECOND_DISPLAY}", "openbox", "--sm-disable"])
        probe = compositor_probe(client, SECOND_DISPLAY)
        if not probe or probe.get("composited") is not False or probe.get("rgba_visual") is not True:
            raise LabFailure(f"the churn display must offer RGBA visuals without a compositor: {probe}")
        evidence["desktop"] = probe
        bus_address = churn_session_bus_address(server)
        fixture_pid, fixture = start(server, "server.churn-fixture", [
            "env", f"DBUS_SESSION_BUS_ADDRESS={bus_address}", "XDG_RUNTIME_DIR=/tmp/server-runtime",
            f"WAYLAND_DISPLAY={command_cli_options('server', 'info')[0]}", "GDK_BACKEND=wayland",
            "PYTHONFAULTHANDLER=1", "python3", CHURN_FIXTURE_HELPER, "server",
        ])
        wait_for_log(server, fixture_pid, directory / "server.churn-fixture.stdout", '"event": "ready"',
                     "detach churn fixture readiness")
        endpoint = ssh_transport["endpoint"]
        for cycle in range(1, DETACH_CHURN_CYCLES + 1):
            role = f"client.churn-{cycle:02d}"
            cycle_pid, cycle_snapshot = start(client, role, [
                "env", f"DISPLAY={SECOND_DISPLAY}", *XPRA_DIAGNOSTICS,
                "xpra", "attach", endpoint, *client_options, *static_cli_options("client", "churn"),
                *ssh_transport["options"],
            ])
            wait_for_log(client, cycle_pid, directory / f"{role}.stdout", "Attached to", f"{role} attach")
            # let window churn and notifications reach the attached client
            time.sleep(1.5)
            pointer_pid, pointer_snapshot = start(client, f"{role}.pointer", [
                "python3", CHURN_FIXTURE_HELPER, "pointer", "--display", SECOND_DISPLAY,
            ])
            wait_for_log(client, pointer_pid, directory / f"{role}.pointer.stdout", '"event": "ready"',
                         f"{role} pointer motion")
            time.sleep(0.5)
            detach = podman_exec(client, [
                "env", *XPRA_DIAGNOSTICS,
                "xpra", "detach", endpoint, *command_cli_options("client", "detach"), *ssh_transport["options"],
            ], check=False)
            for suffix, content in (("stdout", detach.stdout), ("stderr", detach.stderr),
                                    ("exit", f"{detach.returncode}\n")):
                (directory / f"{role}.detach.{suffix}").write_text(content, encoding="utf-8")
            attached = finish(client, role, cycle_pid, cycle_snapshot, stop=False)
            pointer = finish(client, f"{role}.pointer", pointer_pid, pointer_snapshot, stop=True)
            client_log = "\n".join((directory / f"{role}.{suffix}").read_text(encoding="utf-8", errors="replace")
                                   for suffix in ("stdout", "stderr"))
            record = {
                "cycle": cycle,
                "detach_returncode": detach.returncode,
                "client_exit_status": attached["exit_status"],
                "client_processes": attached["processes"],
                "detach_reason_received": "detach request" in client_log,
                "connection_lost": "Connection lost" in client_log,
                "pointer_exit_status": pointer["exit_status"],
                "pointer_processes": pointer["processes"],
                "pointer_moves": max((value.get("moves", 0) for value in
                                      churn_progress(directory / f"{role}.pointer.stdout", "pointer")), default=0),
                "server_survived": bool(require_process_identity(server, server_identity, role="Xpra server")),
            }
            evidence["cycles"].append(record)
            if detach.returncode or attached["exit_status"] or not record["detach_reason_received"]:
                raise LabFailure(
                    f"detach churn cycle {cycle}: detach command {detach.returncode}, attached client "
                    f"{attached['exit_status']}, detach reason received {record['detach_reason_received']}"
                )
        evidence["fixture"] = finish(server, "server.churn-fixture", fixture_pid, fixture, stop=True,
                                     reap_direct=False)
        evidence["fixture"]["progress"] = churn_progress(directory / "server.churn-fixture.stdout", "server")[-1]
        evidence["desktop_processes"] = {
            "client.churn-openbox": finish(client, "client.churn-openbox", openbox_pid, openbox, stop=True,
                                           reap_direct=False),
            "client.churn-xvfb": finish(client, "client.churn-xvfb", xvfb_pid, xvfb, stop=True, reap_direct=False),
        }
        return evidence
    finally:
        if errors := processes.stop():
            evidence["cleanup_errors"] = errors


def detach_churn_checks(evidence: Any) -> dict[str, bool]:
    """Recomputed by the worker and the independent collector."""
    if not isinstance(evidence, dict) or evidence.get("schema") != 1:
        return {"detach_churn_receipts": False}
    cycles = evidence.get("cycles")
    desktop = evidence.get("desktop")
    fixture = evidence.get("fixture")
    progress = fixture.get("progress") if isinstance(fixture, dict) else None
    valid_cycles = bool(isinstance(cycles, list) and len(cycles) == DETACH_CHURN_CYCLES and all(
        isinstance(record, dict) and record.get("cycle") == index for index, record in enumerate(cycles, 1)))
    return {
        "detach_churn_receipts": valid_cycles and "cleanup_errors" not in evidence,
        "detach_churn_non_composited_rgba": isinstance(desktop, dict) and desktop.get("composited") is False
        and desktop.get("rgba_visual") is True,
        "detach_churn_command_status_zero": valid_cycles and all(
            type(record.get("detach_returncode")) is int and record["detach_returncode"] == 0 for record in cycles),
        "detach_churn_client_status_zero": valid_cycles and all(
            type(record.get("client_exit_status")) is int and record["client_exit_status"] == 0 for record in cycles),
        "detach_churn_reason_received": valid_cycles and all(
            record.get("detach_reason_received") is True and record.get("connection_lost") is False
            for record in cycles),
        "detach_churn_pointer_traffic": valid_cycles and all(
            type(record.get("pointer_moves")) is int and record["pointer_moves"] > 0
            and record.get("pointer_exit_status") == 0 for record in cycles),
        "detach_churn_server_survived": valid_cycles and all(record.get("server_survived") is True for record in cycles),
        "detach_churn_session_churned": isinstance(progress, dict) and all(
            type(progress.get(key)) is int and progress[key] > 0 for key in ("created", "destroyed", "notified"))
        and progress.get("notify_errors") == 0 and fixture.get("exit_status") == 0,
    }


def lifecycle_boundary_checks(
    lifecycle_profile: str, lifecycle: dict[str, Any]
) -> dict[str, bool]:
    """Classify only observed process and command outcomes for one lifecycle."""
    server_status = lifecycle.get("server_exit_status")
    server_checks = {"server_exit_zero": type(server_status) is int and server_status == 0}
    if "group_shutdown" in lifecycle:
        evidence = lifecycle["group_shutdown"]
        application = lifecycle.get("application_identity_at_capture")
        server = lifecycle.get("server_identity_at_capture")
        if (lifecycle_profile != "transport-loss" or not isinstance(evidence, dict)
                or not valid_interaction_fixture_identity(application) or not valid_process_identity(server)):
            return {"private_group_lifecycle": False}
        receipt = evidence.get("native_exit")
        return {
            # The fixture's own oracle owns the exact expected status (143, or
            # the abort control's 134); bind the shell-style file to its receipt.
            "server_exit_status_matches_receipt": bool(type(server_status) is int and isinstance(receipt, dict)
                                                       and receipt.get("status") == server_status),
            **shutdown_fixture.evidence_checks(evidence, application=application, server_pid=server["pid"]),
            "server_identity_published": lifecycle.get("server_pid") == server["pid"],
            "transport_disconnect_succeeded": type(lifecycle.get("transport_disconnect_returncode")) is int
            and lifecycle["transport_disconnect_returncode"] == 0,
            "client_exit_connection_lost": type(lifecycle.get("client_exit_status")) is int
            and lifecycle["client_exit_status"] == 1,
            "client_exited_after_transport_loss": lifecycle.get("client_exited_after_transport_loss") is True,
            "lease_channel_exit_after_mux_loss": type(evidence.get("lease_exit_status")) is int
            and evidence["lease_exit_status"] == 255,
        }
    if lifecycle_profile == "application-exit":
        client_exit_status = lifecycle.get("client_exit_status")
        return {
            **server_checks,
            "client_exit_zero": (
                type(client_exit_status) is int and client_exit_status == 0
            ),
            "client_exited_after_server": lifecycle.get("client_exited_after_server")
            is True,
            "server_exited_after_application": lifecycle.get(
                "server_exited_after_application"
            )
            is True,
        }
    after_identity_field = (
        "application_identity_after_detach"
        if lifecycle_profile == "detach"
        else "application_identity_after_transport_loss"
    )
    initial_identity = lifecycle.get("application_identity_at_capture")
    survived_identity = lifecycle.get(after_identity_field)
    before_termination = lifecycle.get("application_identity_before_termination")
    server_after_identity_field = (
        "server_identity_after_detach"
        if lifecycle_profile == "detach"
        else "server_identity_after_transport_loss"
    )
    initial_server_identity = lifecycle.get("server_identity_at_capture")
    survived_server_identity = lifecycle.get(server_after_identity_field)
    server_before_termination = lifecycle.get(
        "server_identity_before_application_termination"
    )
    termination = lifecycle.get("application_termination")
    identity_shape_exact = bool(
        valid_interaction_fixture_identity(initial_identity)
        and valid_interaction_fixture_identity(survived_identity)
        and valid_interaction_fixture_identity(before_termination)
    )
    identity_unchanged = bool(
        identity_shape_exact
        and initial_identity == survived_identity == before_termination
    )
    server_identity_shape_exact = bool(
        valid_process_identity(initial_server_identity)
        and valid_process_identity(survived_server_identity)
        and valid_process_identity(server_before_termination)
    )
    server_identity_unchanged = bool(
        server_identity_shape_exact
        and initial_server_identity
        == survived_server_identity
        == server_before_termination
    )
    server_pid = lifecycle.get("server_pid")
    fixture_distinct_from_server = bool(
        identity_shape_exact
        and server_identity_shape_exact
        and server_pid == initial_server_identity["pid"]
        and initial_identity["pid"] != server_pid
    )
    exact_termination = bool(
        isinstance(termination, dict)
        and set(termination)
        == {
            "identity",
            "pidfd",
            "returncode",
            "server_identity",
            "server_pidfd",
            "signal",
        }
        and termination.get("identity") == before_termination
        and termination.get("pidfd") is True
        and termination.get("server_identity") == server_before_termination
        and termination.get("server_pidfd") is True
        and type(termination.get("returncode")) is int
        and termination["returncode"] == 0
        and termination.get("signal") == "SIGTERM"
    )
    identity_checks = {
        "fixture_identity_published": identity_shape_exact,
        "fixture_identity_unchanged": identity_unchanged,
        "server_identity_published": server_identity_shape_exact,
        "server_identity_unchanged": server_identity_unchanged,
        "fixture_distinct_from_server": fixture_distinct_from_server,
        "server_alive_before_application_termination": (
            lifecycle.get("server_alive_before_application_termination") is True
        ),
        "exact_fixture_termination": exact_termination,
        "application_exited_after_termination": (
            lifecycle.get("application_exited_after_termination") is True
        ),
    }
    if lifecycle_profile == "detach":
        detach_returncode = lifecycle.get("detach_returncode")
        client_exit_status = lifecycle.get("client_exit_status")
        return {
            **server_checks,
            "detach_command_succeeded": (
                type(detach_returncode) is int and detach_returncode == 0
            ),
            "client_exit_zero": (
                type(client_exit_status) is int and client_exit_status == 0
            ),
            "client_exited_after_detach": lifecycle.get("client_exited_after_detach")
            is True,
            "server_survived_detach": lifecycle.get("server_survived_detach") is True,
            "application_survived_detach": (
                lifecycle.get("application_survived_detach") is True
                and identity_unchanged
            ),
            **identity_checks,
            "server_exited_after_application": lifecycle.get(
                "server_exited_after_application"
            )
            is True,
            **(detach_churn_checks(lifecycle["detach_churn"]) if "detach_churn" in lifecycle else {}),
            **(persistent_service_checks(lifecycle["persistent_service"], lifecycle.get("server_pid"),
                                         server_status) if "persistent_service" in lifecycle else {}),
        }
    if lifecycle_profile != "transport-loss":
        raise LabFailure(f"unsupported lifecycle profile: {lifecycle_profile}")
    exit_status = lifecycle.get("client_exit_status")
    disconnect_returncode = lifecycle.get("transport_disconnect_returncode")
    return {
        **server_checks,
        "transport_disconnect_succeeded": (
            type(disconnect_returncode) is int and disconnect_returncode == 0
        ),
        # ExitCode.CONNECTION_LOST in the frozen Xpra source. SIGABRT,
        # SIGSEGV, timeout and unrelated protocol errors are not this outcome.
        "client_exit_connection_lost": type(exit_status) is int and exit_status == 1,
        "client_exited_after_transport_loss": lifecycle.get(
            "client_exited_after_transport_loss"
        )
        is True,
        "server_survived_transport_loss": lifecycle.get(
            "server_survived_transport_loss"
        )
        is True,
        "application_survived_transport_loss": (
            lifecycle.get("application_survived_transport_loss") is True
            and identity_unchanged
        ),
        **identity_checks,
        "server_exited_after_application": lifecycle.get(
            "server_exited_after_application"
        )
        is True,
    }


def zed_graphics_checks(application_gpu: dict[str, Any], render_node: Path | None) -> dict[str, bool]:
    """Zed draws with the driver of the GPU, or with the one which Mesa has for a computer without a GPU."""
    def mapped(library: str) -> bool:
        return any(library in mapping for mapping in application_gpu["gpu_mappings"])

    if render_node is None:
        return {"no_render_node_open": not application_gpu["render_nodes"], "software_vulkan_mapped": mapped("libvulkan_lvp")}
    return {"render_node_open": str(render_node) in application_gpu["render_nodes"], "radv_mapped": mapped("libvulkan_radeon")}


def application_boundary_checks(
    *,
    application: str,
    application_activity: dict[str, Any],
    application_gpu: dict[str, Any],
    log_evidence: dict[str, Any],
    render_node: Path | None,
) -> dict[str, bool]:
    """Return checks observable for the selected tracked application."""
    render_node_open = render_node is not None and str(render_node) in application_gpu["render_nodes"]
    if application in MULTIWINDOW_HARDWARE_APPLICATIONS:
        fixture = hardware_fixture_spec(application)
        checks = {
            "process_alive_at_capture": (
                application_activity.get("process_alive") is True
            ),
            "render_node_open": render_node_open,
            "graphics_frames_changed": bool(
                application_activity.get("graphics_motion", {}).get("changed")
            ),
        }
        if fixture.api == "vulkan":
            checks["radv_mapped"] = any(
                "libvulkan_radeon" in mapping
                for mapping in application_gpu["gpu_mappings"]
            )
            return checks
        opengl = application_activity.get("opengl")
        evidence = opengl if isinstance(opengl, dict) else {}
        renderer = str(evidence.get("renderer", ""))
        vendor = str(evidence.get("vendor", ""))
        renderer_lower = renderer.casefold()
        software = any(
            token in renderer_lower
            for token in ("llvmpipe", "softpipe", "swrast", "software rasterizer")
        )
        checks.update(
            {
                "opengl_context_reported": bool(
                    renderer
                    and evidence.get("api") == "OpenGL"
                    and evidence.get("source") == "glmark2-wayland"
                    and evidence.get("version")
                ),
                "opengl_hardware_renderer": bool(
                    not software
                    and ("amd" in renderer_lower or "radeonsi" in renderer_lower)
                    and "amd" in vendor.casefold()
                ),
                "opengl_driver_mapped": any(
                    "radeonsi_dri" in mapping or "libgallium" in mapping
                    for mapping in application_gpu["gpu_mappings"]
                ),
            }
        )
        return checks
    radv_mapped = any(
        "libvulkan_radeon" in mapping for mapping in application_gpu["gpu_mappings"]
    )
    if application == "vkcube":
        return {
            "process_alive_at_capture": (
                application_activity.get("process_alive") is True
            ),
            "render_node_open": render_node_open,
            "radv_mapped": radv_mapped,
            "graphics_frames_changed": bool(
                application_activity.get("graphics_motion", {}).get("changed")
            ),
        }
    if application != "zed":
        return {
            "process_alive_at_capture": (
                application_activity.get("process_alive") is True
            )
        }
    return {
        **zed_graphics_checks(application_gpu, render_node),
        "wayland_ack_configure": log_evidence["wayland_protocol"]["ack_configure"] > 0,
        "wayland_damage": log_evidence["wayland_protocol"]["damage"] > 0,
        "wayland_commit": log_evidence["wayland_protocol"]["commits"] > 0,
    }


OPAQUE_FOURCC = {"0x34325258", "0x34324258"}


def opaque_native_capture(record: dict[str, Any], *, gpu: bool) -> bool:
    """The server took an opaque picture the way which this computer has for it: from the GPU, or from memory."""
    packed = record.get("pixel_format") in {"RGBX", "BGRX"}
    if not gpu:
        return record.get("kind") == "memory" and packed and record.get("source_fourcc") in OPAQUE_FOURCC
    return (
        record.get("kind") == "normalized-texture" and packed
        or record.get("kind") == "legacy-dmabuf" and record.get("native_fourcc") in OPAQUE_FOURCC
    )


ALPHA_FOURCC = {"0x34325241", "0x34324241"}


def translucent_native_capture(record: dict[str, Any], *, gpu: bool, offset: list[int]) -> bool:
    """The same for an application which draws its own frame: its window, with alpha, without the shadow around it."""
    return (
        record.get("kind") == ("downloaded-dmabuf" if gpu else "memory")
        and record.get("source_fourcc") in ALPHA_FOURCC and record.get("pixel_format") in {"RGBA", "BGRA"}
        and record.get("read_origin") == offset and offset != [0, 0]
        and record.get("read_size") == record.get("logical_size")
    )


def wayland_capture_checks(
    log_evidence: dict[str, Any], updates: dict[str, Any], *, gpu: bool = True, own_frame: bool = False,
) -> dict[str, bool]:
    wid = _exact_int(updates.get("window_id"), positive=True)
    canvases = set()
    for packet in updates.get("updates", ()):
        if not isinstance(packet, dict) or wid is None:
            continue
        options = packet.get("options", {})
        canvas = options.get("window-size") if isinstance(options, dict) else None
        if (
            isinstance(canvas, (list, tuple)) and len(canvas) == 2
            and all(_exact_int(value, positive=True) is not None for value in canvas)
            and isinstance(packet.get("relative_info"), str)
            and packet["relative_info"].startswith(f"screen-updates/{wid}/")
        ):
            canvases.add(tuple(canvas))
    records = log_evidence.get("native_wayland_captures", ())
    primary_capture = any(
        isinstance(record, dict)
        and record.get("window_id") == wid
        and tuple(record.get("logical_size", ())) in canvases
        and (translucent_native_capture(record, gpu=gpu, offset=log_evidence["zed_frame"]["offset"]) if own_frame
             else opaque_native_capture(record, gpu=gpu))
        for record in records
    )
    return {
        "nonempty_commit": log_evidence["nonempty_wayland_commits"] > 0,
        f"primary_native_{'translucent' if own_frame else 'opaque'}_capture": primary_capture,
    }


def classify_boundaries(
    *,
    args: argparse.Namespace,
    application_activity: dict[str, Any],
    application_gpu: dict[str, Any],
    log_evidence: dict[str, Any],
    updates: dict[str, Any],
    direct: dict[str, Any],
    composited: dict[str, Any],
    source_image: dict[str, Any] | None,
    codec_hardware: dict[str, Any],
    interaction: dict[str, Any],
    pixel_evidence: dict[str, Any],
    lifecycle: dict[str, bool],
    interaction_updates: dict[str, Any] | None = None,
    recovery: dict[str, Any] | None = None,
    saved_updates: bool = True,
) -> dict[str, Any]:
    application_checks = application_boundary_checks(
        application=args.application,
        application_activity=application_activity,
        application_gpu=application_gpu,
        log_evidence=log_evidence,
        render_node=args.render_node,
    )
    # see `application_contract`:
    own_frame = args.encoding != "h264"
    wayland_checks = {
        "frame_drawn_by_the_right_side": log_evidence["zed_frame"]["drawn_by"] == ("application" if own_frame else "xpra"),
        **wayland_capture_checks(log_evidence, updates, gpu=args.render_node is not None, own_frame=own_frame),
    } if args.application == "zed" else {
        "nonempty_commit": log_evidence["nonempty_wayland_commits"] > 0,
    }
    positive_payloads = updates["count"] > 0 and all(
        update["payload_bytes"] > 0 for update in updates["updates"]
    )
    if args.application == "programs":
        # each scenario has a transport of its own, only its pictures decide:
        startup_checks: dict[str, bool] | None = None
        encoding_checks = {"positive_saved_payload": positive_payloads} if saved_updates else {
            "server_encoded_updates": log_evidence["rgb_encodes"] + log_evidence["mmap_windows"] > 0,
        }
        transport_checks = {"client_acknowledged_updates": log_evidence["client_successful_paints"] > 0}
        paint_checks = {
            "paint_acknowledged": log_evidence["client_successful_paints"] > 0,
            "no_paint_error": not log_evidence["paint_errors"],
        }
        presentation_checks = {
            "draw_widget_ran": log_evidence["gtk_draw_widgets"] > 0,
            "cairo_draw_ran": log_evidence["gtk_cairo_draws"] > 0,
        }
        encoding_boundary = "window_encoder"
        paint_boundary = "cairo_paint"
        presentation_boundary = "gtk_presentation"
        if gpu_client(args.encoding, args.h264_client_policy):
            renderer = log_evidence["opengl_renderer"]
            paint_checks.update({
                "opengl_painted_rgb": log_evidence["opengl_rgb_paints"] > 0,
                "cairo_not_used": log_evidence["cairo_paints"] == 0,
            })
            presentation_checks = {
                "opengl_presented": log_evidence["opengl_presentations"] > 0,
                "hardware_opengl_renderer": bool(renderer) and not any(
                    name in renderer.lower() for name in ("llvmpipe", "softpipe", "swrast", "software rasterizer")),
                "hardware_desktop_renderer": bool(codec_hardware.get("client_desktop", {}).get("hardware_renderer")),
            }
            paint_boundary = "opengl_rgb_paint"
            presentation_boundary = "opengl_presentation"
        client_presented = log_evidence["client_successful_paints"] > 0
    elif args.encoding == "rgb":
        startup_checks = None
        encoding_checks = {
            "no_rgb_encode_error": not log_evidence["rgb_encode_errors"],
            "only_rgb_packets": bool(updates["encodings"])
            and set(updates["encodings"]) <= {"rgb24", "rgb32"},
            "positive_saved_payload": positive_payloads,
            "rgb_encoder_ran": log_evidence["rgb_encodes"] > 0,
        }
        transport_checks = {
            "client_received_rgb": log_evidence["client_draw_regions"] > 0
        }
        paint_checks = {
            "cairo_painted_rgb": log_evidence["cairo_paints"] > 0,
            "paint_acknowledged": log_evidence["client_successful_paints"] > 0,
            "no_paint_error": not log_evidence["paint_errors"],
        }
        presentation_checks = {
            "draw_widget_ran": log_evidence["gtk_draw_widgets"] > 0,
            "cairo_draw_ran": log_evidence["gtk_cairo_draws"] > 0,
        }
        encoding_boundary = "rgb_encoder"
        paint_boundary = "cairo_paint"
        presentation_boundary = "gtk_presentation"
        client_presented = log_evidence["cairo_paints"] > 0
    elif recovery is not None:
        # Explicitly separate fault recovery from the unchanged positive
        # H.264/VA/90%-dominance assertions in the ordinary scenario.
        startup_checks = {
            "per_window_h264_capabilities_applied": bool(log_evidence["h264_per_window_negotiation_applied"]),
            "no_server_initial_data_error": not log_evidence["server_initial_data_errors"],
            "no_server_logging_error": log_evidence["server_logging_errors"] == 0,
        }
        encoding_checks = {**recovery["checks"], "positive_saved_payload": positive_payloads}
        transport_checks = {"client_received_h264": log_evidence["h264_draw_regions"] > 0,
                            "client_received_picture": recovery["checks"]["picture_decode_acknowledged"]}
        paint_checks = {"opengl_painted_rgb": log_evidence["opengl_rgb_paints"] > 0,
                        "paint_acknowledged": log_evidence["client_successful_paints"] > 0,
                        # several H.264 frames can be on their way when the decoder is lost;
                        # `no_invalid_encoding_after_picture_ack` requires that they end:
                        "no_paint_error": all("invalid encoding: 'h264'" in line for line in log_evidence["paint_errors"])}
        desktop = codec_hardware.get("client_desktop", {})
        renderer = log_evidence["opengl_renderer"].lower()
        presentation_checks = {"opengl_presented": log_evidence["opengl_presentations"] > 0,
                               "hardware_opengl_renderer": bool(renderer) and not any(
                                   value in renderer for value in ("llvmpipe", "softpipe", "swrast", "software rasterizer")),
                               "hardware_desktop_renderer": bool(desktop.get("hardware_renderer"))}
        encoding_boundary, paint_boundary, presentation_boundary = "decoder_recovery", "opengl_rgb_paint", "opengl_presentation"
        client_presented = log_evidence["opengl_presentations"] > 0
    elif args.h264_client_policy in H264_FALLBACK_POLICIES:
        (
            startup_checks,
            encoding_checks,
            transport_checks,
            paint_checks,
            presentation_checks,
        ) = classify_h264_picture_fallback(
            policy=args.h264_client_policy,
            render_node=args.render_node,
            log_evidence=log_evidence,
            updates=updates,
            codec_hardware=codec_hardware,
        )
        encoding_boundary = "picture_fallback"
        paint_boundary = "opengl_rgb_paint"
        presentation_boundary = "opengl_presentation"
        client_presented = log_evidence["opengl_presentations"] > 0
    else:
        encode = codec_hardware.get("h264_encode", {})
        decode = codec_hardware.get("h264_decode", {})
        packet_chain = codec_hardware.get("h264_packet_chain", {})
        production = codec_hardware.get("h264_production", {})
        client_desktop = codec_hardware.get("client_desktop", {})
        renderer = log_evidence["opengl_renderer"]
        software_renderer = any(
            name in renderer.lower()
            for name in ("llvmpipe", "softpipe", "swrast", "software rasterizer")
        )
        startup_checks = {
            "per_window_h264_capabilities_applied": bool(
                log_evidence["h264_per_window_negotiation_applied"]
            ),
            "no_pre_negotiation_h264_error": not log_evidence[
                "h264_pre_negotiation_errors"
            ],
            "no_server_initial_data_error": not log_evidence[
                "server_initial_data_errors"
            ],
            "no_server_logging_error": log_evidence["server_logging_errors"] == 0,
        }
        packet_contract_name = primary_h264_packet_contract_name(
            args.application, args.h264_client_policy
        )
        packet_contract_passed = primary_h264_packets_valid(
            args.application,
            args.h264_client_policy,
            updates,
        )
        all_production_streams_proven = bool(
            production.get("all_streams_proven")
            if args.h264_client_policy == "adaptive-alpha"
            else production.get("production_proven")
        )
        encoding_checks = {
            "no_h264_pipeline_error": not log_evidence["h264_pipeline_errors"],
            packet_contract_name: packet_contract_passed,
            "positive_saved_payload": positive_payloads,
            "hardware_encode_entrypoint": bool(encode.get("entrypoint_present")),
            "hardware_encode_h264_profile": bool(encode.get("h264_profile_present")),
            "hardware_encode_production_size": bool(
                encode.get("production_dimensions")
            ),
            "hardware_encoded_frames": int(encode.get("submitted_frames", 0)) > 0,
            "production_streams_match_encoder_context": (
                all_production_streams_proven
            ),
        }
        if args.h264_client_policy == "adaptive-alpha":
            primary_metrics = codec_hardware.get("h264_primary", {})
            encoding_checks.update(
                h264_dominance_checks(primary_metrics)
            )
            if args.application in MULTIWINDOW_HARDWARE_APPLICATIONS:
                encoding_checks.update(
                    matched_h264_stream_stability_checks(
                        production,
                        primary_metrics,
                    )
                )
        if args.application in MULTIWINDOW_HARDWARE_APPLICATIONS:
            encoding_checks["interaction_window_alpha_capable_packets"] = (
                only_positive_alpha_capable_packets(interaction_updates)
            )
            encoding_checks.update(
                hardware_frame_alpha_state_checks(
                    log_evidence,
                    updates,
                    interaction_updates,
                )
            )
        elif args.h264_client_policy == "adaptive-alpha":
            encoding_checks.update(
                adaptive_frame_alpha_state_checks(log_evidence, updates)
            )
        transport_checks = {
            "client_received_h264": log_evidence["h264_draw_regions"] > 0,
            "saved_packet_matches_process_draw": bool(
                packet_chain.get("process_draw_matches_saved_packet")
            ),
            "saved_packet_matches_draw_region": bool(
                packet_chain.get("draw_region_matches_saved_packet")
            ),
        }
        paint_checks = {
            "hardware_decode_entrypoint": bool(decode.get("entrypoint_present")),
            "hardware_decode_h264_profile": bool(decode.get("h264_profile_present")),
            "hardware_decode_production_size": bool(
                decode.get("production_dimensions")
            ),
            "hardware_decoded_frames": int(decode.get("submitted_frames", 0)) > 0,
            "libva_decoded_saved_packet": bool(
                packet_chain.get("libva_decode_log_matches_saved_packet")
            ),
            "nv12_painted": bool(packet_chain.get("nv12_painted")),
            "decode_acknowledged": bool(packet_chain.get("acknowledged")),
            "no_paint_error": not log_evidence["paint_errors"],
        }
        presentation_checks = {
            "packet_chain_presented": bool(packet_chain.get("complete")),
            "opengl_presented": bool(packet_chain.get("presented_before_overwrite")),
            "hardware_opengl_renderer": bool(renderer) and not software_renderer,
            "hardware_desktop_renderer": bool(client_desktop.get("hardware_renderer")),
            **client_gpu_checks(log_evidence, args.render_node),
        }
        encoding_boundary = "h264_encoder"
        paint_boundary = "h264_decoder"
        presentation_boundary = "opengl_presentation"
        client_presented = bool(packet_chain.get("complete"))
    direct_image = direct["image"]
    direct_xwd = direct["xwd"]
    final_checks = {
        "direct_rgb_nonuniform": direct_xwd["unique_rgb_colors"] > 100,
        "focused_screen_nonuniform": composited["quantized_rgb_colors"] > 100,
        "focused_screen_not_background": (composited["background_match_ratio"] < 0.95),
        "source_nonuniform": bool(
            source_image and source_image["quantized_rgb_colors"] > 32
        ),
        "server_frame_matches_client": bool(
            pixel_evidence.get("matching_server_frame")
        ),
        "red_blue_order_verified": bool(pixel_evidence.get("red_blue_order_verified")),
    }
    if args.application == "programs":
        # the pictures of every step are compared by the interaction checks:
        final_checks = {
            "direct_rgb_nonuniform": direct_xwd["unique_rgb_colors"] > 100,
            "focused_screen_not_background": composited["background_match_ratio"] < 0.95,
            "window_central_alpha_opaque": direct_image["central_opaque_ratio"] >= 0.99,
        }
    elif args.application == "subsurface":
        subsurface_checks = interaction.get("checks", {})
        composite_names = (
            "initial_alpha_composite_exact",
            "changed_alpha_composite_exact",
            "restored_alpha_composite_exact",
            "moved_alpha_composite_exact",
            "overlapping_sibling_stack_exact",
            "lower_update_preserves_upper",
            "sibling_destroy_restores_parent_and_upper",
            "upper_detach_restores_primary",
            "reparent_composite_exact",
        )
        final_checks = {
            "direct_rgb_nonuniform": direct_xwd["unique_rgb_colors"] > 100,
            "focused_screen_nonuniform": composited["quantized_rgb_colors"] > 100,
            "focused_screen_not_background": (
                composited["background_match_ratio"] < 0.95
            ),
            "subsurface_phase_composites_exact": bool(
                isinstance(subsurface_checks, dict)
                and all(
                    subsurface_checks.get(name) is True
                    for name in composite_names
                )
            ),
            "window_central_alpha_opaque": (
                direct_image["central_opaque_ratio"] >= 0.99
            ),
        }
    elif args.application == "gtk":
        final_checks.update(
            image_alpha_content_checks(direct_image, prefix="window")
        )
    else:
        final_checks["window_central_alpha_opaque"] = (
            direct_image["central_opaque_ratio"] >= 0.99
        )
    if args.application in MULTIWINDOW_HARDWARE_APPLICATIONS:
        final_checks["source_viewport_placement_logged"] = bool(
            pixel_evidence.get("source_viewport_placement_logged")
        )
    lifecycle_checks = lifecycle_boundary_checks(args.lifecycle, lifecycle)
    if args.application == "zed":
        interaction_checks = {
            "dark_theme_selected_by_pointer": bool(
                interaction.get("dark_theme_selected")
            ),
            "pointer_changed_pixels": bool(interaction.get("pixels_changed")),
        }
        if args.encoding == "rgb" and args.lifecycle == "application-exit":
            secondary = interaction.get("empty_damage_fixture")
            interaction_checks.update(
                empty_damage_fixture_checks(
                    secondary if isinstance(secondary, dict) else {}
                )
            )
    elif args.application in MULTIWINDOW_HARDWARE_APPLICATIONS | {"gtk"}:
        interaction_checks = {
            "pointer_marker_present": bool(interaction.get("pointer_marker_present")),
            "pointer_changed_pixels": bool(interaction.get("pointer_changed_pixels")),
            **interaction_scroll_checks(interaction.get("scroll")),
        }
        if args.application in MULTIWINDOW_HARDWARE_APPLICATIONS:
            interaction_checks.update(interaction_alpha_content_checks(interaction))
        if args.lifecycle == "application-exit":
            interaction_checks["keyboard_escape_received"] = bool(
                interaction.get("keyboard_escape_received")
            )
    elif args.application == "keyboard":
        keyboard_checks = interaction.get("evidence", {}).get("checks", {})
        check_schema_exact = bool(
            isinstance(keyboard_checks, dict)
            and set(keyboard_checks) == set(KEYBOARD_LIVE_CHECK_NAMES)
        )
        interaction_checks = {
            name: check_schema_exact and keyboard_checks.get(name) is True
            for name in KEYBOARD_LIVE_CHECK_NAMES
        }
    elif args.application == "clipboard":
        clipboard_checks = interaction.get("checks", {})
        check_schema_exact = bool(
            isinstance(clipboard_checks, dict)
            and tuple(clipboard_checks) == CLIPBOARD_LIVE_CHECK_NAMES
        )
        interaction_checks = {
            name: check_schema_exact and clipboard_checks.get(name) is True
            for name in CLIPBOARD_LIVE_CHECK_NAMES
        }
    elif args.application == "programs":
        # `programs.evaluate` raises unless these are exactly the checks of the scenario:
        interaction_checks = {name: value is True for name, value in interaction["checks"].items()}
    elif args.application == "subsurface":
        subsurface_checks = interaction.get("checks", {})
        check_schema_exact = bool(
            isinstance(subsurface_checks, dict)
            and set(subsurface_checks) == set(SUBSURFACE_LIVE_CHECK_NAMES)
        )
        interaction_checks = {
            name: check_schema_exact and subsurface_checks.get(name) is True
            for name in SUBSURFACE_LIVE_CHECK_NAMES
        }
    else:
        interaction_checks = {"not_required_for_vulkan_control": True}
    ordered: dict[str, dict[str, bool]] = {
        "application": application_checks,
        "wayland_capture": wayland_checks,
    }
    if startup_checks is not None:
        ordered["h264_startup"] = startup_checks
    ordered.update(
        {
            encoding_boundary: encoding_checks,
            "transport": transport_checks,
            paint_boundary: paint_checks,
            presentation_boundary: presentation_checks,
            "final_pixels": final_checks,
            "interaction": interaction_checks,
            "lifecycle": lifecycle_checks,
        }
    )
    first_failed = "passed"
    for name, checks in ordered.items():
        if not all(checks.values()):
            first_failed = name
            break
    final_pixels_passed = all(final_checks.values())
    background_ratio = composited["background_match_ratio"]
    if final_pixels_passed and client_presented:
        appearance = "rendered"
    elif direct_xwd["unique_rgb_colors"] <= 2 and background_ratio >= 0.97:
        appearance = "transparent-empty"
    elif direct_xwd["unique_rgb_colors"] <= 2:
        appearance = "opaque-empty"
    else:
        appearance = "unrendered"
    result = {
        "appearance": appearance,
        "boundaries": ordered,
        "first_failed_boundary": first_failed,
    }
    if recovery is not None:
        result["decoder_recovery_passed"] = all(all(checks.values()) for checks in ordered.values())
    elif args.encoding == "h264" and args.h264_client_policy in H264_ACCEPTANCE_POLICIES:
        hardware_boundaries = (
            "h264_encoder",
            "transport",
            "h264_decoder",
            "opengl_presentation",
            "final_pixels",
            "interaction",
            "lifecycle",
        )
        result["hardware_pipeline_passed"] = all(
            all(ordered[name].values()) for name in hardware_boundaries
        )
        result["startup_clean"] = all(startup_checks.values())
    elif args.encoding == "h264":
        result["diagnostic_only"] = True
        result["h264_transport_reached"] = "h264" in set(updates["encodings"])
        result["picture_fallback_observed"] = all(
            all(ordered[name].values())
            for name in (
                "h264_startup",
                "picture_fallback",
                "transport",
                "opengl_rgb_paint",
                "opengl_presentation",
                "final_pixels",
                "interaction",
                "lifecycle",
            )
        )
    return result


def run_scenario(
    args: argparse.Namespace,
    scenario: Scenario,
    *,
    commit: str,
    run_id: str,
    server_context_digest: str,
    client_context_digest: str,
    server_image_id: str,
    client_image_id: str,
    result_directory: Path,
    keyboard_scenario: dict[str, Any] | None,
    keyboard_scenario_sha256: str | None,
    zed_archive: Path | None,
    zed_archive_sha256: str | None,
) -> dict[str, Any]:
    if (args.application == "clipboard") != (
        scenario.clipboard_policy in CLIPBOARD_POLICIES
    ):
        raise LabFailure("clipboard application and direction policy do not match")
    if (args.application == "keyboard") != (
        isinstance(keyboard_scenario, dict)
        and isinstance(keyboard_scenario_sha256, str)
        and re.fullmatch(r"[0-9a-f]{64}", keyboard_scenario_sha256) is not None
    ):
        raise LabFailure("keyboard application and frozen scenario inputs do not match")
    directory = result_directory / scenario.name
    directory.mkdir(mode=0o700)
    ensure_private_directory(directory)
    suffix = uuid.uuid4().hex[:10]
    network = f"xpra-fork-maintenance-live-{suffix}"
    server = f"xpra-fork-maintenance-live-server-{suffix}"
    client = f"xpra-fork-maintenance-live-client-{suffix}"
    containers: list[str] = []
    container_labels = {
        server: workspace.labels("live", run_id, {
            "context": server_context_digest, "image-id": server_image_id, "role": "server",
            "scenario": scenario.name, "source": commit,
        }),
        client: workspace.labels("live", run_id, {
            "context": client_context_digest, "image-id": client_image_id, "role": "client",
            "scenario": scenario.name, "source": commit,
        }),
    }
    network_labels = workspace.labels("live", run_id, {"role": "network", "scenario": scenario.name})
    ledger_path = directory / "podman-objects.json"
    ledger: dict[str, Any] = {
        "objects": {
            "client": {
                "id": "",
                "kind": "container",
                "labels": container_labels[client],
                "name": client,
                "state": "planned",
            },
            "network": {
                "id": "",
                "kind": "network",
                "labels": network_labels,
                "name": network,
                "state": "planned",
            },
            "server": {
                "id": "",
                "kind": "container",
                "labels": container_labels[server],
                "name": server,
                "state": "planned",
            },
        },
        "owner": "live",
        "run_id": run_id,
        "scenario": scenario.name,
        "schema": 1,
    }
    replace_private_json(ledger_path, ledger)

    def bind_object(role: str) -> str:
        item = ledger["objects"][role]
        object_id, labels = inspect_podman_object(item["kind"], item["name"])
        if {key: labels.get(key) for key in item["labels"]} != item["labels"]:
            raise LabFailure(f"created live {role} labels do not match its ledger")
        item.update({"id": object_id, "labels": labels, "state": "created"})
        replace_private_json(ledger_path, ledger)
        return object_id

    network_created = False
    workloads_exited = False
    server_pid = 0
    client_pid = 0
    using_ssh = scenario.name.startswith("ssh-")
    group_order = scenario.name.removeprefix("ssh-group-").rsplit("-", 1)[0] if scenario.name.startswith("ssh-group-") else None
    if group_order is not None and (group_order not in shutdown_fixture.SCENARIO_ORDERS
                                    or args.lifecycle != "transport-loss"):
        raise LabFailure("invalid private-group shutdown scenario")
    detach_churn = scenario.name.startswith("ssh-detach-churn-")
    persistent = scenario.name.startswith("ssh-detach-persistent-")
    if (detach_churn or persistent) and args.lifecycle != "detach":
        raise LabFailure("invalid detach scenario")
    lease_pid = 0
    lease_snapshot: dict | None = None
    decoder_loss = scenario.name == "decoder-loss"
    shared_memory = scenario.name == "program-mmap"
    ssh_transport: dict | None = None
    desktop_snapshots: dict = {}
    desktop_teardown: dict | None = None
    collected_containers: set[str] = set()
    report: dict[str, Any] = {"name": scenario.name, "result": "failed"}
    try:
        run([*workspace.create("network create", network_labels), network])
        network_created = True
        bind_object("network")
        server_run = [
            *workspace.create("run", container_labels[server]),
            "--detach",
            "--name",
            server,
            "--network",
            network,
            "--network-alias",
            "xpra-server",
            *(persistent_server_options() if persistent else live_user_options()),
            *(("--ipc=shareable", ) if shared_memory else ()),
            "--shm-size",
            "1g",
            "--env",
            "XDG_RUNTIME_DIR=/tmp/server-runtime",
        ]
        if group_order is None:
            server_run.extend(render_node_options(args.render_node))
        server_run.append(server_image_id)
        if persistent:
            server_run.append("/usr/lib/systemd/systemd")
            EXEC_USERS[server] = f"{LIVE_CONTAINER_UID}:{LIVE_CONTAINER_GID}"
        containers.append(server)
        server_created = run(server_run).stdout.strip()
        server_id = bind_object("server")
        if server_created != server_id:
            raise LabFailure("server container create output does not match its immutable ID")
        verify_container_image(server, server_image_id)
        persistent_evidence: dict[str, Any] | None = start_persistent_manager(server) if persistent else None
        if args.application == "zed":
            if zed_archive is None or zed_archive_sha256 is None:
                raise LabFailure("frozen Zed payload is unavailable")
            send_zed_payload(server, zed_archive, zed_archive_sha256)

        client_run = [
            *workspace.create("run", container_labels[client]),
            "--detach",
            "--name",
            client,
            "--network",
            network,
            *(client_shared_memory_options(server) if shared_memory else (*live_user_options(), "--shm-size", "1g")),
            "--env",
            "XDG_RUNTIME_DIR=/tmp/client-runtime",
        ]
        # the client needs the GPU for H.264 and for OpenGL:
        client_on_gpu = gpu_client(args.encoding, args.h264_client_policy)
        if client_on_gpu:
            client_run.extend(render_node_options(args.render_node))
        client_run.append(client_image_id)
        containers.append(client)
        client_created = run(client_run).stdout.strip()
        client_id = bind_object("client")
        if client_created != client_id:
            raise LabFailure("client container create output does not match its immutable ID")
        verify_container_image(client, client_image_id)

        for container, runtime in (
            (server, "/tmp/server-runtime"),
            (client, "/tmp/client-runtime"),
        ):
            podman_exec(container, ["install", "-d", "-m", "0700", runtime])
            podman_exec(container, ["test", "-w", "/artifacts"])

        versions = {
            "server": podman_exec(
                server,
                ["xpra", *command_cli_options("server", "version")],
            ).stdout.strip(),
            "client": podman_exec(
                client,
                ["xpra", *command_cli_options("client", "version")],
            ).stdout.strip(),
        }
        operating_systems = {
            "server": read_os_release(server),
            "client": read_os_release(client),
        }
        package_evidence = {}
        for role, container in (("server", server), ("client", client)):
            result = write_command_output(
                container, ["python3", "/opt/xpra-fork-maintenance/package_runtime.py", "verify"],
                directory / f"{role}-package-capabilities.json",
            )
            if result.stderr:
                raise LabFailure(f"unexpected diagnostic during {role} package verification")
            record = json.loads(result.stdout)
            try:
                package_runtime.validate_evidence(record, args.package_provenance[role], role)
            except (KeyError, TypeError, ValueError) as error:
                raise LabFailure(f"{role} runtime package capabilities do not match the frozen executable") from error
            package_evidence[role] = record
        if args.application in {"zed", "hardware", "vkcube"}:
            write_command_output(
                server,
                ["vulkaninfo", "--summary"],
                directory / "server-vulkaninfo.txt",
            )
        server_vainfo: subprocess.CompletedProcess[str] | None = None
        if args.encoding == "h264":
            server_vainfo = write_command_output(
                server,
                [
                    "env",
                    f"LIBVA_DRIVER_NAME={args.libva_driver}",
                    "vainfo",
                    "--display",
                    "drm",
                    "--device",
                    str(args.render_node),
                ],
                directory / "server-vainfo.txt",
            )
            write_command_output(
                client,
                [
                    "env",
                    f"LIBVA_DRIVER_NAME={args.libva_driver}",
                    "vainfo",
                    "--display",
                    "drm",
                    "--device",
                    str(args.render_node),
                ],
                directory / "client-vainfo.txt",
            )
            physical_libva_seccomp_probe(
                client, directory, driver=args.libva_driver, render_node=args.render_node,
            )

        compositor = start_client_desktop(
            client,
            directory,
            hardware=client_on_gpu,
            render_node=args.render_node,
            screen=LARGE_CLIENT_SCREEN if scenario.name in LARGE_SCREEN_SCENARIOS else CLIENT_SCREEN,
        )
        if client_on_gpu and args.application == "programs":
            float_windows(client, compositor["sway_socket"])
        desktop_snapshots = capture_desktop_processes(client, directory, hardware=client_on_gpu)
        if args.application == "clipboard":
            start_x11_clipboard_owner(client)
            run_x11_clipboard_consumer(client, "one", "initial")
        if args.application == "keyboard":
            assert keyboard_scenario is not None
            # Seed the full-stack client's real X11 display from scenario data
            # before attach.  Using the final phase as the baseline makes the
            # first phase a runtime keymap change too: every phase changes the
            # model as well as the layouts of a live, already attached client.
            configure_client_xkb(
                client,
                keyboard_scenario["phases"][-1]["rmlvo"],
            )
        child_command, title_patterns, pid_file = application_contract(args.application, scenario.name, args.encoding)
        encoding_options = program_cli_options("server", scenario.name) if args.application == "programs" else (
            transport_encoding_options(
                args.encoding,
                args.h264_client_policy,
                client=False,
            )
        )
        server_command = [
            "xpra",
            "seamless",
            SERVER_DISPLAY,
            *static_cli_options("server", "base"),
            f"--bind-tcp=0.0.0.0:{SERVER_PORT},auth=none",
            (
                f"--session-name={args.application}-{args.encoding}-"
                f"{args.h264_client_policy}-fork-maintenance"
            ),
            *static_cli_options("server", "lifecycle"),
            f"--start-child={child_command}",
            *encoding_options,
            *static_cli_options("server", "diagnostics"),
        ]
        if args.application == "clipboard":
            if scenario.clipboard_policy is None:
                raise LabFailure("clipboard scenario has no direction policy")
            server_command.extend(
                clipboard_cli_options("server", scenario.clipboard_policy)
            )
        elif scenario.name == "program-paste":
            server_command.extend(clipboard_cli_options("server", "both"))
        elif scenario.name == "program-large":
            server_command.extend((f"--bind-ws=0.0.0.0:{SERVER_WS_PORT},auth=none", "--http-hosts=xpra-server"))
        if group_order is not None:
            server_command.extend(static_cli_options("server", "shutdown"))
        if detach_churn:
            server_command.extend(static_cli_options("server", "churn"))
        server_environment = [*XPRA_DIAGNOSTICS]
        if programs.saves_updates(scenario.name):
            server_environment.append("XPRA_SCREEN_UPDATES_DIRECTORY=/artifacts/screen-updates")
        if args.encoding == "h264":
            server_environment.extend(
                [
                    f"LIBVA_DRIVER_NAME={args.libva_driver}",
                    f"XPRA_LIBVA_DEVICE={args.render_node}",
                    "LIBVA_TRACE=/artifacts/server-va",
                ]
            )
        server_script = (
            "umask 077; install -d -m 0700 /tmp/server-runtime/xpra-sockets "
            "/tmp/server-runtime/xpra-sessions /artifacts/screen-updates; "
            f"env {' '.join(shlex.quote(value) for value in server_environment)} "
            f"{format_command(server_command)} "
            ">/artifacts/server.stdout 2>/artifacts/server.stderr & "
            "child=$!; printf '%s\\n' \"$child\" > /artifacts/server.pid; "
            'status=0; wait "$child" || status=$?; '
            'printf \'%s\\n\' "$status" > /artifacts/server.exit; exit "$status"'
        )
        if persistent:
            assert persistent_evidence is not None
            started = podman_exec(server, ["python3", PERSISTENT_FIXTURE_HELPER, "start", json.dumps({
                "environment": [*server_environment, "XDG_RUNTIME_DIR=/tmp/server-runtime"],
                "command": [XPRA_EXECUTABLE, *server_command[1:]],
            })])
            persistent_evidence["started"] = json.loads(started.stdout)
            replace_private_json(directory / "server.persistent-started.json", persistent_evidence["started"])
        elif group_order is None:
            podman_exec(server, ["bash", "-lc", server_script], detach=True)
        else:
            ssh_transport = start_ssh_transport(server, client, directory)
            podman_exec(server, ["install", "-d", "-m", "0700", "/tmp/server-runtime/xpra-sockets",
                                "/tmp/server-runtime/xpra-sessions", "/artifacts/screen-updates"])
            remote_command = ["env", *server_environment, "python3", SHUTDOWN_FIXTURE_HELPER, "supervise",
                              group_order, XPRA_EXECUTABLE, *server_command[1:]]
            lease_pid = launch_ssh_fixture(client, directory, "client.shutdown-lease", [
                "python3", SHUTDOWN_FIXTURE_HELPER, "heartbeat", *ssh_fixture.ssh_command(),
                ssh_fixture.HOST, format_command(remote_command),
            ])
            lease_snapshot = capture_peer_descendants(client, directory, "client.shutdown-lease", lease_pid)
        server_pid_path = wait_for_container_artifact(
            server,
            directory,
            "server.pid",
            "server PID publication",
        )
        server_pid = int(server_pid_path.read_text().strip())
        if group_order is not None:
            wait_for_container_artifact(server, directory, "server.shutdown-ready.json", "private group / portal readiness")
        wait_for_log(
            server,
            server_pid,
            directory / "server.stderr",
            "xpra is ready.",
            "Wayland Xpra server readiness",
        )
        wait_for_server_tcp_endpoint(
            server,
            server_pid,
            client,
            "xpra-server",
            SERVER_PORT,
            directory / "server.stderr",
        )
        if args.application in MULTIWINDOW_HARDWARE_APPLICATIONS:
            wait_for_hardware_fixture(
                server,
                server_pid,
                directory,
                args.application,
            )
        if scenario.name == "program-attach":
            wait_for_program(server, "playing program",
                             lambda event: event["event"] == "frames" and event["frame"] > 0)
        elif scenario.name == "program-fullscreen":
            # SDL does not ask for fullscreen if the screen changes its size while it creates the window:
            wait_for_program(server, "fullscreen program", lambda event: event["event"] == "ready")

        client_encoding_options = program_cli_options("client", scenario.name) if args.application == "programs" else (
            transport_encoding_options(
                args.encoding,
                args.h264_client_policy,
                client=True,
            )
        )
        client_endpoint = f"xpra-server:{SERVER_PORT}"
        transport_proxy_pid: int | None = None
        if using_ssh and ssh_transport is None:
            ssh_transport = start_ssh_transport(server, client, directory)
        elif args.lifecycle == "transport-loss" and not using_ssh:
            proxy_script = (
                "umask 077; printf '%s\\n' \"$$\" "
                "> /artifacts/transport-proxy.pid; "
                f"exec socat TCP-LISTEN:{CLIENT_PROXY_PORT},reuseaddr "
                f"TCP:xpra-server:{SERVER_PORT} "
                ">/artifacts/transport-proxy.stdout "
                "2>/artifacts/transport-proxy.stderr"
            )
            podman_exec(client, ["bash", "-lc", proxy_script], detach=True)
            proxy_pid_path = wait_for_container_artifact(
                client,
                directory,
                "transport-proxy.pid",
                "transport proxy PID publication",
            )
            transport_proxy_pid = int(proxy_pid_path.read_text().strip())

            def transport_proxy_ready() -> bool:
                if not container_process_exists(client, transport_proxy_pid):
                    return False
                listeners = podman_exec(
                    client,
                    ["ss", "--listening", "--tcp", "--numeric"],
                    check=False,
                )
                return f":{CLIENT_PROXY_PORT} " in listeners.stdout

            wait_for("transport proxy listener", transport_proxy_ready)
            client_endpoint = f"127.0.0.1:{CLIENT_PROXY_PORT}"
        client_url = ssh_transport["endpoint"] if ssh_transport else f"tcp://{client_endpoint}"
        if scenario.name == "program-large":
            client_url = f"ws://xpra-server:{SERVER_WS_PORT}"
        client_command = [
            "xpra",
            "attach",
            client_url,
            *static_cli_options("client", "base"),
            *client_network_options(args.network_profile),
            *client_encoding_options,
            *static_cli_options("client", "diagnostics"),
        ]
        if decoder_loss:
            client_command[:1] = [XPRA_PYTHON, "/opt/xpra-fork-maintenance/decoder_loss_fixture.py"]
        if scenario.name == "program-attach":
            # its first window exists before its codecs are loaded, like on a slow or busy computer:
            client_command[:1] = [XPRA_PYTHON, "/opt/xpra-fork-maintenance/late_codecs_fixture.py"]
        if ssh_transport:
            client_command.extend(ssh_transport["options"])
        if args.application == "clipboard":
            if scenario.clipboard_policy is None:
                raise LabFailure("clipboard scenario has no direction policy")
            client_command.extend(
                clipboard_cli_options("client", scenario.clipboard_policy)
            )
        elif scenario.name == "program-paste":
            client_command.extend(clipboard_cli_options("client", "both"))
        client_environment = [f"DISPLAY={CLIENT_DISPLAY}", *XPRA_DIAGNOSTICS]
        if scenario.disable_alpha:
            client_environment.append("XPRA_ALPHA=0")
        if shared_memory:
            client_environment.append(f"XPRA_MMAP_MIN_SIZE={programs.MMAP_SIZE}")
        if client_on_gpu:
            client_environment.extend(["GDK_BACKEND=x11", "PYOPENGL_PLATFORM=x11"])
        if args.encoding == "h264":
            client_environment.extend(
                [
                    f"LIBVA_DRIVER_NAME={args.libva_driver}",
                    f"XPRA_LIBVA_DEVICE={args.render_node}",
                    "LIBVA_TRACE=/artifacts/client-va",
                ]
            )
        client_script = (
            "umask 077; "
            f"env {' '.join(shlex.quote(value) for value in client_environment)} "
            f"{format_command(client_command)} "
            ">/artifacts/client.stdout 2>/artifacts/client.stderr & "
            "child=$!; printf '%s\\n' \"$child\" > /artifacts/client.pid; "
            'wait "$child"; status=$?; '
            'printf \'%s\\n\' "$status" > /artifacts/client.exit; exit "$status"'
        )
        podman_exec(client, ["bash", "-lc", client_script], detach=True)
        client_pid_path = wait_for_container_artifact(
            client,
            directory,
            "client.pid",
            "client PID publication",
        )
        client_pid = int(client_pid_path.read_text().strip())
        wait_for_log(
            client, client_pid, directory / "client.stdout", "seccomp installed=True",
            "installed default client decode filter",
        )

        found: tuple[str, str] | None = None

        def application_window_ready() -> bool:
            nonlocal found
            if not container_process_exists(client, client_pid):
                if container_artifact_exists(client, "client.stderr"):
                    pull_container_artifacts(client, directory, ("client.stderr",))
                log = (
                    (directory / "client.stderr").read_text(
                        encoding="utf-8", errors="replace"
                    )
                    if (directory / "client.stderr").is_file()
                    else ""
                )
                raise LabFailure(
                    f"Xpra client exited before the application window:\n{log[-12000:]}"
                )
            found = find_window(client, title_patterns)
            return found is not None

        wait_for("forwarded application window", application_window_ready)
        assert found is not None
        window_id, window_title = found
        write_command_output(
            server,
            [
                "xpra",
                "info",
                *command_cli_options("server", "info"),
            ],
            directory / "server-info.txt",
            check=False,
        )
        xpra_wid = server_xpra_window_id(directory / "server-info.txt", title_patterns)
        # the program scenarios wait for their own pictures instead:
        frame_outcome = "success" if args.application == "programs" else wait_for_frame_boundary(
            server,
            server_pid,
            client,
            client_pid,
            directory,
            args.encoding,
            args.h264_client_policy,
            application=args.application,
            expected_xpra_wid=xpra_wid,
            decoder_loss=decoder_loss,
        )
        geometry = window_geometry(client, window_id)
        write_command_output(
            client,
            [
                "env",
                f"DISPLAY={CLIENT_DISPLAY}",
                "xprop",
                "-id",
                window_id,
            ],
            directory / "window-xprop.txt",
        )
        write_command_output(
            client,
            [
                "env",
                f"DISPLAY={CLIENT_DISPLAY}",
                "xwininfo",
                "-id",
                window_id,
            ],
            directory / "window-xwininfo.txt",
        )

        static_capture_pair = (
            args.application == "zed"
            and args.encoding == "rgb"
            and frame_outcome == "success"
        )
        if static_capture_pair:
            direct, focused_screen, root_after = capture_static_window_pair(
                client, window_id, directory,
            )
        else:
            direct = capture_window_when_ready(
                client,
                window_id,
                directory,
                application=args.application,
                # a program whose pictures do not arrive fails its own checks:
                expect_content=args.application != "programs"
                and frame_outcome in {"success", "picture-fallback", "decoder-recovered"},
            )
        background_rgb = tuple(
            compositor["background_capture"]["image"]["dominant_rgb"]
        )
        if len(background_rgb) != 3:
            raise LabFailure("invalid reference background colour")
        if client_on_gpu:
            root_after = capture_grim(
                client,
                directory,
                "root-after",
                compositor["wayland_display"],
            )
            root_crop = crop_composited_window(
                directory,
                "root-after",
                geometry,
                background_rgb,
            )
            with Image.open(directory / "window-composited.png") as source:
                composited_window = source.convert("RGBA")
            composited_window.save(
                directory / "window-focused-screen.rgba.png", format="PNG"
            )
            composited_window.convert("RGB").save(
                directory / "window-focused-screen.rgb.png", format="PNG"
            )
            save_alpha_visualization(
                composited_window,
                directory / "window-focused-screen.alpha.png",
            )
            focused_screen = {
                "image": analyze_image(composited_window),
                "xwd": {"capture": "grim-crop"},
            }
        else:
            if not static_capture_pair:
                capture_xwd(
                    client,
                    directory,
                    "window-focused-screen.xwd",
                    window_id=window_id,
                    screen=True,
                )
                capture_xwd(client, directory, "root-after.xwd")
                focused_screen = convert_xwd(directory, "window-focused-screen")
                root_after = convert_xwd(directory, "root-after")
            root_crop = crop_composited_window(
                directory,
                "root-after",
                geometry,
                background_rgb,
            )
        add_background_comparison(
            focused_screen,
            directory / "window-focused-screen.rgba.png",
            background_rgb,
        )
        application_identity: dict[str, Any] | None = None
        server_process_identity: dict[str, Any] | None = None
        application_process_alive = False
        if args.application == "gtk":
            if pid_file != INTERACTION_IDENTITY_ARTIFACT:
                raise LabFailure("GTK application identity artifact is misconfigured")
            application_identity_path = wait_for_container_artifact(
                server,
                directory,
                pid_file,
                "interaction fixture identity publication",
            )
            application_identity = load_interaction_fixture_identity(
                application_identity_path
            )
            application_pid = application_identity["pid"]
            server_process_identity = container_process_identity(server, server_pid)
            if server_process_identity is None:
                raise LabFailure("Xpra server exited before application capture")
            require_process_identity(
                server,
                server_process_identity,
                role="Xpra server",
            )
            require_interaction_fixture_identity(
                server,
                application_identity,
                server_pid=server_process_identity["pid"],
            )
            application_process_alive = True
        elif pid_file:
            application_pid_path = wait_for_container_artifact(
                server,
                directory,
                pid_file,
                "application PID publication",
            )
            application_pid = int(application_pid_path.read_text().strip())
        elif args.application == "vkcube":
            pgrep = podman_exec(
                server,
                ["pgrep", "--oldest", "--exact", "vkcube"],
            )
            application_pid = int(pgrep.stdout.strip().splitlines()[0])
        else:
            raise LabFailure("application process identity contract is unavailable")
        application_gpu = process_gpu_evidence(server, application_pid)
        if application_identity is not None and not process_gpu_evidence_matches_identity(
            application_gpu,
            application_identity,
        ):
            raise LabFailure("GTK process evidence does not match its published identity")
        application_activity: dict[str, Any] = {
            "process_alive": (
                application_process_alive
                if application_identity is not None
                else container_process_exists(server, application_pid)
            )
        }
        if application_identity is not None:
            application_activity["process_identity"] = application_identity
        client_graphics: dict[str, Any] = {}
        if client_on_gpu:
            client_graphics = process_gpu_evidence(client, client_pid)

        if args.application == "zed":
            graphics = zed_graphics_checks(application_gpu, args.render_node)
            if not all(graphics.values()):
                raise LabFailure(f"Zed does not draw with the expected driver: {graphics}")

        # The subsurface fixture completes and closes the server during its
        # interaction phase. Its process ownership must be captured beforehand.
        peer_snapshots = ({
            "server": capture_peer_descendants(server, directory, "server", server_pid),
            "client": capture_peer_descendants(client, directory, "client", client_pid),
        } if args.application == "subsurface" else {})
        interaction: dict[str, Any] = {"attempted": False}
        hardware_h264_interval: dict[str, Any] | None = None
        if args.application == "zed" and frame_outcome in {
            "success",
            "picture-fallback",
        }:
            interaction = exercise_zed_mouse(
                server,
                client,
                window_id,
                geometry,
                directory,
                direct,
                compositor.get("sway_socket"),
            )
            interaction["attempted"] = True
            if args.encoding == "h264":
                interaction["h264_stimulus"] = exercise_zed_h264_stability(
                    server,
                    client,
                    window_id,
                    xpra_wid,
                    geometry,
                    directory,
                    interaction,
                    compositor.get("sway_socket"),
                )
            elif args.lifecycle == "application-exit":
                interaction["empty_damage_fixture"] = exercise_empty_damage_fixture(
                    server,
                    client,
                    directory,
                )
        elif args.application in MULTIWINDOW_HARDWARE_APPLICATIONS | {"vkcube"}:
            application_activity["graphics_motion"] = capture_graphics_motion(
                client, window_id, directory, direct
            )
            if (
                args.application in MULTIWINDOW_HARDWARE_APPLICATIONS
                and args.encoding == "h264"
                and not decoder_loss
            ):
                hardware_h264_interval = begin_hardware_h264_stimulus(
                    server,
                    directory,
                    xpra_wid,
                )

        interaction_window: tuple[str, str] | None = None
        interaction_xpra_wid: int | None = None
        if args.application in MULTIWINDOW_HARDWARE_APPLICATIONS:

            def interaction_window_ready() -> bool:
                nonlocal interaction_window
                interaction_window = find_window(client, (INTERACTION_READY_TITLE,))
                return interaction_window is not None

            wait_for(
                "forwarded GTK interaction window",
                interaction_window_ready,
            )
            assert interaction_window is not None
            write_command_output(
                server,
                [
                    "xpra",
                    "info",
                    *command_cli_options("server", "info"),
                ],
                directory / "server-info-interaction.txt",
                check=False,
            )
            interaction_xpra_wid = server_xpra_window_id(
                directory / "server-info-interaction.txt",
                (INTERACTION_READY_TITLE,),
            )
            interaction = exercise_interaction_fixture(
                server,
                client,
                interaction_window[0],
                directory,
                close_with_keyboard=False,
                xpra_wid=interaction_xpra_wid,
                sway=compositor,
            )
            if decoder_loss:
                write_command_output(server, ["xpra", "info", *command_cli_options("server", "info")],
                                     directory / "server-info-recovery.txt")
            else:
                if hardware_h264_interval is None:
                    raise LabFailure("hardware H.264 phase baseline is unavailable")
                interaction["h264_stimulus"] = finish_hardware_h264_stimulus(
                    server,
                    directory,
                    xpra_wid,
                    hardware_h264_interval,
                )
            press_escape(client, interaction_window[0], compositor)
            wait_for(
                "GTK keyboard marker",
                lambda: (
                    podman_exec(
                        server,
                        ["test", "-f", INTERACTION_KEY_MARKER],
                        check=False,
                        announce=False,
                    ).returncode
                    == 0
                ),
            )
            interaction["keyboard_escape_received"] = True
        elif args.application == "gtk":
            interaction = exercise_interaction_fixture(
                server,
                client,
                window_id,
                directory,
                close_with_keyboard=args.lifecycle == "application-exit",
                xpra_wid=xpra_wid,
                sway=compositor,
            )
        elif args.application == "keyboard":
            assert keyboard_scenario is not None
            assert keyboard_scenario_sha256 is not None
            interaction = exercise_wayland_keyboard(
                server,
                server_pid,
                client,
                client_pid,
                window_id,
                xpra_wid,
                directory,
                keyboard_scenario,
                keyboard_scenario_sha256,
            )
        elif args.application == "clipboard":
            if scenario.clipboard_policy is None:
                raise LabFailure("clipboard scenario has no direction policy")
            interaction = exercise_x11_clipboard(
                server,
                client,
                client_pid,
                window_id,
                scenario.clipboard_policy,
                directory,
            )
        elif args.application == "programs":
            interaction = exercise_program(
                server,
                client,
                window_id,
                xpra_wid,
                directory,
                scenario.name,
                client_command,
                client_pid,
                compositor,
            )
        elif args.application == "subsurface":
            interaction = exercise_wayland_subsurface(
                server,
                server_pid,
                client,
                client_pid,
                application_pid,
                window_id,
                xpra_wid,
                directory,
            )

        if not peer_snapshots:
            peer_snapshots = {
                "server": capture_peer_descendants(server, directory, "server", server_pid),
                "client": capture_peer_descendants(client, directory, "client", client_pid),
            }
        if ssh_transport:
            ssh_transport["master_before"] = capture_peer_descendants(
                client, directory, "client.ssh-master", ssh_transport["master_pid"],
            )
            ssh_transport["daemon_before"] = capture_peer_descendants(
                server, directory, "server.sshd", ssh_transport["daemon_pid"],
            )
        if group_order is not None:
            lease_snapshot = capture_peer_descendants(client, directory, "client.shutdown-lease", lease_pid)
        lifecycle: dict[str, Any] = {"mode": args.lifecycle}
        if application_identity is not None:
            assert server_process_identity is not None
            lifecycle.update(
                {
                    "application_identity_at_capture": application_identity,
                    "server_identity_at_capture": server_process_identity,
                    "server_pid": server_pid,
                }
            )
        if args.lifecycle in {"detach", "transport-loss"} and application_identity is None:
            raise LabFailure("lifecycle profile requires fixture-owned application identity")
        if args.lifecycle == "application-exit":
            if args.application in MULTIWINDOW_HARDWARE_APPLICATIONS | {"vkcube"}:
                press_escape(client, window_id, compositor)
            elif args.application == "zed":
                time.sleep(0.5)
                podman_exec(
                    server, ["kill", "-TERM", str(application_pid)], check=False
                )
            elif args.application in {"clipboard", "keyboard", "programs"}:
                press_escape(client, window_id, compositor)
            elif (
                args.application == "subsurface"
                and process_exit_status(directory, "subsurface-fixture") != 0
            ):
                raise LabFailure("subsurface fixture exit status changed")
            wait_for(
                "Xpra server exit after application termination",
                lambda: not container_process_exists(server, server_pid),
                timeout=15,
            )
            lifecycle.update(
                {
                    "client_exit_status": wait_for_process_exit(
                        client, client_pid, directory, "client"
                    ),
                    "client_exited_after_server": True,
                    "server_exited_after_application": True,
                }
            )
        elif args.lifecycle == "detach":
            if persistent_evidence is not None:
                persistent_evidence["before_detach"] = persistent_state(server, directory, "before-detach")
            detach = podman_exec(
                client,
                [
                    "env", *XPRA_DIAGNOSTICS,
                    "xpra",
                    "detach",
                    ssh_transport["endpoint"] if ssh_transport else f"tcp://xpra-server:{SERVER_PORT}",
                    *command_cli_options("client", "detach"),
                    *(ssh_transport["options"] if ssh_transport else []),
                ],
                check=False,
            )
            for suffix, content in (("stdout", detach.stdout), ("stderr", detach.stderr),
                                    ("exit", f"{detach.returncode}\n")):
                (directory / f"client.detach.{suffix}").write_text(content, encoding="utf-8")
            lifecycle.update(
                {
                    "detach_returncode": detach.returncode,
                    "detach_stderr": detach.stderr,
                    "detach_stdout": detach.stdout,
                    "client_exit_status": wait_for_process_exit(
                        client, client_pid, directory, "client"
                    ),
                    "client_exited_after_detach": True,
                }
            )
            time.sleep(0.5)
            survived_identity = require_interaction_fixture_identity(
                server,
                application_identity,
                server_pid=server_pid,
            )
            assert server_process_identity is not None
            survived_server_identity = require_process_identity(
                server,
                server_process_identity,
                role="Xpra server",
            )
            lifecycle.update(
                {
                    "application_identity_after_detach": survived_identity,
                    "application_survived_detach": True,
                    "server_identity_after_detach": survived_server_identity,
                    "server_survived_detach": True,
                }
            )
            if not lifecycle["server_survived_detach"]:
                raise LabFailure("Xpra server did not survive detach")
            if persistent_evidence is not None:
                persistent_evidence["after_detach"] = persistent_state(server, directory, "after-detach")
            if detach_churn:
                assert ssh_transport is not None and server_process_identity is not None
                lifecycle["detach_churn"] = exercise_detach_churn(
                    server, client, directory, ssh_transport, server_process_identity, [
                        *static_cli_options("client", "base"), *client_network_options(args.network_profile),
                        *client_encoding_options, *static_cli_options("client", "diagnostics"),
                    ],
                )
            before_termination = require_interaction_fixture_identity(
                server,
                application_identity,
                server_pid=server_pid,
            )
            server_before_termination = require_process_identity(
                server,
                server_process_identity,
                role="Xpra server",
            )
            lifecycle.update(
                {
                    "application_identity_before_termination": before_termination,
                    "server_identity_before_application_termination": (
                        server_before_termination
                    ),
                    "server_alive_before_application_termination": True,
                    "application_termination": terminate_interaction_fixture(
                        server,
                        application_identity,
                        server_identity=server_process_identity,
                    ),
                }
            )
            wait_for(
                "interaction fixture exit after deliberate termination",
                lambda: interaction_fixture_identity_is_gone(
                    server,
                    application_identity,
                ),
            )
            lifecycle["application_exited_after_termination"] = True
            wait_for(
                "Xpra server exit after detached application termination",
                lambda: process_identity_is_gone(
                    server,
                    server_process_identity,
                    role="Xpra server",
                ),
                timeout=15,
            )
            lifecycle["server_exited_after_application"] = True
        elif group_order is not None:
            assert ssh_transport is not None and lease_snapshot is not None
            root = ssh_transport["master_before"]["root"]
            disconnected = podman_exec(client, ["python3", PEER_PROCESSES_HELPER, "stop",
                                               str(root["pid"]), root["start_ticks"], "KILL"])
            lifecycle.update({
                "transport_disconnect_returncode": disconnected.returncode,
                "transport_disconnect_stdout": disconnected.stdout,
                "transport_disconnect_stderr": disconnected.stderr,
                "client_exit_status": wait_for_process_exit(client, client_pid, directory, "client"),
                "client_exited_after_transport_loss": True,
            })
            wait_for_container_artifact(server, directory, "server.shutdown-result.json", "lease-owned group shutdown")
            pull_container_artifacts(server, directory, ("server.native-exit.json",))
            lease_status = wait_for_process_exit(client, lease_pid, directory, "client.shutdown-lease")
            lease_processes = wait_for_peer_reaping(client, directory, "client.shutdown-lease", lease_snapshot)
            lifecycle["group_shutdown"] = {
                "ready": json.loads((directory / "server.shutdown-ready.json").read_text()),
                "result": json.loads((directory / "server.shutdown-result.json").read_text()),
                "native_exit": json.loads((directory / "server.native-exit.json").read_text()),
                "lease_exit_status": lease_status, "lease_processes": lease_processes,
            }
        else:
            if transport_proxy_pid is None and not ssh_transport:
                raise LabFailure("transport-loss profile has no owned TCP proxy")
            if ssh_transport:
                root = ssh_transport["master_before"]["root"]
                disconnected = podman_exec(client, ["python3", PEER_PROCESSES_HELPER, "stop",
                                                     str(root["pid"]), root["start_ticks"], "KILL"])
            else:
                disconnected = podman_exec(
                    client, ["kill", "-KILL", str(transport_proxy_pid)], check=False,
                )
            lifecycle.update(
                {
                    "transport_proxy_pid": transport_proxy_pid,
                    "transport_disconnect_returncode": disconnected.returncode,
                    "transport_disconnect_stderr": disconnected.stderr,
                    "transport_disconnect_stdout": disconnected.stdout,
                    "client_exit_status": wait_for_process_exit(
                        client, client_pid, directory, "client"
                    ),
                    "client_exited_after_transport_loss": True,
                }
            )
            time.sleep(0.5)
            survived_identity = require_interaction_fixture_identity(
                server,
                application_identity,
                server_pid=server_pid,
            )
            assert server_process_identity is not None
            survived_server_identity = require_process_identity(
                server,
                server_process_identity,
                role="Xpra server",
            )
            lifecycle.update(
                {
                    "application_identity_after_transport_loss": survived_identity,
                    "application_survived_transport_loss": True,
                    "server_identity_after_transport_loss": (
                        survived_server_identity
                    ),
                    "server_survived_transport_loss": True,
                }
            )
            if not lifecycle["server_survived_transport_loss"]:
                raise LabFailure("Xpra server did not survive transport loss")
            before_termination = require_interaction_fixture_identity(
                server,
                application_identity,
                server_pid=server_pid,
            )
            server_before_termination = require_process_identity(
                server,
                server_process_identity,
                role="Xpra server",
            )
            lifecycle.update(
                {
                    "application_identity_before_termination": before_termination,
                    "server_identity_before_application_termination": (
                        server_before_termination
                    ),
                    "server_alive_before_application_termination": True,
                    "application_termination": terminate_interaction_fixture(
                        server,
                        application_identity,
                        server_identity=server_process_identity,
                    ),
                }
            )
            wait_for(
                "interaction fixture exit after deliberate termination",
                lambda: interaction_fixture_identity_is_gone(
                    server,
                    application_identity,
                ),
            )
            lifecycle["application_exited_after_termination"] = True
            wait_for(
                "Xpra server exit after transport-loss application termination",
                lambda: process_identity_is_gone(
                    server,
                    server_process_identity,
                    role="Xpra server",
                ),
                timeout=15,
            )
            lifecycle["server_exited_after_application"] = True

        lifecycle["server_exit_status"] = wait_for_process_exit(
            server, server_pid, directory, "server",
        )
        if persistent_evidence is not None:
            persistent_evidence["after_exit"] = persistent_state(server, directory, "after-exit")
            pull_container_artifacts(server, directory, ("server.systemd-exit.json",))
            persistent_evidence["exit_receipt"] = json.loads((directory / "server.systemd-exit.json").read_text())
            lifecycle["persistent_service"] = persistent_evidence
        if ssh_transport:
            lifecycle["ssh_transport"] = finish_ssh_transport(server, client, directory, ssh_transport, args.lifecycle)
        lifecycle["peer_processes"] = {
            role: wait_for_peer_reaping(container, directory, role, peer_snapshots[role],
                                        reap_direct=not (role == "server" and group_order == shutdown_fixture.ABORT_CONTROL))
            for role, container in (("server", server), ("client", client))
        }
        if args.application == "clipboard":
            # Keep the independent root subscription until the Xpra client has
            # really exited. A delayed forbidden token cannot escape the oracle
            # merely because the first raw reverse conversion finished early.
            interaction["transitions"]["client_exit_observed_ns"] = time.monotonic_ns()
            stop_x11_clipboard_monitor(client)
            replace_private_json(
                directory / CLIPBOARD_TRANSITIONS_ARTIFACT, interaction["transitions"],
            )
            stop_x11_clipboard_owner(client)
        desktop_teardown = stop_desktop_writers(client, directory, desktop_snapshots)
        workloads_exited = True
        pull_all_container_artifacts(server, directory, "server")
        collected_containers.add(server)
        pull_all_container_artifacts(client, directory, "client")
        collected_containers.add(client)
        if args.application in MULTIWINDOW_HARDWARE_APPLICATIONS | {"gtk"}:
            interaction["scroll"] = interaction_scroll_evidence(directory, interaction["scroll"])
        if args.application == "keyboard":
            assert keyboard_scenario is not None
            assert keyboard_scenario_sha256 is not None
            interaction = finalize_wayland_keyboard_evidence(
                interaction,
                directory,
                keyboard_scenario,
                keyboard_scenario_sha256,
            )
        elif args.application == "clipboard":
            if scenario.clipboard_policy is None:
                raise LabFailure("clipboard scenario has no direction policy")
            interaction = _clipboard_evidence_from_artifacts(
                directory,
                scenario.clipboard_policy,
            )
        elif args.application == "programs":
            interaction = {
                "attempted": True,
                **programs.evaluate(scenario.name, directory, xpra_wid, gpu=args.render_node is not None),
            }
        elif args.application == "subsurface":
            interaction = finalize_wayland_subsurface_evidence(
                interaction,
                directory,
            )
        if args.application == "opengl":
            application_activity["opengl"] = load_opengl_evidence(
                directory / "opengl.stdout"
            )
        updates = parse_saved_updates(directory, xpra_wid)
        if args.application != "programs":
            # a program whose updates are all lost has none, and fails its own checks:
            updates["initial_pixel_format"] = saved_window_initial_pixel_format(
                directory,
                xpra_wid,
            )
        if args.application == "zed" and args.encoding == "h264":
            stimulus = interaction.get("h264_stimulus")
            if not isinstance(stimulus, dict):
                raise LabFailure("Zed H.264 stimulus evidence is unavailable")
            updates["h264_stimulus"] = {
                "baseline_sequence": stimulus.get("baseline_sequence"),
                "last_sequence": stimulus.get("last_sequence"),
                "window_size": stimulus.get("window_size"),
            }
        elif (
            args.application in MULTIWINDOW_HARDWARE_APPLICATIONS
            and args.encoding == "h264"
            and not decoder_loss
        ):
            stimulus = interaction.get("h264_stimulus")
            if not isinstance(stimulus, dict):
                raise LabFailure("hardware H.264 stimulus evidence is unavailable")
            updates["h264_stimulus"] = {
                "baseline_sequence": stimulus.get("baseline_sequence"),
                "first_sequence": stimulus.get("first_sequence"),
                "last_sequence": stimulus.get("last_sequence"),
                "window_size": stimulus.get("window_size"),
            }
        interaction_updates = (
            parse_saved_updates(directory, interaction_xpra_wid)
            if interaction_xpra_wid is not None
            else None
        )
        if interaction_updates is not None and interaction_xpra_wid is not None:
            interaction_updates["initial_pixel_format"] = (
                saved_window_initial_pixel_format(
                    directory, interaction_xpra_wid
                )
            )
            interaction["source_alpha"] = saved_source_alpha_evidence(
                directory,
                interaction_updates,
            )
        log_evidence = inspect_logs(directory)
        client_log = "\n".join(
            (directory / name).read_text(encoding="utf-8", errors="replace")
            for name in ("client.stdout", "client.stderr")
        )
        log_evidence["decode_seccomp"] = decode_seccomp_evidence(
            client_log, hardware=args.encoding == "h264" and not decoder_loss,
        )
        direct_evidence = direct
        focused_evidence = focused_screen
        direct_rgb_path = directory / "window-direct.rgb.png"
        focused_rgb_path = directory / "window-focused-screen.rgb.png"
        source_viewport: dict[str, Any] | None = None
        if args.application in MULTIWINDOW_HARDWARE_APPLICATIONS:
            stimulus = updates.get("h264_stimulus")
            window_size_value = (
                stimulus.get("window_size") if isinstance(stimulus, dict) else None
            )
            if decoder_loss:
                window_size_value = decoder_recovery.viewport_size(
                    (directory / "server-info-recovery.txt").read_text(encoding="utf-8"), xpra_wid,
                )
            if (
                not isinstance(window_size_value, list)
                or len(window_size_value) != 2
            ):
                raise LabFailure("hardware source viewport size is unavailable")
            source_width = _exact_int(window_size_value[0], positive=True)
            source_height = _exact_int(window_size_value[1], positive=True)
            if source_width is None or source_height is None:
                raise LabFailure("hardware source viewport size is invalid")
            source_size = (source_width, source_height)
            direct_evidence = crop_client_source_viewport(
                directory,
                "window-direct",
                "window-direct-source-viewport",
                source_size,
            )
            direct_evidence["xwd"] = {
                **direct["xwd"],
                "source_viewport": direct_evidence["viewport"],
            }
            focused_evidence = crop_client_source_viewport(
                directory,
                "window-focused-screen",
                "window-focused-source-viewport",
                source_size,
            )
            focused_evidence["xwd"] = {
                **focused_screen["xwd"],
                "source_viewport": focused_evidence["viewport"],
            }
            add_background_comparison(
                focused_evidence,
                directory / "window-focused-source-viewport.rgba.png",
                background_rgb,
            )
            backing_size = tuple(
                int(value)
                for value in direct_evidence["viewport"]["backing_size"]
            )
            source_viewport = {
                "direct": direct_evidence,
                "focused_screen": focused_evidence,
                "placement_logged": bool(
                    backing_size == source_size
                    or client_source_viewport_logged(
                        directory,
                        source_size,
                        backing_size,
                    )
                ),
            }
            direct_rgb_path = directory / "window-direct-source-viewport.rgb.png"
            focused_rgb_path = directory / "window-focused-source-viewport.rgb.png"
        pixel_evidence, source_image = pixel_pipeline_evidence(
            directory,
            pixel_pipeline_source_screenshots(
                args.application,
                updates.get("screenshots", []),
            ),
            direct_rgb_path,
            focused_rgb_path,
            pixel_error_limit(args.application, args.encoding),
            moving_content=args.application in MULTIWINDOW_HARDWARE_APPLICATIONS,
        )
        if (
            args.encoding == "rgb"
            and args.application == "zed"  # the only RGB application which animates by itself
            and not pixel_evidence["matching_server_frame"]
        ):
            sent_frame = sent_rgb_frame_evidence(directory, updates, direct_rgb_path, focused_rgb_path)
            pixel_evidence["sent_frame"] = sent_frame
            pixel_evidence["matching_server_frame"] = sent_frame is not None
        if source_viewport is not None:
            pixel_evidence["source_viewport_placement_logged"] = source_viewport[
                "placement_logged"
            ]
        hardware: dict[str, Any] = {
            "application": application_gpu,
            "render_node": render_node_name(args.render_node),
        }
        recovery = None
        if decoder_loss:
            recovery = decoder_recovery.evaluate(
                client_log=client_log,
                server_log=(directory / "server.stderr").read_text(encoding="utf-8", errors="replace"),
                server_info=(directory / "server-info-recovery.txt").read_text(encoding="utf-8"),
                packets=updates["updates"], window_id=xpra_wid, client_pid=client_pid,
            )
        if client_on_gpu:
            hardware["client_desktop"] = compositor
            hardware["client_graphics_process"] = client_graphics
        if args.encoding == "h264":
            hardware["server_vaapi_h264"] = bool(
                server_vainfo and "VAProfileH264" in server_vainfo.stdout
            )
        if args.encoding == "h264" and not decoder_loss:
            h264_production_updates = updates
            allow_alpha_gaps = False
            allow_lossless_rgb_edges = args.h264_client_policy == "adaptive-alpha"
            if args.h264_client_policy == "adaptive-alpha":
                if args.application in MULTIWINDOW_HARDWARE_APPLICATIONS:
                    h264_production_updates = hardware_h264_context_updates(
                        updates
                    ) or {
                        **updates,
                        "count": 0,
                        "encodings": [],
                        "updates": [],
                    }
                    allow_alpha_gaps = True
                else:
                    allow_alpha_gaps = True
                allow_lossless_rgb_edges = True
                hardware["h264_primary"] = h264_production_metrics(
                    args.application,
                    updates,
                )
            h264_hardware = h264_hardware_evidence(
                directory,
                h264_production_updates,
                history=updates,
                allow_alpha_gaps=allow_alpha_gaps,
                allow_lossless_rgb_edges=allow_lossless_rgb_edges,
                allow_terminal_server_frame=(
                    args.application in MULTIWINDOW_HARDWARE_APPLICATIONS
                ),
                allow_window_resize_gaps=(
                    args.application in MULTIWINDOW_HARDWARE_APPLICATIONS
                ),
            )
            hardware["h264_encode"] = h264_hardware["server"]
            hardware["h264_decode"] = h264_hardware["client"]
            hardware["h264_packet_chain"] = h264_hardware["packet_chain"]
            hardware["h264_production"] = h264_hardware["production"]
        classification = classify_boundaries(
            args=args,
            application_activity=application_activity,
            application_gpu=application_gpu,
            log_evidence=log_evidence,
            updates=updates,
            direct=direct_evidence,
            composited=focused_evidence["image"],
            source_image=source_image,
            codec_hardware=hardware,
            interaction=interaction,
            pixel_evidence=pixel_evidence,
            lifecycle=lifecycle,
            interaction_updates=interaction_updates,
            recovery=recovery,
            saved_updates=programs.saves_updates(scenario.name),
        )
        report = {
            "application": args.application,
            "application_activity": application_activity,
            "artifact_sha256": artifact_sha256(directory),
            "classification": classification,
            "client": {
                "alpha_disabled": scenario.disable_alpha,
                "clipboard_options": (
                    clipboard_cli_options("client", scenario.clipboard_policy)
                    if scenario.clipboard_policy is not None
                    else []
                ),
                "compositor": compositor,
                "network_options": client_network_options(args.network_profile),
                "os_release": operating_systems["client"],
                "version": versions["client"],
                "packages": package_evidence["client"],
            },
            "clipboard_policy": scenario.clipboard_policy,
            "desktop_teardown": desktop_teardown,
            "encoding": args.encoding,
            "h264_client_policy": args.h264_client_policy,
            "hardware": hardware,
            "interaction": interaction,
            "images": {
                "focused_screen_window": focused_screen,
                "root_crop": root_crop,
                "direct_window": direct,
                "pixel_pipeline": pixel_evidence,
                "root_after": root_after,
                "source": source_image,
                "source_viewport": source_viewport,
            },
            "lifecycle": lifecycle,
            "lifecycle_profile": args.lifecycle,
            "logs": log_evidence,
            "name": scenario.name,
            "network_profile": args.network_profile,
            "result": "completed",
            "server": {
                "clipboard_options": (
                    clipboard_cli_options("server", scenario.clipboard_policy)
                    if scenario.clipboard_policy is not None
                    else []
                ),
                "os_release": operating_systems["server"],
                "version": versions["server"],
                "packages": package_evidence["server"],
            },
            "updates": updates,
            "window": {
                "frame_outcome": frame_outcome,
                "geometry": geometry,
                "id": window_id,
                "xpra_id": xpra_wid,
                "title": window_title,
            },
        }
        if recovery is not None:
            report["decoder_recovery"] = recovery
        if interaction_window is not None:
            report["interaction_window"] = {
                "id": interaction_window[0],
                "title": interaction_window[1],
            }
            report["interaction_updates"] = interaction_updates
        (directory / "report.json").write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(
            f"RESULT {scenario.name}: {classification['appearance']}, "
            f"first boundary={classification['first_failed_boundary']}",
            flush=True,
        )
        return report
    except BaseException as error:
        report["failure"] = str(error)
        if group_order is not None and not workloads_exited:
            report["shutdown_fixture_failure"] = end_group_lease_after_failure(
                server, client, directory, lease_pid, lease_snapshot,
            )
        if ssh_transport and not workloads_exited:
            helper_cleanup = []
            for container, role, key in ((client, "client.ssh-master", "master"), (server, "server.sshd", "daemon")):
                try:
                    pid = ssh_transport[f"{key}_pid"]
                    if container_process_exists(container, pid):
                        stop_ssh_fixture(container, ssh_transport[f"{key}_before"], "TERM")
                    status = wait_for_process_exit(container, pid, directory, role)
                    helper_cleanup.append({"role": role, "status": status})
                except BaseException as fixture_error:  # noqa: BLE001
                    helper_cleanup.append({"role": role, "error": str(fixture_error)})
            report["ssh_fixture_failure_cleanup"] = helper_cleanup
        group_quiescent = True
        if group_order is not None and not workloads_exited:
            group_quiescence = quiesce_group_server_after_failure(server, directory)
            report["shutdown_fixture_quiescence"] = group_quiescence
            group_quiescent = bool(group_quiescence.get("quiescent"))
        if not workloads_exited:
            quiescence = quiesce_failed_workloads(
                (
                    ("client", client, client_pid),
                    ("server", server, server_pid),
                )
            )
            report["failure_quiescence"] = quiescence
            workloads_exited = bool(quiescence["passed"]) and group_quiescent
        (directory / "report.json").write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        raise
    finally:
        if workloads_exited and desktop_snapshots and desktop_teardown is None:
            try:
                desktop_teardown = stop_desktop_writers(client, directory, desktop_snapshots)
                report["desktop_teardown"] = desktop_teardown
            except BaseException as desktop_error:  # noqa: BLE001 - retain the original scenario failure
                report["desktop_teardown_error"] = str(desktop_error)
        artifact_collection: list[dict[str, str]] = []
        roles = {server: "server", client: "client"}
        for container in containers:
            if container in collected_containers:
                artifact_collection.append(
                    {"container": container, "status": "collected"}
                )
                continue
            if not workloads_exited:
                artifact_collection.append(
                    {
                        "container": container,
                        "status": "skipped-active-workload",
                    }
                )
                continue
            try:
                pull_all_container_artifacts(container, directory, roles[container])
                artifact_collection.append(
                    {"container": container, "status": "collected"}
                )
            except BaseException as collection_error:  # noqa: BLE001
                artifact_collection.append(
                    {
                        "container": container,
                        "error": str(collection_error),
                        "status": "collection-failed",
                    }
                )
        report["container_artifact_collection"] = artifact_collection
        cleanup: dict[str, Any] = {
            "containers": [],
            "kept": bool(args.keep_containers),
            "network": None,
            "passed": False,
        }
        if args.keep_containers:
            cleanup["containers"] = [
                {"name": container, "status": "kept"} for container in containers
            ]
            cleanup["network"] = {
                "name": network,
                "status": "kept" if network_created else "not-created",
            }
            print(
                f"Kept containers {server}, {client} and network {network}",
                flush=True,
            )
        else:
            for container in reversed(containers):
                role = "server" if container == server else "client"
                item = ledger["objects"][role]
                removal = remove_owned_podman_object(
                    "container",
                    container,
                    item["labels"],
                    item["id"] or None,
                )
                cleanup["containers"].append(removal)
                item["state"] = removal["status"]
                replace_private_json(ledger_path, ledger)
                EXEC_USERS.pop(container, None)
                SWAY_DISPLAYS.pop(container, None)
            if network_created:
                network_item = ledger["objects"]["network"]
                cleanup["network"] = remove_owned_podman_object(
                    "network",
                    network,
                    network_item["labels"],
                    network_item["id"] or None,
                )
                network_item["state"] = cleanup["network"]["status"]
                replace_private_json(ledger_path, ledger)
            else:
                cleanup["network"] = {"name": network, "status": "not-created"}
            cleanup["passed"] = all(
                item["status"] == "removed" for item in cleanup["containers"]
            ) and cleanup["network"]["status"] in {"removed", "not-created"}
        report["artifact_sha256"] = artifact_sha256(directory)
        report["cleanup"] = cleanup
        report["artifact_collection_passed"] = bool(artifact_collection) and all(
            item["status"] == "collected" for item in artifact_collection
        )
        report["result"] = "passed" if scenario_acceptance(report, cleanup) else "failed"
        (directory / "report.json").write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )


def main() -> int:
    if PIL.__version__ != EXPECTED_PILLOW_VERSION:
        raise LabFailure(
            f"Pillow {PIL.__version__} is installed; "
            f"the live harness requires {EXPECTED_PILLOW_VERSION}"
        )
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--encoding",
        choices=("rgb", "h264"),
        default="rgb",
        help="reviewed Xpra transport encoding; RGB is the strict default",
    )
    parser.add_argument(
        "--h264-client-policy",
        choices=ACCEPTANCE_POLICIES,
        default="strict",
        help="reviewed acceptance policy of the transport encoding",
    )
    parser.add_argument(
        "--selection",
        metavar="{cases,stacks}/SLUG",
        required=True,
        help="validated case or stack manifest to apply to the server image",
    )
    parser.set_defaults(source_variant=None)
    parser.add_argument(
        "--application",
        choices=APPLICATIONS,
        default="zed",
        help="remote application; actual Zed is the primary reproducer",
    )
    parser.add_argument(
        "--lifecycle",
        choices=LIFECYCLES,
        default="application-exit",
        help="Xpra lifecycle boundary exercised after presentation and input",
    )
    parser.add_argument(
        "--alpha-scenarios",
        choices=ALPHA_SCENARIOS,
        default="default",
        help="run the reviewed positive alpha scenario",
    )
    parser.add_argument(
        "--network-profile",
        choices=NETWORK_PROFILES,
        default=DEFAULT_NETWORK_PROFILE,
        help="tracked client-side network and quality profile",
    )
    parser.add_argument(
        "--zed-directory",
        type=Path,
        default=DEFAULT_ZED_DIRECTORY,
        help="host Zed application directory streamed read-only into the server",
    )
    parser.add_argument(
        "--render-node",
        type=render_node_argument,
        default=DEFAULT_RENDER_NODE,
        help=f"DRM render node passed to the server and, for H.264 and OpenGL, the client; {NO_RENDER_NODE!r} runs without a GPU",
    )
    parser.add_argument(
        "--libva-driver",
        default="radeonsi",
        help="VA-API driver used by the current AMD host",
    )
    parser.add_argument(
        "--skip-build",
        action="store_true",
        help="reuse images tagged for the current source commit",
    )
    parser.add_argument(
        "--keep-containers",
        action="store_true",
        help="keep disposable containers and networks for post-failure inspection",
    )
    parser.add_argument(
        "--state-root",
        type=Path,
        default=DEFAULT_STATE_ROOT,
        help=(
            f"external build-context and artifact root (default: {DEFAULT_STATE_ROOT})"
        ),
    )
    parser.add_argument(
        "--run-id",
        help="validated no-clobber result directory name supplied by a supervisor",
    )
    parser.add_argument("--bound-inputs", type=Path)
    parser.add_argument("--bound-input-manifest-sha256")
    parser.add_argument("--bound-input-tree-sha256")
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
        if args.selection != LIVE_SELECTION:
            raise ProfileError(f"all live tests require the complete {LIVE_SELECTION} queue")
    except ProfileError as error:
        raise LabFailure(str(error)) from error
    if args.selection is None:
        raise LabFailure("live acceptance requires one non-empty case or stack selection")
    if args.source_variant is not None:
        raise LabFailure("live acceptance does not support clean source variants")
    transport_encoding_options(args.encoding, args.h264_client_policy, client=True)
    static_cli_options("server", "base")
    static_cli_options("server", "lifecycle")
    static_cli_options("server", "diagnostics")
    static_cli_options("client", "base")
    static_cli_options("client", "diagnostics")
    for role in ("server", "client"):
        for policy in CLIPBOARD_POLICIES:
            clipboard_cli_options(role, policy)
        for scenario_name in programs.SCENARIOS:
            program_cli_options(role, scenario_name)
    client_network_options(args.network_profile)
    if args.run_id and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", args.run_id):
        raise LabFailure(f"invalid run ID: {args.run_id!r}")
    bound_values = (
        args.bound_inputs,
        args.bound_input_manifest_sha256,
        args.bound_input_tree_sha256,
    )
    if any(value is not None for value in bound_values) and not all(
        value is not None for value in bound_values
    ):
        raise LabFailure("bound live inputs require path, manifest digest, and tree digest")

    if shutil.which("podman") is None:
        raise LabFailure("podman is not available")
    require_render_node(args.render_node, args.encoding, args.h264_client_policy)
    if args.application == "zed" and args.bound_inputs is None:
        zed_binary = args.zed_directory / "libexec" / "zed-editor"
        if not zed_binary.is_file() or not os.access(zed_binary, os.X_OK):
            raise LabFailure(f"Zed executable is unavailable: {zed_binary}")
        zed_binary_sha256 = sha256_file(zed_binary)
    else:
        zed_binary = None
        zed_binary_sha256 = None

    if args.state_root.is_symlink():
        raise LabFailure(f"state root must not be a symlink: {args.state_root}")
    state_root = args.state_root.absolute()
    ensure_trusted_parent_directory(state_root.parent)
    ensure_private_directory(state_root, create=True)
    if args.run_id:
        result_name = args.run_id
    else:
        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        result_name = f"{timestamp}-{os.getpid()}"
    result_root = state_root / "live-results"
    ensure_private_directory(result_root, create=True)
    result_directory = result_root / result_name
    if args.bound_inputs is not None:
        if args.source_variant is not None:
            raise LabFailure("bound live inputs cannot use a source-variant alias")
        if args.bound_inputs != result_directory / "inputs":
            raise LabFailure("bound live input path does not match the supervised run")
        ensure_private_directory(result_directory)
        if {path.name for path in result_directory.iterdir()} != {"inputs"}:
            raise LabFailure("bound live result directory has unexpected pre-run content")
        bound = load_bound_inputs(
            args.bound_inputs,
            expected_manifest_sha256=args.bound_input_manifest_sha256,
            expected_tree_sha256=args.bound_input_tree_sha256,
        )
        snapshot = bound.snapshot
        server_context = bound.server_context
        client_context = bound.client_context
        server_selection = server_context.selection
        client_selection = client_context.selection
        input_manifest_sha256 = bound.input_manifest_sha256
        input_tree_sha256 = bound.input_tree_sha256
        zed_archive = bound.zed_archive
        zed_archive_sha256 = bound.zed_archive_sha256
        zed_binary_sha256 = bound.zed_binary_sha256
        keyboard_scenario = bound.keyboard_scenario
        keyboard_scenario_sha256 = bound.keyboard_scenario_sha256
        if args.selection != (None if server_selection.name == "master" else server_selection.name):
            raise LabFailure("bound live selection does not match the invocation")
        validate_live_profile_selection(
            application=args.application,
            lifecycle=args.lifecycle,
            encoding=args.encoding,
            h264_client_policy=args.h264_client_policy,
            alpha_scenarios=args.alpha_scenarios,
            selection=server_selection,
        )
        validate_endpoint_contexts(
            args.application,
            server_context,
            client_context,
        )
    else:
        server_selection = resolve_patch_selection(args.selection, args.source_variant)
        validate_live_profile_selection(
            application=args.application,
            lifecycle=args.lifecycle,
            encoding=args.encoding,
            h264_client_policy=args.h264_client_policy,
            alpha_scenarios=args.alpha_scenarios,
            selection=server_selection,
        )
        client_selection = client_selection_for_application(
            args.application,
            server_selection,
        )
        keyboard_scenario_input = (
            selected_keyboard_scenario(server_selection)
            if args.application == "keyboard"
            else None
        )
        keyboard_scenario = (
            keyboard_scenario_input[1] if keyboard_scenario_input else None
        )
        keyboard_scenario_sha256 = (
            keyboard_scenario_input[2] if keyboard_scenario_input else None
        )
        snapshot = create_source_snapshot(state_root)
        server_context = prepare_build_context(
            state_root,
            snapshot,
            server_selection,
            package_runs=configured_package_runs(),
        )
        client_context = server_context
        validate_endpoint_contexts(
            args.application,
            server_context,
            client_context,
        )
        result_directory.mkdir(mode=0o700, exist_ok=False)
        ensure_private_directory(result_directory)
        input_manifest_sha256, zed_archive, zed_archive_sha256 = snapshot_build_inputs(
            result_directory,
            snapshot,
            server_context,
            client_context,
            args.zed_directory if args.application == "zed" else None,
            keyboard_scenario=keyboard_scenario_input,
            zed_binary_sha256=zed_binary_sha256,
        )
        if zed_binary is not None and sha256_file(zed_binary) != zed_binary_sha256:
            raise LabFailure("Zed executable changed while its payload was frozen")
        input_tree_sha256 = tree_sha256(result_directory / "inputs")
    if (args.application == "keyboard") != (keyboard_scenario is not None):
        raise LabFailure("frozen live inputs have the wrong keyboard scenario payload")
    if (keyboard_scenario is None) != (keyboard_scenario_sha256 is None):
        raise LabFailure("frozen keyboard scenario provenance is incomplete")
    input_manifest_path = result_directory / "inputs" / "manifest.json"
    ensure_private_regular_file(input_manifest_path)
    if sha256_file(input_manifest_path) != input_manifest_sha256:
        raise LabFailure("frozen live input manifest changed before use")
    try:
        input_provenance = json.loads(input_manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise LabFailure("frozen live input manifest is invalid JSON") from error
    if not isinstance(input_provenance, dict) or input_provenance.get("schema") != 2:
        raise LabFailure("frozen live input manifest has an unsupported schema")
    args.package_provenance = input_provenance["packages"]
    commit = snapshot.commit
    server_context_digest = server_context.digest
    client_context_digest = client_context.digest
    selection_tag = re.sub(r"[^a-z0-9_.-]+", "-", server_selection.name).strip("-")
    server_suffix = f"{commit[:12]}-{selection_tag}-{server_context_digest[:12]}"
    client_selection_tag = re.sub(
        r"[^a-z0-9_.-]+",
        "-",
        client_selection.name,
    ).strip("-")
    client_suffix = (
        f"{commit[:12]}-{client_selection_tag}-{client_context_digest[:12]}"
    )
    server_image = workspace.image_name("xpra-fork-maintenance-live-server", server_suffix)
    client_image = workspace.image_name("xpra-fork-maintenance-live-client", client_suffix)
    # what the builds of this run returned; a tag can move to an image of another run meanwhile
    image_ids = {"server": server_image, "client": client_image}
    if not args.skip_build:
        for target, image, context in (
            ("server", server_image, server_context),
            ("client", client_image, client_context),
        ):
            if found := present_image(
                image, role=f"{target}-image", base=system_image(context.manifest, target),
                source_commit=commit, context_digest=context.digest,
            ):
                print(f"using the present {target} image {found}", flush=True)
                image_ids[target] = found
                continue
            iidfile = result_directory / f"{target}.iid"
            build_command = [
                *workspace.create("build", workspace.labels("live", more={
                    "context": context.digest, "role": f"{target}-image", "source": commit,
                })),
                "--iidfile",
                str(iidfile),
                "--target",
                target,
                "--build-arg",
                f"XPRA_COMMIT={commit}",
                "--build-arg",
                f"XPRA_SELECTION={context.selection.name}",
                *downloads.build_options(),
                *system_build_arguments(context.manifest),
                "--tag",
                image,
                "-",
            ]
            if context.archive_sha256 is None:
                stream_build_context(build_command, context.path)
            else:
                stream_bound_build_context(build_command, context)
            image_ids[target] = iidfile.read_text(encoding="ascii").strip()
            iidfile.unlink()
    else:
        run(["podman", "image", "exists", server_image])
        run(["podman", "image", "exists", client_image])
    image_inspections = {
        "server": inspect_maintenance_image(
            image_ids["server"],
            role="server-image",
            source_commit=commit,
            context_digest=server_context_digest,
        ),
        "client": inspect_maintenance_image(
            image_ids["client"],
            role="client-image",
            source_commit=commit,
            context_digest=client_context_digest,
        ),
    }
    patch_manifest = server_context.manifest.get("patches")
    patch_series = server_context.manifest.get("patch_series")
    if not isinstance(patch_manifest, dict) or not isinstance(patch_series, list):
        raise LabFailure("server build context has invalid patch provenance")
    if tree_sha256(result_directory / "inputs") != input_tree_sha256:
        raise LabFailure("frozen live inputs changed before scenario execution")

    if args.application == "clipboard":
        scenarios = [
            Scenario(f"clipboard-{policy}", False, policy)
            for policy in CLIPBOARD_POLICIES
        ]
    else:
        scenarios = [
            Scenario(name, disable_alpha)
            for name, disable_alpha in scenario_specs(
                alpha_scenarios=args.alpha_scenarios,
                lifecycle=args.lifecycle,
                application=args.application, encoding=args.encoding, policy=args.h264_client_policy,
            )
        ]
    aggregate: dict[str, Any] = {
        "application": args.application,
        "encoding": args.encoding,
        "h264_client_policy": args.h264_client_policy,
        "lifecycle_profile": args.lifecycle,
        "network_profile": args.network_profile,
        "invocation": {
            "alpha_scenarios": args.alpha_scenarios,
            "application": args.application,
            "encoding": args.encoding,
            "h264_client_policy": args.h264_client_policy,
            "job_id": os.environ.get("XPRA_FORK_JOB_ID"),
            "lifecycle": args.lifecycle,
            "libva_driver": args.libva_driver,
            "network_profile": args.network_profile,
            "render_node": render_node_name(args.render_node),
            "run_id": result_name,
            "selection": server_selection.name,
            "source_variant_alias": args.source_variant,
            "state_root": str(state_root),
        },
        "images": {
            "client": {
                "build_context_sha256": client_context_digest,
                "id": image_inspections["client"]["id"],
                "labels": image_inspections["client"]["labels"],
                "selection": client_selection.name,
                "tag": client_image,
            },
            "server": {
                "build_context_sha256": server_context_digest,
                "id": image_inspections["server"]["id"],
                "labels": image_inspections["server"]["labels"],
                "selection": server_selection.name,
                "tag": server_image,
            },
        },
        "result": "failed",
        "scenarios": [],
        "source": {
            "analysis_pillow_version": PIL.__version__,
            "analysis_python_version": sys.version.split()[0],
            "archive_sha256": snapshot.archive_sha256,
            "commit": commit,
            "harness_sha256": harness_sha256(),
            "input_manifest_sha256": input_manifest_sha256,
            "input_provenance": input_provenance,
            "input_tree_sha256": input_tree_sha256,
            "patches": patch_manifest,
            "patch_series": patch_series,
            "selection": {
                "case_slugs": server_selection.case_slugs,
                "digest": server_selection.digest,
                "kind": server_selection.kind,
                "name": server_selection.name,
                "required_gates": server_selection.required_gates,
                "resolution": server_context.resolution,
                "selector_digests": dict(server_selection.selector_digests),
                "selectors": server_selection.selectors,
            },
            "fork_master": commit,
            "supervisor_sha256": sha256_file(INFRA_ROOT / "job.py"),
            "background_supervisor_sha256": sha256_file(BACKGROUND_SUPERVISOR),
            "workflow_sha256": snapshot.workflow_sha256,
            "zed_sha256": zed_binary_sha256,
            "zed_archive_sha256": zed_archive_sha256,
        },
    }
    try:
        for scenario in scenarios:
            aggregate["scenarios"].append(
                run_scenario(
                    args,
                    scenario,
                    commit=commit,
                    run_id=result_directory.name,
                    server_context_digest=server_context_digest,
                    client_context_digest=client_context_digest,
                    server_image_id=image_inspections["server"]["id"],
                    client_image_id=image_inspections["client"]["id"],
                    result_directory=result_directory,
                    keyboard_scenario=keyboard_scenario,
                    keyboard_scenario_sha256=keyboard_scenario_sha256,
                    zed_archive=zed_archive,
                    zed_archive_sha256=zed_archive_sha256,
                )
            )
        aggregate["scenario_report_sha256"] = {
            scenario.name: sha256_file(result_directory / scenario.name / "report.json")
            for scenario in scenarios
        }
        appearances = {
            report["name"]: report["classification"]["appearance"]
            for report in aggregate["scenarios"]
        }
        passed = all(report.get("result") == "passed" for report in aggregate["scenarios"])
        aggregate["comparison"] = {
            "all_scenarios_rendered": bool(appearances)
            and all(appearance == "rendered" for appearance in appearances.values()),
            "appearances": appearances,
            "clipboard_policies": (
                {
                    report["name"]: report["clipboard_policy"]
                    for report in aggregate["scenarios"]
                }
                if args.application == "clipboard"
                else {}
            ),
            "lifecycle": args.lifecycle,
        }
        aggregate["result"] = "passed" if passed else "failed"
        if tree_sha256(result_directory / "inputs") != input_tree_sha256:
            raise LabFailure("frozen live inputs changed during scenario execution")
        (result_directory / "report.json").write_text(
            json.dumps(aggregate, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        outcome = "PASS" if passed else "FAIL"
        print(
            f"{outcome}: diagnostic evidence written to {result_directory}", flush=True
        )
        return 0 if passed else 1
    except BaseException as error:  # noqa: BLE001
        aggregate["failure"] = str(error)
        (result_directory / "report.json").write_text(
            json.dumps(aggregate, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(f"FAIL: {error}", file=sys.stderr, flush=True)
        print(f"Partial evidence: {result_directory}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
