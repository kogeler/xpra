# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from socket import gethostname
from typing import Final
from collections.abc import Sequence

from xpra.codecs.image import ImageWrapper
from xpra.common import noop
from xpra.constants import MoveResize, SOURCE_INDICATION_NORMAL
from xpra.net.common import Packet
from xpra.net.packet_type import WINDOW_CREATE
from xpra.server.common import get_sources_by_type
from xpra.server.source.window import WindowsConnection
from xpra.server.subsystem.window import WindowServer
from xpra.util.objects import typedict
from xpra.util.rectangle import rectangle
from xpra.wayland.server.models.subsurface_window import SubsurfaceWindow
from xpra.wayland.server.models.window import Window
from xpra.wayland.server.popup import Popup
from xpra.wayland.server.subsurface import Subsurface
from xpra.wayland.server.surface import Surface
from xpra.log import Logger

log = Logger("server", "wayland")
focuslog = Logger("server", "wayland", "focus")

# Per-surface signals connected on each new Surface in `new_surface`.
PER_SURFACE_EVENTS: Final[Sequence[str]] = (
    "map", "unmap", "commit", "destroy",
    "title", "app-id",
    "minimize", "maximize", "fullscreen",
    "move", "resize",
    "surface-image",
    "set-parent",
    "new-subsurface",
)
PER_SUBSURFACE_EVENTS: Final[Sequence[str]] = (
    "commit", "destroy", "subsurface-image", "subsurface-empty-commit",
)


