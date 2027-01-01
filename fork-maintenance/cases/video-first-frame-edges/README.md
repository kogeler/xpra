# Send the edges of the first video frame

Code: the `Fork-Case: video-first-frame-edges` commit on `develop`
(`make -C fork-maintenance case-show CASE=video-first-frame-edges`).

Second review passed: 2027-01-01, on the upstream base `fca5591657`.

## Boundary

Most video encoders need an even width and height. For a window of an odd size, the server encodes the even part as video,
and sends the last column or row as a picture of its own. It learns what the encoder needs when it creates the first one
for a window, and the first video frame is prepared before that. Every server and client is affected, with the default
options, when the first video frame of a window has an odd width or height and its encoder needs even ones, like every H.264 encoder with 4:2:0.

## What breaks without the case

The first video frame leaves out the last column or row, and nobody sends it: the client shows the old pixels there until the
next update of that area. While a window keeps changing the next frame repairs it. It stays when the first video frame is also the last update for a while.

[`program-odd-h264`](../../docs/runbooks/live-tests.md#ordinary-programs-on-native-wayland) of `live-wayland-programs` does this: a still window of 641x481, whose encoding the user changes to
`stream` with a quality of 80, draws one new picture. Without the case the check `step_edges_shown` fails, and the client shows the old colour for the minute until the scenario gives up.

It was found while the run of a live profile with hardware H.264 was examined: the first video frame of a window of 796x1175 pixels had 1174 rows and no picture for the last one. How often it
happens in real use is not known. Zed in `live-h264` gets there every time, and nobody sees it, because the next frame follows at once.

## Embedded-source context

`do_process_damage_image()` runs in the main thread. It cuts the image with `width_mask` and `height_mask`, and sends what is
left over as edges. `do_video_encode()` runs in the encode thread: `check_pipeline()` creates the encoder when there is none which fits, `setup_pipeline_option()` sets both masks from it and from the colour
conversion, and then the new masks are applied to the frame. In upstream both start as `0xFFFF`, which means that every size is accepted. The maintainer wants the whole frame for the
encoders which can take it ([#3359](https://github.com/Xpra-org/xpra/issues/3359)), so this has to stay for the following frames.

Rejected:

- To send the missing edge from the encode thread: it would come after its frame.
- To take the masks from the encoders which could be used. The choice depends on the size, the pixel format and the load, and
  is made in the encode thread for this reason.
- To send the first frame as a picture when the masks change: it turns into a lossy picture, and there may be no encoding for it.
- Even masks alone, without the change of `do_video_encode()`. This was the first form of the case, and broke the encoders which accept odd sizes: see below.

Retire the case when the first video frame of upstream has its edges, and the three scenarios pass without the case.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Masks before there is an encoder | `WindowVideoSource.init_vars()` |
| Masks of the encoder in use | `setup_pipeline_option()`; they are kept when the encoder is closed |
| Cut of the image, edges | `do_process_damage_image()`, main thread |
| Size of the encoded frame | `do_video_encode()`, encode thread |

## Mechanism and lifecycle

Both masks begin with `0xFFFE`. The first frame is cut to an even size, and its edges are sent before it, as for all the later
frames. No encoder of Xpra needs a multiple of more than two.

An encoder which accepts odd sizes (VP8, VP9, x264 with 4:4:4, NVENC with an RGB input) sets the masks to `0xFFFF`. Its pipeline was made for the even size, because
`check_pipeline()` uses the masks from before. `do_video_encode()` therefore keeps these masks as well: the frame has the size of its pipeline, and fits between the edges which were sent.
With the new masks alone the packet had the odd size, and the client stretched the picture by one pixel over the right edges.

WebP, JPEG and NVENC can take the place of a video encoder without a colour conversion. WebP and JPEG encode the image which they are given, not the size of the pipeline, so such a frame is cut to the
size in its packet before it is encoded. Otherwise the client refuses it (`webp image is 641x481, expected 640x480`), and the old picture stays. The encoders which need even
sizes still get the whole image, without a copy: a GPU buffer would have to be read for the cut.

The next frame of such a window is a whole one, for which the pipeline is created again. That happens once for each window, and the second key frame was there without the case too.

Before there is a pipeline, a frame which is prepared for video but sent as a picture after all now also brings its edges. They are redundant, as they already were after the first pipeline.

## Case-commit and integration ownership

Two values, and the use of the earlier masks and the cut in one function. No dependency.

## Commit scope and non-goals

- Pictures are never cut, since the masks only apply to video.
- Scaled windows send no edges (`07817e957c`): their whole image is scaled to the window.
- An encoder which needs even sizes after one which did not can still leave out an edge, when the pipeline changes in a running stream. Upstream has this too, and it was only seen in the code.

## Regression design and clean control

In the upstream module `video_compress_test`:

- `test_first_video_frame_has_edges` takes a source with the values of `init_vars()`, and gives it an image of 65x67 pixels. The last column, the last row and the even part must be sent. On the clean
  source there is one update of 65x67, whose edges the encoder drops.
- `test_video_frame_keeps_the_size_it_was_cut_to` runs the real `do_video_encode()` with an encoder which accepts odd sizes, after even masks. The packet and the image which the encoder gets must have 64x66 pixels; on the clean source it is 65x67.
  The encoder and the pipeline are replaced.

One line of an upstream test is adapted. `test_grayscale_conversion` builds its source without the masks, and expects that the pipeline fails. `do_video_encode()` now reads the masks before it asks
for the pipeline, so the fixture sets them, to the value which upstream starts with. All its checks are unchanged. The unchanged test passes on the clean source, and ends with an `AttributeError` with the case.

`video_encoder_timeout_test` and `refresh_source_test` also run `do_video_encode()`, and pass unchanged.

## Durable live or package boundary

`program-odd-h264` (x264), `program-odd-vp9` (libvpx) and `program-odd-webp` of
[`live-wayland-programs`](../../docs/runbooks/live-tests.md#ordinary-programs-on-native-wayland), without a GPU. They compare the last column and row of the client, and
`one_first_video_frame` requires that the first video frame is the one in question and that no other one repairs it. The first scenario fails without the case, the second one with even masks alone, the third one when
the image is not cut for the encoder.
`live-h264` has a window of odd size from its first frame on, with a hardware encoder, but does not look at the edges. NVENC was not tried.

## Invariants not to simplify

- The masks must never promise more than an encoder accepts: a row which is cut in the encode thread is lost.
- The size in the packet is the size of the pipeline, unless the picture really is scaled, and no encoder gets more of the image than that, unless it needs even sizes.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the modules in `tests-only` and `patched` mode, the full legs, and the
complete live suite.
