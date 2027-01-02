# Send the pointer events to the Wayland windows

Code: the `Fork-Case: wayland-pointer-surface-target` commit on `develop`
(`make -C fork-maintenance case-show CASE=wayland-pointer-surface-target`).

Second review passed: 2027-01-02, on the upstream base `fca5591657`.

## Boundary

The clients send the absolute position of the pointer, and put its position relative to the window in the
`window-position` property (`split_pointer_position()` in `xpra/client/subsystem/pointer.py`). `WaylandPointerManager`
still looks for a position of four elements, which no client sends which this server accepts. So it never tells the
compositor that the pointer has entered a window, and moves it to the absolute coordinates. Every client is
affected, without any other option, in every window of a server with `--backend=wayland`.

## What breaks without the case

Applications get no pointer events: clicks, the wheel and hover do nothing. With the client and the server of upstream
`fca5591657`, five clicks and five wheel steps in a GTK window gave no event at all, and with the case all of them
(2027-01-02, the GTK client on X11). It was caught by the live tests, whose user
clicks and scrolls with a real client. On an earlier base the subsurface profile stopped with `timed out waiting for subsurface upper sibling
pointer release`, the detach and Vulkan hardware profiles with `timed out waiting for GTK pointer marker`, which is a click
on an ordinary button.

## Embedded-source context

`7a666ad897` (#4971) added the property and the common helper, and converted the other servers. The old elements were still sent, so
nothing was broken until `f538ec11ac` ("drop compatibility with versions older than 7.0") removed them.

`37bc4a0bb4` of upstream finds the subsurface under the pointer each time it moves, and keeps the pointer on its surface
while a button is held down. That code runs only once the pointer has entered a window. Its tests call
`enter_surface()` themselves, so they do not show that `set_pointer_focus()` never does.

The generic `PointerManager.get_pointer_window_position()` already reads the property, or the older four elements. `PointerManager._get_pointer_abs_coordinates()`
uses it, for all other servers.

Rejected: to read the property in `_adjust_pointer()`, where upstream sets the focus. That method does not get the
properties, and a new argument would change every server which overrides it.

Retire the case when `WaylandPointerManager` of upstream uses `window-position`.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Admission of an event, readonly clients | `PointerManager.process_mouse_common()`, for motion, buttons and the wheel |
| Absolute position, for requests to move or resize a window | `WaylandPointerManager._adjust_pointer()`, which keeps it in `pointer_position` (`ab49c1e0a5`) |
| Window under the pointer | `WaylandPointerManager.set_pointer_focus()`, called from `get_pointer_target()` |
| Surface within the window | `WaylandPointer.update_focus()` of upstream |

## Mechanism and lifecycle

1. `_adjust_pointer()` keeps the absolute position and no longer sets the focus.
2. `get_pointer_target()`, which `process_mouse_common()` calls next, gets the properties. It reads the position in the
   window, sets the focus with it, and returns it as the position for the device.
3. `set_pointer_focus()` enters the window once. Later moves in the same window go to the device, which looks for the
   surface itself. `wid=0` leaves the window, with or without a position.
4. An event without a position in the window does not enter one, and moves to the absolute position, as before.

A window which is not mapped yet cannot be entered; the next event tries again. When a window is destroyed, upstream takes
the pointer out of it.

## Case-commit and integration ownership

The commit changes `subsystem/pointer.py` and adds one test to the upstream module `unit.wayland.window_test`. No dependency.

## Commit scope and non-goals

- The search for the subsurface, pointer constraints and drags belong to upstream.
- The focus of the keyboard is not changed.

## Regression design and clean control

`test_pointer_enters_window` of `unit.wayland.window_test` gives a real `WaylandPointerManager` a motion event as the
clients send it, through `process_mouse_common()`, with a recording device and the real window subsystem. The window must be
entered at the position in the window, and the move must have that position. An event for no window must leave it. On the
clean source no window is entered. `test_moveresize_position` of upstream checks that the absolute position is kept.

The device is a mock. That the event arrives in the application is shown by the live tests.

## Durable live or package boundary

`live-wayland-subsurface` clicks the centre of a subsurface through the X11 client, and the fixture must report the click on
that surface at its local coordinates. The GTK and hardware fixtures of `live-xpra-detach`, `live-xpra-transport-loss`,
`live-wayland-h264-hardware` and `live-wayland-opengl-h264-hardware` get clicks and wheel steps in ordinary windows.

## Invariants not to simplify

- The device gets the position in the window, `pointer_position` the absolute one.
- The focus is set before the pointer moves: the first motion has to arrive in the new window.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused `unit.wayland.window_test` and the `wayland` gate in
`patched` and `tests-only` modes, the full legs, and the live gates of the manifest within the complete live suite.
