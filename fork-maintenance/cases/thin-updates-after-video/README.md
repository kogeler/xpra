# Send updates thinner than the video mask

Code: the `Fork-Case: thin-updates-after-video` commit on `develop`
(`make -C fork-maintenance case-show CASE=thin-updates-after-video`).

## Boundary

Once a window has been encoded as video, an update which is one pixel wide or
one pixel high never reaches the client. Smallest sequence: play a video in a
window with an encoder which needs even dimensions (x264, libva, vpl, ...),
stop it, then draw a line one pixel wide in the same window. The line stays
missing until something else repaints that place. Thicker updates, windows
which have never used video, and encoders without such a mask (vpx) are not
affected.

## What breaks without the case

Thin lines, a one-pixel text cursor or the edge of a progress bar are missing
or stale in every window which has shown video, with the default options. In
the scenario `program-video` of `live-wayland-programs` the check
`each_thin_line_shown` fails: a player draws ten lines after its video, and
none of them reaches the client (observed on the embedded source: 0 of 10,
with the case 10 of 10).

## Embedded-source context

`WindowVideoSource.do_process_damage_image()`
(`xpra/server/window/video_compress.py`) masks the size of every update with
`width_mask` and `height_mask`. The masks belong to the current video pipeline
(`setup_pipeline()` sets them) and stay set after the last video frame. For a
video coding the rows and columns which the mask removes are sent as separate
edges. For a picture coding there are no edges, and the masked size is only
used to decide whether there is anything to send: 1 & 0xFFFE is 0, so the
whole update is dropped without a packet, a warning or an error. `b48098365a`
("when csc is scaling, the encoder mask does not apply to the raw input") is
the maintainer's precedent for limiting these masks to what the encoder
really receives.

This line was part of a much larger former case about Wayland codec selection.
That case was dropped: with it removed, every live gate passed except the
checks which read its own log lines, and this is the only one of its changes
whose absence a live test could show.

Retire the case when upstream applies the masks to video codings only, or
otherwise sends picture updates whatever the last video encoder needed.

## Surrounding code and ownership map

| Step | Owner |
| --- | --- |
| Damage of the application, merged into regions | `WindowSource.do_damage()`, `send_delayed_regions()` |
| Coding for the region (picture codings for small ones) | `get_best_encoding`, `process_damage_region()` |
| Masks of the last video pipeline | `WindowVideoSource.setup_pipeline()` |
| Edges and handoff to the encode thread | `do_process_damage_image()` |
| Size really encoded | the image itself, in `make_data_packet()` |

## Mechanism and lifecycle

The masks are now applied only when `video_mode` is true, the condition which
the edges already use. A picture update keeps its size, is never empty, and
always reaches `call_encode()`. The size passed there only feeds the
statistics; the encoder reads the size of the image, so nothing changes for the
picture updates which were sent before. Video updates are unchanged, including
the case where the main area is empty and only edges are sent.

The code runs on the thread which already runs it, with no new state.

## Case-commit and integration ownership

The commit changes `do_process_damage_image()` and adds one test to the
upstream module `unit.server.window.video_compress_test`. No dependency.

## Commit scope and non-goals

The masks themselves, the choice between video and pictures and the edges of
video frames are unchanged. The case does not merge or enlarge thin updates.

## Regression design and clean control

`PictureUpdateTest.test_updates_thinner_than_the_video_mask` calls the real
method with real images of 1x50, 50x1 and 1x1 pixels while the masks are
0xFFFE, and expects one image of the exact size on the encode thread. On the
clean source nothing is queued ("Called 0 times"). The source object is built
without its constructor and the encode thread is a mock; real encoding and the
way the masks get set are covered by the live gate.

## Durable live or package boundary

`program-video` of [`live-wayland-programs`](../../docs/runbooks/live-tests.md#ordinary-programs-on-native-wayland):
a GTK3 player on the native Wayland server, x264 on the server and OpenH264 on
the client. The scenario requires that video was used, so it cannot pass
without setting the masks.

## Invariants not to simplify

- The condition is the one of the edges: masking without sending the edges
  loses pixels.
- Do not reset the masks after the last video frame instead: the next frame
  of the same pipeline needs them.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`tests-only` (fails) and `patched` modes, the full legs, and
`live-wayland-programs` within the complete live suite.