class WaylandWindowServer(WindowServer):
    __slots__ = (
        "focused", "pending_popups", "pointer_focus", "subsurface_facades", "subsurface_info",
        "subsurfaces", "toplevel_wid",
    )

    def __init__(self, server=None):
        super().__init__(server)
        self.focused = 0
        self.pointer_focus = 0
        self.toplevel_wid: dict[int, int] = {}
        self.pending_popups: dict[int, tuple[int, Popup]] = {}
        # subsurface wid -> (parent_wid, offset_x, offset_y, logical_w, logical_h, native_w, native_h)
        self.subsurface_info: dict[int, tuple[int, int, int, int, int, int, int]] = {}
        # subsurface wid -> SubsurfaceWindow facade kept alive across the subsurface lifetime.
        self.subsurface_facades: dict[int, SubsurfaceWindow] = {}
        # subsurface wid -> the native Subsurface: a child has its own frame callbacks,
        # which only `frame_done` on its own surface can answer
        self.subsurfaces: dict[int, Subsurface] = {}

    def connect_compositor(self, compositor) -> None:
        compositor.connect("new-surface", self.new_surface)
        compositor.connect("new-popup", self.new_popup)
        compositor.connect("ssd", self.ssd)
        compositor.connect("activate-request", self.activate_request)

    def get_surface(self, wid: int):
        window = self.get_window(wid)
        if not window:
            return None
        return window._gproperties.get("surface")

    def _register_surface_events(self, surface, events: Sequence[str]) -> None:
        for event in events:
            handler = getattr(self, event.replace("-", "_"))
            surface.connect(event, handler)

    def new_surface(self, surface: Surface, title: str, app_id: str, size: tuple[int, int]) -> None:
        self._register_surface_events(surface, PER_SURFACE_EVENTS)
        geom = (0, 0, size[0], size[1])
        window = Window({
            "client-machine": gethostname(),
            "pid": surface.get_client_pid(),
            "display": self.server.compositor.get_display(),
            "surface": surface,
            "colourspace": surface.get_colourspace(),
            "content-types": surface.get_content_types(),
            "title": title,
            "app-id": app_id,
            "parent": 0,
            "transient-for": 0,
            "relative-position": (),
            "override-redirect": False,
            "window-type": ("NORMAL",),
            "role": "",
            "iconic": False,
            "geometry": geom,
            "image": None,
            "depth": 32,
            "has-alpha": True,
            "opaque-region": surface.get_opaque_region(),
            "decorations": False,
        })
        window.setup()
        self.track_toplevel(surface)
        self.do_add_new_window_common(surface.wid, window)
        if size != (0, 0):
            self._do_send_new_window_packet(WINDOW_CREATE, window, geom)

    def new_popup(self, parent_wid: int, popup: Popup,
                  position: tuple[int, int], size: tuple[int, int]) -> None:
        popup.connect("map", self.popup_map)
        popup.connect("unmap", self.unmap)
        popup.connect("commit", self.popup_commit)
        popup.connect("surface-image", self.surface_image)
        popup.connect("reposition", self.popup_reposition)
        popup.connect("destroy", self.popup_destroy)
        self.pending_popups[popup.wid] = (parent_wid, popup)
        self._ensure_popup_window(parent_wid, popup, position, size)

    def _ensure_popup_window(self, parent_wid: int, popup: Popup,
                             position: tuple[int, int], size: tuple[int, int]):
        if window := self.get_window(popup.wid):
            return window
        x, y = position
        w, h = size
        if w <= 0 or h <= 0:
            log("not creating popup window %i yet: invalid size %ix%i", popup.wid, w, h)
            return None
        parent_wid = self._popup_parent_window_wid(popup, parent_wid)
        geom = (x, y, w, h)
        window = Window({
            "client-machine": gethostname(),
            "pid": popup.get_client_pid(),
            "display": self.server.compositor.get_display(),
            "surface": popup,
            "colourspace": popup.get_colourspace(),
            "content-types": popup.get_content_types(),
            "title": "",
            "app-id": "",
            "parent": parent_wid,
            "transient-for": parent_wid,
            "relative-position": position,
            "override-redirect": True,
            "window-type": ("DROPDOWN_MENU", "POPUP_MENU"),
            "role": "popup",
            "iconic": False,
            "geometry": geom,
            "image": None,
            "depth": 32,
            "has-alpha": True,
            "opaque-region": popup.get_opaque_region(),
            "decorations": False,
        })
        window.setup()
        self.do_add_new_window_common(popup.wid, window)
        self.pending_popups.pop(popup.wid, None)
        self._do_send_new_window_packet(WINDOW_CREATE, window, geom)
        return window

    def _popup_parent_window_wid(self, popup: Popup, fallback: int) -> int:
        parent = popup.get_parent()
        while parent:
            wid = getattr(parent, "wid", 0)
            if wid and self.get_window(wid):
                return wid
            parent = parent.get_parent() if hasattr(parent, "get_parent") else None
        return fallback if self.get_window(fallback) else 0

    def track_toplevel(self, surface) -> None:
        if not surface:
            return
        log("toplevel(%s)=%#x", surface, surface.toplevel_ptr)
        if toplevel_ptr := surface.toplevel_ptr:
            self.toplevel_wid[toplevel_ptr] = surface.wid

    def ssd(self, toplevel_ptr: int, ssd: bool) -> None:
        wid = self.toplevel_wid.get(toplevel_ptr, 0)
        log.info("ssd(%#x)=%s (wid=%i)", toplevel_ptr, ssd, wid)

    def activate_request(self, surface_ptr: int, token: str) -> None:
        focuslog("activate-request(%#x, %r)", surface_ptr, token)
        from xpra.wayland.server.wayland_surface import surfaces
        wsurface = surfaces.get(surface_ptr)
        if not wsurface:
            focuslog("activate-request: no surface for %#x", surface_ptr)
            return
        wid = getattr(wsurface, "wid", 0)
        window = self.get_window(wid)
        if not wid or not window:
            focuslog("activate-request: no window for wid=%s", wid)
            return
        self._focus(None, wid, None)
        for ss in get_sources_by_type(self.server, WindowsConnection):
            ss.raise_window(wid, window)

    def surface_image(self, wid: int, image: ImageWrapper) -> None:
        window = self.get_window(wid)
        if not window:
            if wid in self.pending_popups:
                return
            log.warn("Warning: cannot update window %i: not found!", wid)
            return
        log("new surface image for window %i: %s", wid, image)
        # Do not free the image while window compression threads may still reference it.
        image.free = noop
        # The buffer the client has committed tells us whether these pixels really have
        # an alpha channel: an `XRGB` / `XBGR` one has none, which lets the window source
        # use a video encoding for them. This is internal state and not `has-alpha`:
        # the client's backing must keep the alpha a subsurface may still paint into it.
        # It has to be published before the image, so that the encoding selection is
        # already up to date when the `commit` which follows this signal becomes damage:
        window._updateprop("frame-has-alpha", "A" in image.get_pixel_format())
        window._updateprop("image", image)

    def map(self, wid: int, title: str, app_id: str, size: tuple[int, int]) -> None:
        window = self.get_window(wid)
        if not window:
            log.warn("Warning: cannot map window %i: not found!", wid)
            return
        window._updateprop("title", title)
        window._updateprop("app-id", app_id)
        self.update_size(window, size)

    def title(self, wid: int, title: str) -> None:
        if window := self.get_window(wid):
            window._updateprop("title", title)

    def app_id(self, wid: int, app_id: str) -> None:
        if window := self.get_window(wid):
            window._updateprop("app-id", app_id)

    def unmap(self, wid: int) -> None:
        if window := self.get_window(wid):
            window.set_property("iconic", True)

    def minimize(self, wid: int) -> None:
        if window := self.get_window(wid):
            window.set_property("iconic", True)

    def maximize(self, wid: int, maximized: bool) -> None:
        if window := self.get_window(wid):
            window._updateprop("iconic", False)
            self.update_state(window, {"maximized": maximized})

    def fullscreen(self, wid: int, fullscreen: bool) -> None:
        if window := self.get_window(wid):
            self.update_state(window, {"fullscreen": fullscreen})

    @staticmethod
    def update_state(window, state: dict[str, bool]) -> None:
        for name in ("maximized", "fullscreen"):
            if name in state:
                window._updateprop(name, bool(state[name]))
        # applications only believe the state they are configured with:
        surface = window.get_property("surface")
        surface.set_state(window.get_property("maximized"), window.get_property("fullscreen"))

    def commit(self, wid: int, mapped: bool,
               size: tuple[int, int],
               rects: Sequence[tuple[int, int, int, int]],
               subsurfaces: list[tuple[int, int, int, int, int, int, int]]) -> None:
        log(f"commit wid {wid} {mapped=}, {size=}, {rects=}, {subsurfaces=}")
        window = self.get_window(wid)
        if not window:
            return
        surface = self.get_surface(wid)
        self.track_toplevel(surface)
        self.update_colourspace(window, surface)
        self.update_content_types(window, surface)
        self.update_size(window, size)
        self.update_opaque_region(window, surface)
        self.update_subsurface_tree(wid, window, subsurfaces)
        if mapped and not rects:
            window.schedule_empty_acknowledgement()
            return
        if rects:
            # this damage has to reach a client before the frame callback can be answered.
            # marking it must happen before the first `refresh_window_area`, which can send
            # the delayed regions synchronously - and would then have nothing left to clear:
            window.mark_damage_frame_pending()
        options = {"damage": True}
        last = len(rects) - 1
        for i, (x, y, w, h) in enumerate(rects):
            options["more"] = i != last
            self.refresh_window_area(window, x, y, w, h, options=options)

    def update_subsurface_tree(self, wid: int, window,
                               subsurfaces: Sequence[tuple[int, int, int, int, int, int, int]]) -> None:
        for sub_wid, sx, sy, logical_w, logical_h, native_w, native_h in subsurfaces:
            self.subsurface_info[sub_wid] = (wid, sx, sy, logical_w, logical_h, native_w, native_h)
            if facade := self.subsurface_facades.get(sub_wid):
                facade.update_dimensions(logical_w, logical_h)
        self.update_subsurfaces(window, tuple(sub[0] for sub in subsurfaces))

    def update_subsurfaces(self, window, sub_wids: Sequence[int] | None = None) -> None:
        """
        Paint these subsurfaces over the `window`, in this order,
        and repaint the areas where they have changed.
        """
        if sub_wids is None:
            sub_wids = tuple(sub[0] for sub in window.get_subsurfaces())
        subsurfaces = tuple(
            (sub_wid, self.subsurface_facades.get(sub_wid), *self.subsurface_info[sub_wid][1:5])
            for sub_wid in sub_wids if sub_wid in self.subsurface_info
        )
        previous = window.set_subsurfaces(subsurfaces)
        for i in range(max(len(previous), len(subsurfaces))):
            before = previous[i:i + 1]
            after = subsurfaces[i:i + 1]
            if before != after:
                for _wid, _facade, x, y, w, h in before + after:
                    self.refresh_subsurface_area(window, x, y, w, h)

    def refresh_subsurface_area(self, window, x: int, y: int, w: int, h: int) -> None:
        # a subsurface can extend past its window, ie: into the shadow drawn around it
        if area := rectangle(x, y, w, h).intersection(0, 0, *window.get_dimensions()):
            self.refresh_window_area(window, area.x, area.y, area.width, area.height, options={"damage": True})

    def subsurface_image(self, wid: int, image: ImageWrapper,
                         logical_w: int, logical_h: int, native_w: int, native_h: int) -> None:
        """Handle ``subsurface-image`` signals dynamically connected in ``new_subsurface``.

        ``Subsurface.commit`` emits this signal after capturing damaged child pixels,
        which are painted into the parent window's pixels.
        """
        native_w = native_w or image.get_width()
        native_h = native_h or image.get_height()
        logical_w = logical_w or native_w
        logical_h = logical_h or native_h
        facade = self.subsurface_facades.get(wid)
        if facade is None:
            facade = SubsurfaceWindow(logical_w, logical_h, has_alpha=True, depth=32,
                                      surface=self.subsurfaces.get(wid),
                                      display=self.server.compositor.get_display())
            self.subsurface_facades[wid] = facade
        else:
            facade.update_dimensions(logical_w, logical_h)
        facade.set_image(image)
        # this damage has to reach a client before the child's frame callback can be
        # answered - marking it before the damage, which can be sent synchronously:
        facade.mark_damage_frame_pending()
        surface = self.subsurfaces.get(wid)
        parent = surface.get_parent() if surface else None
        window = self.get_window(parent.wid) if parent else None
        if not window or not hasattr(parent, "get_subsurfaces"):
            log("subsurface-image: no parent window for wid=%i", wid)
            return
        # wlroots can map a synchronized child after emitting its parent's commit:
        self.update_subsurface_tree(parent.wid, window, parent.get_subsurfaces())
        if info := self.subsurface_info.get(wid):
            self.refresh_subsurface_area(window, info[1], info[2], logical_w, logical_h)

    def subsurface_empty_commit(self, wid: int) -> None:
        # the child asked for another frame callback without damaging anything:
        # answer it here, since no damage will come through to do it for us
        facade = self.subsurface_facades.get(wid)
        log("subsurface-empty-commit: wid=%i, facade=%s", wid, facade)
        if facade:
            facade.schedule_empty_acknowledgement()

    @staticmethod
    def update_colourspace(window, surface) -> None:
        # the `wp_color_management_surface_v1` tag is double buffered state,
        # so it only takes effect when the surface is committed:
        if surface:
            window._updateprop("colourspace", surface.get_colourspace())

    @staticmethod
    def update_content_types(window, surface) -> None:
        # wp_content_type_v1 state is double-buffered and changes on commit.
        if surface:
            window._updateprop("content-types", surface.get_content_types())

    @staticmethod
    def update_opaque_region(window, surface) -> None:
        if surface:
            window._updateprop("opaque-region", surface.get_opaque_region())

    def update_size(self, window, size: tuple[int, int]) -> None:
        old_geom = window.get_property("geometry")
        w, h = size
        if old_geom[2] == w and old_geom[3] == h:
            return
        geom = (old_geom[0], old_geom[1], w, h)
        window._updateprop("geometry", geom)
        if (old_geom[2] == old_geom[3] == 0) and size[0] and size[1]:
            self._do_send_new_window_packet(WINDOW_CREATE, window, geom)

    @staticmethod
    def update_geometry(window, position: tuple[int, int], size: tuple[int, int]) -> None:
        old_geom = window.get_property("geometry")
        x, y = position
        w, h = size
        if w <= 0 or h <= 0:
            return
        geom = (x, y, w, h)
        if old_geom == geom:
            return
        window._updateprop("geometry", geom)
        window._updateprop("relative-position", position)

    def popup_map(self, wid: int, position: tuple[int, int], size: tuple[int, int]) -> None:
        window = self.get_window(wid)
        if not window:
            popup_info = self.pending_popups.get(wid)
            if not popup_info:
                log.warn("Warning: cannot map popup window %i: not found!", wid)
                return
            parent_wid, popup = popup_info
            window = self._ensure_popup_window(parent_wid, popup, position, size)
            if not window:
                return
        window._updateprop("iconic", False)
        self.update_geometry(window, position, size)

    def popup_commit(self, wid: int, mapped: bool,
                     position: tuple[int, int], size: tuple[int, int],
                     has_image: bool) -> None:
        log(f"popup commit wid {wid} {mapped=}, {position=}, {size=}, {has_image=}")
        window = self.get_window(wid)
        if not window:
            popup_info = self.pending_popups.get(wid)
            if not popup_info:
                return
            parent_wid, popup = popup_info
            window = self._ensure_popup_window(parent_wid, popup, position, size)
            if not window:
                return
        surface = self.get_surface(wid)
        self.update_colourspace(window, surface)
        self.update_content_types(window, surface)
        self.update_geometry(window, position, size)
        self.update_opaque_region(window, surface)
        if mapped and has_image:
            w, h = size
            if w > 0 and h > 0:
                self.refresh_window_area(window, 0, 0, w, h, options={"damage": True})

    def popup_reposition(self, wid: int, position: tuple[int, int]) -> None:
        if window := self.get_window(wid):
            self.update_geometry(window, position, window.get_property("geometry")[2:4])

    def popup_destroy(self, wid: int) -> None:
        self.pending_popups.pop(wid, None)
        self.destroy(wid)

    def destroy(self, wid: int) -> None:
        # The wlroots xdg surface is being freed. Drop every server-side
        # surface reference before delayed focus or encoder callbacks can use it.
        self.subsurfaces.pop(wid, None)
        if facade := self.subsurface_facades.pop(wid, None):
            # drop the frame timeout: it holds a reference to the facade
            facade.unmanage()
        info = self.subsurface_info.pop(wid, None)
        if info and (parent := self.get_window(info[0])):
            self.update_subsurfaces(parent)
        window = self.get_window(wid)
        if window is not None:
            if surface := window.get_property("surface"):
                self.toplevel_wid.pop(getattr(surface, "toplevel_ptr", 0), 0)
            window._internal_set_property("surface", None)
            window.unmanage()
            if not isinstance(surface, Subsurface):
                self._remove_wid(wid)
        if self.focused == wid:
            self.focused = 0
        if self.pointer_focus == wid:
            self.pointer_focus = 0

    def set_parent(self, wid: int, parent_wid: int) -> None:
        log("set_parent: wid=%i, parent_wid=%i", wid, parent_wid)
        window = self.get_window(wid)
        if not window:
            return
        window._updateprop("parent", parent_wid)
        window._updateprop("transient-for", parent_wid)

    def new_subsurface(self, wid: int, subsurface: Subsurface,
                       width: int, height: int, native_width: int = 0, native_height: int = 0) -> None:
        log.info("new subsurface of %i: %s %ix%i native=%ix%i",
                 wid, subsurface, width, height, native_width, native_height)
        self.subsurfaces[subsurface.wid] = subsurface
        self._register_surface_events(subsurface, PER_SUBSURFACE_EVENTS)
        # the surface may already have a buffer, ie: when it is given a new parent:
        if image := subsurface.capture_pixels():
            self.subsurface_image(subsurface.wid, image, width, height, native_width, native_height)

    def move(self, wid: int, serial: int) -> None:
        log(f"move wid {wid}, serial={serial:#x}")
        window = self.get_window(wid)
        if not window:
            log.warn("Warning: cannot move window %i: not found!", wid)
            return
        wsources = self.window_sources()
        if not wsources:
            return
        driversources = [ss for ss in wsources if self.server.ui_driver == ss.uuid]
        source = driversources[0] if driversources else wsources[0]
        x_root, y_root = self.server.subsystems["pointer"].pointer_device.get_position()
        source.initiate_moveresize(wid, window, x_root, y_root, int(MoveResize.MOVE), 1,
                                   SOURCE_INDICATION_NORMAL)

    def resize(self, wid: int, serial: int, moveresize: int) -> None:
        log(f"resize wid {wid:#x}, serial={serial:#x}, moveresize={moveresize}")
        window = self.get_window(wid)
        if not window:
            log.warn("Warning: cannot resize window %i: not found!", wid)
            return
        wsources = self.window_sources()
        if not wsources:
            return
        driversources = [ss for ss in wsources if self.server.ui_driver == ss.uuid]
        source = driversources[0] if driversources else wsources[0]
        x_root, y_root = self.server.subsystems["pointer"].pointer_device.get_position()
        source.initiate_moveresize(wid, window, x_root, y_root, int(moveresize), 1,
                                   SOURCE_INDICATION_NORMAL)

    def _process_map(self, proto, packet: Packet) -> None:
        wid = packet.get_wid()
        window = self.get_window(wid)
        surface = self.get_surface(wid)
        if not (window and surface):
            return
        w = packet.get_i16(4)
        h = packet.get_i16(5)
        cp = packet.get_dict(6) if len(packet) >= 7 else {}
        cp["event"] = "map"
        self._set_client_properties(proto, wid, window, cp)
        surface.resize(w, h)
        self.server.compositor.flush()
        # Flushing dispatches Wayland events, including this window's destruction.
        if self.get_window(wid) is window:
            self.suspend_window(proto, wid, False)
            self.refresh_window(window)

    def _process_unmap(self, proto, packet: Packet) -> None:
        # nothing hides a toplevel here: the application keeps drawing it,
        # but there is no point in sending the pixels to a client which does not show them.
        # (the frame timeout still answers the application, see `FrameCallbackModel`)
        self.suspend_window(proto, packet.get_wid(), True)

    def suspend_window(self, proto, wid: int, suspend: bool) -> None:
        ss = self.get_server_source(proto)
        # clients also unmap the windows which have already been destroyed:
        ws = ss.window_sources.get(wid) if ss else None
        if ws and ws.suspended != suspend:
            if suspend:
                ws.suspend()
            else:
                # its application may have minimized it:
                ws.window._updateprop("iconic", False)
                ws.resume()

    def do_process_window_configure(self, proto, wid, config: typedict) -> None:
        window = self.get_window(wid)
        surface = self.get_surface(wid)
        if not (window and surface):
            return
        if properties := self.get_configure_client_properties(proto, wid, config):
            log("window client properties updates: %s", properties)
            self._set_client_properties(proto, wid, window, properties)
        ss = self.get_server_source(proto)
        ui_driver = self.server.ui_driver
        state = config.dictget("state")
        if state and ss and (not ui_driver or ui_driver == ss.uuid):
            self.update_state(window, state)
        if geometry := config.inttupleget("geometry"):
            w, h = geometry[2:4]
            surface.resize(w, h)
            surface.frame_done()
        if state or geometry:
            self.server.compositor.flush()

    def _focus(self, _server_source, wid: int, modifiers) -> None:
        server = self.server
        focuslog("_focus(%s, %s) current focus=%i", wid, modifiers, self.focused)
        keyboard = server.subsystems.get("keyboard")
        if modifiers is not None and keyboard:
            keyboard.update_keyboard_modifiers(modifiers)
        if self.focused == wid:
            return
        for window_id, state in {
            self.focused: False,
            wid: True,
        }.items():
            if not window_id:
                if state and keyboard and keyboard.device:
                    keyboard.device.focus(0)
                continue
            window = self.get_window(window_id)
            surface = self.get_surface(window_id)
            focuslog("focus: wid=%#x, state=%s, window=%s, surface=%s", window_id, state, window, surface)
            if window and surface:
                surface.focus(state)
                if state and (ptr := surface.xdg_surface_ptr):
                    if keyboard and keyboard.device:
                        keyboard.device.focus(ptr)
        self.focused = wid
        server.compositor.flush()

    def get_focus(self) -> int:
        return self.focused
