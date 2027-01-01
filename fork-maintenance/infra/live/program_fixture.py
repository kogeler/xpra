#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""Ordinary Wayland programs, used the way a person uses them.

`animation`, `states`, `movie`, `large`, `player`, `editor` and `typing` are GTK3 windows, `game` and `game-fullscreen` are
pygame (SDL2) programs. `frames` is a GTK3 window with the title bar of GTK, which opens more windows of its own,
see `FrameWindows`. `burst` has three windows of a whole 4K screen, which change completely with every frame.
`windows` opens three GTK3 windows, one of them transparent, and a menu. They are driven by real keys and record what they have drawn or received, never what the client
should show.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import signal
import socket
import struct
import sys
from pathlib import Path
from time import monotonic_ns

TITLE = "Xpra Live Program"
PID_ARTIFACT = Path("/artifacts/program.pid")
EVENTS_ARTIFACT = Path("/artifacts/program.jsonl")
PROGRAMS = ("animation", "states", "movie", "large", "player", "editor", "typing", "game", "game-fullscreen", "frames", "windows",
            "burst", "odd")
SIZE = (320, 240)
GAME_SIZE = (640, 480)
# most video encoders leave out the last column and row of such a window, `odd` changes them with every picture:
ODD_SIZE = (641, 481)
EDGE_COLOURS = ((0, 0, 255), (255, 0, 0))
# a maximized window on a 4K screen:
LARGE_SIZE = (3790, 2084)
# a fullscreen one, whose pictures all have the same size:
BURST_SIZE = (3840, 2160)
# and how many windows of the same program are behind it, which show the same:
OTHER_WINDOWS = 2
BEHIND_TITLE = "Behind "
VIDEO_HEIGHT = 360
# the thin lines of `player`: one pixel wide, `LINE_STEP` apart
LINE_X, LINE_Y, LINE_STEP, LINE_HEIGHT = 21, 400, 20, 50
# the counter of `game`, repainted on its own:
BOX = (420, 380, 200, 60)
BACKGROUND = (30, 60, 90)
BOX_COLOURS = ((0, 160, 0), (200, 0, 0))
# what the user does to a window without its program, see `manage_window`:
WINDOW_ACTIONS = ("maximize", "unmaximize", "fullscreen", "unfullscreen")
# the windows of `frames`: who draws the frame is negotiated with `xdg-decoration`, in the way each of them does it.
# `undecided` has no preference, like a program which leaves it to the desktop, `late` asks when its window is
# already known to the server, and `client` does not close when it is asked to.
FRAME_WINDOWS = ("undecided", "server", "client", "late")
FRAME_TITLE = "Frame "
FRAME_MODES = {"client": 1, "server": 2}
# the windows of `windows`, and the size of each item of its menu:
WINDOW_SIZES = {"main": GAME_SIZE, "second": SIZE, "glass": (300, 200)}
WINDOW_TITLES = {"main": TITLE, "second": "Second", "glass": "Glass"}
MENU_ITEM_SIZE = (200, 40)
MENU_ITEMS = 3
# the counter of `main`, above its lower edge:
MAIN_BOX = (20, 100, 200, 60)
# `glass` is completely transparent, half transparent and opaque, in columns of this width:
GLASS_COLUMN = 100
GLASS_COLOUR = (255, 0, 0, 128)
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


def paint_edges(paint, frame: int) -> None:
    width, height = ODD_SIZE
    for area in ((width - 1, 0, 1, height), (0, height - 1, width, 1)):
        paint(EDGE_COLOURS[frame % 2], *area)


def paint_window(paint, name: str, count: int, width: int, height: int) -> None:
    """The picture of one window of `windows` after this many updates; `paint` replaces what is below it."""
    if name == "glass":
        paint(GLASS_COLOUR, GLASS_COLUMN, 0, GLASS_COLUMN, height)
        left = 2 * GLASS_COLUMN
        paint((255, 255, 255), left, 0, width - left, height)
        noise(lambda colour, x, y, w, h: paint(colour, left + x, y, w, h), 5, width - left, height)
        return
    paint((255, 255, 255), 0, 0, width, height)
    if name == "main":
        x, above, w, h = MAIN_BOX
        noise(paint, 1, width, height - 2 * above)
        paint(BOX_COLOURS[count % 2], x, height - above, w, h)
    else:
        noise(paint, 100 + count, width, height)


