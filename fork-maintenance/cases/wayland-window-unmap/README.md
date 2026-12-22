# Stop sending the Wayland windows which a client does not show

Code: the `Fork-Case: wayland-window-unmap` commit on `develop`
(`make -C fork-maintenance case-show CASE=wayland-window-unmap`).

## Boundary

When the user minimizes a window, the client sends `window-unmap`. The Wayland
server does not implement that packet: it logs a warning and keeps encoding
and sending every frame of the window to a client which does not show it.

Smallest sequence: a window which animates by itself on a server started with
`--backend=wayland`, minimized on the client. The X11 server handles the same
packet by hiding the window, and sends nothing.

## What breaks without the case

A minimized window with a video, a game or just a spinner goes on using the
network and the CPU of both sides: an animated 800x600 window used 97 MB/s
while it was shown and 49 MB/s while it was minimized. In the scenario
`program-minimized` of `live-wayland-programs` the check
`nothing_sent_while_minimized` fails. Every window which the application
closes also leaves `unimplemented packet handler for 'window-unmap'` in the
server log, because clients unmap a window which they are told to destroy.

## Embedded-source context

The packet handler of the generic `WindowServer` is a placeholder. The X11
subsystem overrides it (`xpra/x11/subsystem/window.py`: `_process_unmap()`
unmaps the client window and hides the model) and so does the shadow server
(it stops its refresh timer). `WaylandWindowServer` overrides `_process_map()`
only. An `xdg_toplevel` cannot be hidden by the compositor, so hiding the model
as on X11 has no equivalent.

`WindowSource` already has the state which is needed: `suspend()` and
`resume()`, used for a client which goes to sleep and for the `suspend` control
command. A suspended source ignores damage and drops what is in flight.
`FrameCallbackModel` (`xpra/wayland/server/models/frame.py`) already answers
the frame callbacks of a window which no client can see, after
`XPRA_WAYLAND_FRAME_TIMEOUT` ("there may well be no client which can see this
window"), so the application neither stalls nor runs at full speed.

Retire the case when the upstream Wayland server handles `window-unmap`.

## Surrounding code and ownership map

| Step | Owner |
| --- | --- |
| `window-unmap` when a window is minimized, `window-map` when it is restored | `xpra/client/gtk3/window/base.py` (`send_iconify()`, `process_map_event()`), other clients likewise |
| Packet handlers, on the main thread | `WaylandWindowServer._process_unmap()`, `_process_map()` |
| Whether this client gets the window's damage | `WindowSource.suspended`, one source per client and window |
| Frame callbacks of a window nobody shows | `FrameCallbackModel.damage_frame_timeout()` |

## Mechanism and lifecycle

`_process_unmap()` suspends the window source of the client which sent the
packet. `_process_map()` resumes it: `resume()` requests a complete lossless
refresh, so the client gets the current picture, whatever was drawn meanwhile.
A window which already has been destroyed has no source and is ignored; that is
the usual packet order when an application closes a window.

The state belongs to one client: with several clients, the others keep
receiving the window. While every source is suspended, damage is not sent and
the frame timeout answers the application once per second, so it keeps
running, slowly.

## Case-commit and integration ownership

The commit changes `xpra/wayland/server/subsystem/window.py` and adds one test
to the upstream module `unit.wayland.window_test`. No dependency.
`wayland-subsurface-stream-ownership` changes other methods of the same file;
subsurfaces are part of their toplevel's pixels there and stop with it.

## Commit scope and non-goals

- The model's `iconic` property is not changed: it is the state which the
  application asks for.
- `resume_window_sources()`, after a client wakes up from sleep, also resumes
  a window which is still minimized; it is suspended again the next time it is
  minimized.
- The application is not told that it is not visible (`xdg_toplevel`
  `suspended` state).

## Regression design and clean control

`WaylandUnmapTest.test_unmapped_windows_are_not_sent` sends the real packets to
a real `WaylandWindowServer` with a mock source: unmap suspends it, map resumes
it, and unmapping an unknown window is harmless. The clean source never
suspends ("Called 0 times"). What a suspended source does, and the frame
callbacks, are covered by the live gate.

## Durable live or package boundary

`program-minimized` of [`live-wayland-programs`](../../docs/runbooks/live-tests.md#ordinary-programs-on-native-wayland):
an animated GTK3 window is minimized with the window manager of the X11 client
for three seconds. The client log must show no update of it in that time while
the application's own record shows that it kept drawing; after the restore the
updates resume, and the last picture is exact.

## Invariants not to simplify

- Suspend the source of the client which sent the packet, not the window.
- Resume before the refresh of `_process_map()`: a suspended source ignores it.
- Do not use `ws.unmap()`: it also locks the batch delay until `ws.map()`,
  which the Wayland server never calls.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`tests-only` (fails) and `patched` modes, the native `wayland` gate, the full
legs, and `live-wayland-programs` within the complete live suite.
