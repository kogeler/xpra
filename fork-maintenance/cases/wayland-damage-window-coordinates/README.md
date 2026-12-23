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

The same damage is in pixels of the buffer. A program can attach a buffer which
does not have the size of its window, with a viewport or a buffer scale: SDL2
does so for a fullscreen game with a lower resolution than the screen. The
damage then names an area of the wrong size at the wrong place.

Both happen with the default options, on every partial update of such a window.
Windows without margins whose buffer has their own size are not affected.

## What breaks without the case

The top and left of each updated area stay stale on the client, as wide as the
margins: 26 and 23 pixels for a GTK3 window. In a text field, for example, the
first characters, the old cursor and the old border remain until the whole
window is repainted.

`live-wayland-keyboard`, `live-x11-clipboard`, `live-xpra-detach` and
`live-xpra-transport-loss` catch it: their GTK fixtures update parts of the
window, and `final_pixels.server_frame_matches_client` requires the client
window to equal a frame which the server saved. On source `a07b426259` no
frame of these runs was ever equal. In the keyboard run the damage of the
entry was `(54, 137, 664, 135)` where the entry is at `(28, 114)`.

In a scaled window each update shows the unscaled pixels of the buffer, at
their position in the buffer. A fullscreen game at 640x480 repaints its whole
picture all the time, so a small copy of it covers the top left corner of the
scaled picture, and its counters only change in that copy. The scenario
`program-fullscreen` of `live-wayland-programs` catches it with the checks
`first_picture_shown` and `each_partial_update_shown` (observed: the damage of
a 1920x1080 window was `(0, 0, 640, 480)`). With a buffer which is larger than
the window, or cropped by a viewport, updates are also lost: their position in
the buffer is outside of the window.

## Embedded-source context

`0143c23eb7` replaced full window refreshes with the commit's damage, and
passed it on as it is. The opaque region was added later (`f50030fce6`), with
`get_clipped_opaque_region()`, which translates a surface region to the window
and clips it. The damage needs the same.

For a scaled surface, `4d41510997`
([#4878](https://github.com/Xpra-org/xpra/issues/4878)) sends the native pixels
of the buffer and the client scales them. `process_damage_region()` only does
this for an update of the whole window. The maintainer about it: "this only
works for full-window updates at present - which is fine since this is
typically used by media players and such. If later we start using partial
damage for viewport-scaled toplevels/subsurfaces, the current full-window-only
shortcut is not sufficient." Toplevels already had partial damage then.

The case can be retired when upstream reports the damage of a commit in window
coordinates, and updates a scaled window as a whole or with scaled partial
updates.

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
of the buffer, and only an update of the whole window can carry them. A
viewport which only crops the buffer does not change the size, and its window
keeps partial updates.

The cost: each update of a scaled window sends the whole buffer, however small
the change is. An unscaled window sends the same updates as before.

Rejected variants:

| Variant | Why not |
| --- | --- |
| Clip with the surface geometry, and update the whole window when the buffer and the surface differ in size | The clip then compares pixels of the buffer with the size of the window. Tried: with a larger or cropped buffer the updates outside of that size are still lost. |
| Send only the changed area of a scaled window | It needs partial updates with scaled pixels, in `get_image()` of the window model and in `process_damage_region()`, which every backend uses; see #4878 above. |
| Decide in `WaylandWindowServer.commit()` | It knows the size of the window, not the part of the buffer which was captured. |

## Case-commit and integration ownership

The commit changes `Surface.commit()` in `xpra/wayland/server/surface.pyx`. No
dependency. `wayland-subsurface-stream-ownership` applies the same translation
to the position of subsurfaces, a few lines below.

## Commit scope and non-goals

Popups refresh their whole window for every image and are not concerned. The
damage of a scaled window is not converted to the exact area. The capture does
not apply the transform of a rotated or flipped buffer
(`wl_surface.set_buffer_transform`), with or without this case.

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
covers the scaled window. It also needs `wayland-window-states`, without which
the game does not fill the screen, and `scaled-rgb-updates`, without which the
client shows none of its pictures. Every live endpoint carries the complete
stack.

The gate only has a buffer which is smaller than its window. A larger one (a
buffer scale of 2, a viewport with 1.5 times the size) and a viewport which
crops were tried with a small test window: without the case updates are lost
or misplaced, with it the picture is right. No ordinary program with such a
buffer is known yet: GTK3 ignores `GDK_SCALE` on Wayland. Margins together with
a scale, and a rotated buffer, were not tried.

## Invariants not to simplify

- Clip as well as translate: the first commit damages the whole surface, which
  is larger than the window on every side.
- Use the same area as the capture. The two must not drift apart.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the native `wayland`
gate, the three full legs, and the live gates of the manifest within the
complete live suite.
