# Show the windows in xpra top

Code: the `Fork-Case: top-window-list` commit on `develop`
(`make -C fork-maintenance case-show CASE=top-window-list`).

## Boundary

`xpra top <display>` lists the windows of a session. The server's description of the
windows also has their `count` and `total`. `top` takes every value for a window,
and fails on the first number.

## What breaks without the case

As soon as the session answers, `xpra top` shows a Python traceback which ends with
`TypeError: 'int' object is not iterable`, written over the screen, instead of
the windows. The number of windows is wrong by two. It happens with the default
options, for every session of a server which has windows.

It was caught by the check `xpra top shows the window` of the standalone
scenario `self-start`, after
[`top-curses-seccomp`](../top-curses-seccomp/README.md) had let `top` draw at all.
With `--seccomp=no` the failure does not depend on that case.

## Embedded-source context

`WindowServer.get_windows_info()` (`xpra/server/subsystem/window.py`) puts the two
counters beside the windows, whose keys are their IDs. `xpra info` prints the
whole table, so the counters are useful there. `top` is the only reader which
goes through all values. No statement of the maintainer about it was found.

Rejected: moving the counters on the server, which changes the output of `xpra info`
and leaves `top` broken with released servers.

Retire the case when upstream shows the windows again.

## Surrounding code and ownership map

`TopSessionClient.do_update_screen()` in `xpra/client/base/top.py` runs in the input
thread. `slidictget("windows")` returns the last description from the server, and
`get_window_info()` formats one window.

## Mechanism and lifecycle

Only values which are dictionaries are windows. The list is made before the
heading, so that the number of windows is the number of entries.

## Case-commit and integration ownership

One block of `do_update_screen()`. No dependency: `top-curses-seccomp` changes
another method of the class.

## Commit scope and non-goals

What is shown about a window does not change.

## Regression design and clean control

No unit test: the module has none, and a new one would have to replace the
terminal and the server. `unit.client.command_test` covers the commands of this
family.

## Durable live or package boundary

`self-start` of the standalone checks runs `xpra top` in a pseudo-terminal against a
real server with one window, and looks for `1 windows:` and the geometry of that
window.

## Invariants not to simplify

Do not select by key: the IDs of windows may arrive as numbers or as strings.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`patched` mode, the full legs, and
the scenario `self-start` of the [standalone checks](../../docs/runbooks/standalone.md#check)
on both distributions. No live profile reaches this path; the complete live
suite only shows that nothing else changed.
