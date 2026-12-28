# End the sessions of a QUIC connection with it

Code: the `Fork-Case: quic-connection-end` commit on `develop`
(`make -C fork-maintenance case-show CASE=quic-connection-end`).

## Boundary

A QUIC connection ends when the other side closes it, or when nothing has arrived for its idle
timeout of 60 seconds. aioquic reports both with one event. Xpra stored the event and told nobody:
the sessions of the connection went on waiting for data which could not come any more.

Clients and servers are affected. With the default options, the pings of Xpra end such a session
later. Without them (`--pings=no`, `--minimal`) nothing does. A client which gets the last packet of
its server is not affected, and TCP reports the end of the connection by itself.

## What breaks without the case

- The server ends while a slow link is still busy, so its last packet does not arrive. The windows
  stay on the screen of the client, frozen, for about another minute, and without pings for ever.
- The server is killed or the network fails: the same without pings.
- A client is gone: a server without pings keeps it, and counts it as connected.

It was caught by our E2E tests of the user interface, which wait for the client to end with its
session. It happens every time. In the scenario `quic-end` the checks `the client ends` fail for a killed
server and for one with a busy link, and so does `the server forgets a client which is gone`.

| | Without the case | With the case | TCP |
| --- | --- | --- | --- |
| Server ends, link busy, default options | code 1 after 53 s | code 1 after 7 s | |
| Server ends, link busy, no pings | runs after 95 s | code 1 after 4 s | code 1 after 2 s |
| Server killed, no pings | runs after 95 s | code 1 after 57 s, 67 s with `quic-keepalive` | code 1 after 0.3 s |
| Client killed, no pings | still counted after 80 s | gone after 58 s | |
| Server ends normally | code 0, with the reason | the same | the same |

## Embedded-source context

`connection_terminated` in `xpra/net/quic/protocol.py` was read only by the client, and only while it
connects. In [#5224](https://github.com/Xpra-org/xpra/issues/5224) the maintainer lists as not done yet
that the end of the QUIC connection is not passed on to its sessions. `fa65206dc9` wakes the
reader when a single session is closed; the case uses exactly that.

Retire the case when upstream ends the sessions together with their connection.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Event of the end | `XpraQuicConnectionProtocol.quic_event_received()`, on the asyncio thread |
| Sessions of a connection | `WebSocketClient`, `WebTransportClient`, `HttpServerProtocol` |
| End of one session | `XpraQuicConnection.close()`: the blocked `read()` gets the end of the data |
| What follows | the read thread of the protocol, as for any lost connection |
| Failed handshake of a client | `_watch_handshake()` in `xpra/net/quic/client.py`, with its own exit codes |

## Mechanism and lifecycle

When the event arrives, every session of the connection is closed. The end is queued behind the
packets which have arrived before it, so a reason which made it to the client is still
read first and the client exits with 0.

Each of the three protocol classes keeps its sessions in a dictionary of its own, and the one of the
server also has the requests for pages. `get_sessions()` gives the common class what it needs from them.

While a client connects, the event means that the handshake has failed. `_watch_handshake()` then
sets the exit code before it wakes the reader. Closing the session first would lose that code, so
sessions are closed only after the handshake: a wrong certificate still gives 19, no server
18. `handshake_completed` remembers it from the event of aioquic, whose own flag is only set
on a side which waits for the connection, never on a server. A server can have a session before the end
of the handshake only through early data, which the clients of Xpra do not send; the login timeout ends it.

`close()` sends nothing on a connection which has ended, and a second call does nothing.

## Case-commit and integration ownership

`protocol.py` decides, the client and server classes name their sessions. No dependency:
`close()` of a session works the same with and without
[`quic-webtransport-stream`](../quic-webtransport-stream/README.md), because nothing is sent on a connection
which has ended. [`quic-keepalive`](../quic-keepalive/README.md) changes another function of `client.py`; it
keeps a session which is only silent from ending like this.
[`disconnect-before-server-exit`](../disconnect-before-server-exit/README.md) sends the reason in the first
place.

## Commit scope and non-goals

How long QUIC waits is not changed. A client which loses its server does not find out earlier than
the idle timeout, except when the server closes the connection.

## Regression design and clean control

`test_connection_ends` uses the three real protocol classes with their real sessions, and a request
for a page beside those of the server. After the handshake it requires what has arrived and then the end of the
data. Without a handshake it requires that nothing wakes the reader, because `_watch_handshake()` has to do it.
On the clean source each class fails: the session still waits for data.

The events of QUIC and the HTTP/3 connection are made by the test, so it does not show that aioquic
reports the end of a real connection. The scenario does.

The upstream test container skips the QUIC modules, see
[`quic-webtransport-stream`](../quic-webtransport-stream/README.md#regression-design-and-clean-control).

## Durable live or package boundary

`quic-end` of the standalone checks, without pings, in three pairs of containers: the server is killed
with SIGKILL; the application ends while the link of 8 Mbit/s is full; the client is killed. The exit code of the
client and the number of clients which the server reports are the oracles. The refused certificate is part of the
scenario `quic`.

## Invariants not to simplify

- Data which has arrived comes before the end.
- The exit code of a failed handshake belongs to `_watch_handshake()`.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the modules in `tests-only` and `patched`
mode with [`standalone-check CASE=`](../../docs/runbooks/standalone.md#check), the full legs,
and the scenarios `quic-end`, `quic` and `quic-opengl` on both distributions. No live profile
reaches this path; the complete live suite only shows that nothing else changed.
