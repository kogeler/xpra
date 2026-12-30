# Ask a Wayland application to close its window

Code: the `Fork-Case: wayland-window-close` commit on `develop`
(`make -C fork-maintenance case-show CASE=wayland-window-close`).

## Boundary

When a user closes a window with its title bar, the task bar or Alt+F4, the client of Xpra sends `window-close`, and the
server asks the application to close it. The application decides: it may ask back, or refuse. The Xpra server
with `--backend=wayland` does nothing with this packet, with the default options and any client. The X11 server is not
affected. An application which draws its own close button is not either, because a click on it is an ordinary click.

## What breaks without the case

The window cannot be closed, and the log of the server has `unimplemented packet handler for 'window-close'`. It was
found in real use with the Spotify client in a seamless session on the Wayland server. It happens every
time. `xpra control :100 close <wid>` answers that the window was closed, and nothing happens either. In
`live-wayland-programs` the scenario `program-frames` fails on `close_requests_arrive`.

## Embedded-source context

`WindowServer._process_close()` is only a warning, which every backend replaces. `Window.request_close()` of the
Wayland server was another one, "not implemented yet". The X11 server has the pattern for both:
`_process_close()` in `xpra/x11/subsystem/window.py` ignores a client which may only look, and calls `request_close()` of the
model, which sends `WM_DELETE_WINDOW`. The Wayland counterpart is `xdg_toplevel.close`, with
`wlr_xdg_toplevel_send_close()` of wlroots.

Rejected: the handler of X11 in the common class, for both servers. It would change the X11 server, whose handler
also repaints its root window overlay.

Retire the case when the Wayland server of upstream passes the request on.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| The user's request | `do_delete_event()` of the GTK client, then `WindowClose.window_close_event()`; the option `--window-close` |
| Who may close a window | `WaylandWindowServer._process_close()` |
| The request to the application | `Window.request_close()`, also for `xpra control close` |
| The event of the protocol | `Surface.close()` in `surface.pyx` |
| The end of the window | the application; `WaylandWindowServer.destroy()` when it is gone |

## Mechanism and lifecycle

The server sends the event and changes nothing else. If the application destroys its window, the clients are told
in the usual way. If it does not, the window stays on the client, which never closes a window by itself. A repeated
request is sent again.

The event is flushed at once, like an answered frame callback: nothing else may happen in an idle session which
would send it.

Three cases have no toplevel to ask: a window which is already gone, a surface which wlroots has destroyed while the
model still exists, and a popup, which belongs to its application. All three do nothing.

## Case-commit and integration ownership

One method in each of the four places of the table which belong to the server, and `close()` of the popup, which has the same
interface as a toplevel. No dependency. [`wayland-window-frame`](../wayland-window-frame/README.md) gives the window the
frame with the button.

## Commit scope and non-goals

- An application which does not answer is not killed. The X11 server does that only for windows which do not support the request;
  every Wayland window supports it.
- `xpra control delete` calls `send_delete()`, which only the X11 windows have.

## Regression design and clean control

`test_close` in the upstream module `compositor_test` runs the real compositor and model, and counts the events which a client
has received without waiting for anything else: none for its popup, one for each request to its window. After the client
is gone, a request does nothing. On the clean source no event arrives. `test_only_the_application_closes_its_window` in `window_test` calls the handler of the real
subsystem with a real model: a client which may only look, one which may close, an unknown window, and one whose surface
is gone. On the clean source the handler sends nothing.

## Durable live or package boundary

`program-frames` of [`live-wayland-programs`](../../docs/runbooks/live-tests.md#ordinary-programs-on-native-wayland): the user presses Alt+F4,
which Openbox turns into the request to close. One window refuses twice and must stay; two others must go. A second
client which attached with `--readonly=yes` tries it in vain, and the window must still be there.

## Invariants not to simplify

- The application decides. The server never destroys the window.
- A client which may only look cannot close anything.
- Send the event at once.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the native `wayland` gate in `tests-only` and `patched` mode,
the full legs, and `live-wayland-programs` within the complete live suite.
