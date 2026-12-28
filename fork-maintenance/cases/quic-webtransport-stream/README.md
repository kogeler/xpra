# Answer WebTransport requests on their own stream

Code: the `Fork-Case: quic-webtransport-stream` commit on `develop`
(`make -C fork-maintenance case-show CASE=quic-webtransport-stream`).

## Boundary

One QUIC connection carries many HTTP/3 streams. The client numbers them: its first
request uses stream 0, the next ones 4, 8 and so on. Xpra accepts up to two sessions on
one connection (`XPRA_QUIC_MAX_SESSIONS`), as WebSocket or as WebTransport.

A WebTransport session worked only on stream 0, and its end was the end of the whole
connection. Every server which listens on QUIC is affected (`--bind-quic`), with the
default options and before any login. WebSocket sessions are not affected.

## What breaks without the case

- A request on another stream gets no answer. The server logs an unhandled
  `AssertionError`, and keeps a session which nobody can use.
- When one of two sessions ends, the other one is cut off with it, whatever it is doing.

It was caught with a small HTTP/3 client in the checks of our standalone server, which asked for a
page first and for a session on the same connection next. It fails every time: in the scenario
`quic-webtransport` the checks `requests, after a page` and the similar ones. The clients of Xpra and its
HTML5 client open one session on stream 0 and do not meet it; any other HTTP/3 client which
reuses its connection does.

| Requests on one connection | Without the case | With the case |
| --- | --- | --- |
| WebTransport | 200 | 200 |
| page, WebTransport | 404, no answer | 404, 200 |
| WebSocket, WebTransport | 200, no answer | 200, 200 |
| WebTransport three times | 200, no answer, 503 | 200, 200, 503 |
| two sessions, the first ends, a new one | connection closed | 200 |
| 200 connections: page, WebTransport, end | none complete, a traceback for each | all complete, no traceback |

## Embedded-source context

The assertion came with the first WebTransport server (`c1b032d8b6`), which its message calls almost
working. The limit of two sessions (`a294f108ac`) shows that a second session is intended, and it is
never on stream 0.

For WebSocket the maintainer has ended the stream instead of the connection in `dbca65a3e8`.
In [#5224](https://github.com/Xpra-org/xpra/issues/5224) he lists as not done yet that closing any
session closes its whole QUIC connection.

Retire the case when upstream answers on the stream of the request and ends only that one.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Which request becomes which session | `HttpServerProtocol.new_http_handler()` in `xpra/net/quic/listener.py` |
| Stream, reading and writing of a session | `XpraQuicConnection` in `xpra/net/quic/connection.py` |
| Answer to the request | `send_accept()` of the WebSocket and WebTransport classes |
| End of a session | `close()` of `XpraQuicConnection`, which calls `send_close()` |
| All calls of aioquic | the asyncio thread, `get_threaded_loop()` |

## Mechanism and lifecycle

`send_accept()` already answered on the stream of its request; only the assertion in front of it
stopped every other stream than 0. It goes.

`WebSocketConnection.send_close()` moves to `XpraQuicConnection`, so that every session ends the
same way, in the asyncio thread:

- an accepted session ends its stream;
- a client which gives up before the answer resets the stream, which is why the WebTransport
  client now has the flag `CLIENT` as the WebSocket client does;
- a server which refuses before the answer sends the status 503.

If the QUIC connection is already closing, nothing is sent. The own `send_close()` and
`send_http_close()` of the WebTransport class, which always wrote to stream 0 and from any
thread, are gone.

## Case-commit and integration ownership

No dependency: the listener of upstream already creates the second session. The neighbors
[`quic-connection-end`](../quic-connection-end/README.md) and
[`quic-keepalive`](../quic-keepalive/README.md) change other functions of the same files. The first of
them is the opposite direction: there the connection ends, and its sessions must learn it.

## Commit scope and non-goals

A third session on one connection still gets 503. Data which a browser sends on separate streams
of a WebTransport session is not answered there: aioquic does not allow ordinary frames on them,
and that is a feature which upstream does not have.

## Regression design and clean control

`TestWebTransportStreams` connects a real HTTP/3 client of aioquic with the real
`HttpServerProtocol`. The UDP socket is replaced by memory, the thread of the loop by a list of
calls, and the server of Xpra behind the listener by a mock. So nothing reads the sessions here; the
scenario below does.

| Test | Requires | On the clean source |
| --- | --- | --- |
| `test_answer_on_the_stream_of_the_request` | a status for each of four requests | the assertion of `send_accept()` |
| `test_close_ends_only_its_stream` | nothing is sent before the asyncio thread runs; then one stream ends, and the other session still writes | the same assertion |
| `test_client_gives_up_before_the_answer` | the stream is reset | the connection is closed instead |

One line of an upstream test changes. `test_websocket_close_ends_only_its_stream` replaces
`get_threaded_loop` in the module which has `send_close()`: before `xpra.net.quic.websocket`, now
`xpra.net.quic.connection`. Its checks are the same. Unchanged it is green on the clean source, and with
the case it fails because the old module does not have the name any more.

The upstream test container has an aioquic which Xpra refuses, and skips these modules. Use
`standalone-check` with `CASE=` for both modes.

## Durable live or package boundary

`quic-webtransport` of the standalone checks: an ordinary client works while a `wt://` client of
Xpra attaches, sends a key and leaves. Then `webtransport.py`, a client which has only aioquic, runs
the sequences of the table and 200 connections against the same server. The log of the server must have no
traceback, and the first client must still work. No browser is tested.

## Invariants not to simplify

- Only the asyncio thread may call aioquic, which has no locks.
- A session never closes the QUIC connection: another one may use it.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the modules in `tests-only` and `patched`
mode with [`standalone-check CASE=`](../../docs/runbooks/standalone.md#check), the full legs,
and the scenarios `quic-webtransport`, `quic` and `quic-opengl` on both distributions. No live
profile reaches this path; the complete live suite only shows that nothing else changed.
