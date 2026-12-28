# Run Python helpers with the current interpreter

Code: the `Fork-Case: python-own-interpreter` commit on `develop`
(`make -C fork-maintenance case-show CASE=python-own-interpreter`).

## Boundary

Xpra starts Python itself for small tasks: it sources shell files such as
`/etc/profile` and prints the resulting environment, it starts `ibus` through
its `daemonizer`, and it wraps a server with `systemd-run`. The command for
that is looked up in `$PATH`: `python3.14`, then `python3`, then `python`.

That is a different interpreter whenever Xpra does not run with the one of the
system: an installation with its own Python, or a virtual environment. If the
system has none, the command does not exist at all. The default options are
enough, on every POSIX system except macOS, which has its own rule.

## What breaks without the case

A server which starts on a machine without a system Python does not read
`/etc/profile`: programs of the session miss what the administrator sets
there. Every start logs `Error 127 running source script '/etc/profile'` and
`failed to decode '/etc/profile' output`.

It was caught by starting Xpra with its own Python on a clean Ubuntu 26.04 and
a clean Debian 13. The check `server log: nothing failed to start` of the
standalone scenario `self-start` fails because of it, at every start.

## Embedded-source context

`get_python_execfile_command()` comes from the time when the scripts had no
interpreter of their own version. Its callers want the current one: the comment
in `xpra/scripts/main.py` says "make sure we run via the same interpreter", and
`do_get_xpra_command()` in `xpra/platform/posix/paths.py` already answers the
same question with `sys.executable` when that is a Python. The case uses the
same condition. No statement of the maintainer about this function was found.

Rejected: putting the directory of the interpreter into `$PATH`, which changes
the environment of the programs of the session.

Retire the case when upstream prefers `sys.executable` here.

## Surrounding code and ownership map

| User | What it runs |
| --- | --- |
| `env_from_sourcing()` in `xpra/util/env.py` | prints the environment after sourcing a file |
| `may_start_ibus()` in `xpra/x11/subsystem/keyboard.py` | the `daemonizer` script |
| `run_mode()` in `xpra/scripts/main.py` | the server below `systemd-run` |

Win32 and macOS replace the function and are not affected. The variables
`XPRA_PYTHON_COMMAND`, `XPRA_PYTHON_EXEC_COMMAND` and
`XPRA_PYTHON_EXECFILE_COMMAND` still come first.

## Mechanism and lifecycle

The function returns `sys.executable` if its name contains `python`. Otherwise,
for example inside of a program which embeds Python, the lookup in `$PATH`
stays as it was. For the package of a distribution the result is the same
interpreter as before, with its full path.

## Case-commit and integration ownership

One condition in `xpra/platform/paths.py` and one test in an upstream module.
No dependency. [`python-isolated-helpers`](../python-isolated-helpers/README.md) builds on it: it adds the
option `-I` to the command.

## Commit scope and non-goals

How a file is sourced and which variables are taken from it do not change.

## Regression design and clean control

`test_python_command_is_our_interpreter` asks for the command with a `$PATH`
which has no Python. The clean source answers `python`, which does not exist.
`unit.util_env_test` covers the sourcing itself.

## Durable live or package boundary

`self-start` of the standalone checks: a real server on a system without Python
sources `/etc/profile`, and its log must not have a failed start.

## Invariants not to simplify

Keep the condition on the name: `sys.executable` may be empty or an embedding
program.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused modules in
`tests-only` (the new test fails) and `patched` modes, the full legs, and
the scenario `self-start` of the [standalone checks](../../docs/runbooks/standalone.md#check)
on both distributions. No live profile reaches this path; the complete live
suite only shows that nothing else changed.
