# Keep the state of a Wayland window the same for the application and the client

Code: the `Fork-Case: wayland-window-states` commit on `develop`
(`make -C fork-maintenance case-show CASE=wayland-window-states`).

## Boundary

A window can be maximized, fullscreen or minimized by its application, for
example with a button in its title bar, and by the user, with the window
manager of the client. A Wayland application learns from the next `configure`
which state its window has: also when it has asked for that state itself. The
Xpra server with `--backend=wayland` passes these states on in neither
direction:

- it never puts a state into a `configure`, so the application must believe
  that its window is a normal one;
- it ignores the state which the client reports;
- it handles each request of an application as a toggle, without looking at
  what was requested.

Smallest sequences, each with a server started with `--backend=wayland`:

| Action | Expected | Actual |
| --- | --- | --- |
| An SDL2 game starts fullscreen at 640x480 | its picture fills the screen | it is drawn in the top left corner |
| The user leaves fullscreen with the window manager, then presses F11 in the application | fullscreen again | nothing: the server takes the second request for leaving fullscreen |
| The application restores a window which is not maximized | nothing changes | the window is maximized |
| Over a slow connection, the user double clicks the minimize button of an application | the window is minimized | the second click brings it back |

The X11 server does all of this. Windows which nobody maximizes, minimizes or
makes fullscreen are not affected.

## What breaks without the case

The failures were caught by running ordinary programs on the Wayland server
and using their windows. They do not depend on the options or on the hardware,
and all but the last one happen every time:

- a fullscreen game plays in a corner of the screen, and a program which only
  repaints what has changed stops updating there. In `live-wayland-programs`
  the scenario `program-fullscreen` fails on `surface_fills_the_client_window`,
  `first_picture_shown` and `each_partial_update_shown`;
- the maximize button of a GTK3 application and F11 work every other time. The
  scenario `program-states` fails on `maximize_steps_right` and
  `fullscreen_steps_right`;
- a double click on the minimize button of an application leaves its window on
  the screen, when the second click arrives before the window is gone: 10 of 10
  times with a network delay longer than the 100 to 150 ms between the clicks,
  and in none of 15 with a shorter one. `program-states` fails on
  `minimize_steps_right`.

## Embedded-source context

The toggle comes from the first version of the state handling (`3c668f92be`,
"basic state sync"), before the server had any way to answer. The functions of
wlroots which set the states of an `xdg_toplevel` are declared in
`wlroots.pxd` and have no caller. `Surface.focus()` shows the pattern, for the
only state which is sent, `wlr_xdg_toplevel_set_activated()`.

The other direction has its precedent in the X11 server:
`_set_window_state()` (`xpra/x11/subsystem/window.py`) applies the `state` of
a `window-configure` packet, only from the client which drives the session.
While no client does, X11 makes the sender the driver. The Wayland server leaves
that to keys and clicks, and accepts the state from every client until then,
the same condition as `may_move_pointer()` of the pointer subsystem.

The maintainer's reviews of this fork's patches say nothing about the window
states of the Wayland server. The upstream issue tracker was not searched.

The requested value, the answer to the application and the state from the
client belong to one change. A server which stops toggling but does not answer
breaks the title bar button of a GTK3 application, which then asks to maximize
again instead of restoring. One which answers but does not listen to the client
leaves the application in its fullscreen look after the user has left
fullscreen, which works without the case. Two other variants were rejected:

- To clear `iconic` with every `window-map`, as X11 does, instead of sending
  each request to minimize: a window which minimizes itself right after its
  start came back on the screen, see `wayland-window-unmap`.
- To wait for the client before the application is told its new state: with no
  client attached it would never get an answer, and wlroots requires one.

Retire the case when the upstream Wayland server configures its applications
with the requested state and with the one which the client reports.

## Surrounding code and ownership map

| Step | Owner |
| --- | --- |
| Request of the application and its value | wlroots, `wlr_xdg_toplevel.requested`; `Surface.request_maximize()`, `request_fullscreen()`, `request_minimize()` (`surface.pyx`) |
| State of the window for the server and every client | properties `maximized`, `fullscreen` and `iconic` of the model; a change is sent as window metadata |
| State as the application sees it | `Surface.set_state()`, the only caller of the wlroots setters |
| Both together | `WaylandWindowServer.update_state()` |
| State as the user has changed it | `update_window_state()` of the client (`xpra/client/gtk3/window/base.py`), `do_process_window_configure()` of the server |
| Minimized and restored by the user | `window-unmap` and `window-map`, see `wayland-window-unmap` |
| Size of the window | the window manager of the client; `Surface.resize()` applies what the client reports |

## Mechanism and lifecycle

**The application asks.** The signals `maximize` and `fullscreen` carry the
requested value. `update_state()` sets the property, which goes to the
clients, and answers the application with a `configure`. A repeated request
changes nothing, but it is answered too, as wlroots requires.

