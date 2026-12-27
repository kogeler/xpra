# Don't log an error when a window closes with the focus

Code: the `Fork-Case: vanished-window-state` commit on `develop`
(`make -C fork-maintenance case-show CASE=vanished-window-state`).

## Boundary

The X11 seamless server keeps `_NET_WM_STATE` of every window up to date. When a
window which has the focus is closed by its application, the server takes the focus
away from its model, which writes this property once more. The window does not exist
any more, and the X11 server answers with `BadWindow`.

Any client and any program are affected, with the default options.

## What breaks without the case

The log of the server gets an error with a traceback and a second backtrace of about
twenty lines, for an ordinary event: the user closed a window. Nothing else happens.

It was caught by the checks of the standalone executable on a GitHub runner with
Debian 13: `server.log: no traceback` failed in all three scenarios which close a GTK
program, `ssh`, `quic` and `quic-opengl`. On a fast computer the same scenarios
passed in every run, also with two processors only.

The difference is when the answer of the X11 server arrives. `raw_prop_set()` does
not wait for it, because it is inside of another X11 context. An answer which comes
later is found at the end of the outer context, which ignores it. One which has
arrived already is raised at once, and the same outer context logs it as an error.
With `XPRA_X_SYNC=1`, where every request waits for its answer, it happens each
time: three of three closed windows.

## Embedded-source context

`xlog` around this property is older than the focus packets which change it:
`658c9cffec` made the server synchronize `_NET_WM_STATE_FOCUSED` with them.
`d0562f016e` cares about `_NET_ACTIVE_WINDOW` for the same event, and uses `xswallow`.
So do the other places of the window models which expect that a window may be gone.
No statement of the maintainer about this message was found.

Rejected: not to update the state of a lost window in `_lost_window()`. A focus packet
of the client can arrive before the server knows that the window is gone, and a window
which is only withdrawn still needs the update.

Retire the case when upstream accepts a missing window here.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| The property and its state | `BaseWindowModel._sync_state()` in `xpra/x11/models/base.py` |
| Focus of a window which goes away | `_lost_window()`, `_focus()` and `set_focused_state()` in `xpra/x11/subsystem/window.py` |
| X11 contexts | `xlog`, `xswallow` in `xpra/x11/error.py` |

## Mechanism and lifecycle

`_sync_state()` ignores errors of the X11 server always, not only when they come late.
They stay visible with `-d x11,util`. The state of the model changes as before.

## Case-commit and integration ownership

`_sync_state()` and its unit test. No dependency.

## Commit scope and non-goals

The other users of `xlog`: none of them has shown such an error.

## Regression design and clean control

`test_lost_focused_window` gives a real window the focus, destroys it, and takes the focus
away while every X11 request waits for its answer. Without the case the error is
logged.

## Durable live or package boundary

The standalone scenarios `ssh`, `quic` and `quic-opengl` close a GTK program with the
focus, and refuse a traceback in the log of the server. `live-xpra-detach` audits
the logs of X11 servers.

## Invariants not to simplify

The model has to lose the focus even if the window is gone.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`tests-only` (it fails) and `patched` modes, the full legs, the standalone scenarios on
both distributions, and the complete live suite.
