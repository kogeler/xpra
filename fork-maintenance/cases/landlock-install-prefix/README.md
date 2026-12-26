# Read the configuration of the install prefix under strict landlock

Code: the `Fork-Case: landlock-install-prefix` commit on `develop`
(`make -C fork-maintenance case-show CASE=landlock-install-prefix`).

## Boundary

With `--landlock=strict` a server may read only the paths which
`get_strict_landlock_read_paths()` lists. The list has the configuration
directories of the user, and `/etc` as a whole, but not the one of the install
prefix. An installation outside of `/usr`, `/etc` and `/opt` cannot read its
own files below `<prefix>/etc/xpra`.

## What breaks without the case

The server starts, but no window appears: an exception interrupts the setup of
each window, `PermissionError: [Errno 13] Permission denied:
'<prefix>/etc/xpra/content-type'`. It happens to every window, every time.

It was caught by starting Xpra from a directory of the user with
`--landlock=strict`, which is not the default. The check `strict landlock: the
server starts its application` of the standalone scenario `self-start` fails.

## Embedded-source context

Strict landlock came with `9e53793b92`. `get_system_conf_dirs()` is the
existing answer to where the configuration is, and the readers of these files
use it (`load_content_type_defs()`). The list already takes the resources, the
Python library and the user's configuration from the functions which own these
paths. No statement of the maintainer about this list was found.

Rejected: allowing the whole install prefix. For an installation in `~/.local`
that would open data of other programs.

Retire the case when upstream lists the system configuration directories.

## Surrounding code and ownership map

`get_strict_landlock_read_paths()` (`xpra/platform/posix/security.py`) builds the
list, `enforce_landlock()` applies it on the server and on the client.
`xpra/server/window/content_guesser.py` is the first reader which fails, when a
window is created after the restriction.

## Mechanism and lifecycle

The directories of `get_system_conf_dirs()` are added to those of the user. Most
are below `/etc` and `/usr` and were readable before; the new one is
`<prefix>/etc/xpra`. Access is read-only. Directories which do not exist are
skipped as before.

## Case-commit and integration ownership

One line and its import in `security.py`, one test in the upstream module. No
dependency.

## Commit scope and non-goals

The `default` landlock mode does not have the defect, because it allows the home
directory. Write access does not change.

## Regression design and clean control

`test_strict_reads_the_configuration_of_the_install_prefix` sets another prefix
and looks for its configuration directory in the list. It is missing on the
clean source.

## Durable live or package boundary

`self-start` of the standalone checks: a real server with `--landlock=strict`, on a
kernel with landlock, creates the window of an application.

## Invariants not to simplify

Use the functions which own the paths, not the prefix itself.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused modules in
`tests-only` (the new test fails) and `patched` modes, the full legs, and
the scenario `self-start` of the [standalone checks](../../docs/runbooks/standalone.md#check)
on both distributions. No live profile reaches this path; the complete live
suite only shows that nothing else changed.
