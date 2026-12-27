# Release the Wayland keyboard before the compositor

Code: the `Fork-Case: wayland-keyboard-cleanup` commit on `develop`
(`make -C fork-maintenance case-show CASE=wayland-keyboard-cleanup`).

## Boundary

The Wayland server gives its virtual keyboard to a seat of the compositor. When the
server ends, the compositor destroys the seat, but nothing tells the keyboard. A client
which goes away at the same time still resets the focus and the modifiers, through a
callback of the main loop. If the main loop runs once more after the compositor is gone,
the keyboard writes to the seat which does not exist any more.

Only the Wayland backend is affected, with the default options.

## What breaks without the case

The server ends with a segmentation fault instead of a clean exit. The last cleanup does
not run, and whoever started the server sees a crash. The client does not notice it: it has
been told already that the session is over.

It was caught while another failure of a slow computer was reproduced: a GTK program was
ended while a client was attached, on a processor with other work. 17 of 48 servers crashed
like this, and none of 48 on an idle computer. The user's action is an ordinary one: to
close the last program of a session.

The main loop runs again only when the worker thread is still busy for 50 milliseconds
after the cleanup (`quit_worker()`), here with the icon of the program's window. A program
which is closed soon after its first window appeared, or a slow computer, is enough.

## Embedded-source context

`WaylandKeyboard.cleanup()` exists, and the other methods of the class expect that it "can
have run before a packet gets here", but no code calls it. The precedent is
`WaylandPointerManager.cleanup()` in the file beside it, which releases its device. The one difference: the keyboard keeps its device object,
because `clear_keys_pressed()` of the base class also runs from such a late callback and
needs one.

Rejected: not to run the callback when the server is closing. Other subsystems of all
backends listen to the same signal.

Retire the case when upstream releases the keyboard device.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| The `wlr_keyboard` and its use of the seat | `WaylandKeyboard` in `xpra/wayland/server/keyboard.pyx` |
| Creation and release of the device | `WaylandKeyboardManager` in `xpra/wayland/server/subsystem/keyboard.py` |
| The seat | the compositor, which `WaylandManager.cleanup()` destroys after the other subsystems |
| The late callback | `do_cleanup_source()` in `xpra/server/subsystem/client_session.py`, then `reset_focus()` in the window subsystem |

## Mechanism and lifecycle

The subsystems are cleaned in the reverse order of their creation, so the keyboard comes
before the compositor. The base class first releases the pressed keys, with a device which
still works. Then the device frees its `wlr_keyboard`, which also detaches it from the seat.
From now on its methods which would use the seat return at once.

## Case-commit and integration ownership

One method of the subsystem and one test. No dependency. `wayland-client-layout-lists` and
`wayland-keysym-level` change the keymap in the same file, not the life of the device.

## Commit scope and non-goals

`WaylandKeyboard.focus()` has no such guard. It would need a window which still has the focus
after the compositor has gone, and no run has reached that.

## Regression design and clean control

`test_cleanup` in the upstream module of the Wayland keyboard requires that the cleanup of the
subsystem reaches the device. The device is the fake one of that module, because the crash
itself depends on freed memory. On the clean source the device is never told.

## Durable live or package boundary

Every live profile with a Wayland server requires the exit status 0 of the server, which a
crash does not have. The moment is rare on a fast computer; the hosted runners of the release
are slower.

## Invariants not to simplify

- Release the keyboard before the compositor destroys its seat.
- Keep the device object: late callbacks still use it.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md) with the manifest's modules, also
`PATCH_MODE=tests-only` as the clean control, the full legs and the complete live suite.