def paint_menu(paint) -> None:
    width, height = MENU_ITEM_SIZE
    for item in range(MENU_ITEMS):
        paint((255, 255, 255), 0, item * height, width, height)
        noise(lambda colour, x, y, w, h, top=item * height: paint(colour, x, top + y, w, h), 200 + item, width, height)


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

    width, height = {"animation": SIZE, "states": SIZE, "large": LARGE_SIZE, "burst": BURST_SIZE,
                     "odd": ODD_SIZE}.get(mode, GAME_SIZE)
    video_height = VIDEO_HEIGHT if mode == "player" else height
    state = {"frame": 0, "playing": mode not in ("large", "player", "burst", "odd"), "lines": 0}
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
        if mode == "odd":
            paint_edges(paint, state["frame"])

    def tick(*_args) -> bool:
        if state["playing"]:
            state["frame"] += 1
            area.queue_draw_area(0, 0, width, video_height)
            for other in others:
                other.queue_draw()
        return True

    def report() -> bool:
        if state["playing"]:
            events.record("frames", frame=state["frame"])
        return True

    others: list[Gtk.DrawingArea] = []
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

    def toggle() -> bool:
        state["playing"] = not state["playing"]
        events.record("playing" if state["playing"] else "paused", frame=state["frame"])
        return False

    def key_pressed(_window, event) -> bool:
        name = Gdk.keyval_name(event.keyval)
        if name == "Escape":
            events.record("exit")
            Gtk.main_quit()
        elif mode == "states":
            change_state(name)
        elif name == "p":
            toggle()
        elif name == "s":
            state["frame"] += 1
            area.queue_draw()
            events.record("step", frame=state["frame"])
        elif name == "l":
            area.queue_draw_area(LINE_X + LINE_STEP * state["lines"], LINE_Y, 1, LINE_HEIGHT)
            state["lines"] += 1
            events.record("line", lines=state["lines"])
        return True

    if mode == "burst":
        # a client which is stopped cannot send the key:
        signal.signal(signal.SIGUSR1, lambda *_args: GLib.idle_add(toggle))
    area.connect("draw", draw)
    area.add_tick_callback(tick)
    GLib.timeout_add(250, report)
    def ready() -> None:
        events.record("ready", mode=mode, size=[width, height])
        if mode == "states":
            record_state()
            window.connect_after("window-state-event", record_state)
            window.connect_after("size-allocate", record_state)

    for index in range(OTHER_WINDOWS if mode == "burst" else 0):
        other = Gtk.DrawingArea()
        other.connect("draw", draw)
        others.append(other)
        behind = Gtk.Window(title=f"{BEHIND_TITLE}{index}")
        behind.set_decorated(False)
        behind.set_default_size(width, height)
        behind.add(other)
        behind.show_all()
    window.connect("key-press-event", key_pressed)
    window.connect("destroy", Gtk.main_quit)
    if mode == "states":
        # like a program which remembers how it was closed:
        window.maximize()
    window.show_all()
    GLib.idle_add(ready)
    Gtk.main()
    return 0


