# Window encoders are updated from the main thread

Code: the `Fork-Case: encoding-packets-main-thread` commit on `develop`
(`make -C fork-maintenance case-show CASE=encoding-packets-main-thread`).

## Boundary

Clients send `encoding-config` right after the `hello`, while the server is
creating their window sources on the main thread. The server handled that
packet on the network parse thread, so two threads could run
`init_encoders()` for the same window source. `encoding-set` and
`encoding-options` change the same sources and were handled there too.

## What breaks without the case

Two failures follow from one interleaving, both observed in the same
connection on source `a07b426259`:

- the parse thread empties the source's `_encoders` while the main thread
  selects an encoding: `ValueError: no common encodings found (server:  vs
  client: rgb24, rgb32)` out of `send_initial_data()`, which stops the
  initial windows from being sent;
- the parse thread is then the first to queue encoding work, so it is the one
  which starts the encode thread. The thread inherits the parse thread's
  seccomp filter and cannot open or create files for the rest of the
  connection.

The client stays connected, but the window being created stays blank until its
application redraws it and the ones after it never appear. `live-xpra-transport-loss`
reported `timed out waiting for RGB frame outcome`: all 7 frames failed with
`PermissionError: [Errno 1] Operation not permitted` in the encode thread, on
the debug copy of each frame which the harness enables. Without that option the
frames themselves would have been sent; hardware encoders, which open the
render node from the encode thread, would not work (from the code, not
observed). Seen once in 98 attaches.

## Embedded-source context

`docs/Usage/Seccomp.md` states the rule: a thread inherits the filter of the
thread which creates it, so such handlers use `main_thread=True`. Upstream
`7b98c05e94` fixed the same inheritance in the encoder server by starting its
encode thread from `add_new_client()`. The regular server was not changed.
The other caller of the encoder rebuild, `reinit_encodings()` once the codecs
are loaded, already runs on the main thread.

## Surrounding code and ownership map

| Step | Owner |
| --- | --- |
| Queues `main_thread=True` handlers to the main loop, in order | `PacketDispatcher.call_packet_handler` |
| `encoding-config`, `encoding-set`, `encoding-options` | `EncodingServer` (`xpra/server/subsystem/encoding.py`) |
| Creates the window sources, on the main thread | `WindowsConnection.make_window_source` |
| Starts the encode thread from whichever thread queues work first | `ClientConnection.start_queue_encode` |

## Mechanism and lifecycle

The three handlers are declared with `main_thread=True`. Window sources are
then created and updated by one thread, and the encode thread is started by it.
The three move together so that they stay in the order the client sent them:
`encoding-config` also carries the quality and speed settings, and would
otherwise undo a later `encoding-options`. A handler which runs after the
client is gone finds no source and returns.

Reading the client's configuration may allocate its CUDA context, now on the
main thread, where the `hello` already does the same.

## Case-commit and integration ownership

The commit changes the three decorators, adds a row to the handler table of
`docs/Usage/Seccomp.md` and one test to the upstream module
`unit.server.subsystem.encoding_test`. No dependency.

## Commit scope and non-goals

The packets, `init_encoders()` and the way the encode thread is started are
unchanged.

`init_encoders()` empties the registry before it fills it again, so a frame
which the encode thread looks up in between is dropped with `no encoder found`.
The fork used to hold a lock there; upstream declined it
(Xpra-org/xpra#5218), and with this case and without that lock the loss has no
visible effect. It happens to the first frame of a window, sent while the
client's `encoding-config` arrives, and the `window-map` which follows makes the
server send the complete window again: the client window was right in every
one of 40 attaches, 14 of which had dropped a frame. The debug logging of the
rebuild opens the gap: with `-d window,metadata,wayland` a third of the
attaches to an idle window dropped its first frame, and without `-d` none of
100 did, on both server backends. No frame was dropped either in 750 attaches to
eight windows which were all playing, nor by a client which repeated its
configuration 5,800 times. By the
[rule for such defects](../../../AGENTS.md#a-defect-visible-only-in-the-code-is-not-fixed)
the lock was removed. A window which stays wrong after that message, or a live
gate which reports it, would be the missing evidence.

## Regression design and clean control

`EncodingMixinTest.test_encoders_updated_from_main_thread` dispatches
`encoding-config` and `encoding-options` through the real `PacketDispatcher`
with a recorded main loop: nothing may change until the main loop runs, then
each handler runs once. On the clean source the encoders are rebuilt at once
and the test fails on that assertion. It does not reproduce the two threads or
the seccomp filter; the live run which failed is the evidence for those.

## Durable live or package boundary

`live-xpra-transport-loss` and `live-xpra-detach`, which attach many times
under the default seccomp policy. The race is rare, so one pass does not prove
the fix.

## Invariants not to simplify

- Keep the three handlers on the same thread, or their order is lost.
- Do not lock `init_encoders()` instead: the encode thread would still be
  started by the filtered thread.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`patched` and `tests-only` modes, the three full legs, and both live profiles
with `STACK=develop`.
