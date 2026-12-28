# Don't refresh an odd sized window during its video

Code: the `Fork-Case: odd-size-video-refresh` commit on `develop`
(`make -C fork-maintenance case-show CASE=odd-size-video-refresh`).

## Boundary

After a lossy update the server schedules a lossless refresh of the same area. An
update of the whole window restarts that timer, so that a window which keeps changing
is only refreshed when it stops. A video encoder needs even dimensions: of a window
with an odd width or height it gets everything but the last column or row, and that
edge is sent separately, without loss. This update covers 99% of the window and does
not restart the timer.

Any such window is affected while it plays video, until the server recognizes it as
a video region. With the default options this takes longer than the refresh does.

## What breaks without the case

One picture of the whole window, encoded without loss, is sent in the middle of the
video, 0.5 to 0.9 seconds after its start. It has more data than the video frames
around it, and it takes the time of one of them.

It was caught by the live gate `live-debian-server-wayland-opengl-h264-hardware`, an OpenGL program in a window
of 796x1175 pixels: `timed out waiting for stable hardware H.264 phase baseline`,
because the saved updates had a WebP picture between the frames 15 and 16, 17 and 18,
or 19 and 20 of one H.264 stream. Three of six runs failed. Whether it happens depends on
which comes first, the refresh or the detection of the video region.

## Embedded-source context

The condition `percent == 100` is older than `RefreshController`, which was extracted
from the window source in `c00fb81351`. `test_full_window_restarts_the_timer` shows
that the restart is intended, and `test_repeated_updates_have_a_bounded_target` that
partial updates have a limit of five times the delay. No statement of the maintainer
about odd dimensions was found.

Rejected: rounding the percentage up, since 99% may also be a real partial update of
a large window; and removing the limit, which would keep small areas lossy for as long as
something changes in them.

Retire the case when upstream restarts the timer for such an update.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Even dimensions, lossless edges | `width_mask`, `height_mask` in `xpra/server/window/video_compress.py` |
| Timer of the refresh | `RefreshController.update()` in `xpra/server/window/refresh.py` |
| Refresh of a video region | `xpra/server/window/video_subregion.py`, a separate timer |

## Mechanism and lifecycle

An update counts as one of the whole window if it is as large as the window rounded
down to even dimensions. The timer starts again, as for a window of an even size. When
the video stops, the refresh comes after the normal delay and covers the window.

With a video region nothing changes: its updates belong to another timer, and restarting
this one would lose the refresh of the areas around it.

## Case-commit and integration ownership

`RefreshController.update()` and its unit test. No dependency.
[`thin-updates-after-video`](../thin-updates-after-video/README.md) also concerns
the updates around a video, in another file.

## Commit scope and non-goals

The detection of video regions, the refresh delays, and the limit for partial updates.

## Regression design and clean control

`test_video_of_an_odd_sized_window_restarts_the_timer` sends the three packets of a
frame for a window of 101x101 pixels, 50 times. Without the case the time of the
event stays at the first frame. Its second part keeps the timer of the other areas when there is a
video region.

## Durable live or package boundary

`live-debian-server-wayland-opengl-h264-hardware` and `live-wayland-opengl-h264-hardware`:
the windows are 1175 and 1173 pixels high, and the stream must have no other picture after its first frame.

## Invariants not to simplify

A lossless edge must not cancel the refresh of the rest of the window.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`tests-only` (it fails) and `patched` modes, the full legs, and the complete live suite.
