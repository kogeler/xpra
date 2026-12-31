# Let the client accept updates as large as the screen

Code: the `Fork-Case: client-packet-size-limit` commit on `develop`
(`make -C fork-maintenance case-show CASE=client-packet-size-limit`).

## Boundary

A protocol refuses packets above 16 MB. `DisplayClient.set_max_packet_size()` raises this to the size of an uncompressed update of the whole screen. It did so
too late, and not for every protocol:

- it ran from `adjust_display()`, an idle callback after the handshake. The window packets do not wait for this callback, so the server could already
  have received the map of the first window and answered with its picture;
- it did nothing unless the type of the protocol is `xpra`. The type of WebSocket is `websocket`, and QUIC uses WebSocket.

An uncompressed update is larger than 16 MB from about 2048x2048 pixels.

## What breaks without the case

The client loses its connection to a session with a large window, as soon as one update stays above 16 MB. It reports "received uninterpretable nonsense: packet size requested is 31593440
but maximum allowed is 16777216", or "BINARY websocket frame of 31593533 bytes exceeds the 16777216 bytes limit", and exits.

It was found while the send time of `partial-write-copies` was measured, by a client which attached to a running program with a 3790x2084 window, with
`rgb` and without compression:

| Transport | Without the case |
| --- | --- |
| `ssh://` | 9 of 32 clients were refused, with four to six sessions at the same time |
| `ws://`, `wss://`, `quic://` | every client was refused |
| `tcp://` | never seen |

The default options are enough when the picture does not compress: over `ws://` a window full of noise arrives as a `png` of 23.7 MB, and the client is refused. A
real photograph was not tried.

In the live suite, `program-large` of `live-wayland-programs` fails: the client exits before it shows the window.

## Embedded-source context

Both causes are the same in the current upstream `master`. The limit itself is needed, and was tightened recently: `e235da4d49` and `105b9e5682` restrict a protocol until the
hello is accepted, `ec064612d4` limits WebSocket frames. This case keeps these limits.

The condition for the types is the one of `client/subsystem/ping.py`. The other places of the client which look at the type exclude only `rfb`.

## Surrounding code and ownership map

| Who | What |
| --- | --- |
| `SocketProtocol.__init__()` | the limits before the hello |
| `SocketProtocol.lift_initial_limits()` | 16 MB, or more when it was already raised |
| `DisplayClient.set_max_packet_size()` | the size of the larger of both screens |
| `DisplayClient.parse_server_capabilities()` | learns the size of the server's screen, before the handlers for windows are installed |

## Mechanism and lifecycle

`parse_server_capabilities()` now sets the limit itself. The client sends nothing about a window before this, so no window can arrive earlier.
`adjust_display()` still sets it again, and so does a change of the screen.

`RFB` is excluded, its protocol has no such limit. The protocol is read with `getattr`, because an upstream test parses the capabilities without a client.

## Case-commit and integration ownership

One file, and a test in its module. No dependency.

## Commit scope and non-goals

- A window which is larger than both screens can still exceed the limit. This was not observed.
- The server does not know the limit of the client. Since `1600536883` it splits an update above 16384 pixels per side or 67 million pixels, because clients
  refuse larger images. This is far above a 4K screen, whose uncompressed update of 32 MB is still sent in one piece.
- Uncompressed updates of this size remain slow over QUIC: about 1.5 seconds each, on a machine where WebSocket needs 40 ms.

## Regression design and clean control

`test_max_packet_size_from_hello` of `unit.client.subsystem.display_test` parses the capabilities of a server, for a client with a screen of 3840x2160, with the types `xpra` and
`websocket`. The protocol must then accept an uncompressed picture of the screen. Without the case the limit is still 16 MB. The order of the callbacks is not a part of the
test: it was observed in real sessions.

## Durable live or package boundary

`program-large` of [`live-wayland-programs`](../../docs/runbooks/live-tests.md#ordinary-programs-on-native-wayland): a client with a screen of 3840x2160 attaches over
WebSocket to a window of 3790x2084, and must show its picture exactly. The first update has 31.6 MB. This proves the condition for the types every time. The order of the
callbacks over SSH is not forced by any profile.

## Invariants not to simplify

- Do not move the call back into a callback: the packets of a window do not wait for it.
- Do not raise the limit before the hello is accepted.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md): `case-check` and `stack-check`, the focused modules of the
manifest in the modes `tests-only` and `patched`, the three full legs, and the complete live suite.
