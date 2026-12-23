#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""Ordinary Wayland programs, used the way a person uses them.

`animation`, `states`, `movie`, `player`, `editor` and `typing` are GTK3 windows, `game` and `game-fullscreen` are
pygame (SDL2) programs. They are driven by real keys and record what they have drawn or received, never what the client should show.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import sys
from pathlib import Path
from time import monotonic_ns

TITLE = "Xpra Live Program"
PID_ARTIFACT = Path("/artifacts/program.pid")
EVENTS_ARTIFACT = Path("/artifacts/program.jsonl")
PROGRAMS = ("animation", "states", "movie", "player", "editor", "typing", "game", "game-fullscreen")
SIZE = (320, 240)
GAME_SIZE = (640, 480)
VIDEO_HEIGHT = 360
# the thin lines of `player`: one pixel wide, `LINE_STEP` apart
LINE_X, LINE_Y, LINE_STEP, LINE_HEIGHT = 21, 400, 20, 50
# the counter of `game`, repainted on its own:
BOX = (420, 380, 200, 60)
BACKGROUND = (30, 60, 90)
BOX_COLOURS = ((0, 160, 0), (200, 0, 0))
# what the user does to a window without its program, see `manage_window`:
WINDOW_ACTIONS = ("maximize", "unmaximize", "fullscreen", "unfullscreen")
# `large_text`, 29 characters each:
PASTE_LINES = 80_000


def large_text() -> str:
    """More than one chunk of an incremental X11 selection transfer."""
    return "".join(f"line {index:07d} of a large text\n" for index in range(PASTE_LINES))


class Events:

    def __init__(self) -> None:
        self.stream = EVENTS_ARTIFACT.open("x", encoding="utf-8", buffering=1)
        self.count = 0

    def record(self, name: str, **details: object) -> None:
        self.stream.write(json.dumps({
            "schema": 1, "seq": self.count, "monotonic_ns": monotonic_ns(), "event": name, **details,
        }, sort_keys=True) + "\n")
        self.count += 1


def manage_window(action: str, xid: int) -> int:
    """Ask the window manager of the client to do this, like its title bar, menu or key would."""
    import gi
    gi.require_version("Gdk", "3.0")
    gi.require_version("GdkX11", "3.0")
    from gi.repository import Gdk, GdkX11

    display = Gdk.Display.get_default()
    getattr(GdkX11.X11Window.foreign_new_for_display(display, xid), action)()
    display.sync()
    return 0


def noise(paint, seed: int, width: int, height: int) -> None:
    """Paint content which changes completely from one frame to the next."""
    generator = random.Random(seed)
    for _ in range(200):
        colour = tuple(generator.randrange(256) for _ in range(3))
        paint(colour, generator.randrange(width - 24), generator.randrange(height - 18), 24, 18)


def editor_program(mode: str, events: Events) -> int:
    """A text editor: Ctrl+V pastes through GTK's own text buffer, and `typing` records what is typed before the text."""
    import gi
    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, GLib, Gtk

    window = Gtk.Window(title=TITLE)
    window.set_decorated(False)
    window.set_default_size(*GAME_SIZE)
    view = Gtk.TextView()
    view.set_cursor_visible(False)
    buffer = view.get_buffer()
    # something to look at until the text is pasted:
    initial = "\n".join(f"{line} The quick brown fox jumps over the lazy dog" for line in range(20))
    buffer.set_text(initial)
    buffer.place_cursor(buffer.get_start_iter())
    scrolled = Gtk.ScrolledWindow()
    scrolled.add(view)
    window.add(scrolled)

    def pasted(_buffer, _clipboard) -> None:
        text = buffer.get_text(*buffer.get_bounds(), True)
        events.record("pasted", characters=len(text), sha256=hashlib.sha256(text.encode("utf-8")).hexdigest())

    def typed(_buffer) -> None:
        text = buffer.get_text(*buffer.get_bounds(), True)
        events.record("typed", text=text.removesuffix(initial))

    def key_pressed(_window, event) -> bool:
        name = Gdk.keyval_name(event.keyval)
        if name == "Escape":
            events.record("exit")
            Gtk.main_quit()
            return True
        if name == "v" and event.state & Gdk.ModifierType.CONTROL_MASK:
            buffer.set_text("")
        # GTK handles the paste itself:
        return False

    buffer.connect("paste-done", pasted)
    if mode == "typing":
        buffer.connect("changed", typed)
    window.connect("key-press-event", key_pressed)
    window.connect("destroy", Gtk.main_quit)
    window.show_all()
    view.grab_focus()
    GLib.idle_add(lambda: events.record("ready", mode=mode, size=list(GAME_SIZE)))
    Gtk.main()
    return 0


