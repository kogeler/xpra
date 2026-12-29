# Exit on a signal after the late cleanup

Code: the `Fork-Case: signal-quit-cleanup` commit on `develop`
(`make -C fork-maintenance case-show CASE=signal-quit-cleanup`).

## Boundary

A server which gets SIGTERM or SIGINT cleans up in two steps: `clean_quit()` at once, and `quit()` with the late
cleanup when the background worker has ended. If the worker needs more than 50 milliseconds, the second
step is delayed by a timer of 250 milliseconds. The exit of the process did not wait for it.

All servers which use `ServerCore` are affected, with every transport. `xpra stop`, `xpra exit` and the end of the
last program are not: they queue no exit of their own.

## What breaks without the case

The server exits with 143 as usual, and its session directory stays, with `server.pid`, `cmdline`, `config` and the
other files. Nothing in the log tells it. Everything else in `late_cleanup()` is skipped as well,
for example the end of the programs with `--terminate-children`.

It was caught by our E2E tests of the user interface: 3 of 96 ends of a server on two busy processors,
with SSH and with QUIC. With a worker which is busy for half a second it happens every time.

## Embedded-source context

`signal_quit()` queued `clean_quit` and `sys.exit(128 + signum)` one behind the other, in the same main
loop. `cb2cba1d29` ([#5186](https://github.com/Xpra-org/xpra/issues/5186)) moved the logging out of the signal handler
and kept this order. `quit_worker()` in `xpra/util/background_worker.py` delays its callback when the
worker is still alive.

Rejected: a longer wait for the worker in `quit_worker()`, which would block the main loop and only make the failure
rarer.

Retire the case when upstream exits after `quit()`.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Signal | `ServerCore.signal_quit()` |
| First step | `ServerCore.clean_quit()` |
| Waiting for the worker | `quit_worker()` in `xpra/util/background_worker.py` |
| Late cleanup, end of the main loop, exit | `ServerCore.quit()` |
| Limits | `deadly_signal()` for a second signal, `force_quit()` after 5 seconds |

## Mechanism and lifecycle

The signal handler records the signal, and `quit()` exits with 128 + signal as its last action, wherever it is called
from. Without a signal `quit()` returns as before, and the server exits with 0.

A second signal still ends the process at once. An error in one subsystem does not stop the cleanup of the others. If
`quit()` is never reached, `force_quit()` ends the process after 5 seconds.

## Case-commit and integration ownership

`ServerCore` only. No dependency. [`disconnect-before-server-exit`](../disconnect-before-server-exit/README.md) changes
what happens in the first step.

## Commit scope and non-goals

The waiting times of `quit_worker()` stay. The servers which do not use `ServerCore` have their own `signal_quit()`
without an exit.

## Regression design and clean control

`test_signal_quit_exits_after_late_cleanup` starts a process with a real `ServerCore`, main loop and worker, and sends
it SIGTERM: once with an idle worker, once with one which is busy for half a second. Both must run the late cleanup
once and exit with 143. The clean source fails only for the busy one.

The first step of the cleanup is left out, because the process has no session. The scenario has one.

## Durable live or package boundary

`signal-end` of the standalone checks: a real server whose worker always has something to do gets SIGTERM. It must exit
with 143 and leave no session directory. The live gate `live-wayland-programs` checks the exit codes and files of a
server which ends together with its bus.

## Invariants not to simplify

- Nothing may end the process between `clean_quit()` and `quit()`, except a second signal and the limit of 5 seconds.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the module in `tests-only` and `patched` mode, the full legs, the
scenario `signal-end` on both distributions, and the complete live suite.
