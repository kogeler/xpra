# Acknowledge the updates which the client refuses

Code: the `Fork-Case: refused-draw-ack` commit on `develop`
(`make -C fork-maintenance case-show CASE=refused-draw-ack`).

## Boundary

The server waits for the answer to every `window-draw` packet, and holds back further updates when answers are missing. `WindowDraw._process_draw()` parses the packet first. When that
fails, the packet was only logged, and the server never got an answer.

## What breaks without the case

One refused packet stops the window for good. It was caught with the chunks of no length which `mmap-full-area` prevents: the client logged
`Error processing 'window-draw' packet`, and the window kept an older picture. A new client still meets them with a server which has no such fix.

## Embedded-source context

`951bd4eb2f` and its neighbors made the parser strict. What `_do_draw()` refuses later is already answered with `WINDOW_DECODE_ERROR`; only the parser was left out. Unchanged in
the current upstream `master`.

## Surrounding code and ownership map

| Who | What |
| --- | --- |
| `parse_draw_packet()` | raises `ValueError` or `TypeError` |
| `WindowDraw._process_draw()` | main thread, hands the update to the decode thread |
| `MmapClient.free_packet_chunks()` | checks the chunks, and frees them |
| `WindowSource.damage_packet_acked()` on the server | ends the wait, and refreshes the window after an error |

## Mechanism and lifecycle

`refuse_draw()` needs the window and the sequence. When even these cannot be read, its own error takes the way of the first one. The answer goes through the decode thread and the main
thread like the one of any other update, so that the space of an mmap update is not freed before the earlier ones are painted. The exception is raised again: the packet
is still logged, and the policy for invalid packets still applies.

With mmap the refresh which follows needs `mmap-full-refresh`.

## Case-commit and integration ownership

One method, its call and its test. No dependency: the answer alone ends the wait.

## Commit scope and non-goals

- The parser stays as strict as it is.
- Fragments of video frames are not changed, a missing one is answered after a timeout.

## Regression design and clean control

`test_refused_packet_is_acked` of `unit.client.subsystem.window_draw_test` sends a packet with an invalid option and one with an empty chunk through the real method. The threads are
replaced by direct calls. Without the case there is no answer.

## Durable live or package boundary

No live profile reaches it with all cases, because the server does not send such packets any more. With the writer of upstream in the server, [`program-mmap`](../../docs/runbooks/live-tests.md#a-client-which-stops-for-a-while) of `live-wayland-programs` still gets the last
pictures with this case, until the client leaves after ten of these packets, which is its policy for invalid ones (`PACKET_ERROR_POLICY`). Without the case the window freezes at the first one.

## Invariants not to simplify

- Free the chunks, and only after the updates which were sent before.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md): `case-check` and `stack-check`, the focused modules of the
manifest in the modes `tests-only` and `patched`, the three full legs, and the complete live suite.