def gtk_program(mode: str, events: Events) -> int:
    import gi
    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, GLib, Gtk

    width, height = SIZE if mode in ("animation", "states") else GAME_SIZE
    video_height = VIDEO_HEIGHT if mode == "player" else height
    state = {"frame": 0, "playing": mode != "player", "lines": 0}
    window = Gtk.Window(title=TITLE)
    window.set_decorated(False)
    window.set_default_size(width, height)
    area = Gtk.DrawingArea()
    window.add(area)

    def draw(_area, context) -> None:
        def paint(colour, x, y, w, h) -> None:
            context.set_source_rgb(*(value / 255 for value in colour))
            context.rectangle(x, y, w, h)
            context.fill()
        paint((255, 255, 255), 0, 0, width, height)
        noise(paint, state["frame"], width, video_height)
        for i in range(state["lines"]):
            paint((0, 0, 0), LINE_X + LINE_STEP * i, LINE_Y, 1, LINE_HEIGHT)

    def tick(*_args) -> bool:
        if state["playing"]:
            state["frame"] += 1
            area.queue_draw_area(0, 0, width, video_height)
        return True

    def report() -> bool:
        if state["playing"]:
            events.record("frames", frame=state["frame"])
        return True

    told: dict[str, object] = {}

    def window_state() -> str:
        flags = window.get_window().get_state()
        if flags & Gdk.WindowState.FULLSCREEN:
            return "fullscreen"
        return "maximized" if flags & Gdk.WindowState.MAXIMIZED else "normal"

    def record_state(*_args) -> None:
        """What the program believes about its window, which decides what its buttons do."""
        current = {"state": window_state(), "size": list(window.get_size())}
        if told != current:
            told.update(current)
            events.record("state", **current)

    def change_state(key: str) -> None:
        if key == "m":
            # the button in the title bar:
            (window.unmaximize if window_state() == "maximized" else window.maximize)()
        elif key == "f":
            # F11:
            (window.unfullscreen if window_state() == "fullscreen" else window.fullscreen)()
        elif key == "n":
            window.unmaximize()
        elif key == "i":
            window.iconify()
        elif key == "d":
            # a double click on its minimize button: over a slow network, the second one still finds the window
            window.iconify()
            window.iconify()

    def key_pressed(_window, event) -> bool:
        name = Gdk.keyval_name(event.keyval)
        if name == "Escape":
            events.record("exit")
            Gtk.main_quit()
        elif mode == "states":
            change_state(name)
        elif name == "p":
            state["playing"] = not state["playing"]
            events.record("playing" if state["playing"] else "paused", frame=state["frame"])
        elif name == "l":
            area.queue_draw_area(LINE_X + LINE_STEP * state["lines"], LINE_Y, 1, LINE_HEIGHT)
            state["lines"] += 1
            events.record("line", lines=state["lines"])
        return True

    area.connect("draw", draw)
    area.add_tick_callback(tick)
    GLib.timeout_add(250, report)
    def ready() -> None:
        events.record("ready", mode=mode, size=[width, height])
        if mode == "states":
            record_state()
            window.connect_after("window-state-event", record_state)
            window.connect_after("size-allocate", record_state)

    window.connect("key-press-event", key_pressed)
    window.connect("destroy", Gtk.main_quit)
    if mode == "states":
        # like a program which remembers how it was closed:
        window.maximize()
    window.show_all()
    GLib.idle_add(ready)
    Gtk.main()
    return 0


def pygame_program(mode: str, events: Events) -> int:
    os.environ["SDL_VIDEODRIVER"] = "wayland"
    os.environ["SDL_AUDIODRIVER"] = "dummy"
    import pygame

    pygame.display.init()
    fullscreen = mode == "game-fullscreen"
    screen = pygame.display.set_mode(GAME_SIZE, pygame.FULLSCREEN if fullscreen else 0)
    pygame.display.set_caption(TITLE)
    screen.fill(BACKGROUND)
    noise(lambda colour, x, y, w, h: screen.fill(colour, (x, y, w, h)), 1, 400, 330)
    pygame.display.flip()
    events.record("ready", mode=mode, size=list(GAME_SIZE), driver=pygame.display.get_driver())
    count = ticks = 0
    clock = pygame.time.Clock()
    while True:
        # like any game, it also repaints when nothing has changed:
        ticks += 1
        if ticks % 8 == 0:
            pygame.display.flip()
        for event in pygame.event.get():
            if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
                events.record("exit")
                pygame.display.quit()
                return 0
            if event.type == pygame.KEYDOWN and event.key == pygame.K_SPACE:
                count += 1
                screen.fill(BOX_COLOURS[count % 2], BOX)
                pygame.display.update(pygame.Rect(BOX))
                events.record("count", count=count)
        clock.tick(30)


def main() -> int:
    if sys.argv[1:] == ["large-text"]:
        # for `xclip`, on the client:
        sys.stdout.write(large_text())
        return 0
    if len(sys.argv) == 3 and sys.argv[1] in WINDOW_ACTIONS:
        # also on the client:
        return manage_window(sys.argv[1], int(sys.argv[2]))
    if len(sys.argv) != 2 or sys.argv[1] not in PROGRAMS:
        print(f"usage: program_fixture.py {'|'.join(PROGRAMS)}|large-text|{'|'.join(WINDOW_ACTIONS)} XID", file=sys.stderr)
        return 2
    mode = sys.argv[1]
    with PID_ARTIFACT.open("x", encoding="ascii") as stream:
        stream.write(f"{os.getpid()}\n")
    events = Events()
    try:
        if mode in ("editor", "typing"):
            return editor_program(mode, events)
        return (pygame_program if mode.startswith("game") else gtk_program)(mode, events)
    finally:
        events.stream.close()


if __name__ == "__main__":
    raise SystemExit(main())
