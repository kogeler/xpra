#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""Account for every error and warning which the peers of a live run logged.

A passing scenario can still leave an error behind in a log. Every such line is
either explained below, or it keeps the live suite from being accepted.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass


TIMESTAMP = rb"(?:\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3} )?"
# xpra's log format has no level: its errors and warnings are recognized by how the
# message starts. An indented line continues the message above it.
DIAGNOSTIC = re.compile(
    rb"(?im)^(?:"
    + TIMESTAMP + rb"(?P<xpra>(?:error|warning)\b[^\r\n]*)"
    rb"|(?P<glib>\([^()\r\n]+:\d+\): (?:[\w.-]+-)?(?:WARNING|CRITICAL|ERROR) \*\*:[^\r\n]*)"
    rb"|\d\d:\d\d:\d\d\.\d{3} (?P<wlroots>\[ERROR\] [^\r\n]*)"
    rb"|(?P<python>[^\s:][^:\r\n]*:\d+: \w*Warning: [^\r\n]*)"
    rb"|(?P<library>(?:lib[\w-]+|[\w.-]+:) (?:error|warning)\b[^\r\n]*)"
    rb")",
)
MASKS = (
    # a quoted value may be clipboard text:
    (re.compile(r"(?<!\w)'[^']*'|\"[^\"]*\""), "'...'"),
    (re.compile(r"0x[0-9a-fA-F]+|\d+"), "N"),
)
TEXT_LIMIT = 160


@dataclass(frozen=True)
class Explained:
    """One diagnostic which a positive live run is expected to log, and why."""

    text: str       # regular expression, matched from the start of the message
    source: str     # regular expression for the whole "<scenario>/<log file>"
    reason: str


GUI_CLIENT = r".*/client(\.churn-\d+|\.second)?\.stdout"
# these clients use the second display of the lab, which has no compositor
SECOND_DISPLAY = r"(ssh-detach-churn-\d+/client\.churn-\d+|program-(layouts|frames)/client\.second)\.stdout"
# only the processes which podman starts keep the group of the render node, the user manager does not
USER_SERVICE = r"ssh-detach-persistent-\d+/server\.stderr"
NO_GPU = r"ssh-group-[a-z-]+-\d+/server\.stderr"
ANY_SERVER = r".*/server\.stderr"


def no_gpu_reports(source: str, reason: str) -> tuple[Explained, ...]:
    """What a server and its libraries say when there is no render node."""
    return (
        Explained(r"Warning: no DRM render node found for wayland GPU renderer", source, reason),
        Explained(r"\[ERROR\] \[render/wlr_renderer\.c:\d+\] drmGetDevices2 failed: No such file or directory", source, reason),
        Explained(r"Error querying drm devices: -2", source, reason),
    )


