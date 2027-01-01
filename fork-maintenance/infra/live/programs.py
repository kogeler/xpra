# Copyright (C) 2026 kogeler
"""Decide from retained artifacts whether ordinary programs work through Xpra.

Each scenario runs one program of `program_fixture.py`. The client window is compared with the
picture which that program has drawn, computed here from its own event stream.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops

import program_fixture as fixture
from live_config import PROGRAM_SCENARIOS

EVENTS_ARTIFACT = fixture.EVENTS_ARTIFACT.name
INTERVALS_ARTIFACT = "program-intervals.json"
PICTURES_ARTIFACT = "program-pictures.json"
STATES_ARTIFACT = "program-states.json"
TYPED_ARTIFACT = "program-typed.json"
FRAMES_ARTIFACT = "program-frames.json"
STALLS_ARTIFACT = "program-stalls.json"
PHASES_ARTIFACT = "program-phases.json"
# the logs of the second client of `typing` and `frames`:
SECOND_CLIENT = "client.second"
MAX_EVENTS_BYTES = 256 * 1024
MIN_SHOWN_DRAWS = 10
# `movie` is captured as often as possible for `PICTURES_SECONDS`, and the client must show at least one
# in `FRAMES_PER_PICTURE` of the frames which the program has drawn meanwhile:
PICTURES_SECONDS = 5
FRAMES_PER_PICTURE = 3
# who acts on the window of `states`, what they do, and how the client shows it afterwards:
# the program answers to keys, and decides from the state which it has been told.
# Each group starts with a normal window, also when the previous one has gone wrong.
STATE_STEPS = {
    "maximize": (
        ("program", "start", "maximized"),
        ("user", "unmaximize", "normal"),
        # a toggle can be right once by accident:
        ("program", "n", "normal"),
        ("program", "n", "normal"),
        ("program", "m", "maximized"),
        ("program", "m", "normal"),
        ("user", "maximize", "maximized"),
        ("program", "m", "normal"),
    ),
    "fullscreen": (
        ("program", "f", "fullscreen"),
        ("user", "unfullscreen", "normal"),
        ("program", "f", "fullscreen"),
        ("program", "f", "normal"),
        ("user", "fullscreen", "fullscreen"),
        ("program", "f", "normal"),
    ),
    "minimize": (
        ("program", "i", "minimized"),
        ("user", "restore", "normal"),
        ("program", "i", "minimized"),
        ("user", "restore", "normal"),
        ("program", "d", "minimized"),
        ("user", "restore", "normal"),
    ),
}
# the X11 layouts of the two clients of `typing`: together they are the four which a keymap can hold
CLIENT_LAYOUTS = {"first": ("us", "ru"), "second": ("de", "fr")}
# who types, in which of its own layouts, on which key, and the letter which that key has there.
# The second client attaches before its first key:
TYPING_STEPS = (
    ("first", "ru", 24, "й"),
    ("second", "de", 47, "ö"),
    ("second", "fr", 11, "é"),
    ("first", "ru", 24, "й"),
    ("first", "us", 24, "q"),
)
# who draws the frame of the windows of `frames`, and what a user sees: the window which GTK decorates
# itself has no frame of the client. The keys change the mind of the program about its window `undecided`:
# the mode which it has to be told then, and whether the client draws the frame.
FRAMED = {"gtk": False, "undecided": True, "server": True, "client": False, "late": True}
FRAME_STEPS = (
    ("c", "client", False),
    ("s", "server", True),
    ("c", "client", False),
    ("n", "server", True),
    ("d", "", False),
)
# a title bar is higher than any border:
MIN_TITLE_BAR = 10
# where the user clicks into the window `server`, relative to its picture, not to its title bar:
FRAME_CLICKS = ((20, 30), (250, 200))
# whose window the user closes, and how often the program is asked then: the first two are refused.
# The second client is not allowed to close anything.
FRAME_CLOSES = (("first", "client", 1), ("first", "client", 2), ("first", "server", 1), ("second", "late", 0), ("first", "late", 1))
# where the windows of `windows` are on the screen, side by side also when `main` is larger:
WINDOW_PLACES = {"main": (100, 100), "second": (100, 800), "glass": (1000, 150)}
# there the coloured part of `main` is behind the transparent column of `glass` and nothing behind the other ones,
# and then its white part is behind all of them:
GLASS_OVER_MAIN = {"glassnoise": (640, 150), "glasswhite": (340, 380)}
# where the user opens the menu, in `main`, and which item is chosen:
MENU_PLACE, MENU_CHOICE = (200, 150), 1
# the user makes `main` larger and smaller:
WINDOW_RESIZES = ((820, 620), (420, 360))
THIN_LINES = 10
# the client shows the still picture of `odd`, then the encoding is changed to video, then the program draws again:
ODD_PHASES = ("still", "stream", "step")
# the one which has the first video frame of the window: VP9 and WebP are used for a still picture too, H.264 is not
FIRST_VIDEO_PHASE = {"program-odd-h264": "step", "program-odd-vp9": "stream", "program-odd-webp": "stream"}
# a whole frame of VP9 is lossy, also at the edges:
EDGE_TOLERANCE = 32
# for how many seconds the client is stopped while `burst` draws, each time:
# the last one is longer than the server waits before it gives up an update which is late.
STALLS = {"program-stalled": (4, 12), "program-mmap": (*(4, ) * 10, 12)}
# how long `burst` draws before the client is stopped, and again before it pauses while the client is stopped:
STALL_DRAWING_SECONDS = 1
# before that, `burst` keeps drawing while the client stops and continues this often, for so many seconds each:
HICCUPS, HICCUP_SECONDS = 30, (0.3, 0.1)
# the shared memory of `program-mmap`, which holds 8 pictures of `burst`:
MMAP_SIZE = 256 * 1024 * 1024
# what a client accepts until it knows the size of the screens: an update of `large` has to be larger
INITIAL_PACKET_LIMIT = 16 * 1024 * 1024
WEBSOCKET_ATTACHED = b"Attached to websocket server at ws://"
GAME_UPDATES = 2
CLIENT_DRAW_RE = re.compile(rb"process_draw: +(?P<bytes>[0-9]+) .* for window +(?P<wid>[0-9]+), ")
VIDEO_DRAW = b"using   h264 encoding"
# only the encoder of a stream counts the pictures of WebP:
VIDEO_DRAW_RE = re.compile(rb"process_draw: [^\n]* for window +(?P<wid>[0-9]+), [^\n]*using +(?:(?:h264|vp9) encoding"
                           rb"|webp encoding [^\n]*'frame': [0-9])")
# an update in the shared memory, and the acknowledgement which the client sends when it has painted it:
MMAP_DRAW_RE = re.compile(rb"process_draw: [^\n]* for window +(?P<wid>[0-9]+), sequence +(?P<sequence>[0-9]+), [^\n]* using +mmap encoding"
                          rb"[^\n]*'chunks': \((?P<chunks>(?:\([0-9]+, [0-9]+\)(?:, |,)?)+)\)")
DRAW_ACK_RE = re.compile(rb"sending ack: \('window-ack', (?P<wid>[0-9]+), [0-9]+, [0-9]+, (?P<sequence>[0-9]+), ")
WINDOW_FRAME_RE = re.compile(rb"get_client_window_class\(.*'decorations': (?P<framed>True|False).*'title': '"
                             + fixture.FRAME_TITLE.encode() + rb"(?P<name>[a-z]+)'")
WINDOW_CREATED = b" make_new_window("
# the decode thread installs its filter once it has loaded every codec:
CODECS_LOADED = b" seccomp installed=True"
# what the OpenGL backing of a window logs when it takes pixels, and when it has shown them:
OPENGL_PAINT_RE = re.compile(rb"GLDrawingArea\((?P<wid>[0-9]+), [^\n]*?\)\.do_paint_rgb\(rgb")
OPENGL_PRESENT_RE = re.compile(rb"GLDrawingArea\((?P<wid>[0-9]+), [^\n]*?\)\.do_present_fbo\(\) done")
CAIRO_PAINT = b"cairo._do_paint_rgb"
COMMIT_RE = re.compile(r"commit wid (?P<wid>[0-9]+) mapped=True, size=\((?P<width>[0-9]+), (?P<height>[0-9]+)\)")
# flat areas of `game`, away from every edge, relative to its picture:
GAME_POINTS = ((600, 100), (450, 200), (100, 450), (300, 400), (440, 400), (500, 420))


@dataclass(frozen=True)
class ProgramScenario:
    program: str
    checks: tuple[str, ...]


COMMON_CHECKS = ("events_complete", "no_encode_error", "no_decode_error")
SCENARIOS = {
    "program-minimized": ProgramScenario("animation", (
        *COMMON_CHECKS, "drawn_while_shown", "nothing_sent_while_minimized", "application_kept_drawing",
        "drawn_after_restore", "final_picture_exact",
    )),
    "program-fullscreen": ProgramScenario("game-fullscreen", (
        *COMMON_CHECKS, "surface_fills_the_client_window", "first_picture_shown", "each_partial_update_shown",
    )),
    "program-states": ProgramScenario("states", (
        *COMMON_CHECKS, *(f"{group}_steps_right" for group in STATE_STEPS), "drawn_after_restore",
    )),
    "program-gpu": ProgramScenario("game", (
        *COMMON_CHECKS, "gpu_buffer_used", "first_picture_exact", "each_update_exact",
    )),
    "program-attach": ProgramScenario("movie", (
        *COMMON_CHECKS, "window_before_codecs", "video_used", "picture_keeps_moving", "final_picture_exact",
    )),
    "program-video": ProgramScenario("player", (
        *COMMON_CHECKS, "video_used", "each_thin_line_shown",
    )),
    **{name: ProgramScenario("odd", (
        *COMMON_CHECKS, "one_first_video_frame", *(f"{phase}_edges_shown" for phase in ODD_PHASES),
    )) for name in FIRST_VIDEO_PHASE},
    "program-paste": ProgramScenario("editor", (
        *COMMON_CHECKS, "large_text_pasted_whole",
    )),
    "program-layouts": ProgramScenario("typing", (
        *COMMON_CHECKS, "typed_alone", "second_client_typed", "first_client_still_types",
    )),
    "program-frames": ProgramScenario("frames", (
        *COMMON_CHECKS, "frames_known_from_the_start", "frames_as_negotiated", "frame_follows_each_change", "framed_picture_exact", "clicks_arrive_in_place",
        "later_client_shows_the_frames", "close_requests_arrive", "refused_window_stays", "readonly_client_closes_nothing",
    )),
    "program-large": ProgramScenario("large", (
        *COMMON_CHECKS, "websocket_used", "large_update_received", "first_picture_exact",
    )),
    "program-stalled": ProgramScenario("burst", (
        *COMMON_CHECKS, "client_stopped_while_drawing", "last_pictures_exact", "other_windows_exact", "shared_memory_not_used",
    )),
    "program-mmap": ProgramScenario("burst", (
        *COMMON_CHECKS, "client_stopped_while_drawing", "last_pictures_exact", "other_windows_exact", "shared_memory_used",
        "wrapped_while_unread", "unread_pictures_kept", "server_gave_up_an_update",
    )),
    "program-windows": ProgramScenario("windows", (
        *COMMON_CHECKS, "every_window_painted_with_opengl", "first_pictures_exact", "transparency_exact",
        "each_update_exact", "menu_exact", "menu_item_chosen", "nothing_left_of_the_menu",
        "each_size_exact", "other_windows_unchanged",
    )),
}
# on a computer without a GPU the program draws into ordinary memory, and everything else stays the same:
WITHOUT_GPU = {"gpu_buffer_used": "memory_buffer_used"}
if set(SCENARIOS) != set(PROGRAM_SCENARIOS):
    raise RuntimeError("the program scenarios and their transports differ")


def check_names(name: str, *, gpu: bool = True) -> tuple[str, ...]:
    names = SCENARIOS[name].checks
    return names if gpu else tuple(WITHOUT_GPU.get(check, check) for check in names)


def saves_updates(name: str) -> bool:
    """Whether the server of this scenario writes its updates to files, which it can only do for a single client."""
    # the files would slow down `burst`, whose updates have to fill the shared memory
    return not has_second_client(name) and name not in STALLS


def has_second_client(name: str) -> bool:
    return PROGRAM_SCENARIOS.get(name) == "shared"


def load_events(path: Path) -> list[dict[str, Any]]:
    """Return the collected event stream of the fixture."""
    return parse_events(path.read_bytes())


def parse_events(raw: bytes) -> list[dict[str, Any]]:
    """Return the fixture's ordered event stream, or raise ValueError."""
    if not raw or len(raw) > MAX_EVENTS_BYTES or not raw.endswith(b"\n"):
        raise ValueError("program events are missing, truncated or too large")
    events = [json.loads(line) for line in raw.decode("utf-8").splitlines()]
    previous = 0
    for index, event in enumerate(events):
        if (not isinstance(event, dict) or event.get("schema") != 1 or event.get("seq") != index
                or type(event.get("monotonic_ns")) is not int or event["monotonic_ns"] < previous
                or not isinstance(event.get("event"), str)):
            raise ValueError(f"invalid program event {index}")
        previous = event["monotonic_ns"]
    return events


