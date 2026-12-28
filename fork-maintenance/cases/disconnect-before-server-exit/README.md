# Send the reason before the server exits

Code: the `Fork-Case: disconnect-before-server-exit` commit on `develop`
(`make -C fork-maintenance case-show CASE=disconnect-before-server-exit`).

## Boundary

A server ends when its last program is closed (`--exit-with-children`) or by a signal. It tells every
client the reason with a last packet, and then its process exits, whether the packet has left or
not. `xpra stop` and `xpra exit` are not affected: they disconnect the clients half a second before
the end.

All servers of a session are affected (seamless, desktop, shadow), with the default options.
With a plain connection it is a race, which a busy or slow computer loses. With `ws://`, `wss://`
and `quic://` the packet is lost each time. A client which is disconnected while the server goes
on is not affected.

## What breaks without the case

The client reports `Connection lost` and exits with an error, although the server ended
normally. By default `xpra attach` then tries to connect again to a server which is gone. A
QUIC client gets nothing at all: its windows stay on the screen, frozen, until the connection
times out after about a minute.

It was caught by `client_exit_zero` in `live-wayland-programs` (`program-attach`) and in
`live-debian-server-wayland-programs` (`program-paste`), each once in three passes of the set on four processors.

| Sessions which lost the reason | Without the case | With the case |
| --- | --- | --- |
| TCP, processors with other work | 10 of 410 | 0 of 420 |
| TCP, the write thread is 20 ms late | 9 of 15 | 0 of 10 |
| WebSocket, idle computer | 14 of 15 | 0 of 30 |
| QUIC, idle computer | 5 of 5 | 0 of 12 |

## Embedded-source context

`ServerCore.do_cleanup()` waits 0.1 seconds, "just a bit of time for the protocol packet
flush". `ServerBase.do_cleanup()`, which every session server uses, replaced it and never waited.

`86db566bf3` ([#5166](https://github.com/Xpra-org/xpra/pull/5166)) fixed another way to lose the
same packet, `b098d4a406` made the server complete it once, and `dbca65a3e8` gave WebSockets their
closing handshake. All of them rely on the main loop for what cannot be done at once.

Rejected: to run the main loop during the cleanup. A signal handler has queued `sys.exit()` there,
which would end the cleanup half way.

Retire the case when upstream sends the last packet of a server without its main loop.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Order of the exit | `ServerCore.cleanup()`: disconnect all, `do_cleanup()`, close the sockets |
| The last packet, plain | `do_flush_then_close()` in `xpra/net/protocol/socket_handler.py` |
| The last packet, WebSocket and QUIC | `_queue_close()` in `xpra/net/websockets/protocol.py` |
| Writing | the write thread, from a queue for one packet |

## Mechanism and lifecycle

The packet was lost in three ways:

1. It was in the queue, and the process ended before the write thread ran. The pause of
   `ServerCore` now applies to all servers.
2. Another packet was in the queue, usually the one which removes the last window. The last packet
   then waited for a timer of the main loop, which never came. Now the main thread gives the write
   thread up to 0.1 seconds to take the queued packet, normally less than one millisecond.
3. A WebSocket queued it in a callback of the main loop, which had already stopped. Now it does so at
   once when it is called on the main thread, as a server does.

If the write thread is stuck with a client which does not read, the timers continue as before.

## Case-commit and integration ownership

One line in the server, one helper of the protocol with a call in each of the two protocols.
No dependency. [`disconnect-after-write-error`](../disconnect-after-write-error/README.md) is the
other end: there the packet has arrived, and the client does not read it.

## Commit scope and non-goals

A server which exits while megabytes are still on their way to a slow client cuts them off, and the
reason behind them as well. Nobody waits longer than 0.1 seconds for such a client.

QUIC needs nothing more than TCP here. In 20 exits of each kind both delivered the reason every time on
a quiet link and with 20% of the packets lost; on a link of 8 Mbit/s with a full queue both lost it every
time, and the client exited with code 1. For QUIC that takes
[`quic-connection-end`](../quic-connection-end/README.md). With a client which was gone, the server
ended within 3 seconds.

## Regression design and clean control

`test_disconnect_behind_queued_packet`, for both protocols, lets no timer and no callback run and holds
the write thread until the queue is looked at. `test_cleanup_waits_for_disconnect_packets` requires
the pause between the disconnection and the closing of the sockets, for both server classes. On the
clean source the first one fails for both protocols, the second one for `ServerBase`.

## Durable live or package boundary

Every live profile whose server ends first requires the exit status 0 of the client; four processors
show the race. In the scenario `quic-opengl` of the standalone checks the server ends with its last
application, and the log of the client must have the reason. This fails without the case.

## Invariants not to simplify

- The last packet may not depend on the main loop.
- The wait has a limit: one client which does not read may not keep the server alive.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md) with the manifest's modules, also
`PATCH_MODE=tests-only` as the clean control, the full legs, the complete live suite, and the
scenarios above.
