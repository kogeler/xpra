# Start the screen of xpra top from the main thread

Code: the `Fork-Case: top-curses-seccomp` commit on `develop`
(`make -C fork-maintenance case-show CASE=top-curses-seccomp`).

## Boundary

`xpra top <display>` starts `curses` when the server accepts the connection. This
runs on the thread which parses packets, and that thread has a seccomp filter
which does not allow it to open files. `curses` has to read the description of
the terminal from a file, so it fails. The default options are enough, on any
system with seccomp.

## What breaks without the case

`xpra top :100` shows nothing but `error processing hello packet from server:
setupterm: could not find terminal` and ends. It fails every time;
`--seccomp=no` avoids it.

It was caught by running every command of Xpra on a clean system. The check `xpra
top draws` of the standalone scenario `self-start` fails.

## Embedded-source context

The filter of this thread became strict after its handlers had been moved elsewhere;
`xpra/seccomp/parse.py` and `docs/Usage/Seccomp.md` describe that work. The canon is
to leave the thread: packet handlers which open files are declared with
`main_thread=True`, and `GObjectClientAdapter.quit()` goes through `idle_add()` with
the same reason in its comment. `server_connection_established()` is not a packet
handler, so the case uses `idle_add()`.

Rejected variants:

| Variant | Why not |
| --- | --- |
| Start `curses` before the connection | A failed connection would print its error into a screen which is then erased. |
| Allow the filter to open files | Weakens the protection of every client. |

Retire the case when upstream starts `curses` outside of the parse thread.

## Surrounding code and ownership map

`TopSessionClient` in `xpra/client/base/top.py`: `setup()` creates `stdscr`;
`input_thread()` waits for it, then draws and reads keys; `cleanup()` ends the
screen. `InfoTimerClient` asks the server for its information.

## Mechanism and lifecycle

`setup()` now runs from the main loop, which is not filtered. `input_thread()`
already polls until `stdscr` exists, so the order does not matter to it, and
`update_screen()` only sets a flag. If the client quits first, the main loop ends
and the screen is never created; `cleanup()` accepts that.

## Case-commit and integration ownership

One call in `top.py`. No dependency.

## Commit scope and non-goals

`TopClient`, the list of all sessions, starts `curses` from the main thread already.
What `top` shows does not change.

## Regression design and clean control

No unit test: it would need a terminal, a server and a filtered thread, which the
scenario has. `unit.client.command_test` covers the commands of this family.

## Durable live or package boundary

`self-start` of the standalone checks runs `xpra top` against a real server in a
pseudo-terminal, with the default options, and checks that it draws.

## Invariants not to simplify

Nothing which opens files may move back to `server_connection_established()`.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`patched` mode, the full legs, and
the scenario `self-start` of the [standalone checks](../../docs/runbooks/standalone.md#check)
on both distributions. No live profile reaches this path; the complete live
suite only shows that nothing else changed.
