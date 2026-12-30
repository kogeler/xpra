# Answer WebTransport requests on their own stream

Code: the `Fork-Case: quic-webtransport-stream` commit on `develop`
(`make -C fork-maintenance case-show CASE=quic-webtransport-stream`).

## Boundary

One QUIC connection carries many HTTP/3 streams. The client numbers them: its first
request uses stream 0, the next ones 4, 8 and so on. Xpra accepts up to two sessions on
one connection (`XPRA_QUIC_MAX_SESSIONS`), as WebSocket or as WebTransport.

A WebTransport session works only on stream 0. Every server which listens on QUIC is
affected (`--bind-quic`), with the default options and before any login. WebSocket sessions
are not affected.

## What breaks without the case

A request on another stream gets no answer. The server logs an unhandled
`AssertionError`, and keeps a session which nobody can use.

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

## Embedded-source context

The assertion came with the first WebTransport server (`c1b032d8b6`), which its message calls almost
working. The limit of two sessions (`a294f108ac`) shows that a second session is intended, and it is
never on stream 0. Upstream has since made a session end alone, without its connection (`8efa622641`),
and serves browsers, which open more streams for their packets (`f110b7ee8e`). Both work on any stream.

Retire the case when upstream answers on the stream of the request.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Which request becomes which session | `HttpServerProtocol.new_http_handler()` in `xpra/net/quic/listener.py`, which also refuses a third session with 503 |
| Stream, reading and writing of a session | `XpraQuicConnection` in `xpra/net/quic/connection.py` |
| Answer to the request | `send_accept()` of `ServerWebTransportConnection` in `xpra/net/quic/webtransport.py` |

## Mechanism and lifecycle

`send_accept()` already answers on `self.stream_id`, the stream of its request; only the assertion in front of it
stopped every other stream than 0. It goes. It ran on the asyncio thread, in the handler of the request, after the
session had been created: this is why the session stayed.

## Case-commit and integration ownership

One line. No dependency: the listener of upstream already creates the second session.
[`quic-connection-end`](../quic-connection-end/README.md) is the opposite direction: there the connection ends,
and its sessions must learn it.

## Commit scope and non-goals

`send_http_close()` still writes to stream 0. It is for a session which ends before it has answered, and that
was not observed: the answer is sent while the request is handled. A third session on one connection still gets 503.

## Regression design and clean control

`test_accept_uses_the_stream_of_the_request` of the upstream module `unit.net.quic.webtransport_test` gives a real
`ServerWebTransportConnection` a request on stream 4 and requires that the headers go to this stream. On the clean
source the assertion fails. The HTTP/3 connection is a mock, as in the other tests of the module; the scenario below has a
real client.

## Durable live or package boundary

`quic-webtransport` of the standalone checks: an ordinary client works while a `wt://` client of
Xpra attaches, sends a key and leaves. Then `webtransport.py`, a client which has only aioquic, runs
the sequences of the table, ends sessions beside others, and opens 200 connections to the same server. The log of
the server must have no traceback, and the first client must still work. No browser is tested.

## Invariants not to simplify

- A session is answered on the stream which asked for it. No other place knows that stream.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the module in `tests-only` and `patched`
mode, the full legs, and the scenarios `quic-webtransport`, `quic` and `quic-opengl` on both distributions. No live
profile reaches this path; the complete live suite only shows that nothing else changed.