# for a run with RENDER_NODE=none, and for no other one:
WITHOUT_RENDER_NODE = (
    *no_gpu_reports(ANY_SERVER, "the run was started without a render node on purpose"),
    Explained(
        r"MESA(-EGL)?: (warning|error): (failed to get driver name for fd -1|MESA-LOADER: failed to retrieve device information"
        r"|ZINK: failed to choose pdev|egl: failed to create dri2 screen)",
        r"program-(fullscreen|gpu)/server\.stderr",
        "the game asks Mesa for a GPU before it draws into memory",
    ),
)
EXPLAINED = (
    *no_gpu_reports(NO_GPU, "the runner gives these containers no render node"),
    Explained(
        r"Warning: cannot disable 'mmap' feature", GUI_CLIENT,
        "--minimal turns the feature off after the command line parser has imported the module",
    ),
    Explained(
        r"Warning: gnome input sources requires the python dbus bindings", GUI_CLIENT,
        "--minimal turns the dbus feature off, and the keyboard code probes it",
    ),
    Explained(
        r"Warning: ignoring invalid monitor \d+ refresh-rate: value is outside the range", GUI_CLIENT,
        "the virtual X11 display of the client has no refresh rate",
    ),
    Explained(
        r"Warning: dropping clipboard targets not allowed by the 'clipboard-targets' option",
        r"clipboard-[^/]+/server\.stderr",
        "the GTK fixture offers its private rich text format, which the default policy drops",
    ),
    Explained(
        r"Warning: using '/run/user/\d+' as XDG_RUNTIME_DIR",
        r"ssh-[^/]+/client(\.churn-\d+)?(\.detach)?\.stderr",
        "the proxy command runs in an ssh session of a container, which no login manager prepares",
    ),
    Explained(
        r"Warning: cannot handle window transparency", SECOND_DISPLAY,
        "the display has no compositor, so the client uses opaque windows",
    ),
    Explained(
        r"Warning: window 0x[0-9a-f]+ changed its transparency attribute", SECOND_DISPLAY,
        "the opaque window of a display without compositor receives the metadata of a transparent one",
    ),
    Explained(
        r"\(churn_fixture\.py:\d+\): dbind-WARNING \*\*: [\d:.]+: AT-SPI: Error retrieving accessibility bus address",
        r"ssh-detach-churn-\d+/server\.churn-fixture\.stderr",
        "the container of the fixture has no accessibility bus",
    ),
    Explained(
        r"Warning: too many notifications, some have been dropped", r"ssh-detach-churn-\d+/client(\.churn-\d+)?\.stdout",
        "the fixture sends 40 in 10 seconds and the client shows 20: one which stays for longer than 5 seconds drops some",
    ),
    Explained(
        r"Warning: failed to open DRM render node '[^']+': \[Errno 13\] Permission denied", USER_SERVICE,
        "the service of the systemd user manager has no access to the render node",
    ),
    Explained(
        r"Warning: failed to create GLES2 renderer for DRM render node '[^']+'", USER_SERVICE,
        "the service of the systemd user manager has no access to the render node",
    ),
    Explained(
        r"\[ERROR\] \[render/wlr_renderer\.c:\d+\] Failed to open '/dev/dri/[^']+': Permission denied", USER_SERVICE,
        "wlroots' own report of the refused render node",
    ),
    Explained(
        r"Error releasing the dbus notification forwarder:", r"ssh-group-(together|bus-first)-\d+/server\.stderr",
        "the scenario stops the bus before the server or together with it",
    ),
    Explained(
        r"Warning: only one video encoder is enabled: (libva|x264)$", r".*/server\.stderr",
        "the transport selects this encoder on purpose, so that nothing else can encode",
    ),
    Explained(
        r"Warning: only one video encoder is enabled: (vpx|webp)$", r"program-odd-(vp9|webp)/server\.stderr",
        "the scenarios are about encoders which accept odd sizes",
    ),
    Explained(
        r"Warning: only a few encodings are enabled: webp, rgb$", r"program-odd-webp/(server|client)\.stderr",
        "the scenario leaves WebP alone in the place of the video encoder",
    ),
    Explained(
        r"Warning: OpenGL-accelerate is missing", r".*/client\.stdout",
        "an optional accelerator, which the package does not depend on",
    ),
    Explained(
        r"Warning: decoder libva does not support 'h264': live fixture permanently lost H\.264 decoder",
        r"decoder-loss/client\.stdout",
        "the fixture of this scenario takes the decoder away",
    ),
    Explained(
        r"Warning: client does not support any csc modes with h264 on window 0x[0-9a-f]+", r"decoder-loss/server\.stderr",
        "the client has reported the decoder which the fixture took away",
    ),
    # the classification of this scenario requires that no other encoding fails, and that these frames end:
    Explained(
        r"Error: invalid encoding: 'h264'$", r"decoder-loss/client\.stdout",
        "several frames can be on their way when the decoder is lost",
    ),
    Explained(
        r"Warning: client decoding error:$", r"decoder-loss/server\.stderr",
        "the answer to each of these frames",
    ),
    Explained(
        r"Warning: long timer waiting time,", r"program-(stalled|mmap)/client\.stdout",
        "the scenario stops the client for several seconds",
    ),
    Explained(
        r"Warning: delayed region timeout", r"program-(stalled|mmap)/server\.stderr",
        "the client is stopped for longer than the server waits for its answers",
    ),
    Explained(
        r"Warning: mmap area is full!", r"program-mmap/server\.stderr",
        "the scenario is about this: the client is stopped while the programs draw",
    ),
    Explained(
        r"<frozen importlib\._bootstrap>:\d+: RuntimeWarning: Your system is avx2 capable but pygame",
        r"program-(fullscreen|gpu)/server\.stderr",
        "the game's own output, about the pygame build of the distribution",
    ),
)


@dataclass
class Diagnostic:
    """One message of one kind of log; the place is where it was first seen."""

    text: str
    source: str
    line: int
    count: int = 0
    logs: int = 0

    def __str__(self) -> str:
        repeated = f" ({self.count} times in {self.logs} logs)" if self.count > 1 else ""
        return f"{self.source}:{self.line}: {self.text}{repeated}"


def is_explained(message: str, source: str, table: Iterable[Explained] = EXPLAINED) -> bool:
    return any(re.match(entry.text, message) and re.fullmatch(entry.source, source) for entry in table)


def masked(message: str) -> str:
    for pattern, replacement in MASKS:
        message = pattern.sub(replacement, message)
    return message[:TEXT_LIMIT]


def messages(content: bytes) -> Iterator[tuple[int, str]]:
    line, position = 1, 0
    for match in DIAGNOSTIC.finditer(content):
        line += content.count(b"\n", position, match.start())
        position = match.start()
        yield line, match[match.lastgroup].decode("utf-8", errors="replace").rstrip()


def unexplained(logs: Iterable[tuple[str, str, bytes]], table: Iterable[Explained] = EXPLAINED) -> list[Diagnostic]:
    """The diagnostics without an explanation, one entry for each text and kind of log."""
    found: dict[tuple[str, str], Diagnostic] = {}
    for scenario, filename, content in logs:
        source = f"{scenario}/{filename}"
        seen = set()
        for line, message in messages(content):
            if is_explained(message, source, table):
                continue
            key = (masked(filename), masked(message))
            entry = found.setdefault(key, Diagnostic(key[1], source, line))
            entry.count += 1
            entry.logs += key not in seen
            seen.add(key)
    return list(found.values())


def main(argv: list[str]) -> int:
    # imported here: the suite itself uses this module
    import job
    import suite

    if len(argv) != 1:
        print("usage: log_audit.py RUN", file=sys.stderr)
        return 2
    try:
        report = job.result_path(job.validate_name(argv[0]))
        found = suite.unexplained_diagnostics(argv[0], job.sha256_file(report))
    except (job.JobError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    for text in found:
        print(text)
    print(f"unexplained_diagnostics={len(found)}")
    return int(bool(found))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
