# Collect the signal watcher after killing it

Code: the `Fork-Case: signalwatcher-kill-collect` commit on `develop`
(`make -C fork-maintenance case-show CASE=signalwatcher-kill-collect`).

## Boundary

The client starts one small helper, `xpra_signal_listener`, for each remote process
which has a window. When its last window goes away, `kill_signalwatcher()` asks it to
exit, waits 10 milliseconds, and then sends `SIGKILL` and returns. Nobody waits for
the killed process there.

While the client runs, its child reaper collects the process later. When the client
exits, it does not: the windows are destroyed during the cleanup, after the main loop
has ended, and the reaper looks at its children only once more. A helper which is not
gone at that moment is left behind.

Every GTK client on a POSIX system is affected, with the default options. A helper
which exits within the 10 milliseconds is not.

## What breaks without the case

The client exits with a child which it has never collected. Python reports it with
`-W always::ResourceWarning`: `subprocess 276 is still running`. In a container whose
first process does not collect orphans, the dead process stays. On an ordinary computer
the user sees nothing.

It was caught by `live-xpra-detach`, in a run whose computer was busy with other
tests: one of the clients which detach while windows open and close left its helper,
and the check of its log (`resource-leak`) failed. How often it happens depends on the
computer only. The helper needs about 7 milliseconds to exit on a fast one, which leaves
little of the 10; in that run the limit was exceeded in several of about 60 exits, and
one of these was not collected.

## Embedded-source context

`81096f3320` made the client always clean the pipes of the helper, and `3aac0c3542`
([#5161](https://github.com/Xpra-org/xpra/pull/5161)) closes its stdin when the request
to exit fails. The first version of that patch also waited after `SIGKILL`; this part
was dropped, because no run had shown the failure then.

The precedent for the solution is `WSLBridge.reap()` in `xpra/net/wsl.py`: it
waits for a limited time, kills, and waits again. `55d197dd07` leaves a slow SSH tunnel
to the reaper instead of waiting for it, but that process is not killed, and it can take
as long as it wants.

Rejected: a longer first wait. It would only make the failure less frequent, and a helper
which does not answer would block the client for that time, once for each remote process.
Rejected: a second look of the reaper at exit. It is shared by the server and all clients,
and it cannot know that a process has just been killed.

Retire the case when upstream collects the killed helper.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| The helper process and its pipes | `kill_signalwatcher()`, `clean_signalwatcher()` in `xpra/client/subsystem/window/signalwatcher.py` |
| Which helper serves which windows | `WindowSignalWatcher`, and `destroy_window()` in `xpra/client/subsystem/window/manager.py` |
| Exit status of children while the main loop runs | `ChildReaper` in `xpra/util/child_reaper.py` |
| Order of the exit | `XpraClientBase.cleanup()` in `xpra/client/base/client.py`: the subsystems first, then `reaper_cleanup()` |

## Mechanism and lifecycle

After `SIGKILL`, `Popen.wait()` collects the process. A killed process cannot delay its
end, so this returns as soon as the kernel has removed it. The limit of one second is for
a process which the kernel itself holds; it is then left behind as before, without an
error. `noerr()` covers this and is the way in which this function already ignores errors.

The reaper polls the same `Popen` object, so while the main loop runs it finds the status
which was recorded here, and calls the callback as before. Both run in the main thread.

## Case-commit and integration ownership

One added call in `kill_signalwatcher()`, and one test in the module which upstream has for
it. No dependency. `ssh-tunnel-close-owner` does the same for the SSH process of a client,
which another function owns.

## Commit scope and non-goals

The request to exit, `SIGTERM`, the 10 milliseconds and the reaper stay as they are. A
helper which is slow is still killed instead of ending by itself: it has nothing to save.

## Regression design and clean control

`test_killed_watcher_is_collected` starts a real process which ignores `SIGTERM` and never
reads its stdin, so the function has to kill it every time. It then requires the exit
status `-SIGKILL` without waiting itself. On the clean source the status is `None`. The
helper program itself and the exit of a client are not part of it.

## Durable live or package boundary

`live-xpra-detach`: a client detaches from a session whose windows open and close, and
exits. Its log must have no `ResourceWarning`, and it must have no child left. The limit is
exceeded only on a slow or busy computer, so a run on a fast one proves little; the hosted
arm64 runners of the release are slow.

## Invariants not to simplify

- Wait after `SIGKILL`, not only before it.
- Keep the wait limited: this runs in the main thread.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md) with the manifest's modules, also
`PATCH_MODE=tests-only` as the clean control, the full legs and the complete live suite.
