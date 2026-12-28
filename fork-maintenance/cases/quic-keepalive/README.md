# Keep a silent QUIC connection open

Code: the `Fork-Case: quic-keepalive` commit on `develop`
(`make -C fork-maintenance case-show CASE=quic-keepalive`).

## Boundary

QUIC gives a connection up when nothing has arrived for 60 seconds, the default of aioquic. Usually
the pings of Xpra are more frequent. A session without them (`--pings=no` or `--minimal` on the
client) in which nothing happens for a minute loses its connection, even when the server
has pings enabled. A TCP session with the same options stays: Xpra enables the keepalive of
every TCP socket.

## What breaks without the case

The user comes back after a minute, the window is still there, and no key or click
reaches the application. With [`quic-connection-end`](../quic-connection-end/README.md) the client
would exit instead of hanging, which is no better for a session where everything works.

It was caught by comparing QUIC with TCP in the checks of our standalone client. It happens every time:
after 66 seconds of silence a key arrives over TCP and never over QUIC, and the check `QUIC: a key
reaches the application after a minute of silence` of the scenario `quic-idle` fails.

## Embedded-source context

`xpra/net/bytestreams.py` sets `SO_KEEPALIVE` for TCP, after 10 seconds of silence and unless
`XPRA_SOCKET_KEEPALIVE=0`. Nothing does the same for QUIC. No statement of the maintainer about
it was found. `ping()` of aioquic sends the PING frame of QUIC and waits for the reply.

Rejected: a longer idle timeout, which would also delay the discovery of a peer which is gone; and
enabling the pings of Xpra, which the user has switched off.

Retire the case when upstream keeps silent QUIC connections open.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Idle timeout | aioquic, for each side of the connection |
| Switch | `SOCKET_KEEPALIVE` in `xpra/net/bytestreams.py`, shared with TCP |
| Connection of a client | `_quic_connect()` in `xpra/net/quic/client.py` |
| Pings | `_keepalive()`, a task of the asyncio loop which `_quic_connect()` starts |

## Mechanism and lifecycle

Every 10 seconds the client sends a PING frame and waits for the acknowledgement. The frame renews
the timeout of the server, the reply that of the client, so one side is enough. A server sends
none: it does not keep the forgotten connections of others open.

The next ping starts only after the reply to the last one, so they cannot pile up. When the
connection ends, aioquic raises `ConnectionError` in the waiting ping, or the task sees
`connection_terminated` before the next one.

A peer which is gone is now found after 60 to 70 seconds instead of 60: the first packet which is
sent after the last received one renews the timeout as well (RFC 9000, 10.1). 67 seconds were
measured.

## Case-commit and integration ownership

One function and its start in `_quic_connect()`, which no other case changes. No dependency: the
session stays usable with and without `quic-connection-end`.

## Commit scope and non-goals

The `pings` option and the pings of Xpra stay as they are. They also measure the latency and show
an unresponsive server, which this does not.

## Regression design and clean control

`test_pings_until_the_connection_ends` connects through the real `_quic_connect()` with an interval of 10
milliseconds. A stand-in for the protocol counts the pings and ends the connection instead of the fourth
reply: four pings are required, no task may be left, and none is sent when the switch is off. The
clean source sends none at all.

The test has no real connection, so it does not show that a ping renews the timeout on both sides.
The scenario does.

The upstream test container skips the QUIC modules, see
[`quic-webtransport-stream`](../quic-webtransport-stream/README.md#regression-design-and-clean-control).

## Durable live or package boundary

`quic-idle` of the standalone checks: two clients with `--minimal`, one over QUIC and one over TCP, are
silent for 66 seconds, then a key of each must reach the application.

## Invariants not to simplify

- Wait for the reply before the next ping, or they pile up on a link which has failed.
- Only the client sends them.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the module in `tests-only` and `patched`
mode with [`standalone-check CASE=`](../../docs/runbooks/standalone.md#check), the full legs,
and the scenarios `quic-idle` and `quic-end` on both distributions. No live profile reaches this
path; the complete live suite only shows that nothing else changed.