def gtk_picture(program: str, frame: int, lines: int) -> Image.Image:
    """The picture which `animation`, `movie`, `large`, `burst`, `odd` or `player` draws for this frame."""
    size = {"animation": fixture.SIZE, "large": fixture.LARGE_SIZE, "burst": fixture.BURST_SIZE,
            "odd": fixture.ODD_SIZE}.get(program, fixture.GAME_SIZE)
    image = Image.new("RGB", size, (255, 255, 255))

    def paint(colour, x: int, y: int, w: int, h: int) -> None:
        image.paste(colour, (x, y, x + w, y + h))
    fixture.noise(paint, frame, size[0], fixture.VIDEO_HEIGHT if program == "player" else size[1])
    for i in range(lines):
        paint((0, 0, 0), fixture.LINE_X + fixture.LINE_STEP * i, fixture.LINE_Y, 1, fixture.LINE_HEIGHT)
    if program == "odd":
        fixture.paint_edges(paint, frame)
    return image


def game_picture(count: int) -> Image.Image:
    """The picture which `game` shows after this many updates of its counter."""
    image = Image.new("RGB", fixture.GAME_SIZE, fixture.BACKGROUND)

    def paint(colour, x: int, y: int, w: int, h: int) -> None:
        image.paste(colour, (x, y, x + w, y + h))
    fixture.noise(paint, 1, 400, 330)
    if count:
        paint(fixture.BOX_COLOURS[count % 2], *fixture.BOX)
    return image


