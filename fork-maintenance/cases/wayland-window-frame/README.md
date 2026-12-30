# Draw the frame of the Wayland windows which rely on it

Code: the `Fork-Case: wayland-window-frame` commit on `develop`
(`make -C fork-maintenance case-show CASE=wayland-window-frame`).

## Boundary

A Wayland application and its compositor agree on who draws the frame of a window: the title bar with its
buttons. The protocol for this is `xdg-decoration`. The Xpra server with `--backend=wayland` answers every
application that it will draw the frame, whatever the application has asked for. It then tells its clients
that the window has no decorations. So nobody draws the frame.

Every application which speaks the protocol is affected, with the default options and any client: Chromium and
Electron, Qt, SDL and most terminals. GTK does not speak it and draws its own frame, so its windows are right.

| The application | It is told | Frame expected | Frame without the case |
| --- | --- | --- | --- |
| asks for nothing | the server draws it | client of Xpra | none |
| asks the server to draw it | the server draws it | client of Xpra | none |
| asks to draw it itself | the server draws it | its own | none |
| gives up the protocol later | nothing | its own | its own |
| does not speak the protocol | nothing | its own | its own |

## What breaks without the case

The window has no title bar: it cannot be moved, maximized or closed with the mouse. It was found in real use with
the Spotify client, started with `--ozone-platform=wayland` in a seamless session and shown by the GTK client on
an X11 desktop. It happens every time. In `live-wayland-programs` the scenario `program-frames` fails on
`frames_as_negotiated`, `frame_follows_each_change` and `later_client_shows_the_frames`.

## Embedded-source context

`new_toplevel_decoration()` of the compositor always answered with the mode of the server (`b8f4c06161`,
"by default, wayland windows use CSD"), and the signal `ssd`, which was meant to reach the window, only wrote a line to
the log. It was sent when the object is created, before the application can ask for anything, so it was
always false. Requests which came later were not read. `f63b669224` made the server forget the object when the
application destroys it before its first commit; the case keeps that listener and holds on to the object until then.

The state of a window which changes with a commit is read in `WaylandWindowServer.commit()`:
`update_colourspace()`, `update_content_types()` and `update_opaque_region()` are the precedents, and
`update_decorations()` is one more of them. It replaces the signal. `track_toplevel()`, which only this signal used,
is left as it is. The property `decorations` and what the clients do with it exist for X11 windows.

The upstream issues and the discussion of the Wayland server
([#387](https://github.com/Xpra-org/xpra/issues/387)) have nothing about this defect.

Rejected:

- To tell the application to draw its frame itself, always. That is one line, and right for most of them. Applications
  which cannot draw one, such as many games and terminals, would stay without, and the window manager of the user
  could not treat the windows like its own.
- To change the property as soon as the object is destroyed. An application destroys it right before its window, and
  the frame would vanish for a moment before the window does. The protocol also says that it takes effect with the
  next commit.
- To use the mode of the last commit, `current.mode`, instead of the one which was told. A window can be sent to the
  clients before the application has committed anything with that mode, and the frame would be added to a window
  which is already on the screen.

Retire the case when the Wayland server of upstream sends `decorations` for these windows.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Object of the protocol, what was asked for and what was told | wlroots, `wlr_xdg_toplevel_decoration_v1`: `requested_mode`, `scheduled_mode` |
| Its lifetime in the server, and the answer | `Surface.set_decoration()`, `clear_decoration()`, `apply_decoration_mode()` in `surface.pyx` |
| Property `decorations` of the window | `WaylandWindowServer.update_decorations()`, from `commit()`; sent with a new window, then with each change |
| The frame | the client: `_is_decorated()` and `set_decorations()`. The GTK client has a title bar of its own, or leaves it to the window manager: with `--headerbar=no`, and for windows whose size is limited |

## Mechanism and lifecycle

1. The application creates the object. wlroots accepts a mode only once the surface is initialized, so the
   answer may have to wait for the first commit, as before.
2. The application gets the mode which it has asked for, or the one of the server if it has no preference. A new request
   (`set_mode`, `unset_mode`) is answered in the same way, whenever it comes. Only a request is answered: an
   answer makes the application commit, and an answer to that commit would never end.
3. Each commit copies the mode into the property. The window may have been sent to the clients before: then
   they get the change as metadata.

   A new window is sent by the `commit()` which maps it. wlroots emits `map` before that commit, so sending the window from
   `map()` told the clients the state of the commit before. Zed asks for its own frame between the two,
   and the clients created its window with a frame which went at once.
4. When the application destroys the object, both listeners go, which wlroots requires. The next commit removes the frame.
   When the window is destroyed, wlroots destroys the object first.

Popups are not toplevels: they have no such object, and their property stays false.

The picture of a window has the same size with and without a frame, because the client reports the size of its
picture, and the position of the pointer relative to it.

## Case-commit and integration ownership

The commit changes `surface.pyx`, `compositor.pyx`, the model and the subsystem of the windows, with one test in each of two
upstream modules. No dependency. [`wayland-window-close`](../wayland-window-close/README.md) makes the button in the
frame work: without it the frame has a button which does nothing. Each works alone.

## Commit scope and non-goals

- An application which draws its own frame keeps it. It is not asked to give it up. Its window may no longer
  be opaque then: Zed has round corners, and stops to declare an opaque region. Xpra uses no H.264 for a window with
  alpha, as for any other. Zed has the option `"window_decorations": "server"`.
- The X11 server is not changed.
- The older protocol of KDE (`org_kde_kwin_server_decoration`), which GTK3 speaks, is not offered.

## Regression design and clean control

`test_decorations` in the upstream module `compositor_test` runs the real compositor with a client which writes the protocol
itself. For each request it checks what the application is told and what the window reports, changes its mind three times,
requires that an ordinary commit is not answered, and destroys the object. On the clean source the first
application which asks for its own frame is told that the server draws it.

`test_the_frame_follows_the_application` in `window_test` uses the real model and requires one notification for each
change of a dynamic property, which is what the clients get. The surface is a mock. On the clean source there is none.
`test_the_frame_is_known_when_the_window_is_sent` shows a window whose application has asked after its first commit.

Neither one shows a frame. The live scenario does.

## Durable live or package boundary

`program-frames` of [`live-wayland-programs`](../../docs/runbooks/live-tests.md#ordinary-programs-on-native-wayland): one program
with five windows, one for each row of the table, and one which asks after its window is known to the client. The
first client has the default options and draws the title bars itself. The program changes its mind five times. The picture
below a title bar must be exact, and two clicks must arrive where the user has clicked. A second client, which attaches
later, must show the same frames; there the window manager draws them. The window which draws its own frame asks for it like
Zed, and the client has to create it without one.

The Zed editor runs in `live-rgb` with its own frame, which is its default, and in `live-h264` with the one of the client.

Spotify itself is not in the test. The clients for Windows, macOS and HTML5 were not tried.

## Invariants not to simplify

- What the application is told and what the clients show have to agree. Every other combination has no frame, or two.
- Answer requests only, not commits.
- Remove both listeners when the object goes: wlroots aborts otherwise.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the native `wayland` gate in `tests-only` and `patched` mode,
the full legs, and `live-wayland-programs` within the complete live suite.
