# Wayland damage in window coordinates

Code: the `Fork-Case: wayland-damage-window-coordinates` commit on `develop`
(`make -C fork-maintenance case-show CASE=wayland-damage-window-coordinates`).

## Boundary

A client-side decorated Wayland window draws margins around itself, usually a
shadow, and tells the compositor which part of its surface is the window
(`xdg_surface.set_window_geometry`). Xpra captures only that part, but it
reported the damage of a commit relative to the whole surface. Every partial
update was therefore sent for an area which is too far right and down by the
size of the margins.

The same damage is in pixels of the buffer. For a window which scales its
surface with a viewport, such as an SDL2 game in fullscreen mode at a lower
resolution, it therefore names an area which is too small and too close to the
top left corner.

## What breaks without the case

The top and left of each updated area stay stale on the client, as wide as the
margins: 26 and 23 pixels for a GTK3 window. In a text field, for example, the
first characters, the old cursor and the old border remain until the whole
window is repainted. Applications with server-side decorations and no margins
are not affected.

`live-wayland-keyboard`, `live-x11-clipboard`, `live-xpra-detach` and
`live-xpra-transport-loss` catch it: their GTK fixtures update parts of the
window, and `final_pixels.server_frame_matches_client` requires the client
window to equal a frame which the server saved. On source `a07b426259` no
frame of these runs was ever equal. In the keyboard run the damage of the
entry was `(54, 137, 664, 135)` where the entry is at `(28, 114)`.

In a scaled window, whatever changes outside of that smaller area is never
updated: a fullscreen game at 640x480 shows its first picture, and its
counters stay as they were. The scenario `program-fullscreen` of
`live-wayland-programs` catches it with the check `each_partial_update_shown`
(observed: the damage of a 1920x1080 window was `(0, 0, 640, 480)`).

## Embedded-source context

`0143c23eb7` replaced full window refreshes with the commit's damage. The
opaque region had the same problem and was corrected later with
`get_clipped_opaque_region()`, which translates a surface region to the window
and clips it. The damage was not. For a scaled surface, `4d41510997` (#4878)
sends the native pixels of the buffer with the size of the window, which
`process_damage_region()` only does for an update of the whole window.

## Surrounding code and ownership map

| Step | Owner |
| --- | --- |
| Window part of the surface | the client, as `wlr_xdg_surface.geometry` |
| Pixels of that part | `Surface.capture_surface_pixels` (`surface.pyx`) |
| Damage of the commit | `Surface.commit`, from `wlr_surface.buffer_damage` |
| The window part in pixels of the buffer | `get_buffer_source_geometry_for_surface_rect` (`wayland_surface.pyx`) |
| Translation and clipping | `get_clipped_opaque_region` (`surface.pyx`) |
| Refresh of each damaged area | `WaylandWindowServer.commit` |

## Mechanism and lifecycle

`Surface.commit()` passes the damage through `get_clipped_opaque_region()`
with the window part of the buffer, the same area which
`capture_surface_pixels()` reads. A commit which only damages the margins now
reports no damage; `WaylandWindowServer.commit()` already answers its frame
callback as for any commit without damage.

When that area and the window have different sizes, the surface is scaled, and
any damage becomes damage of the whole window: the captured pixels are those
of the buffer, and only an update of the whole window can carry them.

## Case-commit and integration ownership

The commit changes `Surface.commit()` in `xpra/wayland/server/surface.pyx`. No
dependency. `wayland-subsurface-stream-ownership` applies the same translation
to the position of subsurfaces, a few lines below.

## Commit scope and non-goals

Popups refresh their whole window for every image and are not concerned. The
damage of a scaled window is not converted to the exact area: that would need
partial updates with scaled pixels, which the server does not have. A buffer
which is only rotated or flipped (`wl_surface.set_buffer_transform`) keeps its
size; its picture is not transformed by the capture, with or without this case.

## Regression design and clean control

There is no unit test: `Surface.commit()` needs a live wlroots surface, which
no upstream test creates, and the translation helper is unchanged. The
regression is the live profile. The native `wayland` gate compiles and loads
the module.

## Durable live or package boundary

`live-wayland-keyboard`, `live-x11-clipboard`, `live-xpra-detach` and
`live-xpra-transport-loss`: their fixtures are GTK windows with margins.
`program-fullscreen` of
[`live-wayland-programs`](../../docs/runbooks/live-tests.md#ordinary-programs-on-native-wayland)
covers the scaled window; it also needs `scaled-rgb-updates`, without which
the client shows none of its pictures. Every live endpoint carries the
complete stack.

## Invariants not to simplify

- Clip as well as translate: the first commit damages the whole surface, which
  is larger than the window on every side.
- Use the same area as the capture. The two must not drift apart.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the native `wayland`
gate, the three full legs, and the live gates of the manifest within the
complete live suite.
