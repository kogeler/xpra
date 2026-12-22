# Send pointer events to the Wayland surface under the pointer

Code: the `Fork-Case: wayland-pointer-surface-target` commit on `develop`
(`make -C fork-maintenance case-show CASE=wayland-pointer-surface-target`).

## Boundary

On the native Wayland server, a click on a window's subsurface must reach the
application on that subsurface's `wl_surface`, at coordinates relative to it,
as with any Wayland compositor. On the embedded source two things prevent it:

- Clients send the absolute pointer position and put the position relative to
  the window in the `window-position` property (`split_pointer_position()`,
  `xpra/client/subsystem/pointer.py`). `WaylandPointerManager` still expects
  a four-element position (`len(pointer) >= 4` in `set_pointer_focus()`,
  `pos[2], pos[3]` in `get_pointer_target()`), so it never enters a surface
  and moves the pointer to the absolute coordinates.
- `WaylandPointer.enter_surface()` only ever enters the toplevel's own
  `wl_surface`, and `set_pointer_focus()` does nothing while the pointer stays
  in the same window, so moving onto a subsurface does not change the focus.

In the `live-wayland-subsurface` fixture, the click on the upper subsurface
therefore never reaches it. Windows without subsurfaces need only the first
part.

## What breaks without the case

With current Xpra clients, pointer events never reach a native Wayland
application: no surface gets the pointer focus, so clicks, wheel scrolling and
hover do nothing, in every window. With the focus fixed, a click on a part of
the window drawn in a subsurface would still go to the toplevel's surface,
at the wrong coordinates.

In the live suite, `live-wayland-subsurface` times out waiting for the
fixture's `sibling-click` event (`fixture_pointer_path`). The GTK and hardware
fixtures of `live-xpra-detach`, `live-xpra-transport-loss`,
`live-wayland-h264-hardware` and `live-wayland-opengl-h264-hardware` get no
scroll event, which fails `scroll_application_displacement_exact` and
`scroll_visible_response`. Observed without the case: the subsurface profile
stops with `timed out waiting for subsurface upper sibling pointer release`,
and the detach and Vulkan hardware profiles with `timed out waiting for GTK
pointer marker`, the click on an ordinary button.

## Embedded-source context

This is part of the change the maintainer rejected as a whole in
[#5037](https://github.com/Xpra-org/xpra/issues/5037) (item 3), separated from
the subsurface composition (`wayland-subsurface-stream-ownership`) as he asks
for in other reviews ("This looks valid, and may need separating out.",
[#5019](https://github.com/Xpra-org/xpra/pull/5019#discussion_r3855128182)).
It uses the generic `PointerManager.get_pointer_window_position()`, which
already reads the property or a legacy four-element position, and wlroots'
own hit test, `wlr_surface_surface_at()`.

## Ownership map

| Owner | Responsibility |
| --- | --- |
| `PointerManager.process_mouse_common()` (generic, unchanged) | Calls `get_pointer_target()` for every motion and button event. |
| `WaylandPointerManager.get_pointer_target()` | Takes the window-relative position and enters the surface under it, then returns that position. |
| `WaylandPointerManager.set_pointer_focus()` | Leaves the focus for `wid=0`, otherwise asks the device to enter the window's surface under the pointer on every event. |
| `WaylandPointer.enter_surface()` (`pointer.pyx`) | Hit-tests the toplevel's surface tree, records the offset from window to surface coordinates and notifies the seat when the surface changes. |
| `WaylandPointer.move_pointer()` | Sends motion in the focused surface's coordinates, using that signed offset. |

## Mechanism

1. `get_pointer_target()` reads the window position from the event's
   properties, calls `set_pointer_focus()` with it and returns it as the
   device position. Without a window position it returns the absolute pair,
   as before.
2. `enter_surface()` adds the XDG geometry offset and calls
   `wlr_surface_surface_at()` on the toplevel's `wl_surface`; wlroots returns
   the mapped surface whose input region contains the point, and the point in
   its coordinates. The offset between the two coordinate systems is kept as
   a signed integer: a subsurface's origin makes it negative, which the
   previous `uint32_t` fields could not hold.
3. If that surface is already the seat's focus, nothing else is sent.
   Comparing with `seat.pointer_state.focused_surface` rather than a pointer
   of our own means a destroyed surface is never mistaken for the new one:
   wlroots clears the seat focus when its surface is destroyed. Otherwise the
   seat gets `enter` and `frame`, and pointer constraints are moved to the new
   surface, as when a window gained the focus before.

The work per event is one hit test; the compositor flush that already
follows every event is unchanged.

## Case-commit and integration ownership

The commit changes `pointer.pyx`, `subsystem/pointer.py` and adds two
declarations to `wlroots.pxd`. No dependency: it applies to the upstream
base alone. Without
`wayland-subsurface-stream-ownership` the click reaches the subsurface, but the
picture of overlapping subsurfaces on the client is wrong.

## Non-goals

- Confinement of a constrained pointer is still computed in window
  coordinates, as upstream does; this case does not translate the
  constraint's region of a subsurface. An SDL2 program which confines the
  pointer to its window received exact positions, also in all four corners.
- Keyboard focus is unchanged: it stays on the toplevel.

## Regression design

`unit.wayland.pointer_test` sends a motion event with an absolute position
and a `window-position` property to a real `WaylandPointerManager` with a
mock device: the surface must be entered at the window position on every
event, also within the same window. On the clean source the absolute position
is returned and no surface is entered. The hit test itself needs a real
wlroots surface tree and is covered by the live boundary.

## Durable live boundary

`live-wayland-subsurface` clicks the centre of the upper subsurface through
the X11 client with `xdotool`; the fixture must report the click on the upper
surface at its local coordinates within the input deadline. The GTK and
hardware fixtures of `live-xpra-detach`, `live-xpra-transport-loss`,
`live-wayland-h264-hardware` and `live-wayland-opengl-h264-hardware` click and
scroll in windows without subsurfaces, which needs the window position.

## Invariants not to simplify

- The hit test runs on every event: the pointer can move between surfaces of
  the same window.
- The offset is signed.
- The seat is notified only when the surface under the pointer changes, so
  relative motion keeps its last position.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused
`unit.wayland.pointer_test` and the `wayland` gate in `patched` and
`tests-only` modes, the full legs, and the live gates of the manifest within
the complete live suite.
