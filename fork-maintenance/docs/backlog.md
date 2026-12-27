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

## Video over QUIC costs more CPU time than over TCP

- **What happens:** for the same H.264 scene the server used 46% and 69% of one
  core over QUIC in two runs, and 15% over SSL on TCP; the client 31% and 37%
  instead of 14%. Both transports sent about the same number of frames, 760
  and 770 in 10 seconds.
- **Reproduced:** two measurements of each on one machine, with the standalone
  build for Ubuntu 26.04 on 2026-12-27. An earlier one, which showed a whole core and fewer
  frames, was made with extensions built without optimization. The cause is not known:
  the server was not profiled.
- **Affects:** only sessions which use QUIC for video.
- **Upstream:** the transport code is the same; it was not measured separately.
- **Decision:** not investigated now, 2026-12-27.

## A client with the strict H.264 policy is refused over TCP

- **What happens:** with `--encodings=h264` on both sides, and no other
  encoding, the server disconnects the client with "client failed to specify
  any supported encodings".
- **Reproduced:** with the standalone build and with the DEB packages.
- **Affects:** only a session which allows nothing but H.264. The adaptive
  policies, which also allow WebP and RGB, work.
- **Upstream:** not checked separately.
- **Decision:** not fixed now, 2026-12-26.

## The HTML5 client cannot log in with Keycloak

- **What happens:** the Keycloak module of the server requires the `state` of
  the authorization response. The bundled HTML5 client passes only the `code`,
  so the server must refuse with "authorization response state does not match".
- **Reproduced:** no, this was only seen in the code. No login with a real
  Keycloak server was tried; the unit tests of the module pass.
- **Affects:** `--auth=keycloak` with the HTML5 client.
- **Upstream:** has the same server code at `a07b426259`; the client is the released
  version which the build bundles.
- **Decision:** not fixed now, 2026-12-27.