def rgba_picture(size: tuple[int, int], draw) -> Image.Image:
    """A picture with alpha as Wayland and X11 hold it: the colours are multiplied by it."""
    image = Image.new("RGBA", size, (0, 0, 0, 0))

    def paint(colour, x: int, y: int, w: int, h: int) -> None:
        *rgb, alpha = (*colour, 255)[:4]
        image.paste((*(round(value * alpha / 255) for value in rgb), alpha), (x, y, x + w, y + h))
    draw(paint)
    return image


def window_picture(name: str, count: int = 0, size: tuple[int, int] | None = None) -> Image.Image:
    """The picture of this window of `windows` after this many updates, on the black desktop."""
    size = size or fixture.WINDOW_SIZES[name]
    return rgba_picture(size, lambda paint: fixture.paint_window(paint, name, count, *size)).convert("RGB")


def menu_picture() -> Image.Image:
    width, height = fixture.MENU_ITEM_SIZE
    return rgba_picture((width, height * fixture.MENU_ITEMS), fixture.paint_menu).convert("RGB")


def glass_over_main(place: tuple[int, int]) -> Image.Image:
    """What the screen shows in `glass` at this place: itself over `main`, and over the black desktop beside it."""
    size = fixture.WINDOW_SIZES["glass"]
    left, top = (there - here for there, here in zip(place, WINDOW_PLACES["main"]))
    # (outside of `main` this is black)
    behind = window_picture("main").crop((left, top, left + size[0], top + size[1]))
    glass = rgba_picture(size, lambda paint: fixture.paint_window(paint, "glass", 0, *size))
    alpha = glass.getchannel("A")
    return Image.merge("RGB", [
        ImageChops.add(own, ImageChops.multiply(below, ImageChops.invert(alpha)))
        for own, below in zip(glass.split(), behind.split())
    ])


