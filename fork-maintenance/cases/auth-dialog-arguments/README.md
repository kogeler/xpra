# Pass the arguments to the authentication dialog

Code: the `Fork-Case: auth-dialog-arguments` commit on `develop`
(`make -C fork-maintenance case-show CASE=auth-dialog-arguments`).

## Boundary

With `--auth=exec` a server asks its user before it lets a client in: it starts
the helper `auth_dialog` with a description of the client and a timeout. The
helper calls the dialog without these arguments, and ends with a `TypeError`
before anything is shown.

## What breaks without the case

Nobody can log in: the dialog never appears, and every client is refused with
`authentication failed`. The log of the server has `main() missing 1 required
positional argument: 'argv'`. It happens every time, with the default command of
this module, on X11 and on Wayland.

It was caught by the checks `dialog: the user accepts` and `dialog: the user
refuses` of the standalone scenario `logins`.

## Embedded-source context

`main()` in `xpra/gtk/dialogs/auth_dialog.py` got its parameter in `c308461d81`,
which changed all entry points for the C launcher. The helper script in
`fs/libexec/xpra` calls the same function and was not changed. It is the only
script there which does. No report of this defect was found.

Rejected: a default value of the parameter, since the function has nothing to show
without the arguments.

Retire the case when upstream passes the arguments.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Command `${auth_dialog} ${info} ${timeout}` | `Authenticator` in `xpra/auth/exec.py` |
| Start of the dialog | `fs/libexec/xpra/auth_dialog` |
| Dialog, its exit code is the answer | `main()` in `xpra/gtk/dialogs/auth_dialog.py` |

## Mechanism and lifecycle

The script passes `sys.argv`. The dialog shows the first argument, counts down the
second one, and answers with its exit code: 0 lets the client in.

## Case-commit and integration ownership

One line in the helper script. No dependency.
[`libexec-install-prefix`](../libexec-install-prefix/README.md) finds the helper in
an installation outside of `/usr`; for a package in `/usr` this case is enough.

## Commit scope and non-goals

What the dialog shows, its timeout, and the other modules for logins.

## Regression design and clean control

No unit test: the defect is in a script which needs a display.
`unit.auth.auth_handlers_test` covers the module which starts it.

## Durable live or package boundary

`logins` of the standalone checks: a real server starts the dialog for a real
client. Accepting lets the client in, refusing does not.

## Invariants not to simplify

The first argument of the function is the name of the program, as in `sys.argv`.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`patched` mode, the full legs, and
the scenario `logins` of the [standalone checks](../../docs/runbooks/standalone.md#check)
on both distributions. No live profile reaches this path; the complete live
suite only shows that nothing else changed.
