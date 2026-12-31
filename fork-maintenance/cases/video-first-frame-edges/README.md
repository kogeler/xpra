# Send the edges of the first video frame

Code: the `Fork-Case: video-first-frame-edges` commit on `develop`
(`make -C fork-maintenance case-show CASE=video-first-frame-edges`).

## Boundary

Most video encoders need an even width and height. For a window of an odd size, the server encodes the even part as video,
and sends the last column or row as a picture of its own. It learns what the encoder needs when it creates the first one
for a window. The first video frame is prepared before that. Every server and client is affected, with the default
options, when the first video frame of a window has an odd width or height.

## What breaks without the case

The first video frame leaves out the last column or row, and nobody sends it: the client shows the old pixels there until the
next update of that area.

It was caught by the live test of hardware H.264 with the server on Debian 13. The window has 796x1175 pixels. Its first video
frame had 1174 rows and no picture for the last one, while each of the next thousand frames had one. The profile
stops with `timed out waiting for sustained dominant hardware H.264 phase`, because it requires that the updates cover the
window. Usually the first video frame is sent while this window still has 640x480 pixels, which hides the
defect. That run had other tests beside it, and this one frame was sent as a picture instead.

## Embedded-source context

`do_process_damage_image()` runs in the main thread. It cuts the image with `width_mask` and `height_mask`, and sends what is
left over as edges. `setup_pipeline()` runs in the encode thread and sets both masks from the encoder and the colour
conversion. Until then they were `0xFFFF`, which means that every size is accepted. `video_encode()` runs after
`setup_pipeline()` and applies the new masks, so it drops the row which the main thread did not see.

Rejected:

- To send the missing edge from the encode thread. The image is converted there and may be freed, and the edge would be sent after
  its frame.
- To take the masks from the encoders which could be used. The choice depends on the size, the pixel format and the load, and
  is made in the encode thread for this reason.

Retire the case when the first video frame of upstream has its edges.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Masks before there is an encoder | `WindowVideoSource.init_vars()` |
| Masks of the encoder in use | `setup_pipeline()`; they are kept when the encoder is closed |
| Cut of the image, edges | `do_process_damage_image()` |
| Choice between video and picture | `get_best_encoding_video()`, which only uses the masks for its limits |

## Mechanism and lifecycle

Both masks begin with `0xFFFE`. The first frame is cut to an even size, and its edges are sent before it, as for all the later
frames. No encoder of Xpra needs a multiple of more than two.

An encoder which accepts odd sizes, x264 with 4:4:4, sets the masks to `0xFFFF`. The next frame of a window with an odd size is then
one pixel larger, and the encoder is created again. This happens once for each such window, and costs one key frame.

## Case-commit and integration ownership

Two values and one test. No dependency.

## Commit scope and non-goals

- Pictures are never cut, since the masks only apply to video.
- Scaled windows send no edges (`07817e957c`): their whole image is scaled to the window.
- What happens with odd sizes after the first frame is not changed.

## Regression design and clean control

`test_first_video_frame_has_edges` in the upstream module `video_compress_test` takes a source with the values of
`init_vars()`, and gives it an image of 65x67 pixels. The last column, the last row and the even part must be sent. On the clean
source there is one update of 65x67, whose edges the encoder drops.

## Durable live or package boundary

`live-wayland-h264-hardware` and `live-wayland-opengl-h264-hardware` require that every H.264 frame of an odd window comes with
its edge, from the first one on. They do not force the first video frame to be an odd one; the unit test does.

## Invariants not to simplify

- The masks must never promise more than an encoder accepts: a row which is cut in the encode thread is lost.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the module in `tests-only` and `patched` mode, the full legs, and the
complete live suite.
