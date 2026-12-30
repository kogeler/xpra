# Close the QUIC listener after its connections

Code: the `Fork-Case: disconnect-before-server-exit` commit on `develop`
(`make -C fork-maintenance case-show CASE=disconnect-before-server-exit`).

## Boundary

A server ends when its last program is closed (`--exit-with-children`) or by a signal. It tells every
client the reason with a last packet. A client which is connected with `quic://` never gets this packet. All servers of a
session are affected (seamless, desktop, shadow), with the default options. Other connections are not, and
neither are `xpra stop` and `xpra exit`, which disconnect the clients half a second before the end.

## What breaks without the case

The client reports `Connection lost` and exits with an error, although the server ended normally. By
default `xpra attach` then tries to connect again to a server which is gone. It happens every time.

It was caught by the scenario `quic-opengl` of our standalone checks, in which the server ends with its last application: the
check `the client is told why the server ended` fails on both distributions.

## Embedded-source context

Upstream solved this for all other connections in `681b96dfa3` and `e135af4499`. A WebSocket protocol queues its last packet from the main
loop, so the server now lets the main loop run for 250 ms (`XPRA_QUIT_DELAY`) between the two halves of its end: `cleanup()`
disconnects the clients, `late_cleanup()` frees what is left.

QUIC sessions are WebSocket sessions too, but `cleanup()` also closed what they are sent with. All connections of a QUIC
listener use its one socket, while each TCP connection has its own. And only the asyncio loop may call aioquic. Both were gone before
the main loop ran.

Rejected:

- To queue the last packet at once instead of from the main loop. It fails when another packet is still in the queue, usually
  the one which removes the last window, and it goes back behind the solution of upstream.
- To close all listeners late. New clients could connect to a server which is about to exit.

Retire the case when a QUIC client of upstream is told why its server ends.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Order of the end | `ServerCore.clean_quit()`, `cleanup()`, then `quit()` and `late_cleanup()` in `xpra/server/core.py` |
| Listening sockets | `NetworkServer.sockets`, closed by `cleanup_sockets()` and `late_cleanup()` in `xpra/server/subsystem/network.py` |
| Socket of the QUIC connections | the listener, `close_endpoint()` in `xpra/net/quic/listener.py` |
| The last packet | `_queue_close()` in `xpra/net/websockets/protocol.py` |
| Calls of aioquic | the asyncio thread; `stop_asyncio_loop()` in `xpra/common.py` ends it |

## Mechanism and lifecycle

`cleanup_sockets()` keeps the QUIC listeners in `self.sockets` and closes the others, as before. The main loop runs, the
protocols queue the reason, the write threads hand it to the asyncio loop, and aioquic sends it. Then `late_cleanup()` of the
network subsystem closes what is left in `self.sockets`, the remaining protocols are closed by force, and the asyncio loop stops.

Closing the listener tells the clients that their connection has ended, which they need when the reason did not get through.
It is only a call which waits for the asyncio thread, and the process ends right after `late_cleanup()`. So
`ThreadedAsyncioLoop.stop()` waits until the thread has made the calls before it, for one second at most. Without this a
client whose server was busy sending stayed for the whole idle timeout of QUIC, in 4 of 12 sessions on a slow link.

A server which fails before its main loop runs has no `late_cleanup()`. The process ends then, and the asyncio thread is a daemon
thread, so nothing waits for it.

## Case-commit and integration ownership

One method of the subsystem, one line of `ServerCore` which moves, and the end of the asyncio thread, which
clients use as well. No dependency.
[`quic-connection-end`](../quic-connection-end/README.md) is for a server which cannot send a reason any more.

## Commit scope and non-goals

For 250 ms longer than before, the QUIC port of a server which exits is still open. A client which connects in this time gets a connection
which is closed at once.

A server which exits while megabytes are still on their way to a slow client cuts them off, and the reason behind
them as well.

## Regression design and clean control

`test_quic_connections_outlive_the_cleanup` in the upstream module `network_test` runs both halves of the real `ServerCore` with the
real `NetworkServer`, and records when each of three listeners and the asyncio loop are closed. On the clean source all are closed in the first
half. Upstream's own tests of this order stay as they are.

`test_the_last_calls_are_made_before_the_exit` stops a real loop which is busy: a call which was made before must have
happened. On the clean source it has not. Stopping the loop from its own thread must not wait.

## Durable live or package boundary

`quic-opengl` of the standalone checks: the server ends with its last application, and the log of the client must have the reason. `quic-end`: the server
ends while it sends more than a slow link can take, and the client has to end too, with or without the reason.

## Invariants not to simplify

- What carries a connection must live until the main loop has run once more.
- The process must not end before the asyncio thread has closed the connections.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md) with the manifest's modules, also
`PATCH_MODE=tests-only` as the clean control, the full legs, the complete live suite, and the
scenarios `quic-opengl`, `quic` and `quic-end` on both distributions.