**The user acts.** The client reports `state`, and `update_state()` does the
same with it. State and size of one packet end up in one `configure`, because
wlroots sends it when the event loop is idle, and `flush()` comes after both.
The client receives its own change back as metadata, as from the X11 server. It
already has that state, so this changes nothing.

**Before the first commit** wlroots does not accept a state. `set_state()`
then does nothing, and `commit()` applies the requested values together with
the first `configure`. This is how a program starts maximized.

**Minimized** is not a state for a Wayland application: it can only ask for it,
and is never told that the window was restored. Each request is sent to the
clients, whatever the server remembers. A client ignores a request which it has
already carried out.

The size does not come with the answer to a request: the application is
configured with the new state and its old size first, and with the size of the
client's window as soon as the client has reported it.

Everything runs on the main thread, in packet handlers or wlroots callbacks.

## Case-commit and integration ownership

The commit changes `surface.pyx`, `subsystem/window.py`, and adds one class to
the upstream module `unit.wayland.window_test`.

No dependency. `wayland-window-unmap` handles the packets with which a client
minimizes and restores a window, and there the server forgets that the
application had minimized it. `program-states` needs both cases: without that
one a restored window stays slow.

A fullscreen program which scales its picture does so for every frame, with a
viewport. `scaled-rgb-updates` lets the client accept these pixels, and
`wayland-damage-window-coordinates` sends the later updates.

## Commit scope and non-goals

- With several clients, only the one which drives the session changes the
  state. The size still follows every client, as before: a second client which
  maximizes its window resizes the application, which is not told that it is
  maximized.
- A user who toggles a state faster than one round trip can lose the last
  change, because the client also applies the older state which comes back. The
  X11 server behaves the same.
- The `state` which `window-map` can carry is not read. The GTK client sends
  the state which its window manager gives to a new window, for example by a
  rule which maximizes every window, with the `window-configure` which follows.
  From the code, the Windows client can report there that a minimized window
  was restored as a maximized one; this was not tested.
- An application is told its new state one round trip before its new size, and
  draws one frame in the old size for it. The client's window has already grown
  then and is black around the old picture, as it is without the case, for as
  long.
- Seen only in the code, not reproduced: a client which reports a state for a
  popup, which has no `set_state()` (40 menus of a GTK3 application reported
  none), and a toolkit which asks for a state between an unmap and the next
  commit of the same toplevel, which only the application would learn (GTK3
  creates a new toplevel).
- A `state` without `maximized` or `fullscreen` still sends the application a
  `configure` which changes nothing.
- The output on which an application asks to be fullscreen is ignored.
- The application is not told that it is hidden (`xdg_toplevel` `suspended`).

## Regression design and clean control

`WaylandWindowStateTest` calls the handlers of a real `WaylandWindowServer`
with a real model; the native surface and the connection are mocks.

| Test | Clean source | With the case |
| --- | --- | --- |
| `test_the_application_is_told_what_the_user_does` | the model stays unchanged | model and surface get the state, once per packet; a client which does not drive the session, or has already gone, changes nothing |
| `test_each_request_to_minimize_is_sent` | the second request restores the window | both ask the clients to minimize it |

What an application requests, and the `configure` which it gets, belong to a
real `wlr_xdg_toplevel`, which no upstream test creates. The native `wayland`
gate compiles and loads the module; the live scenarios cover the behavior.

## Durable live or package boundary

Two scenarios of [`live-wayland-programs`](../../docs/runbooks/live-tests.md#ordinary-programs-on-native-wayland):

- `program-states`: a GTK3 window which starts maximized is maximized, made
  fullscreen, minimized and restored, alternately by the program and by the
  window manager of the client. The program decides from what it has been told,
  like a real title bar button. After every step the client window must have the
  expected state, and the program must know the state and the size of that
  window. The three groups of steps, one for each state, have a check of their
  own and start with a normal window, so that each failure shows by itself. The
  double click is forced: the program asks twice before the client can answer.
- `program-fullscreen`: a pygame program at 640x480, with a client screen whose
  size is not the one of the server's output. Its picture must fill the client
  window, also after each of two partial updates.

Neither one covers a second client, a slow network or a client other than GTK3
on X11.

## Invariants not to simplify

- Use the requested value, do not toggle: applications repeat requests.
- Change the model and the surface together. An application which is not told
  that it is maximized asks for it again instead of restoring its window.
- Check `initialized` before setting a state: wlroots asserts it.
- Accept the state only from the client which drives the session. Otherwise a
  second user who maximizes a window maximizes it for the first one.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`tests-only` (fails) and `patched` modes, the native `wayland` gate, the full
legs, and `live-wayland-programs` within the complete live suite.
