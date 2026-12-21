# No window-destroy before the hello

Code: the `Fork-Case: window-destroy-before-hello` commit on `develop`
(`make -C fork-maintenance case-show CASE=window-destroy-before-hello`).

## Boundary

A window which closes while a client is connecting is announced to that client
before the server's `hello`. Before the `hello` the client accepts only the
connection packets, so it treats `window-destroy` as invalid and disconnects.
Any seamless server is concerned; the rest of the connection sequence is not
changed.

## What breaks without the case

`xpra attach` fails with `unknown or invalid packet type 'window-destroy'` and
`Connection failed` when an application closes a window at that moment.
`live-xpra-detach` catches it in its churn scenarios, which open and close
windows while clients attach: `client.churn-NN exited before descendant
capture`. Observed once in 67 attaches on source `a07b426259`.

## Embedded-source context

Every other window packet already waits for the `hello`: `new_window`,
`window_metadata`, the geometry and restacking packets go through
`WindowsConnection.can_send_window()`, which tests `hello_sent`, and `bell`,
`window_grab` and `window_ungrab` test it themselves. `lost_window()` has no
test because it cannot use `can_send_window()`: the window is gone and the
client's window filters no longer apply. Upstream `e59daacb39` fixed the same
omission for the audio level and signal packets.

## Surrounding code and ownership map

| Step | Owner |
| --- | --- |
| Accepts the client: stores its source, then schedules the rest with `idle_add` | `ClientSessionServer.hello_oked` |
| Sends the `hello`, then the existing windows | `ClientSessionServer.process_hello_ui` → `WindowServer.send_initial_windows` |
| Broadcasts a closed window to every stored source | `WindowServer.do_remove_window` |
| Decides what a client is sent | `WindowsConnection` (`xpra/server/source/window.py`) |

## Mechanism and lifecycle

`lost_window()` sends only once `hello_sent` is set. Nothing is lost: a client
without the `hello` has not been told about any window, and
`send_initial_windows()` later goes through the windows which still exist.
`do_remove_window()` and `process_hello_ui()` both run on the main thread, so
no window can close between the `hello` and the initial windows.

## Case-commit and integration ownership

The commit changes `lost_window()` and adds one test to the upstream module
`unit.server.source.window_test`. No dependency; no other case changes these
files.

## Commit scope and non-goals

The connection sequence, `can_send_window()` and the client's handling of
unknown packets are unchanged.

## Regression design and clean control

`WindowConnectionTest.test_lost_window_before_hello` closes a window before
and after the `hello` and checks the packets sent. On the clean source the
first one is sent and the test fails on that assertion. The interleaving
itself is exercised by the live churn only.

## Durable live or package boundary

`live-xpra-detach`. The race is rare, so one pass does not prove the fix; the
test does. The profile proves that attaching and detaching still work.

## Invariants not to simplify

Do not replace the test with `can_send_window()`: it asks the window filters
about a window which is already gone, and the client would keep it.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`patched` and `tests-only` modes, the three full legs, and `live-xpra-detach`
with `STACK=develop`.