class FrameWindows:
    """
    A Wayland client which writes the protocol itself: no toolkit negotiates its frame in all these ways,
    or lets a program change its mind.
    """
    INTERFACES = {"wl_compositor": 4, "wl_shm": 1, "wl_seat": 1, "xdg_wm_base": 1, "zxdg_decoration_manager_v1": 1}
    MODE_NAMES = {value: name for name, value in FRAME_MODES.items()}

    def __init__(self, events: Events) -> None:
        self.record = events.record
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.socket.connect(os.path.join(os.environ["XDG_RUNTIME_DIR"], os.environ["WAYLAND_DISPLAY"]))
        self.last_id = 1
        self.received = b""
        # what the events of each object do, by opcode:
        self.handlers: dict[int, dict] = {1: {0: self.protocol_error}}
        self.globals: dict[str, int] = {}
        self.windows: dict[str, dict] = {}
        self.pointer = {"window": "", "position": (0, 0)}
        registry = self.request(1, 1, "n")
        self.handlers[registry] = {0: lambda data: self.bind(registry, data)}
        synced: list[bool] = []
        self.handlers[self.request(1, 0, "n")] = {0: lambda _data: synced.append(True)}
        while not synced:
            self.process()
        self.handlers[self.globals["xdg_wm_base"]] = {0: lambda data: self.request(self.globals["xdg_wm_base"], 3, data)}
        pointer = self.request(self.globals["wl_seat"], 0, "n")
        self.handlers[pointer] = {0: self.pointer_enter, 2: self.pointer_motion, 3: self.pointer_button}
        for name in FRAME_WINDOWS:
            self.open(name)

    def request(self, obj: int, opcode: int, signature: str | bytes = "", *args, fds=()) -> int:
        """Send a request, whose arguments may be raw bytes, and return the id of the object which it creates."""
        new_id = 0
        body = signature if isinstance(signature, bytes) else b""
        values = list(args)
        for kind in signature if isinstance(signature, str) else "":
            if kind == "n":
                self.last_id = new_id = self.last_id + 1
                body += struct.pack("=I", new_id)
            elif kind == "s":
                data = values.pop(0).encode() + b"\0"
                body += struct.pack("=I", len(data)) + data + b"\0" * (-len(data) % 4)
            else:
                body += struct.pack("=i" if kind == "i" else "=I", values.pop(0))
        socket.send_fds(self.socket, [struct.pack("=II", obj, (len(body) + 8) << 16 | opcode) + body], fds)
        return new_id

    def process(self, *_args) -> bool:
        data = self.socket.recv(65536)
        if not data:
            raise ConnectionError("the Wayland server has closed the connection")
        self.received += data
        while len(self.received) >= 8:
            obj, header = struct.unpack_from("=II", self.received)
            size = header >> 16
            if len(self.received) < size:
                break
            body, self.received = self.received[8:size], self.received[size:]
            if handler := self.handlers.get(obj, {}).get(header & 0xffff):
                handler(body)
        return True

    @staticmethod
    def protocol_error(data: bytes) -> None:
        raise RuntimeError(f"Wayland protocol error: {data!r}")

    def bind(self, registry: int, data: bytes) -> None:
        name, size = struct.unpack_from("=II", data)
        interface = data[8:8 + size - 1].decode()
        if interface in self.INTERFACES:
            self.globals[interface] = self.request(registry, 0, "usun", name, interface, self.INTERFACES[interface])

    def open(self, name: str) -> None:
        window = {"name": name, "size": SIZE, "drawn": (), "decoration": 0, "closes": 0}
        window["surface"] = self.request(self.globals["wl_compositor"], 0, "n")
        window["xdg_surface"] = self.request(self.globals["xdg_wm_base"], 2, "nu", window["surface"])
        window["toplevel"] = self.request(window["xdg_surface"], 1, "n")
        self.windows[name] = window
        self.handlers[window["xdg_surface"]] = {0: lambda serial: self.configured(window, serial)}
        self.handlers[window["toplevel"]] = {0: lambda data: self.resized(window, data), 1: lambda _data: self.close(window)}
        self.request(window["toplevel"], 2, "s", FRAME_TITLE + name)
        if name == "late":
            # the size is all that the server needs to tell its clients about the window:
            self.request(window["xdg_surface"], 3, "iiii", 0, 0, *SIZE)
            self.request(window["surface"], 6)
        self.decorate(window)
        if name == "client":
            # like Zed, which asks when the server has already decided, but before it shows the window
            self.request(window["surface"], 6)
            self.ask(name, name)
            return
        if name in FRAME_MODES:
            self.ask(name, name)
        self.request(window["surface"], 6)

    def decorate(self, window: dict) -> None:
        decoration = window["decoration"] = self.request(
            self.globals["zxdg_decoration_manager_v1"], 1, "nu", window["toplevel"])
        self.handlers[decoration] = {0: lambda data: self.record(
            "mode", window=window["name"], mode=self.MODE_NAMES[struct.unpack("=I", data)[0]])}

    def ask(self, name: str, mode: str) -> None:
        """Ask for this mode, for none of them, or give up the negotiation."""
        window = self.windows[name]
        if mode in FRAME_MODES:
            self.request(window["decoration"], 1, "u", FRAME_MODES[mode])
        elif mode == "none":
            self.request(window["decoration"], 2)
        else:
            self.request(window["decoration"], 0)
            self.record("mode", window=name, mode="")
            # it takes effect with the next picture:
            self.request(window["surface"], 6)

    def resized(self, window: dict, data: bytes) -> None:
        width, height = struct.unpack_from("=ii", data)
        if width > 0 and height > 0:
            window["size"] = (width, height)

    def configured(self, window: dict, serial: bytes) -> None:
        self.request(window["xdg_surface"], 4, serial)
        if window["drawn"] != window["size"]:
            self.draw(window)
        self.request(window["surface"], 6)

    def draw(self, window: dict) -> None:
        width, height = window["size"]
        rows = [bytearray(b"\xff" * width * 4) for _ in range(height)]

        def paint(colour, x: int, y: int, w: int, h: int) -> None:
            for row in rows[y:y + h]:
                row[x * 4:(x + w) * 4] = bytes((*reversed(colour), 255)) * w
        noise(paint, FRAME_WINDOWS.index(window["name"]), width, height)
        fd = os.memfd_create("picture")
        try:
            os.write(fd, b"".join(rows))
            pool = self.request(self.globals["wl_shm"], 0, "nu", width * height * 4, fds=(fd, ))
        finally:
            os.close(fd)
        # XRGB8888:
        picture = self.request(pool, 0, "niiiiu", 0, width, height, width * 4, 1)
        self.request(window["surface"], 1, "uii", picture, 0, 0)
        self.request(window["surface"], 2, "iiii", 0, 0, width, height)
        if window["name"] == "late":
            self.request(window["xdg_surface"], 3, "iiii", 0, 0, width, height)
        window["drawn"] = window["size"]
        self.record("drawn", window=window["name"], size=[width, height])

    def close(self, window: dict) -> None:
        window["closes"] += 1
        self.record("close", window=window["name"], count=window["closes"])
        if window["name"] == "client":
            return
        for obj in (window["decoration"], window["toplevel"], window["xdg_surface"], window["surface"]):
            self.request(obj, 0)
        del self.windows[window["name"]]

    def pointer_enter(self, data: bytes) -> None:
        surface = struct.unpack_from("=II", data)[1]
        self.pointer["window"] = next((name for name, window in self.windows.items() if window["surface"] == surface), "")
        self.pointer_motion(data[4:])

    def pointer_motion(self, data: bytes) -> None:
        # 24.8 fixed point numbers:
        self.pointer["position"] = [value / 256 for value in struct.unpack_from("=ii", data, 4)]

    def pointer_button(self, data: bytes) -> None:
        if struct.unpack_from("=IIII", data)[3]:
            self.record("button", **self.pointer)


