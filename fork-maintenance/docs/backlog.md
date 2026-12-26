# Deferred findings

Defects and questions which were reproduced, and which the operator decided
not to fix now. This list is not a way around
[a defect which showed itself is fixed](../../AGENTS.md#a-defect-which-showed-itself-is-fixed):
an entry is added only by the operator's decision. A suspicion which nothing
reproduced belongs in the session record, not here.

Each entry states what happens, how it was reproduced, whom it affects,
whether unmodified upstream has it, and the decision with its date. Remove the
entry together with the change which fixes the defect, or when it no longer
reproduces on the current source. Never name the parent product or link
ignored local files.

## A WebTransport request on a stream other than 0 fails

- **What happens:** `ServerWebTransportConnection.send_accept` in
  `xpra/net/quic/webtransport.py` asserts that its stream is 0. A client whose
  CONNECT request uses another stream gets no answer, and the server logs an
  unhandled `AssertionError` and then an `InvalidStreamStateError`. The server
  keeps running and serves other clients.
- **Reproduced:** with a small aioquic client against a server with
  `--bind-quic`, before authentication.
- **Affects:** only servers which listen on QUIC. Whether an ordinary browser
  can connect with WebTransport was not checked.
- **Upstream:** has the same code at `a07b426259`.
- **Decision:** not fixed now, 2026-12-26.

## Video over QUIC costs the server a whole core

- **What happens:** for the same H.264 scene the server used about one full
  core over QUIC and 18% of one over TCP, and sent 636 frames in 10 seconds
  instead of 725.
- **Reproduced:** one measurement on one machine. The cause is not known: the
  server was not profiled.
- **Affects:** only sessions which use QUIC for video. TCP, SSL and SSH do not.
- **Upstream:** the transport code is the same; it was not measured separately.
- **Decision:** not investigated now, 2026-12-26.

## A client with the strict H.264 policy is refused over TCP

- **What happens:** with `--encodings=h264` on both sides, and no other
  encoding, the server disconnects the client with "client failed to specify
  any supported encodings".
- **Reproduced:** with the standalone build and with the DEB packages.
- **Affects:** only a session which allows nothing but H.264. The adaptive
  policies, which also allow WebP and RGB, work.
- **Upstream:** not checked separately.
- **Decision:** not fixed now, 2026-12-26.
