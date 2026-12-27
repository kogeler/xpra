# Record the wakeup timer before it can run

Code: the `Fork-Case: ui-wakeup-timer-race` commit on `develop`
(`make -C fork-maintenance case-show CASE=ui-wakeup-timer-race`).

## Boundary

A thread of the client checks regularly that the main thread still runs: it schedules a timer
with a delay of zero, and stores its number for the cleanup. The main thread runs the timer and
clears the number. It can do both before the other thread has stored it. Then the number of a
timer which is gone stays there, and the cleanup tries to remove it.

Every GTK client is affected, with the default options.

## What breaks without the case

A client which exits prints `Warning: Source ID 203 was not found when attempting to remove
it`, with a line of the source code. Nothing else happens.

It was caught by the log check of `live-xpra-detach`, on four processors with other work: one
client of about 60. The user sees it only in a terminal.

## Embedded-source context

`520d1a9e3e` added `state_lock`, which both threads hold when they change the state of the
watcher. The timer is the only shared value which was left out.

Rejected: to ask the main loop whether the timer still exists before removing it. It hides the
wrong number instead of avoiding it, and a new timer could have the same one.

Retire the case when upstream stores the timer under the lock, or without a second thread.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Scheduling, and removal at the end | `poll_ui_loop()`, `cancel_ui_wakeup_timer()` in `xpra/util/ui_thread_watcher.py` |
| The timer itself | `ui_thread_wakeup()`, in the main thread |

## Mechanism and lifecycle

The polling thread now holds `state_lock` while it schedules the timer and stores its number.
`ui_thread_wakeup()` takes the same lock before it clears the number, so it waits for these two
steps. They take microseconds. The other holders of the lock run callbacks, for which the
polling thread already waits in the same loop.

## Case-commit and integration ownership

One statement moves under an existing lock, and one test in the upstream module. No dependency.

## Commit scope and non-goals

The intervals, the callbacks and the end of the thread stay as they are.

## Regression design and clean control

`test_wakeup_before_the_timer_is_recorded` delays the polling thread between the two steps, with
a real main loop and the real thread, and polls once. The cleanup must not print a warning. On
the clean source it prints the one which was seen.

## Durable live or package boundary

`live-xpra-detach` accepts no unexplained warning in the log of any of its clients. The moment is
rare, also on a slow computer.

## Invariants not to simplify

- Schedule the timer and store its number under the lock which `ui_thread_wakeup()` takes.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md) with the manifest's modules, also
`PATCH_MODE=tests-only` as the clean control, the full legs and the complete live suite.