def frames_program(mode: str, events: Events) -> int:
    import gi
    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, GLib, Gtk

    window = Gtk.Window(title=TITLE)
    window.set_default_size(*SIZE)
    area = Gtk.DrawingArea()
    window.add(area)

    def draw(_area, context) -> None:
        def paint(colour, x, y, w, h) -> None:
            context.set_source_rgb(*(value / 255 for value in colour))
            context.rectangle(x, y, w, h)
            context.fill()
        paint((255, 255, 255), 0, 0, *SIZE)
        noise(paint, 0, *SIZE)

    def key_pressed(_window, event) -> bool:
        name = Gdk.keyval_name(event.keyval)
        if name == "Escape":
            events.record("exit")
            Gtk.main_quit()
        elif name in ("c", "s", "n", "d"):
            # what the program wants for its window `undecided` from now on:
            frames.ask("undecided", {"c": "client", "s": "server", "n": "none", "d": "destroy"}[name])
        return True

    area.connect("draw", draw)
    window.connect("key-press-event", key_pressed)
    window.connect("destroy", Gtk.main_quit)
    window.show_all()
    events.record("ready", mode=mode, size=list(SIZE))
    frames = FrameWindows(events)
    GLib.io_add_watch(frames.socket.fileno(), GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN | GLib.IOCondition.HUP, frames.process)
    Gtk.main()
    return 0


