# Start isolated helpers from an isolated interpreter

Code: the `Fork-Case: python-isolated-helpers` commit on `develop`
(`make -C fork-maintenance case-show CASE=python-isolated-helpers`).

## Boundary

`python -I` starts an interpreter which ignores the variables of Python (`PYTHONPATH`, `PYTHONHOME` and
the others) and the packages which a user has installed below `~/.local`. A program which brings its
own Python needs that: these are meant for the Python of the system, and can break any other.

Xpra starts Python itself for small tasks: it sources shell files such as `/etc/profile`, it runs
its `daemonizer`, and it starts `xpra` again to ask the state of each session. These interpreters
were started without the option, whatever Xpra itself was started with.

Only an installation which uses `-I` is affected, as our standalone build does. Without the option
nothing changes.

## What breaks without the case

A user has set `PYTHONHOME` for another program. Xpra starts, but `/etc/profile` is not read, the
`daemonizer` fails, and `xpra displays` shows a session which works as `DEAD`. The log has `Fatal
Python error: Failed to import encodings module`.

It was caught by starting the standalone build, whose command has the option, with such variables. It fails
every time: in the scenario `environment` the check `xpra displays asks the session`, and those of the logs, which
may name only the own Python.

## Embedded-source context

[`python-own-interpreter`](../python-own-interpreter/README.md) made these commands use
`sys.executable`, because the helpers want the same interpreter as Xpra. An isolated one is a different
one without its option. Other options of the interpreter are not passed on, as before. No statement of
the maintainer about `-I` was found.

Rejected: removing the variables from the environment. The programs of the session get the
same environment, and there they belong to the user.

Retire the case when upstream passes the option on.

## Surrounding code and ownership map

| Function | What uses it |
| --- | --- |
| `get_python_execfile_command()` in `xpra/platform/paths.py` | sourcing of files, the `daemonizer`, `systemd-run` |
| `do_get_xpra_command()` in `xpra/platform/posix/paths.py` | everything which starts `xpra` again |

Win32 starts helpers with another program than its own, which the condition leaves alone. On macOS the
option is added only if Xpra itself has it, as everywhere.

## Mechanism and lifecycle

Both functions add `-I` when `sys.flags.isolated` is set and the command is the own interpreter. The
option comes before the script or `-c`, so what follows is unchanged. `XPRA_PYTHON_COMMAND` and the similar
variables still come first.

## Case-commit and integration ownership

A few lines in each function. It depends on `python-own-interpreter`: without that one the helpers may
use another interpreter, which does not get the option. The first change is in the caller of the function which
that case changes, so that each can be removed without a conflict.

## Commit scope and non-goals

The environment of all programs stays as the user has set it.

## Regression design and clean control

`test_isolated_interpreter_starts_isolated_ones` starts a real interpreter, once with and once without
`-I`, and compares both commands which Xpra gives there. Without the case the isolated one gets
commands without the option. In `tests-only` mode the dependency is missing as well, so there the
ordinary one fails too: it gets the interpreter from `$PATH`.

The test does not run the commands. The scenario does.

## Durable live or package boundary

`environment` of the standalone checks sets `PYTHONHOME`, `PYTHONPATH` with a broken module,
`PYTHONWARNINGS=error` and a broken package below `~/.local`. A server and a client must show the window,
`xpra displays` must find the session, and nothing in their logs or in the output of the `daemonizer`, `xdg-open` and the
CUPS backend may come from another Python. The application of the session must see the variables unchanged.

## Invariants not to simplify

Add the option only when Xpra itself runs with it.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the modules in `tests-only` and `patched`
mode, the full legs, and the scenarios `environment` and `self-start` of the
[standalone checks](../../docs/runbooks/standalone.md#check) on both distributions. The live suite uses the same
executables.
