# Copyright (C) 2026 kogeler
"""Exercise the verdicts of the ordinary program scenarios on synthetic artifacts."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

LIVE_DIRECTORY = Path(__file__).resolve().parent
sys.path.insert(0, str(LIVE_DIRECTORY))
sys.path.insert(0, str(LIVE_DIRECTORY.parents[1] / "tools"))

import program_fixture as fixture  # noqa: E402 - needs the path bootstrap above
import programs  # noqa: E402 - needs the path bootstrap above
import run as live_run  # noqa: E402 - needs the path bootstrap above

WID = 3
DRAW = b"2026-12-22 10:00:00,000 process_draw: 100 <class 'bytes'> for window   %i, sequence        1, 1x1 at 0,0\n"
SURFACE = "commit wid 3 mapped=True, size=(%i, %i), rects=((0, 0, 640, 480),), subsurfaces=[]\n"


class ProgramVerdictTest(unittest.TestCase):

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.write("server.stderr", "")
        self.write("client.stdout", "")

    def write(self, name: str, text: str | bytes) -> None:
        (self.root / name).write_bytes(text if isinstance(text, bytes) else text.encode())

    def events(self, *events: dict) -> None:
        self.write(programs.EVENTS_ARTIFACT, "".join(
            json.dumps({"schema": 1, "seq": index, "monotonic_ns": 100 + index, **event}) + "\n"
            for index, event in enumerate(events)
        ))

    def picture(self, step: str, image) -> None:
        image.save(self.root / f"{programs.capture_name(step)}.rgb.png", format="PNG")

    def failed(self, scenario: str, *, gpu: bool = True) -> set[str]:
        verdict = programs.evaluate(scenario, self.root, WID, gpu=gpu)
        # the collection computes it again, and compares it with the one in the report:
        self.assertEqual(json.loads(json.dumps(verdict)), verdict)
        checks = verdict["checks"]
        self.assertEqual(tuple(checks), programs.check_names(scenario, gpu=gpu))
        return {name for name, passed in checks.items() if not passed}

    def game(self, scenario: str, count: int = programs.GAME_UPDATES) -> None:
        self.events({"event": "ready", "mode": programs.SCENARIOS[scenario].program},
                    *({"event": "count", "count": i} for i in range(1, count + 1)), {"event": "exit"})

    def test_minimized(self) -> None:
        shown, hidden = DRAW % WID * 12, DRAW % 9 * 4
        self.write("client.stdout", shown + hidden + shown)
        bounds = {
            "shown": [0, len(shown)], "minimized": [len(shown), len(shown) + len(hidden)],
            "restored": [len(shown) + len(hidden), 2 * len(shown) + len(hidden)],
        }
        intervals = {name: {"log_range": value, "observed_ns": [100, 200]} for name, value in bounds.items()}
        self.write(programs.INTERVALS_ARTIFACT, json.dumps(intervals))
        self.events({"event": "ready", "mode": "animation"}, {"event": "frames", "frame": 5},
                    {"event": "frames", "frame": 6}, {"event": "paused", "frame": 9}, {"event": "exit"})
        self.picture("final", programs.gtk_picture("animation", 9, 0))
        self.assertEqual(self.failed("program-minimized"), set())
        # the picture of the previous frame:
        self.picture("final", programs.gtk_picture("animation", 8, 0))
        self.assertEqual(self.failed("program-minimized"), {"final_picture_exact"})
        # a single update of the minimized window:
        self.picture("final", programs.gtk_picture("animation", 9, 0))
        self.write("client.stdout", shown + DRAW % WID + DRAW % 9 * 3 + shown)
        self.assertEqual(self.failed("program-minimized"), {"nothing_sent_while_minimized"})
        # an application which has stopped proves nothing:
        self.write("client.stdout", shown + hidden + shown)
        self.events({"event": "ready", "mode": "animation"}, {"event": "frames", "frame": 5},
                    {"event": "frames", "frame": 5}, {"event": "paused", "frame": 9}, {"event": "exit"})
        self.assertEqual(self.failed("program-minimized"), {"application_kept_drawing"})

    def test_fullscreen(self) -> None:
        size = (1600, 1200)
        self.write("server.stderr", SURFACE % size)
        self.game("program-fullscreen")
        for count in range(programs.GAME_UPDATES + 1):
            self.picture(str(count), programs.game_picture(count).resize(size))
        self.assertEqual(self.failed("program-fullscreen"), set())
        # an update which never arrived:
        self.picture("2", programs.game_picture(1).resize(size))
        self.assertEqual(self.failed("program-fullscreen"), {"each_partial_update_shown"})
        # the picture in a corner of the window, in its original size:
        corner = programs.Image.new("RGB", size, "black")
        corner.paste(programs.game_picture(0), (0, 0))
        self.write("server.stderr", SURFACE % fixture.GAME_SIZE)
        self.picture("0", corner)
        self.assertEqual(self.failed("program-fullscreen"), {
            "surface_fills_the_client_window", "first_picture_shown", "each_partial_update_shown",
        })

    def test_states(self) -> None:
        # what the program reports after each step, and the client window 5ns later:
        sizes = {"normal": [320, 240], "maximized": [1600, 1200], "fullscreen": [1600, 1200]}
        expected = [(group, *step) for group, steps in programs.STATE_STEPS.items() for step in steps]

        def follow(told: dict[int, dict] | None = None, shown: dict[int, dict] | None = None, first: int = 20) -> None:
            events: list[dict] = [{"event": "ready", "mode": "states"}]
            steps, state = [], "normal"
            for index, (group, _by, action, after) in enumerate(expected):
                window = {"state": after, "size": sizes["normal" if after == "minimized" else after]}
                if after != "minimized":
                    state = after
                events.append({"event": "state", "monotonic_ns": 200 + 10 * index, "state": state, "size": sizes[state],
                               **(told or {}).get(index, {})})
                steps.append({"group": group, "action": action, "observed_ns": 205 + 10 * index,
                              "window": {**window, **(shown or {}).get(index, {})}})
            events.append({"event": "exit", "monotonic_ns": 900})
            self.events(*events)
            log = b""
            for step, draws in zip([step for step in steps if step["action"] == "restore"], (first, 20, 20)):
                start, log = len(log), log + DRAW % WID * draws
                step["restored"] = {"log_range": [start, len(log)]}
            self.write("client.stdout", log)
            self.write(programs.STATES_ARTIFACT, json.dumps(steps))
        follow()
        self.assertEqual(self.failed("program-states"), set())
        # the program is not told that the user has left fullscreen, or still draws for the whole screen:
        left = expected.index(("fullscreen", "user", "unfullscreen", "normal"))
        for told in ({"state": "fullscreen"}, {"size": sizes["fullscreen"]}):
            follow(told={left: told})
            with self.subTest(told=told):
                self.assertEqual(self.failed("program-states"), {"fullscreen_steps_right"})
        # a normal window is maximized when it is restored for the second time:
        restored = expected.index(("maximize", "program", "n", "normal")) + 1
        follow(told={restored: {"state": "maximized"}}, shown={restored: {"state": "maximized"}})
        self.assertEqual(self.failed("program-states"), {"maximize_steps_right"})
        # a double click brings the window back:
        follow(shown={expected.index(("minimize", "program", "d", "minimized")): {"state": "normal"}})
        self.assertEqual(self.failed("program-states"), {"minimize_steps_right"})
        # one update per second is all that a window which is still "minimized" for the server gets:
        follow(first=2)
        self.assertEqual(self.failed("program-states"), {"drawn_after_restore"})
        steps = json.loads((self.root / programs.STATES_ARTIFACT).read_text())
        self.write(programs.STATES_ARTIFACT, json.dumps(steps[:-1]))
        with self.assertRaises(ValueError):
            programs.evaluate("program-states", self.root, WID)

    def test_client_window_state(self) -> None:
        shown = "WM_STATE(WM_STATE):\n\t\twindow state: Normal\n_NET_WM_STATE(ATOM) = _NET_WM_STATE_FOCUSED"
        maximized = ", _NET_WM_STATE_MAXIMIZED_VERT, _NET_WM_STATE_MAXIMIZED_HORZ"
        for text, state in (
                (shown, "normal"),
                (shown + ", _NET_WM_STATE_MAXIMIZED_VERT", "normal"),
                (shown + maximized, "maximized"),
                (shown + maximized + ", _NET_WM_STATE_FULLSCREEN", "fullscreen"),
                (shown.replace("Normal", "Iconic") + maximized, "minimized"),
        ):
            with self.subTest(text=text):
                self.assertEqual(programs.client_window_state(text), state)

    def test_gpu(self) -> None:
        self.write("server.stderr", "new surface image for window 3: DMABufImageWrapper(0x34325258:(0, 0, 640, 480, 32)\n")
        self.game("program-gpu")
        for count in range(programs.GAME_UPDATES + 1):
            self.picture(str(count), programs.game_picture(count))
        self.assertEqual(self.failed("program-gpu"), set())
        self.write("server.stderr", "Error: failed to create data packet\n")
        self.picture("1", programs.Image.new("RGB", fixture.GAME_SIZE, "white"))
        self.assertEqual(self.failed("program-gpu"), {"no_encode_error", "gpu_buffer_used", "each_update_exact"})

    def test_the_gpu_program_without_a_gpu(self) -> None:
        """Only the place of the picture differs, and a GPU buffer there would be a wrong claim about the run."""
        self.game("program-gpu")
        for count in range(programs.GAME_UPDATES + 1):
            self.picture(str(count), programs.game_picture(count))
        in_memory = "new surface image for window 3: ImageWrapper(BGRX:(0, 0, 640, 480, 24):PACKED)\n"
        for log, wrong in ((in_memory, set()), ("", {"memory_buffer_used"}),
                           (in_memory + in_memory.replace("ImageWrapper", "DMABufImageWrapper"), {"memory_buffer_used"})):
            self.write("server.stderr", log)
            self.assertEqual(self.failed("program-gpu", gpu=False), wrong)
        self.assertEqual({name for name in programs.SCENARIOS
                          if programs.check_names(name) != programs.check_names(name, gpu=False)}, {"program-gpu"})

    def test_video(self) -> None:
        self.write("client.stdout", b"process_draw: 9 <class 'bytes'> for window   3, using   h264 encoding\n")
        self.events({"event": "ready", "mode": "player"}, {"event": "playing", "frame": 0},
                    {"event": "paused", "frame": 40},
                    *({"event": "line", "lines": i} for i in range(1, programs.THIN_LINES + 1)), {"event": "exit"})
        # the video area is lossy, the lines are not:
        image = programs.gtk_picture("player", 41, programs.THIN_LINES)
        self.picture("lines", image)
        self.assertEqual(self.failed("program-video"), set())
        self.picture("lines", programs.gtk_picture("player", 40, programs.THIN_LINES - 1))
        self.assertEqual(self.failed("program-video"), {"each_thin_line_shown"})
        self.picture("lines", image)
        self.write("client.stdout", b"process_draw: 9 <class 'bytes'> for window   3, using   webp encoding\n")
        self.assertEqual(self.failed("program-video"), {"video_used"})

    def test_odd(self) -> None:
        def log(*frames: int, encoding: str = "h264", options: str = "{'frame': 0}") -> None:
            """ so many video frames in each phase, and a picture in between """
            text, ends = b"", []
            for count in frames:
                text += b"process_draw: 9 <class 'bytes'> for window   3, using   webp encoding\n"
                text += f"process_draw: 9 <class 'bytes'> for window   3, using {encoding:>6} encoding with options={options}\n".encode() * count
                ends.append(len(text))
            self.write("client.stdout", text)
            self.write(programs.PHASES_ARTIFACT, json.dumps(ends))

        self.events({"event": "ready", "mode": "odd"}, {"event": "step", "frame": 1}, {"event": "exit"})
        still, step = (programs.gtk_picture("odd", frame, 0) for frame in (0, 1))
        for name, encoding, frames, wrong in (("program-odd-h264", "h264", (0, 0, 1), (0, 1, 1)),
                                              ("program-odd-vp9", "vp9", (0, 1, 1), (0, 0, 1)),
                                              ("program-odd-webp", "webp", (0, 1, 1), (0, 0, 1))):
            with self.subTest(name=name):
                for phase, image in zip(programs.ODD_PHASES, (still, still, step)):
                    self.picture(phase, image)
                log(*frames, encoding=encoding)
                self.assertEqual(self.failed(name), set())
                # not where the scenario needs it, or followed by another one, or none at all:
                for other in (wrong, tuple(2 * count for count in frames), (0, 0, 0)):
                    log(*other, encoding=encoding)
                    self.assertEqual(self.failed(name), {"one_first_video_frame"})
                log(*frames, encoding=encoding)
                # the old edges, and a picture which was stretched by one pixel:
                self.picture("step", still)
                self.assertEqual(self.failed(name), {"step_edges_shown"})
                self.picture("step", step)
                self.picture("stream", still.crop((0, 0, 640, 480)).resize(still.size))
                self.assertEqual(self.failed(name), {"stream_edges_shown"})
                # a lossy one is still right:
                self.picture("stream", still.point(lambda value: max(0, value - 3)))
                self.assertEqual(self.failed(name), set())

    def test_attach(self) -> None:
        def captured(changes: int, *checksums: str) -> None:
            # each picture is captured more than once:
            pictures = [hashlib.sha256(bytes([i // 4])).hexdigest() for i in range(4 * (changes + 1))]
            self.write(programs.PICTURES_ARTIFACT, json.dumps({
                "observed_ns": [100, 102], "sha256": list(checksums) if checksums else pictures,
            }))
        start = programs.WINDOW_CREATED + b"..)\n", programs.CODECS_LOADED + b"\n"
        draw = b"process_draw: 9 <class 'bytes'> for window   3, using   h264 encoding\n"
        self.write("client.stdout", b"".join((*start, draw)))
        self.events({"event": "ready", "mode": "movie"}, {"event": "frames", "frame": 5},
                    {"event": "frames", "frame": 305}, {"event": "paused", "frame": 400}, {"event": "exit"})
        self.picture("final", programs.gtk_picture("movie", 400, 0))
        captured(100)
        self.assertEqual(self.failed("program-attach"), set())
        # the few pictures which are shown when every video frame is rejected:
        captured(50)
        self.write("server.stderr", "Warning: client decoding error:\n")
        self.assertEqual(self.failed("program-attach"), {"no_decode_error", "picture_keeps_moving"})
        self.write("server.stderr", "")
        self.picture("final", programs.gtk_picture("movie", 399, 0))
        captured(200)
        self.assertEqual(self.failed("program-attach"), {"final_picture_exact"})
        # a client which has loaded its codecs before the first window proves nothing:
        self.write("client.stdout", b"".join((*reversed(start), draw)))
        self.assertEqual(self.failed("program-attach"), {"final_picture_exact", "window_before_codecs"})
        for incomplete in (("xwd:", "xwd:"), (hashlib.sha256(b"").hexdigest(), )):
            captured(0, *incomplete)
            with self.subTest(incomplete=incomplete), self.assertRaises(ValueError):
                programs.evaluate("program-attach", self.root, WID)

    def test_paste(self) -> None:
        text = fixture.large_text()
        self.assertGreater(len(text), 2 * 1024 * 1024)
        for pasted, failures in ((text, set()), (text[:1048575], {"large_text_pasted_whole"})):
            self.events({"event": "ready", "mode": "editor"},
                        {"event": "pasted", "characters": len(pasted), "sha256": hashlib.sha256(pasted.encode()).hexdigest()},
                        {"event": "exit"})
            self.assertEqual(self.failed("program-paste"), failures)

    def test_layouts(self) -> None:
        def typed(*letters: str) -> None:
            texts = ["".join(letters[:index]) for index in range(1, len(letters) + 1)]
            self.events({"event": "ready", "mode": "typing"},
                        *({"event": "typed", "monotonic_ns": 200 + 10 * index, "text": text}
                          for index, text in enumerate(texts) if letters[index]),
                        {"event": "exit", "monotonic_ns": 900})
            self.write(programs.TYPED_ARTIFACT, json.dumps([205 + 10 * index for index in range(len(letters))]))
        letters = [letter for *_step, letter in programs.TYPING_STEPS]
        self.assertEqual(sum(len(layouts) for layouts in programs.CLIENT_LAYOUTS.values()), 4)
        typed(*letters)
        self.assertEqual(self.failed("program-layouts"), set())
        for index, check in enumerate((
            "typed_alone", "second_client_typed", "second_client_typed",
            "first_client_still_types", "first_client_still_types",
        )):
            for wrong in ("", "x", letters[index] * 2):
                with self.subTest(index=index, wrong=wrong):
                    typed(*letters[:index], wrong, *letters[index + 1:])
                    self.assertEqual(self.failed("program-layouts"), {check})
        typed(*letters[:-1])
        with self.assertRaises(ValueError):
            programs.evaluate("program-layouts", self.root, WID)

    def frames(self) -> tuple[list[dict], dict]:
        """What a run records in which everything is right: each event 10ns after the previous one."""
        events: list[dict] = [{"event": "ready", "mode": "frames"}]
        events += [{"event": "drawn", "window": name, "size": [320, 240]} for name in fixture.FRAME_WINDOWS]
        events.append({"event": "mode", "window": "undecided", "mode": "server"})

        def look(height: int, extents: tuple = (0, 0, 0, 0), **changed: bool) -> dict:
            windows = {}
            for name, framed in {**programs.FRAMED, **changed}.items():
                own = 287 if name == "gtk" else 240
                windows[name] = {"extents": list(extents) if framed else [0] * 4, "size": [320, own + (height if framed else 0)]}
            return {"observed_ns": 100 + 10 * len(events) - 5, "windows": windows}
        # the title bar which the client draws is a part of its window:
        observed = {"first": look(37), "steps": [], "closes": []}
        for key, mode, framed in programs.FRAME_STEPS:
            events.append({"event": "mode", "window": "undecided", "mode": mode})
            observed["steps"].append({"key": key, **look(37, undecided=framed)})
        events += [{"event": "button", "window": "server", "position": list(position)} for position in programs.FRAME_CLICKS]
        # the one of the window manager is not:
        observed["second"] = look(0, (1, 1, 20, 1), undecided=False)
        for client, name, count in programs.FRAME_CLOSES:
            if count:
                events.append({"event": "close", "window": name, "count": count})
            observed["closes"].append({"client": client, "window": name, "observed_ns": 100 + 10 * len(events) - 5,
                                       "shown": name == "client" or not count})
        events.append({"event": "exit"})
        return events, observed

    def test_frames(self) -> None:
        self.write("server.stderr", SURFACE % (320, 287))
        created = {name: b"get_client_window_class((0, 0, 320, 240), typedict({'decorations': %r, 'title': 'Frame %s'}), False)\n"
                   % (framed, name.encode()) for name, framed in programs.FRAMED.items() if name != "gtk"}
        self.write("client.stdout", b"".join(created.values()))

        def window(name: str, x: int = 5, y: int = 50) -> None:
            image = Image.new("RGB", (330, 295), (230, 230, 230))
            image.paste(programs.frame_picture(name, (320, 240)), (x, y))
            self.picture("server", image)
        window("server")

        def failed(change=lambda _events, _observed: None) -> set[str]:
            events, observed = self.frames()
            change(events, observed)
            self.events(*({**event, "monotonic_ns": 100 + 10 * index} for index, event in enumerate(events)))
            self.write(programs.FRAMES_ARTIFACT, json.dumps(observed))
            return self.failed("program-frames")
        self.assertEqual(failed(), set())
        # the client is told later that this window has a frame of its own, or it never shows the window:
        for wrong in (created["server"].replace(b"server", b"client"), b""):
            with self.subTest(wrong=wrong):
                self.write("client.stdout", b"".join({**created, "client": wrong}.values()))
                self.assertEqual(failed(), {"frames_known_from_the_start"})
        self.write("client.stdout", b"".join(created.values()))
        # nobody draws a frame, or the client draws one around the window which has its own:
        no_frame = {"extents": [0, 0, 0, 0], "size": [320, 240]}
        for client, check in (("first", "frames_as_negotiated"), ("second", "later_client_shows_the_frames")):
            with self.subTest(client=client):
                self.assertEqual(failed(lambda _events, seen, client=client: seen[client]["windows"].update(late=no_frame)), {check})
                self.assertEqual(failed(lambda _events, seen, client=client: seen[client]["windows"]["gtk"].update(
                    extents=[1, 1, 21, 5])), {check})
                self.assertEqual(failed(lambda _events, seen, client=client: seen[client]["windows"].pop("server")), {check})
        # the border of a window without a title bar is not a frame:
        self.assertEqual(failed(lambda _events, seen: seen["steps"][1]["windows"]["undecided"].update(no_frame, extents=[1, 1, 1, 1])),
                         {"frame_follows_each_change"})
        # the frame is there, but the program was told to draw it:
        told = next(i for i, event in enumerate(self.frames()[0]) if event.get("mode") == "client") + 1
        self.assertEqual(failed(lambda events, _seen: events[told].update(mode="client")), {"frame_follows_each_change"})
        # the frame moves the pointer by its own height:
        click = next(i for i, event in enumerate(self.frames()[0]) if event["event"] == "button")
        self.assertEqual(failed(lambda events, _seen: events[click].update(position=[20, 9])), {"clicks_arrive_in_place"})
        # another picture, one which is cut off, and one without a title bar above it:
        for wrong in (("late", ), ("server", 5, 56), ("server", 5, 5)):
            with self.subTest(wrong=wrong):
                window(*wrong)
                self.assertEqual(failed(), {"framed_picture_exact"})
        window("server")

        def no_requests(events: list, seen: dict) -> None:
            for event in events:
                if event["event"] == "close":
                    event["event"] = "ignored"
            for close in seen["closes"]:
                close["shown"] = True
        self.assertEqual(failed(no_requests), {"close_requests_arrive"})
        self.assertEqual(failed(lambda _events, seen: seen["closes"][1].update(shown=False)), {"refused_window_stays"})
        last = len(self.frames()[0]) - 2
        self.assertEqual(failed(lambda events, _seen: events[last - 1].update(window="late")),
                         {"readonly_client_closes_nothing", "close_requests_arrive"})
        with self.assertRaises(ValueError):
            failed(lambda _events, seen: seen["steps"].pop())

    def test_large(self) -> None:
        attached = programs.WEBSOCKET_ATTACHED + b"xpra-server:14501/\n"
        draw = (DRAW % WID).replace(b" 100 ", b" 31593440 ")
        picture = programs.gtk_picture("large", 0, 0)
        self.events({"event": "ready", "mode": "large"}, {"event": "exit"})
        self.picture("0", picture)
        self.write("client.stdout", attached + draw)
        self.assertEqual(self.failed("program-large"), set())
        # another transport, or an update which every client accepts, proves nothing:
        self.write("client.stdout", draw)
        self.assertEqual(self.failed("program-large"), {"websocket_used"})
        self.write("client.stdout", attached + DRAW % WID + draw.replace(b"window   3", b"window   9"))
        self.assertEqual(self.failed("program-large"), {"large_update_received"})
        self.write("client.stdout", attached + draw)
        self.picture("0", programs.Image.new("RGB", picture.size, "white"))
        self.assertEqual(self.failed("program-large"), {"first_picture_exact"})

    @patch.object(fixture, "BURST_SIZE", (64, 48))
    def test_burst(self) -> None:
        line = (b"2026-12-22 10:00:00,000 process_draw:       0    bytes for window %3i, sequence %8i, 3840x2160 at    0,0   "
                b" using   mmap encoding with options=typedict({'rgb_format': 'BGRX', 'chunks': (%s), 'flush': 0})\n")
        ack = b"2026-12-22 10:00:00,000 sending ack: ('window-ack', %i, 3840, 2160, %i, 10437, \"''\")\n"

        # the update of the third window wraps around the end, into the memory of the first one:
        draws = (line % (3, 1, b"(8, 100),"), line % (4, 1, b"(108, 100),"), line % (5, 1, b"(208, 100), (8, 50)"))
        painted = tuple(ack % (wid, 1) for wid in (3, 4, 5))

        def log(*order: bytes, more: bytes = b"") -> None:
            # the second window waits to be painted, the first one does not:
            order = order or (draws[0], painted[0], *draws[1:], *painted[1:])
            self.write("client.stdout", b"".join(order) + more)

        picture = programs.gtk_picture("burst", 7, 0)
        other = programs.gtk_picture("burst", 6, 0)
        for name, seconds in programs.STALLS.items():
            stalls = [{"state": "T", "stopped_ns": [1000 * index, 1000 * index + 500]} for index in range(1, len(seconds) + 1)]
            steps = ["hiccups", *(f"stall{index}" for index in range(1, len(seconds) + 1)), "behind0", "behind1"]
            paused = [{"event": "paused", "frame": 7, "monotonic_ns": 1000 * index + 250} for index in range(len(seconds) + 1)]
            end = {"event": "exit", "monotonic_ns": 10 ** 6}

            def events(last: int = len(paused)) -> None:
                self.events({"event": "ready", "mode": "burst"}, *paused[:last], end)
            for step in steps:
                self.picture(step, picture)
            events()
            self.write(programs.STALLS_ARTIFACT, json.dumps(stalls))
            if name == "program-mmap":
                log()
                self.write("server.stderr", b"Warning: delayed region timeout\n")
            else:
                self.write("client.stdout", DRAW % WID)
            with self.subTest(name=name):
                self.assertEqual(self.failed(name), set())
                for step, check in (("hiccups", "last_pictures_exact"), (steps[-3], "last_pictures_exact"), ("behind1", "other_windows_exact")):
                    self.picture(step, other)
                    self.assertEqual(self.failed(name), {check})
                    self.picture(step, picture)
                # a client which was not stopped, or not while the program drew its last picture:
                for wrong in ({"state": "S"}, {"stopped_ns": [1, 2]}):
                    self.write(programs.STALLS_ARTIFACT, json.dumps([*stalls[:-1], {**stalls[-1], **wrong}]))
                    self.assertEqual(self.failed(name), {"client_stopped_while_drawing"})
                # the scenario ends with the first picture which never arrives:
                self.write(programs.STALLS_ARTIFACT, json.dumps(stalls[:-1]))
                events(len(paused) - 1)
                self.assertEqual(self.failed(name), {"client_stopped_while_drawing", "last_pictures_exact"})
                self.write(programs.STALLS_ARTIFACT, json.dumps(stalls))
                events()
                if name == "program-mmap":
                    log(*draws, *painted)
                    self.assertEqual(programs.evaluate(name, self.root, WID)["overwritten"], [[[5, 1], [3, 1]]])
                    self.assertEqual(self.failed(name), {"unread_pictures_kept"})
                    # nothing waits when the update wraps around:
                    log(*(part for pair in zip(draws, painted) for part in pair))
                    self.assertEqual(self.failed(name), {"wrapped_while_unread"})
                    log(more=DRAW % WID)
                    self.assertEqual(self.failed(name), {"shared_memory_used"})
                    log()
                    self.write("server.stderr", b"")
                    self.assertEqual(self.failed(name), {"server_gave_up_an_update"})
                else:
                    log()
                    self.assertEqual(self.failed(name), {"shared_memory_not_used"})

    def test_windows(self) -> None:
        backing = "2026-12-22 10:00:00,000 GLDrawingArea({0}, (64, 64)).{1}\n"

        def log(wids=(3, 4, 5, 11), without: str = "", more: bytes = b"") -> None:
            lines = [line for wid in wids for line in (
                (DRAW % wid).decode(), backing.format(wid, "do_paint_rgb(rgb, BGRX, 9 bytes, x=0)"),
                backing.format(wid, "do_present_fbo() done"))]
            self.write("client.stdout", "".join(line for line in lines if not without or without not in line).encode() + more)

        def events(*changed: dict) -> None:
            self.events({"event": "ready", "mode": "windows"}, {"event": "count", "count": 1}, {"event": "menu"}, *(changed or (
                {"event": "chosen", "item": programs.MENU_CHOICE},
                *({"event": "size", "size": list(size)} for size in programs.WINDOW_RESIZES))), {"event": "exit"})
        log()
        events()
        pictures = {
            **{f"{name}{count}": programs.window_picture(name, count) for name in ("main", "second") for count in (0, 1)},
            "glass0": programs.window_picture("glass"), "glass2": programs.window_picture("glass"),
            **{step: programs.glass_over_main(place) for step, place in programs.GLASS_OVER_MAIN.items()},
            "menu": programs.menu_picture(), "main2": programs.window_picture("main", 1), "second2": programs.window_picture("second", 1),
            **{f"size{index}": programs.window_picture("main", 1, size) for index, size in enumerate(programs.WINDOW_RESIZES)},
        }
        for step, image in pictures.items():
            self.picture(step, image)
        self.assertEqual(self.failed("program-windows"), set())
        # the transparent column and the half transparent one, over black and over white:
        self.assertEqual([[pictures[step].getpixel((x, 5)) for x in (5, 105)] for step in ("glass0", "glasswhite")],
                         [[(0, 0, 0), (128, 0, 0)], [(255, 255, 255), (255, 127, 127)]])

        owners = {"main0": "first_pictures_exact", "second0": "first_pictures_exact", "main1": "each_update_exact",
                  "second1": "each_update_exact", "glass0": "first_pictures_exact", "glassnoise": "transparency_exact",
                  "glasswhite": "transparency_exact", "menu": "menu_exact", "main2": "nothing_left_of_the_menu",
                  "second2": "other_windows_unchanged", "glass2": "other_windows_unchanged",
                  "size0": "each_size_exact", "size1": "each_size_exact"}
        self.assertEqual(set(owners), set(pictures))
        for step, check in owners.items():
            # one wrong value of one pixel is enough:
            wrong = pictures[step].copy()
            red, green, blue = wrong.getpixel((7, 7))
            wrong.putpixel((7, 7), (red ^ 1, green, blue))
            self.picture(step, wrong)
            with self.subTest(step=step):
                self.assertEqual(self.failed("program-windows"), {check})
            self.picture(step, pictures[step])
        # an opaque window hides what is behind it:
        for step in programs.GLASS_OVER_MAIN:
            self.picture(step, pictures["glass0"])
            with self.subTest(opaque=step):
                self.assertEqual(self.failed("program-windows"), {"transparency_exact"})
            self.picture(step, pictures[step])
        # a window without OpenGL, one which is never shown, one which Cairo paints, and a missing one:
        for arguments in ({"without": "do_paint_rgb"}, {"without": "do_present_fbo"}, {"more": programs.CAIRO_PAINT},
                          {"wids": (3, 4, 5)}, {"wids": (4, 5, 6, 7)}):
            log(**arguments)
            with self.subTest(arguments=arguments):
                self.assertEqual(self.failed("program-windows"), {"every_window_painted_with_opengl"})
        log()
        sizes = [{"event": "size", "size": list(size)} for size in programs.WINDOW_RESIZES]
        events({"event": "chosen", "item": 0}, *sizes)
        self.assertEqual(self.failed("program-windows"), {"menu_item_chosen"})
        events({"event": "chosen", "item": programs.MENU_CHOICE}, sizes[0])
        self.assertEqual(self.failed("program-windows"), {"each_size_exact"})

    def test_capture_of_a_window_on_the_screen(self) -> None:
        """X11 can hold an older picture of a window which the compositor shows right."""
        commands, pulled = [], []
        old, shown = (programs.Image.new("RGBA", (2, 1), colour) for colour in ((9, 9, 9, 128), (1, 2, 3, 255)))
        with (patch.object(live_run, "podman_exec", side_effect=lambda _container, command, **_options: commands.append(command)),
              patch.object(live_run, "pull_container_artifacts", side_effect=lambda _container, _directory, names: pulled.extend(names)),
              patch.object(live_run, "decode_xwd", side_effect=lambda _path: (old, {"unique_rgb_colors": 1, "depth": 32})),
              patch.dict(live_run.SWAY_DISPLAYS, {"sway": "wayland-1"}, clear=True)):
            live_run.capture_xwd("xvfb", self.root, "window-a.xwd", window_id="7")
            live_run.capture_xwd("sway", self.root, "window-b.xwd", window_id="7")
            self.assertEqual(pulled, ["window-a.xwd", "window-b.xwd", "window-b.screen.png"])
            self.assertEqual([live_run.CAPTURE_ON_SCREEN in command for command in commands], [False, True])
            self.assertIn("WAYLAND_DISPLAY=wayland-1", commands[1])
            for name in pulled:
                self.assertTrue(any(pattern.fullmatch(name) for pattern in live_run.CLIENT_ARTIFACT_PATTERNS))
            shown.save(self.root / "window-b.screen.png")
            for stem, pixel in (("window-a", (9, 9, 9, 128)), ("window-b", (1, 2, 3, 128))):
                live_run.convert_xwd(self.root, stem)
                with programs.Image.open(self.root / f"{stem}.rgba.png") as image:
                    self.assertEqual(image.getpixel((0, 0)), pixel)

    def test_both_states_of_a_continuous_subsurface_in_one_series(self) -> None:
        """A computer which needs seconds to read a capture still sees states which last for a moment."""
        pictures = {state: live_run.subsurface_expected_composites(
            live_run.SUBSURFACE_CONTINUOUS_FINAL_PHASE, state)["primary"].convert("RGB") for state in (3, 4)}
        start = 1_000
        clock = iter((start + 1, start + 2, start + 9 * live_run.SUBSURFACE_CONTINUOUS_ACTIVE_DEADLINE_NS))
        stem = "subsurface-client-primary-continuous-active"
        listing = "".join(f"{index % 2}  /artifacts/{stem}-{index}.xwd\n" for index in range(8))
        read = []

        def convert(directory: Path, name: str) -> dict:
            read.append(name)
            image = pictures[3 if name.endswith("0") or name.endswith("6") else 4]
            image.save(directory / f"{name}.rgb.png")
            return {"image": {"width": image.width, "height": image.height}}
        records = [{"monotonic_ns": start}] * (live_run.SUBSURFACE_CONTINUOUS_START_INDEX + 1)
        with (patch.object(live_run, "podman_exec", return_value=Mock(stdout=listing)),
              patch.object(live_run, "pull_container_artifacts"),
              patch.object(live_run, "convert_xwd", side_effect=convert),
              patch.object(live_run, "container_process_exists", return_value=True),
              patch.object(live_run, "read_container_subsurface_events", return_value=records),
              patch.object(live_run, "_subsurface_continuous_event_prefix", return_value=([], None)),
              patch.object(live_run, "wait_for", side_effect=lambda _description, reached: reached()),
              patch.object(live_run.time, "monotonic_ns", side_effect=lambda: next(clock))):
            active = live_run._wait_subsurface_continuous_active(
                "server", "client", 1, self.root, window_id="7", dimensions=list(pictures[3].size))
        self.assertEqual(active["observed_monotonic_ns"], {"3": start + 2, "4": start + 2})
        # equal captures are read once:
        self.assertEqual(len(read), 2)
        for state, image in pictures.items():
            with programs.Image.open(self.root / live_run.subsurface_client_rgb_artifact("primary", f"continuous-lower-{state}")) as kept:
                self.assertEqual(kept.convert("RGB").tobytes(), image.tobytes())

    def test_invalid_events_are_not_evidence(self) -> None:
        for raw in (b"", b"{}\n", b'{"schema": 1, "seq": 0, "monotonic_ns": 1, "event": "ready"}'):
            self.write(programs.EVENTS_ARTIFACT, raw)
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                programs.evaluate("program-paste", self.root, WID)

    def test_the_scenarios_are_the_configured_ones(self) -> None:
        by_policy = {policy: tuple(name for name, _alpha in live_run.scenario_specs(
            alpha_scenarios="default", lifecycle="application-exit", application="programs", encoding="rgb", policy=policy,
        )) for policy in live_run.live_config.TRANSPORT_POLICIES["rgb"]}
        self.assertEqual(by_policy["strict-opengl"], ("program-windows", ))
        self.assertEqual((*by_policy["strict"], *by_policy["strict-opengl"]), tuple(live_run.live_config.PROGRAM_SCENARIOS))
        for name, scenario in programs.SCENARIOS.items():
            command, patterns, pid_file = live_run.application_contract("programs", name)
            self.assertTrue(command.endswith(f"/program_fixture.py {scenario.program}"))
            self.assertEqual((patterns, pid_file), ((fixture.TITLE.lower(), ), fixture.PID_ARTIFACT.name))
        for artifact in (fixture.PID_ARTIFACT.name, programs.EVENTS_ARTIFACT):
            self.assertTrue(any(pattern.fullmatch(artifact) for pattern in live_run.SERVER_ARTIFACT_PATTERNS))
        for step in ("0", "final", "lines", "server", "main0", "glasswhite", "size1"):
            self.assertTrue(any(pattern.fullmatch(f"{programs.capture_name(step)}.xwd")
                                for pattern in live_run.CLIENT_ARTIFACT_PATTERNS))
        # two clients would write the same files, and the second one would lose the update:
        self.assertEqual([name for name in programs.SCENARIOS if programs.has_second_client(name)], ["program-layouts", "program-frames"])
        # and the files would slow down the programs which have to fill the shared memory:
        self.assertEqual([name for name in programs.SCENARIOS if not programs.saves_updates(name)],
                         ["program-layouts", "program-frames", "program-stalled", "program-mmap"])
        self.assertTrue(programs.saves_updates("default-alpha"))
        for suffix in ("stdout", "stderr", "pid", "exit"):
            self.assertTrue(any(pattern.fullmatch(f"{programs.SECOND_CLIENT}.{suffix}")
                                for pattern in live_run.CLIENT_ARTIFACT_PATTERNS))
        recipe = (LIVE_DIRECTORY / "Containerfile").read_text(encoding="utf-8")
        self.assertEqual(recipe.count("COPY program_fixture.py /opt/xpra-fork-maintenance/program_fixture.py"), 2)
        self.assertIn("!program_fixture.py", (LIVE_DIRECTORY / ".containerignore").read_text(encoding="utf-8").splitlines())


if __name__ == "__main__":
    unittest.main()