def same_picture(expected: Image.Image, capture: Path) -> bool:
    with Image.open(capture) as image:
        observed = image.convert("RGB")
    return observed.size == expected.size and observed.tobytes() == expected.tobytes()


def same_lower_part(expected: Image.Image, capture: Path) -> bool:
    """Compare the area of `player` which is never encoded as video."""
    with Image.open(capture) as image:
        observed = image.convert("RGB")
    area = (0, fixture.VIDEO_HEIGHT, *expected.size)
    return observed.size == expected.size and observed.crop(area).tobytes() == expected.crop(area).tobytes()


def same_edges(expected: Image.Image, capture: Path) -> bool:
    """Compare the last column and the last row, the rest can be video."""
    with Image.open(capture) as image:
        observed = image.convert("RGB")
    width, height = expected.size
    return observed.size == expected.size and all(
        upper <= EDGE_TOLERANCE for area in ((width - 1, 0, width, height), (0, height - 1, width, height))
        for _, upper in ImageChops.difference(observed.crop(area), expected.crop(area)).getextrema())


def same_scaled_picture(expected: Image.Image, capture: Path) -> bool:
    """Compare flat areas of a picture which fills the client window, whatever its size."""
    with Image.open(capture) as image:
        observed = image.convert("RGB")
    return observed.size != expected.size and all(
        observed.getpixel((x * observed.width // expected.width, y * observed.height // expected.height))
        == expected.getpixel((x, y))
        for x, y in GAME_POINTS
    )


def surface_size(server_log: str, wid: int) -> tuple[int, int] | None:
    """The size of this window in its latest commit, which is not the size of its buffer when it is scaled."""
    sizes = [(int(match["width"]), int(match["height"]))
             for match in COMMIT_RE.finditer(server_log) if int(match["wid"]) == wid]
    return sizes[-1] if sizes else None


def picture_changes(checksums: Any) -> int:
    """How often the picture has changed between these consecutive captures."""
    if (not isinstance(checksums, list) or len(checksums) < 2
            or any(not isinstance(line, str) or re.fullmatch(r"[0-9a-f]{64}", line) is None for line in checksums)):
        raise ValueError("the captures of the moving picture are incomplete")
    return sum(before != after for before, after in zip(checksums, checksums[1:]))


def drawn_frames(events: list[dict[str, Any]], observed_ns: list[int]) -> int:
    """How many frames the program has drawn between its first and last report of this interval."""
    start, end = observed_ns
    frames = [event["frame"] for event in events
              if event["event"] == "frames" and start <= event["monotonic_ns"] <= end]
    return frames[-1] - frames[0] if frames else 0


def client_window_state(xprop: str) -> str:
    """How the window manager shows this window, from its `WM_STATE` and `_NET_WM_STATE`."""
    if "window state: Iconic" in xprop:
        return "minimized"
    if "_NET_WM_STATE_FULLSCREEN" in xprop:
        return "fullscreen"
    if "_NET_WM_STATE_MAXIMIZED_VERT" in xprop and "_NET_WM_STATE_MAXIMIZED_HORZ" in xprop:
        return "maximized"
    return "normal"


def program_window_state(events: list[dict[str, Any]], observed_ns: int) -> dict[str, Any]:
    """What the program believed about its window at that time."""
    told = [event for event in events if event["event"] == "state" and event["monotonic_ns"] <= observed_ns]
    return {name: told[-1][name] for name in ("state", "size")} if told else {"state": "", "size": []}


def state_step_right(expected: str, window: dict[str, Any], program: dict[str, Any]) -> bool:
    """The window has the expected state, and the program knows its state and its size."""
    # nothing tells a Wayland program that it is minimized:
    return window["state"] == expected and (expected == "minimized" or program == window)


def typed_text(events: list[dict[str, Any]], observed_ns: int) -> str:
    """Everything which the program had received at that time."""
    texts = [event["text"] for event in events if event["event"] == "typed" and event["monotonic_ns"] <= observed_ns]
    return texts[-1] if texts else ""


def frame_picture(name: str, size: tuple[int, int]) -> Image.Image:
    """The picture which `frames` draws into this window."""
    image = Image.new("RGB", size, (255, 255, 255))

    def paint(colour, x: int, y: int, w: int, h: int) -> None:
        image.paste(colour, (x, y, x + w, y + h))
    fixture.noise(paint, fixture.FRAME_WINDOWS.index(name), *size)
    return image


def picture_offset(expected: Image.Image, capture: Path) -> tuple[int, int] | None:
    """Where this picture is in a window, which can also hold the title bar and the borders which the client draws."""
    with Image.open(capture) as image:
        observed = image.convert("RGB")
    width, height = expected.size
    for y in range(observed.height - height + 1):
        for x in range(observed.width - width + 1):
            # most positions already differ in their first row:
            if all(observed.crop((x, y, x + width, y + rows)).tobytes() == expected.crop((0, 0, width, rows)).tobytes()
                   for rows in (1, height)):
                return x, y
    return None


def title_bar_height(window: dict[str, Any], picture_height: int) -> int:
    """The frame of the window manager above this window, or the title bar which the client draws inside of it."""
    return max(window["extents"][2], window["size"][1] - picture_height)


def frames_shown(windows: dict[str, dict[str, Any]], heights: dict[str, int]) -> dict[str, bool]:
    """Which of these windows of a client have a title bar."""
    return {name: title_bar_height(window, heights[name]) >= MIN_TITLE_BAR for name, window in windows.items()}


def told_mode(events: list[dict[str, Any]], observed_ns: int) -> str:
    """Who has to draw the frame of `undecided`, as far as the program knew at that time."""
    modes = [event["mode"] for event in events
             if event["event"] == "mode" and event["window"] == "undecided" and event["monotonic_ns"] <= observed_ns]
    return modes[-1] if modes else ""


def picture_heights(events: list[dict[str, Any]], observed_ns: int, gtk: int) -> dict[str, int]:
    """The height of the picture in every window at that time; GTK draws the title bar of its own one."""
    drawn = {event["window"]: event["size"][1] for event in events
             if event["event"] == "drawn" and event["monotonic_ns"] <= observed_ns}
    return {"gtk": gtk, **drawn}


def close_requests(events: list[dict[str, Any]], name: str, observed_ns: int) -> int:
    return sum(event["event"] == "close" and event["window"] == name and event["monotonic_ns"] <= observed_ns
               for event in events)


def capture_name(step: str) -> str:
    return f"program-{step}"


def client_draws(log: bytes, bounds: Any, wid: int) -> int:
    if (not isinstance(bounds, list) or len(bounds) != 2 or any(type(value) is not int for value in bounds)
            or not 0 <= bounds[0] <= bounds[1] <= len(log)):
        raise ValueError("invalid program log interval")
    return sum(int(match["wid"]) == wid for match in CLIENT_DRAW_RE.finditer(log[bounds[0]:bounds[1]]))


def shared_memory_updates(log: bytes) -> tuple[list[list[list[int]]], int]:
    """
    The updates (window, sequence) which use memory of an earlier one that the client has not painted yet, with that one,
    and how many updates wrapped around the end of the area while the client still had to paint an earlier one from there.
    """
    unread: dict[tuple[int, int], list[tuple[int, int]]] = {}
    found = []
    wrapped = 0
    for line in log.splitlines():
        if match := DRAW_ACK_RE.search(line):
            unread.pop((int(match["wid"]), int(match["sequence"])), None)
        elif match := MMAP_DRAW_RE.search(line):
            update = (int(match["wid"]), int(match["sequence"]))
            chunks = [(int(start), int(start) + int(size)) for start, size in re.findall(rb"([0-9]+), ([0-9]+)", match["chunks"])]
            found += [[list(update), list(earlier)] for earlier, others in unread.items()
                      if any(start < other_end and other < end for start, end in chunks for other, other_end in others)]
            # the client copies an update of several chunks, it only paints the others from the area:
            wrapped += len(chunks) > 1 and any(len(others) == 1 for others in unread.values())
            unread[update] = chunks
    return found, wrapped


def evaluate(name: str, directory: Path, wid: int, *, gpu: bool = True) -> dict[str, Any]:
    """Recompute the whole verdict of one scenario from its artifacts."""
    scenario = SCENARIOS[name]
    events = load_events(directory / EVENTS_ARTIFACT)
    names = [event["event"] for event in events]
    server_log = (directory / "server.stderr").read_text(encoding="utf-8", errors="replace")
    client_log = (directory / "client.stdout").read_bytes()

    def picture(step: str) -> Path:
        return directory / f"{capture_name(step)}.rgb.png"

    checks: dict[str, bool] = {
        "events_complete": names[0] == "ready" and events[0].get("mode") == scenario.program
        and names[-1] == "exit" and names.count("exit") == names.count("ready") == 1,
        "no_encode_error": "failed to create data packet" not in server_log,
        "no_decode_error": "client decoding error" not in server_log,
    }
    evidence: dict[str, Any] = {"schema": 1, "program": scenario.program, "transport": PROGRAM_SCENARIOS[name]}
    if scenario.program == "animation":
        intervals = json.loads((directory / INTERVALS_ARTIFACT).read_text(encoding="utf-8"))
        if not isinstance(intervals, dict) or set(intervals) != {"shown", "minimized", "restored"}:
            raise ValueError("program intervals are incomplete")
        draws = {phase: client_draws(client_log, value["log_range"], wid) for phase, value in intervals.items()}
        paused = [event for event in events if event["event"] == "paused"]
        checks.update({
            "drawn_while_shown": draws["shown"] >= MIN_SHOWN_DRAWS,
            "nothing_sent_while_minimized": draws["minimized"] == 0,
            "application_kept_drawing": drawn_frames(events, intervals["minimized"]["observed_ns"]) > 0,
            "drawn_after_restore": draws["restored"] >= MIN_SHOWN_DRAWS,
            "final_picture_exact": len(paused) == 1
            and same_picture(gtk_picture("animation", paused[0]["frame"], 0), picture("final")),
        })
        evidence["draws"] = draws
    elif scenario.program == "states":
        steps = json.loads((directory / STATES_ARTIFACT).read_text(encoding="utf-8"))
        expected = [(group, *step) for group, group_steps in STATE_STEPS.items() for step in group_steps]
        if [(step["group"], step["action"]) for step in steps] != [(group, action) for group, _, action, _ in expected]:
            raise ValueError("the steps of the window states are incomplete")
        evidence["steps"] = [
            {"group": group, "by": by, "action": action, "expected": state, "window": step["window"],
             "program": (program := program_window_state(events, step["observed_ns"])),
             "right": state_step_right(state, step["window"], program)}
            for (group, by, action, state), step in zip(expected, steps)
        ]
        restored = [client_draws(client_log, step["restored"]["log_range"], wid)
                    for step in steps if step["action"] == "restore"]
        checks.update({
            f"{group}_steps_right": all(step["right"] for step in evidence["steps"] if step["group"] == group)
            for group in STATE_STEPS
        })
        checks["drawn_after_restore"] = min(restored) >= MIN_SHOWN_DRAWS
        evidence["draws"] = {"restored": restored}
    elif scenario.program == "movie":
        captures = json.loads((directory / PICTURES_ARTIFACT).read_text(encoding="utf-8"))
        changes = picture_changes(captures["sha256"])
        frames = drawn_frames(events, captures["observed_ns"])
        paused = [event for event in events if event["event"] == "paused"]
        window, codecs = client_log.find(WINDOW_CREATED), client_log.find(CODECS_LOADED)
        checks.update({
            # otherwise this is not the client which the scenario is about:
            "window_before_codecs": 0 <= window < codecs,
            "video_used": VIDEO_DRAW in client_log,
            "picture_keeps_moving": changes * FRAMES_PER_PICTURE >= frames > 0,
            "final_picture_exact": len(paused) == 1
            and same_picture(gtk_picture("movie", paused[0]["frame"], 0), picture("final")),
        })
        evidence["pictures"] = {"drawn": frames, "shown": changes}
    elif scenario.program == "odd":
        ends = json.loads((directory / PHASES_ARTIFACT).read_text(encoding="utf-8"))
        if not isinstance(ends, list) or len(ends) != len(ODD_PHASES) or ends != sorted(ends) or ends[-1] > len(client_log):
            raise ValueError("program phases are incomplete")
        frames = {phase: sum(int(match["wid"]) == wid for match in VIDEO_DRAW_RE.finditer(client_log[start:end]))
                  for phase, start, end in zip(ODD_PHASES, (0, *ends), ends)}
        first = next((phase for phase, count in frames.items() if count), "")
        checks.update({
            # a second frame would repair what the first one has left out:
            "one_first_video_frame": first == FIRST_VIDEO_PHASE[name] and frames[first] == 1,
            **{f"{phase}_edges_shown": same_edges(gtk_picture("odd", int(phase == "step"), 0), picture(phase)) for phase in ODD_PHASES},
        })
        evidence["video_frames"] = frames
    elif scenario.program == "large":
        sizes = [int(match["bytes"]) for match in CLIENT_DRAW_RE.finditer(client_log) if int(match["wid"]) == wid]
        checks.update({
            "websocket_used": WEBSOCKET_ATTACHED in client_log,
            # otherwise any client accepts it:
            "large_update_received": max(sizes, default=0) > INITIAL_PACKET_LIMIT,
            "first_picture_exact": same_picture(gtk_picture("large", 0, 0), picture("0")),
        })
        evidence["update_bytes"] = sizes
    elif scenario.program == "burst":
        stalls = json.loads((directory / STALLS_ARTIFACT).read_text(encoding="utf-8"))
        paused = [event for event in events if event["event"] == "paused"]
        exact = [same_picture(gtk_picture("burst", event["frame"], 0), picture(f"stall{index}" if index else "hiccups"))
                 for index, event in enumerate(paused)]
        seconds = STALLS[name]
        mmap_draws = sum(1 for _ in MMAP_DRAW_RE.finditer(client_log))
        checks.update({
            # the last change has to happen while the client does not read anything:
            "client_stopped_while_drawing": len(stalls) == len(paused[1:]) == len(seconds) and all(
                stall["state"] == "T" and stall["stopped_ns"][0] < event["monotonic_ns"] < stall["stopped_ns"][1]
                for stall, event in zip(stalls, paused[1:])),
            "last_pictures_exact": len(exact) == 1 + len(seconds) and all(exact),
            "other_windows_exact": bool(paused) and all(
                same_picture(gtk_picture("burst", paused[-1]["frame"], 0), picture(f"behind{index}"))
                for index in range(fixture.OTHER_WINDOWS)),
        })
        if PROGRAM_SCENARIOS[name] == "mmap":
            overwritten, wrapped = shared_memory_updates(client_log)
            checks.update({
                "shared_memory_used": mmap_draws == sum(1 for _ in CLIENT_DRAW_RE.finditer(client_log)) > 0,
                # without this order of events the next check proves nothing:
                "wrapped_while_unread": wrapped > 0,
                "unread_pictures_kept": not overwritten,
                # the last stop has to outlast the patience of the server:
                "server_gave_up_an_update": "Warning: delayed region timeout" in server_log,
            })
            evidence.update({"overwritten": overwritten, "wrapped_while_unread": wrapped})
        else:
            checks["shared_memory_not_used"] = mmap_draws == 0
        evidence["stalls"] = [{"frame": event["frame"], "exact": same} for event, same in zip(paused, exact)]
    elif scenario.program == "windows":
        drawn = {int(match["wid"]) for match in CLIENT_DRAW_RE.finditer(client_log)}
        painted, presented = ({int(match["wid"]) for match in pattern.finditer(client_log)}
                              for pattern in (OPENGL_PAINT_RE, OPENGL_PRESENT_RE))
        sizes = [event["size"] for event in events if event["event"] == "size"]
        chosen = [event["item"] for event in events if event["event"] == "chosen"]

        def same(step: str, expected: Image.Image) -> bool:
            return same_picture(expected, picture(step))
        checks.update({
            # the three windows and the menu:
            "every_window_painted_with_opengl": len(drawn) == len(fixture.WINDOW_SIZES) + 1 and wid in drawn
            and drawn == painted == presented and CAIRO_PAINT not in client_log,
            "first_pictures_exact": all(same(f"{name}0", window_picture(name)) for name in fixture.WINDOW_SIZES),
            "transparency_exact": all(same(step, glass_over_main(place)) for step, place in GLASS_OVER_MAIN.items()),
            "each_update_exact": all(same(f"{name}1", window_picture(name, 1)) for name in ("main", "second")),
            "menu_exact": same("menu", menu_picture()),
            "menu_item_chosen": chosen == [MENU_CHOICE],
            "nothing_left_of_the_menu": same("main2", window_picture("main", 1)),
            "each_size_exact": all(list(size) in sizes and same(f"size{index}", window_picture("main", 1, size))
                                   for index, size in enumerate(WINDOW_RESIZES)),
            "other_windows_unchanged": same("second2", window_picture("second", 1)) and same("glass2", window_picture("glass")),
        })
        evidence["windows"] = {"drawn": sorted(drawn), "painted": sorted(painted), "presented": sorted(presented)}
        evidence["sizes"] = sizes
    elif scenario.program == "game-fullscreen":
        size = surface_size(server_log, wid)
        counts = [event["count"] for event in events if event["event"] == "count"]
        with Image.open(picture("0")) as image:
            window = image.size
        checks.update({
            # the program scales its smaller picture itself, with a viewport:
            "surface_fills_the_client_window": size == window != fixture.GAME_SIZE,
            "first_picture_shown": same_scaled_picture(game_picture(0), picture("0")),
            "each_partial_update_shown": counts == list(range(1, GAME_UPDATES + 1))
            and all(same_scaled_picture(game_picture(count), picture(str(count))) for count in counts),
        })
        evidence["surface_size"] = list(size) if size else None
    elif scenario.program == "game":
        counts = [event["count"] for event in events if event["event"] == "count"]
        on_the_gpu = f"new surface image for window {wid}: DMABufImageWrapper(" in server_log
        images = f"new surface image for window {wid}: " in server_log
        checks.update({
            **({"gpu_buffer_used": on_the_gpu} if gpu else {"memory_buffer_used": images and not on_the_gpu}),
            "first_picture_exact": same_picture(game_picture(0), picture("0")),
            "each_update_exact": counts == list(range(1, GAME_UPDATES + 1))
            and all(same_picture(game_picture(count), picture(str(count))) for count in counts),
        })
    elif scenario.program == "editor":
        text = fixture.large_text()
        pasted = [event for event in events if event["event"] == "pasted"]
        checks["large_text_pasted_whole"] = bool(
            len(pasted) == 1 and pasted[0]["characters"] == len(text)
            and pasted[0]["sha256"] == hashlib.sha256(text.encode("utf-8")).hexdigest()
        )
    elif scenario.program == "typing":
        observed = json.loads((directory / TYPED_ARTIFACT).read_text(encoding="utf-8"))
        if len(observed) != len(TYPING_STEPS) or observed != sorted(observed):
            raise ValueError("the typed letters are incomplete")
        texts = ["", *(typed_text(events, value) for value in observed)]
        # a lost or a wrong letter fails its own step, not the following ones:
        evidence["typed"] = [
            {"client": client, "layout": layout, "expected": letter, "typed": after.removeprefix(before)}
            for (client, layout, _keycode, letter), before, after in zip(TYPING_STEPS, texts, texts[1:])
        ]
        right = [(step["client"], step["typed"] == step["expected"]) for step in evidence["typed"]]
        checks.update({
            "typed_alone": right[0] == ("first", True),
            "second_client_typed": all(passed for client, passed in right if client == "second"),
            "first_client_still_types": all(passed for client, passed in right[1:] if client == "first"),
        })
    elif scenario.program == "frames":
        observed = json.loads((directory / FRAMES_ARTIFACT).read_text(encoding="utf-8"))
        if ([step["key"] for step in observed["steps"]] != [key for key, _mode, _framed in FRAME_STEPS]
                or [(close["client"], close["window"]) for close in observed["closes"]]
                != [(client, name) for client, name, _count in FRAME_CLOSES]):
            raise ValueError("the steps of the window frames are incomplete")
        size = surface_size(server_log, wid)

        def framed_windows(seen: dict[str, Any]) -> dict[str, bool]:
            return frames_shown(seen["windows"], picture_heights(events, seen["observed_ns"], size[1] if size else 0))
        evidence["first_client"] = framed_windows(observed["first"])
        evidence["second_client"] = framed_windows(observed["second"])
        evidence["steps"] = [
            {"key": key, "expected": [mode, framed],
             "observed": [told_mode(events, step["observed_ns"]), framed_windows(step).get("undecided")]}
            for (key, mode, framed), step in zip(FRAME_STEPS, observed["steps"])
        ]
        drawn = [event for event in events if event["event"] == "drawn" and event["window"] == "server"]
        offset = picture_offset(frame_picture("server", tuple(drawn[-1]["size"])), picture("server")) if drawn else None
        evidence["picture_offset"] = list(offset or ())
        evidence["clicks"] = [[event["window"], event["position"]] for event in events if event["event"] == "button"]
        evidence["closes"] = [
            {"client": client, "window": name, "expected": count,
             "requests": close_requests(events, name, close["observed_ns"]), "shown": close["shown"]}
            for (client, name, count), close in zip(FRAME_CLOSES, observed["closes"])
        ]
        by_user = [close for close in evidence["closes"] if close["client"] == "first"]
        evidence["created"] = {
            match["name"].decode(): match["framed"] == b"True" for match in WINDOW_FRAME_RE.finditer(client_log)}
        checks.update({
            # a frame which comes or goes later is seen by the user (`late` has nothing to say at the start):
            "frames_known_from_the_start": all(
                evidence["created"].get(name) == framed for name, framed in FRAMED.items() if name not in ("gtk", "late")),
            "frames_as_negotiated": evidence["first_client"] == FRAMED,
            "frame_follows_each_change": all(step["observed"] == step["expected"] for step in evidence["steps"]),
            # below the title bar which this client draws:
            "framed_picture_exact": offset is not None and offset[1] >= MIN_TITLE_BAR,
            "clicks_arrive_in_place": evidence["clicks"] == [["server", list(position)] for position in FRAME_CLICKS],
            # the program has destroyed the negotiation of `undecided` by then:
            "later_client_shows_the_frames": evidence["second_client"] == {**FRAMED, "undecided": False},
            "close_requests_arrive": all(close["requests"] == close["expected"] for close in by_user)
            and not any(close["shown"] for close in by_user if close["window"] != "client"),
            "refused_window_stays": all(close["shown"] for close in by_user if close["window"] == "client"),
            "readonly_client_closes_nothing": all(
                close["requests"] == 0 and close["shown"] for close in evidence["closes"] if close["client"] == "second"),
        })
    else:
        paused = [event for event in events if event["event"] == "paused"]
        lines = [event["lines"] for event in events if event["event"] == "line"]
        checks.update({
            "video_used": VIDEO_DRAW in client_log,
            "each_thin_line_shown": len(paused) == 1 and lines == list(range(1, THIN_LINES + 1))
            and same_lower_part(gtk_picture("player", paused[0]["frame"], THIN_LINES), picture("lines")),
        })
    if tuple(checks) != check_names(name, gpu=gpu):
        raise ValueError("program checks are inconsistent")
    evidence["checks"] = checks
    return evidence
