# Read the reason for a disconnection after a write error

Code: the `Fork-Case: disconnect-after-write-error` commit on `develop`
(`make -C fork-maintenance case-show CASE=disconnect-after-write-error`).

## Boundary

A server which ends tells its clients why, and closes the connection. A client may be sending
at that moment, for example the position of the pointer or the acknowledgement of a picture.
Its write fails, and the client closes the connection at once. The reason has arrived already,
but it is never read.

Every client and every transport which uses `SocketProtocol` is affected, with the default
options, and in the same way a server whose client goes away.

## What breaks without the case

The client reports `Connection lost` and exits with an error, although the server ended
normally. By default `xpra attach` then tries to connect again to a server which is gone.

It was caught by `live-wayland-programs` with four processors which had other work: the text
editor of `program-paste` ended the session, and `client_exit_zero` failed. With a client which
is slower than its server and a pointer which moves while the program is closed, it happened in
10 of 13 sessions, and with this case in none for this reason.

## Embedded-source context

`86db566bf3` ([#5166](https://github.com/Xpra-org/xpra/pull/5166)) fixed the other side of the same
symptom: the server closed the connection before it had sent the reason. `b098d4a406` made the
server complete that last packet once.

The precedent is `invalid()` in the same class: it schedules `_connection_lost()` after one second,
so that a packet which is on its way can still be handled.

Rejected: to stop the write thread without any timer. The parse thread closes the connection when it
has read everything, but it may not do so for a transport with two pipes, of which only one is closed.

Retire the case when upstream lets the parse thread finish after a write error.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Write thread and its errors | `_write_thread_loop()`, `_io_thread_loop()` in `xpra/net/protocol/socket_handler.py` |
| What has been received | `do_read_parse_thread_loop()`, which calls `read_eof()` at the end |
| Closing, once | `close()`, on the main thread for both |
| What the user is told | `_process_connection_close()` and `_process_connection_lost()` in `xpra/client/base/client.py` |

## Mechanism and lifecycle

The write thread ends, as before, but it leaves the connection open. The kernel still delivers what
the peer had sent before it closed. The parse thread reads this, hands it to the main thread, then
finds the end of the data and closes the connection. Normally all of this takes milliseconds. If the
parse thread does not get there, the timer closes the connection after one second, with the message of
the write error. `close()` does nothing the second time.

Packets which are queued in between are not sent; nobody could receive them.

## Case-commit and integration ownership

One statement of `_io_thread_loop()`, which only the write thread uses, and one test. No dependency.
`ssh-tunnel-close-owner` acts when the connection is closed, which happens as before.

## Commit scope and non-goals

A server which exits while megabytes are still on their way to a slow client cuts them off, and the
reason behind them as well. Nobody waits for such a client, and this case does not change that. Other
errors of the write thread still close the connection at once.

## Regression design and clean control

`test_write_error_after_disconnect` uses a real pair of sockets and the real connection class: the peer
sends its reason and closes, then the write thread runs, then the parse thread. The main thread's
callbacks are called directly, and the timer never fires. The packets must be the reason, then the lost
connection. On the clean source only the second one arrives. It runs for the plain protocol and for
WebSockets.

## Durable live or package boundary

Every live profile whose server ends first requires the exit status 0 of the client. The order of
events which loses the reason needs a slow client; the hosted runners of the release are slower than
this computer.

## Invariants not to simplify

- Do not close the connection from the write thread while something may be left to read.
- Keep the timer: the end of the data may never come.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md) with the manifest's modules, also
`PATCH_MODE=tests-only` as the clean control, the full legs and the complete live suite.
