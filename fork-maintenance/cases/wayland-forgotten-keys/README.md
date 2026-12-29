# Forget the keys pressed in a Wayland window which is gone

Code: the `Fork-Case: wayland-forgotten-keys` commit on `develop`
(`make -C fork-maintenance case-show CASE=wayland-forgotten-keys`).

## Boundary

An application closes a window when a key is pressed, not when it is released. The window of the client goes too, and
when the key is released, the client may have no window with the focus. Then it sends no release, and the server
keeps the key as pressed until its key repeat timeout, 1 to 2 seconds later. The Wayland server is affected, with
keyboard synchronization, which is the default. The X11 server is not: it clears its keys when the window with
the focus goes.

## What breaks without the case

Escape closes a dialog. If the next one is opened within a second, Escape does nothing there, and has to be pressed
again. The same happens with Enter, Ctrl+w and every other key which closes a window.

It was caught by our E2E tests of the user interface: 12 of 64 sessions with 10 dialogs each, over SSH and QUIC. When
the key is released while there is no window, every second press is lost.

## Embedded-source context

`_handle_key()` in `xpra/server/subsystem/keyboard.py` ignores the press of a key which is in `keys_pressed`. The
release is missing because GTK gets no event for a window which is destroyed; the log of the client shows the press and no
release. `WindowServer._focus()` of X11 calls `clear_keys_pressed()` when the focus goes to no window.

Rejected: `clear_keys_pressed()` here as well. It forgets the modifiers, which are still held down for the next
window. Also rejected: a release sent by the client for its closed window, because the client does not know whether the key is
still held down, and older clients would keep the failure.

Retire the case when the Wayland server of upstream forgets these keys.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| End of a window | `WaylandWindowServer.destroy()` |
| Pressed keys and the repeat timer | `KeyboardManager` in `xpra/server/subsystem/keyboard.py` |
| What is forgotten | `WaylandKeyboardManager.forget_keys_pressed()` |
| State of the modifiers in the application | `update_keyboard_modifiers()`, from every key packet |

## Mechanism and lifecycle

When the window which has the focus is destroyed, the server forgets its pressed keys and stops the repeat timer. No
release is sent: the application has lost the focus of the keyboard with its window, which ends its pressed keys.

A release which still arrives finds no pressed key and is ignored with a debug message, as before. Modifiers stay in
the list, so their release reaches the next window.

## Case-commit and integration ownership

One method and its call. No dependency.

## Commit scope and non-goals

A key which is still held down when its window goes is repeated by the client, if it has the next window. Its first repeat is
now a new press there, as in a local X11 session. A focus which leaves all windows without closing one is not changed: no
failure is known.

## Regression design and clean control

`CloseWindowKeyTest` uses the real window and keyboard subsystems with a recording device: the same key in the next window, a late
release, a modifier which is held while three windows are closed, and the end of a window without the focus. The first three
fail on the clean source.

## Durable live or package boundary

`close-dialogs` of the standalone checks: an application whose dialogs are closed by Escape, then by Ctrl+w with Ctrl held down,
six times each. The key is released before the next dialog opens. Every dialog must get its key, with a Wayland server
and with an X11 server.

## Invariants not to simplify

- The modifiers stay.
- Only the end of the window with the focus counts.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the modules in `tests-only` and `patched` mode, the full legs, the
scenario `close-dialogs` on both distributions, `live-wayland-keyboard` and the complete live suite.
