# Tell Wayland applications that they are fullscreen

Code: the `Fork-Case: wayland-fullscreen-state` commit on `develop`
(`make -C fork-maintenance case-show CASE=wayland-fullscreen-state`).

## Boundary

An application asks for a fullscreen window with `xdg_toplevel.set_fullscreen`
and learns the answer from the next `configure`, which carries the size and the
list of states. The Xpra server makes the client's window fullscreen, but the
`configure` events which it sends to the application never contain the
`fullscreen` state. The application must conclude that it is a normal window.

Smallest sequence: a server with `--backend=wayland` and an SDL2 game which
starts in fullscreen mode at 640x480. Expected: the game fills the screen of
the client. Actual: the client's window is fullscreen, and the game draws in
640x480 pixels in its top left corner.

A second defect is in the same request: the server treats it as a toggle. An
application which asks for fullscreen twice, as SDL2 does while it creates its
window, ends up not fullscreen on the client.

Windows which never ask for fullscreen are not affected.

## What breaks without the case

A fullscreen game shows its picture in the corner of the client's screen, over
the rest of its first frame, which was scaled. A program which only repaints
what has changed stops updating altogether. In the scenario
`program-fullscreen` of `live-wayland-programs` the checks
`surface_fills_the_client_window` and `each_partial_update_shown` fail
(observed with an ordinary pygame program).

## Embedded-source context

`Surface.request_fullscreen()` (`xpra/wayland/server/surface.pyx`) only emits a
signal, and `WaylandWindowServer.fullscreen()` toggles the `fullscreen`
property of the model, which reaches the client as window metadata. The state
which wlroots keeps for the application is never set:
`wlr_xdg_toplevel_set_fullscreen()` is declared in `wlroots.pxd` and has no
caller. `focus()` shows the pattern for the only state which is sent,
`wlr_xdg_toplevel_set_activated()`. wlroots expects its compositor to answer the
request with a `configure` in any case, and keeps the requested value in
`toplevel.requested.fullscreen`.

Retire the case when the upstream server sets the fullscreen state from the
application's request.

## Surrounding code and ownership map

| Step | Owner |
| --- | --- |
| Request of the application, its value | wlroots, `wlr_xdg_toplevel.requested` |
| Listener of the request, first `configure` | `Surface.request_fullscreen()`, `Surface.commit()` (`surface.pyx`) |
| Window metadata for the clients | `WaylandWindowServer.fullscreen()`, property `fullscreen` of the model |
| Size of the fullscreen window | the client's window manager; `Surface.resize()` applies what the client reports |

## Mechanism and lifecycle

`request_fullscreen()` passes the requested value to
`wlr_xdg_toplevel_set_fullscreen()`, which schedules a `configure` with the
state, and emits the same value. The model takes that value instead of
toggling, so a repeated request changes nothing, and `unset_fullscreen` turns
the state off for the application and the client alike.

wlroots only accepts a state once the surface is initialized. An application
can ask before its first commit; `commit()` therefore applies the requested
value together with the first `configure`, where the size is set.

The first size is still the one of the server's own output. The client then
reports the size of its fullscreen window, and `resize()` sends it to the
application together with the state.

Everything runs on the main thread, inside wlroots callbacks.

## Case-commit and integration ownership

The commit changes `surface.pyx` and `subsystem/window.py`. No dependency.
A program which scales its picture then does so for every frame, with a
viewport, which needs two other cases to be shown: `scaled-rgb-updates` for the
client to accept the pixels, and `wayland-damage-window-coordinates` for the
server to send later updates.

## Commit scope and non-goals

- `maximize` is still a toggle and is not reported to the application either.
  No failure was observed: a repeated request restores the window, which is
  what the button of a GTK3 window expects.
- A window which the user makes fullscreen, or restores, with the client's
  window manager is not reported to the application, as before.
- The output on which the application asked to be fullscreen is ignored.

## Regression design and clean control

There is no unit test: the request, the state and the `configure` belong to a
real `wlr_xdg_toplevel`, which no upstream test creates. The regression is the
live scenario. The native `wayland` gate compiles and loads the module.

## Durable live or package boundary

`program-fullscreen` of [`live-wayland-programs`](../../docs/runbooks/live-tests.md#ordinary-programs-on-native-wayland):
a pygame program at 640x480 on the native Wayland server, with a client screen
whose size is not the one of the server's output. Its surface must get the
size of the client window, and its picture must fill it, also after each of two
partial updates.

## Invariants not to simplify

- Use the requested value, do not toggle: applications repeat the request.
- Check `initialized` before setting a state: wlroots asserts it.
- Set the state before the first `configure` is scheduled, or the
  application starts as a normal window.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the native `wayland`
gate, the full legs, and `live-wayland-programs` within the complete live
suite.
