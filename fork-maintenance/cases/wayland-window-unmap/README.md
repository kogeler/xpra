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

It happens with the default options, every time, for any window which changes
while it is minimized. The second half of the case concerns every window which
is minimized with its own button and restored from the task bar.

## What breaks without the case

A minimized window with a video, a game or just a spinner goes on using the
network and the CPU of both sides: an animated 800x600 window used 97 MB/s
while it was shown and 49 MB/s while it was minimized. In the scenario
`program-minimized` of `live-wayland-programs` the check
`nothing_sent_while_minimized` fails. Every window which the application
closes also leaves `unimplemented packet handler for 'window-unmap'` in the
server log, because clients unmap a window which they are told to destroy.

A window which its own application has minimized is updated once per second
after the user has restored it, and the next client to attach shows it
minimized: the server never learns that it was restored. In the scenario
`program-states` the check `drawn_after_restore` fails: about 1 update per
second instead of 50. On upstream alone the application also cannot minimize
the window a second time, because its request toggles the state which was left
behind; `wayland-window-states` removes that toggle.

## Embedded-source context

The packet handler of the generic `WindowServer` is a placeholder, which logs
"unimplemented packet handler" since `17bde599b2`. `WaylandWindowServer`
overrides `_process_map()` only. The X11, shadow and desktop servers have both:
they record with `_window_mapped_at()` that the client does not show the window,
which makes its source idle. The X11 server then hides the window and the shadow
server stops its refresh timer, so no more pixels come. An `xdg_toplevel` cannot
be hidden by the compositor, so this second step has no equivalent here.

`WindowSource` already has the state which is needed: `suspend()` and
`resume()`, written for a client which goes to sleep. A suspended source
ignores damage and drops what is in flight. On this base only the case reaches
them: the `suspend` packet of a sleeping client arrives, but the handlers which
its connection has registered for the signal are not called.

`FrameCallbackModel` (`xpra/wayland/server/models/frame.py`) already answers
the frame callbacks of a window which no client can see, after
`XPRA_WAYLAND_FRAME_TIMEOUT` ("there may well be no client which can see this
window"), so the application neither stalls nor runs at full speed.

A window which stays `iconic` although the user sees it was also a defect of
the X11 server ([#5151](https://github.com/Xpra-org/xpra/issues/5151)): it was
sluggish, and `1e1c96494a` clears the state at the server.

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

If the application had minimized the window, its `iconic` property is cleared
first. While it is set, `WindowSource._iconic_changed()` locks the batch delay
of the source at one second. The X11 server clears it when it shows a window
which it had hidden. The equivalent here is a `window-map` from the client which
had unmapped the window, and not every `window-map`: the first one of a new
window can be on its way while the application already minimizes it, and
clearing `iconic` there brought such a window back on the screen.

The state belongs to one client: with several clients, the others keep
receiving the window. While every source is suspended, damage is not sent and
the frame timeout answers the application once per second, so it keeps
running, slowly.

Known divergence from the constraint to follow the precedents of the same area
([M11](../../docs/runbooks/case-review.md#the-canon-constraints-from-the-maintainer)):
the handlers do not use `_window_mapped_at()`, like those of the other servers.
That was tried, with a window which draws all the time:

| Server | Updates per second while minimized | In the first seconds after the restore |
| --- | --- | --- |
| Wayland, without the case | 24 | 50 |
| Wayland, `_window_mapped_at()` in both handlers | 1 | 9 |
| Wayland, with the case | 0 | 50 |
| X11, for comparison | 0 | 10 |

An idle source still sends, once per second, and nothing else stops the pixels
here. The divergence can go when the compositor can stop the application from
drawing, or when an idle source of an unmapped window sends nothing.

Other rejected variants:

| Variant | Why not |
| --- | --- |
| Clear `iconic` for every `window-map` | Tried: a program which minimizes itself 20 or 30 ms after its window is shown came back on the screen in each of four runs. |
| Tell the application with the `xdg_toplevel` state `suspended` | It would complement the case and not replace it: the application decides whether it stops drawing, and with several clients another one may still show the window. Not tried. |

## Case-commit and integration ownership

The commit changes `xpra/wayland/server/subsystem/window.py` and adds two tests
to the upstream module `unit.wayland.window_test`. No dependency.
`wayland-subsurface-stream-ownership` changes other methods of the same file;
with it, subsurfaces are part of their toplevel's pixels and stop with it. On
upstream alone each has a source of its own, which the case does not suspend;
upstream's `suspend_window_sources()` does not either.

## Commit scope and non-goals

- What the application asks for, and what it is told, belongs to
  `wayland-window-states`.
- Sleep and wake-up of the client do not change a minimized window, because
  their signal does not reach the window sources, see above. If upstream repairs
  that, `resume_window_sources()` would also resume a window which is still
  minimized.
- The application is not told that it is not visible (`xdg_toplevel`
  `suspended` state).
- A read-only client is not refused, as in upstream's `_process_map()` of this
  server. The X11 server ignores its `window-unmap`.

## Regression design and clean control

`WaylandUnmapTest.test_unmapped_windows_are_not_sent` sends the real packets to
a real `WaylandWindowServer` with a mock source: unmap suspends it, map resumes
it, and unmapping an unknown window is harmless. The clean source never
suspends ("Called 0 times").
`test_restoring_a_window_which_its_application_has_minimized` does the same
with a real model: it stays `iconic` for the first `window-map`, and not after
the restore. On the clean source it stays so for ever. What a suspended source
does, and the frame callbacks, are covered by the live gate.

## Durable live or package boundary

`program-minimized` of [`live-wayland-programs`](../../docs/runbooks/live-tests.md#ordinary-programs-on-native-wayland):
an animated GTK3 window is minimized with the window manager of the X11 client
for three seconds. The client log must show no update of it in that time while
the application's own record shows that it kept drawing; after the restore the
updates resume, and the last picture is exact. `program-states` minimizes its
window itself, and its picture must move again after the restore.

No gate covers the following. Tried by hand, and right with the case: a second
client keeps its updates while the first one has minimized the window; a client
which attaches after the restore shows the window normal; a client which sleeps
and wakes up while the window is minimized gets no update of it. Not tried: a
window manager which keeps minimized windows mapped, a read-only client, and
`--sharing=combine`.

## Invariants not to simplify

- Suspend the source of the client which sent the packet, not the window.
- Do not clear `iconic` for every `window-map`, see above.
- Resume before the refresh of `_process_map()`: a suspended source ignores it.
- Do not replace `suspend()` with `_window_mapped_at()`: an idle source still
  sends once per second, see the divergence above.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`tests-only` (fails) and `patched` modes, the native `wayland` gate, the full
legs, and `live-wayland-programs` within the complete live suite.