def windows_program(mode: str, events: Events) -> int:
    """Several windows at once, one which shows what is behind it, and a menu: a click on the box of `main` changes the opaque ones."""
    import gi
    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    import cairo
    from gi.repository import Gdk, GLib, Gtk

    # a menu of nothing but its items, whatever the theme is:
    provider = Gtk.CssProvider()
    provider.load_from_data(
        b"menu, menuitem { margin: 0; padding: 0; border: none; border-radius: 0; box-shadow: none; min-height: 0; min-width: 0; }")
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    state = {"count": 0}
    windows: dict[str, Gtk.Window] = {}

    def painter(context, top: int = 0):
        # replace the pixels, also by transparent ones:
        context.set_operator(cairo.Operator.SOURCE)

        def paint(colour, x, y, w, h) -> None:
            context.set_source_rgba(*(value / 255 for value in (*colour, 255)[:4]))
            context.rectangle(x, y - top, w, h)
            context.fill()
        return paint

    def draw(area, context, name: str) -> None:
        paint_window(painter(context), name, state["count"], area.get_allocated_width(), area.get_allocated_height())

    for name, size in WINDOW_SIZES.items():
        window = windows[name] = Gtk.Window(title=WINDOW_TITLES[name])
        window.set_decorated(False)
        window.set_default_size(*size)
        if name == "glass":
            window.set_visual(window.get_screen().get_rgba_visual())
            window.set_app_paintable(True)
        area = Gtk.DrawingArea()
        area.connect("draw", draw, name)
        window.add(area)
    main_window = windows["main"]

    menu = Gtk.Menu()
    menu.attach_to_widget(main_window)
    menu.set_reserve_toggle_size(False)
    for index in range(MENU_ITEMS):
        item = Gtk.MenuItem()
        content = Gtk.DrawingArea()
        content.set_size_request(*MENU_ITEM_SIZE)
        content.connect("draw", lambda _area, context, top: paint_menu(painter(context, top)), index * MENU_ITEM_SIZE[1])
        item.add(content)
        item.connect("activate", lambda _item, number: events.record("chosen", item=number), index)
        menu.append(item)
    menu.show_all()

    def button_pressed(_window, event) -> bool:
        x, above, w, h = MAIN_BOX
        top = main_window.get_allocated_height() - above
        if not (x <= event.x < x + w and top <= event.y < top + h):
            menu.popup_at_pointer(event)
            events.record("menu")
            return True
        state["count"] += 1
        main_window.get_child().queue_draw_area(x, top, w, h)
        windows["second"].queue_draw()
        events.record("count", count=state["count"])
        return True

    def key_pressed(_window, event) -> bool:
        if event.keyval == Gdk.KEY_Escape:
            events.record("exit")
            Gtk.main_quit()
        return True

    sizes: list[list[int]] = []

    def resized(_area, allocation) -> None:
        size = [allocation.width, allocation.height]
        if sizes[-1:] != [size]:
            sizes.append(size)
            events.record("size", size=size)

    def ready() -> None:
        events.record("ready", mode=mode, size=list(GAME_SIZE))
        main_window.get_child().connect("size-allocate", resized)

    main_window.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
    main_window.connect("button-press-event", button_pressed)
    main_window.connect("key-press-event", key_pressed)
    for window in windows.values():
        window.connect("destroy", Gtk.main_quit)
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
        if mode == "frames":
            return frames_program(mode, events)
        if mode == "windows":
            return windows_program(mode, events)
        return (pygame_program if mode.startswith("game") else gtk_program)(mode, events)
    finally:
        events.stream.close()


if __name__ == "__main__":
    raise SystemExit(main())
