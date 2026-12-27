# Use the libnotify notifier only with a notification service

Code: the `Fork-Case: gi-notifier-service` commit on `develop`
(`make -C fork-maintenance case-show CASE=gi-notifier-service`).

## Boundary

The GTK client tries its notifiers in this order: D-Bus, libnotify, its own GTK
windows. The first two need a notification service of the desktop. The D-Bus one is
skipped without it, but the libnotify one is not: it never asks. A desktop without
such a service is a window manager without a desktop environment, for example, and
the libnotify bindings (`gir1.2-notify-0.7`) come with many other programs.

## What breaks without the case

No notification is shown, neither those of the remote session nor those of Xpra
itself. Each one logs `Error: failed to show notification` with
`The name org.freedesktop.Notifications was not provided by any .service files`.
The GTK windows, which need nothing, are never used.

It was caught by the log audit of the live profile `live-xpra-detach`: 339 lost
notifications in the scenarios `ssh-detach-churn`, with a client on Openbox.

## Embedded-source context

`DBUS_Notifier_factory()` in `xpra/notification/dbus_backend.py` returns nothing
without a service, and `make_instance()` then takes the next class. The libnotify
notifier was added to the list as a class, without such a check. No report of this
defect was found.

Rejected: removing the notifier, which still serves a client without `dbus-python`.

Retire the case when upstream checks for the service.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Order of the notifiers | `get_notifier_classes()` in `xpra/client/gtk3/client.py`, `get_backends()` in `xpra/platform/posix/notification.py` |
| Choice of the first which works | `make_instance()` in `xpra/util/objects.py` |
| libnotify | `xpra/client/gtk3/notifier.py` |
| GTK windows | `xpra/gtk/notifier.py` |

## Mechanism and lifecycle

The factory asks libnotify for the information about the service. If none answers, it
returns nothing, like the one for D-Bus, and the GTK notifier is next. The question
also starts a service which D-Bus can start on demand. The answer is not repeated: a service
which appears later is used after the next start of the client.

## Case-commit and integration ownership

The factory, its use in the GTK client, and a unit test. No dependency.

## Commit scope and non-goals

The D-Bus notifier with its warning, the GTK notifier, and the other platforms.

## Regression design and clean control

`notifier_test` replaces libnotify and runs the real `make_instance()`: without a
service the next notifier is taken, with one the libnotify notifier. The module fails to
run without the case.

## Durable live or package boundary

`live-xpra-detach`, scenarios `ssh-detach-churn`: the client has the bindings and no
service, and the log audit rejects lost notifications.

## Invariants not to simplify

Nothing may be raised without a service: `make_instance()` reports an exception as an
error of the installation.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`tests-only` (it fails) and `patched` modes, the full legs, and the complete live suite.
