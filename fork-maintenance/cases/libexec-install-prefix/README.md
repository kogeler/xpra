# Find the helpers of the install prefix

Code: the `Fork-Case: libexec-install-prefix` commit on `develop`
(`make -C fork-maintenance case-show CASE=libexec-install-prefix`).

## Boundary

Xpra installs helper programs into `<prefix>/libexec/xpra`: `xdg-open`,
`daemonizer`, `auth_dialog`, `xpra_signal_listener` and others. It looks for
them in `/usr/libexec/xpra` and below its resources directory, which is
`<prefix>/share/xpra`. An installation with a prefix other than `/usr` never
finds them. If the machine also has a package of Xpra in `/usr`, it uses the
helpers of that other version.

## What breaks without the case

An application of the session which opens a link does not open it on the client.
`--forward-xdg-open`, which is on by default, puts the directory of the `xdg-open`
helper in front of `$PATH`; without the helper the application starts the
`xdg-open` of the server, or finds none. The other helpers are missing in the
same silent way: the login dialog of `--auth=exec`, and the exact process ID of
`ibus-daemon`.

The `xdg-open` helper then asks the server with the command `xpra`, which it
takes from `$PATH`. An installation outside of `$PATH` fails there as well:
`failed to forward to xpra server ... No such file or directory: 'xpra'`.

It was caught by starting Xpra from a directory of the user, by its full path.
The check
`an application opens a link through Xpra` of the standalone scenario
`self-start` fails every time.

## Embedded-source context

`find_libexec_command()` got the resources directory in `9dd2a4aa1e` and the
`Helpers` directory of the macOS bundle in `c3e31172cd`. Neither is where
`setup.py` installs the files below another prefix. `get_install_prefix()`
already answers where Xpra is installed, and `do_get_system_conf_dirs()` finds
`<prefix>/etc/xpra` with it. No statement of the maintainer about this function
was found.

Rejected: searching relative to `sys.argv[0]`, which `get_install_prefix()`
already does; `get_xpra_command()` in the helper, because it answers with the
script which runs, here the helper itself.

Retire the case when upstream looks into the install prefix.

## Surrounding code and ownership map

| User | Helper |
| --- | --- |
| `NetworkServer.init_local_sockets()` in `xpra/server/subsystem/network.py` | `xdg-open`, by its directory |
| `may_start_ibus()` in `xpra/x11/subsystem/keyboard.py` | `daemonizer` |
| `xpra/auth/exec.py` | `auth_dialog` |
| `xpra/client/subsystem/window/signalwatcher.py` | `xpra_signal_listener` |

## Mechanism and lifecycle

The install prefix is searched first, so that an installation uses its own
helpers. For a package of a distribution it is `/usr`, and the result does not
change. The other places stay as they were.

`xdg-open` knows its own path, `<prefix>/libexec/xpra/xdg-open`, and starts
`<prefix>/bin/xpra`. That is the version which put this helper into `$PATH`. If
there is no such file, it falls back to `$PATH` as before.

## Case-commit and integration ownership

One entry in the list of `find_libexec_command()` in `xpra/util/io.py` with an
assertion in an upstream test, and the command in `fs/libexec/xpra/xdg-open`.
Links are forwarded only with both. No dependency.

## Commit scope and non-goals

Where `setup.py` installs the helpers, and what `xdg-open` does with a file or a
link. No other helper starts `xpra`.

## Regression design and clean control

`test_libexec_discovery_and_absolute_command` has a helper in every place and
expects the one of the install prefix; the clean source returns the one of
`/usr`. The helper itself is covered only by the scenario.

## Durable live or package boundary

`self-start` of the standalone checks: an application of a real session runs
`xdg-open` with a link, and the client opens it.

## Invariants not to simplify

The install prefix comes before `/usr`: helpers of another version are not
ours.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused modules in
`tests-only` (the changed test fails) and `patched` modes, the full legs, and
the scenario `self-start` of the [standalone checks](../../docs/runbooks/standalone.md#check)
on both distributions. No live profile reaches this path; the complete live
suite only shows that nothing else changed.
