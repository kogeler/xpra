# Notice a QUIC handshake which ends early

Code: the `Fork-Case: quic-early-handshake` commit on `develop`
(`make -C fork-maintenance case-show CASE=quic-early-handshake`).

## Boundary

The QUIC client opens its session before the handshake is done, and a task watches the handshake in
the background. aioquic remembers a completed handshake only when something is already waiting for it. When
the answer of the server is handled before the task has started, the task waits for something which has
happened already, and gives the connection up after `XPRA_CONNECT_TIMEOUT`, 20 seconds.

Every QUIC client can meet it, with WebSocket and with WebTransport. The other transports have no such task.

## What breaks without the case

The session works, and after 20 seconds the client ends it with "Connection failed" and code 18,
the code for a server which cannot be reached. A handshake which fails early is reported after 20 seconds
instead of at once.

It was caught by a run of our standalone checks on GitHub: a client of the scenario `quic-end` ended with code 18
exactly 20 seconds after it had connected. How often it happens depends on how late the event loop is. On one
computer, through the loopback interface, 1 of 40 connections was dropped without any delay, and 40 of 40 with a delay of 3
milliseconds. All 80 handshakes were completed.

## Embedded-source context

`QuicConnectionProtocol._process_events()` of aioquic sets `_connected` only together with the result of
an existing waiter, so `wait_connected()` never returns when it is called later. `_watch_handshake()`
in `xpra/net/quic/client.py` is started with `ensure_future()` after the first packet has been sent, and
the loop may read the answer before it runs the task.

Rejected: starting to wait before the first packet is sent, which needs an extra turn of the loop and another
signature of `_watch_handshake()`; and setting the private `_connected` of aioquic.

Retire the case when `wait_connected()` of aioquic returns after a completed handshake, or when upstream no
longer depends on it.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Events of the handshake and of the end | `XpraQuicConnectionProtocol.quic_event_received()` |
| Waiting for the handshake | `XpraQuicConnectionProtocol.wait_connected()` |
| Callers | `_watch_handshake()`, and `connect()` in `_quic_connect()` without fast open |
| Exit code of a failed handshake | `_watch_handshake()` |

## Mechanism and lifecycle

`wait_connected()` first looks at what the protocol has recorded. A completed handshake returns at once, also when
the connection has ended since: its sessions are already closed. A connection which ended without a handshake raises
the same `ConnectionError` as aioquic. Otherwise aioquic waits as before.

Events and waiting share the asyncio thread, and nothing runs between the look and the start of the waiting.

## Case-commit and integration ownership

One method. It depends on [`quic-connection-end`](../quic-connection-end/README.md), which records
`handshake_completed`.

## Commit scope and non-goals

The timeout and the exit codes stay as they are, and so does the fast open.

## Regression design and clean control

`EarlyHandshakeTest` lets the real aioquic protocol handle the events first and starts the real
`_watch_handshake()` afterwards. It must end without using its timeout: without an error after a completed handshake,
with the reason of the server after a failed one. Without the case both tests time out.

The events are made by the test, so it does not show that a real answer can be that early. The scenario does.

The upstream test container skips the QUIC modules, see
[`quic-webtransport-stream`](../quic-webtransport-stream/README.md#regression-design-and-clean-control).

## Durable live or package boundary

`quic-handshake` of the standalone checks: the client code of the build connects 20 times to a real server while
its event loop is busy for 50 milliseconds after the first packet. All sessions must outlive a timeout of 2 seconds.

## Invariants not to simplify

- Look at the completed handshake before the end of the connection, or a session which has ended normally
  gets the exit code of a failed handshake.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the module in `tests-only` and `patched`
mode with [`standalone-check CASE=`](../../docs/runbooks/standalone.md#check), the full legs,
and the scenarios `quic-handshake`, `quic-end` and `quic` on both distributions. No live profile reaches this
path; the complete live suite only shows that nothing else changed.
