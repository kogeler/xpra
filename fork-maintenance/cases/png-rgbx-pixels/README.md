# Save RGBX pixels as png

Code: the `Fork-Case: png-rgbx-pixels` commit on `develop`
(`make -C fork-maintenance case-show CASE=png-rgbx-pixels`).

## Boundary

The Pillow encoder cannot save an image whose pixels are `RGBX` as png: the
frame is lost with `OSError: cannot write mode RGBX as PNG`. The Wayland server
gets such pixels whenever it reads back the GPU buffer of an application which
has no alpha channel.

Smallest sequence: a server with `--backend=wayland` on a machine with a GPU,
`--minimal` on either side and no `--encodings` option, and any program which
draws with the GPU. `--minimal` selects `rgb,png,jpeg`, png is chosen for the
window, and nothing is ever shown. With webp available, png is rarely chosen
and the defect is hidden. Applications which
draw in shared memory (`BGRX`, `BGRA`) are not affected.

## What breaks without the case

The window of a game, or of any other program which draws with the GPU, stays
blank with `--minimal`, and the server logs `failed to create data packet` for
each frame. In the scenario `program-gpu` of `live-wayland-programs` the checks
`no_encode_error`, `first_picture_exact` and `each_update_exact` fail, on a blank
window (observed on the embedded source with an ordinary pygame window).

## Embedded-source context

`encode()` (`xpra/codecs/pillow/encoder.py`) imports the pixels with
`Image.frombuffer("RGB", size, pixels, "raw", "RGBX", ...)`. For the raw modes
which Pillow can map without a copy (`RGBX` is one), `frombuffer` returns an
image in the raw mode and ignores the requested one. The result has the mode
`RGBX`, which jpeg and webp can save and png cannot. For every other opaque
format (`BGRX`, `XRGB`, `BGR`) Pillow converts the pixels, so the mode is `RGB`
as the code expects.

`c0e2d75bd9` ("XRGB should work") and `a305cfc816` ("strip alpha in one place")
are the maintainer's earlier corrections of the same import.

Retire the case when the upstream encoder always gets an `RGB` image from
`RGBX` pixels.

## Surrounding code and ownership map

| Step | Owner |
| --- | --- |
| Read back of a GPU buffer, `XRGB8888` becomes `RGBX` | `get_capture_pixel_format()`, `xpra/wayland/server/wayland_surface.pyx` |
| Choice of png | `WindowSource.get_auto_encoding()` from the common encodings |
| Import of the pixels, scaling, palettes, saving | `encode()`, `xpra/codecs/pillow/encoder.py` |

## Mechanism and lifecycle

After the import, an image which does not have the requested mode is converted
to it. Only `RGBX` pixels take this path, for all the encodings of the module:
one copy of the pixels, as for the formats which Pillow converts during the
import. The rest of the function then finds the mode it was written for, which
also lets `png/P` build its palette.

## Case-commit and integration ownership

The commit changes the import and adds one test to the upstream module
`unit.codecs.pillow_encoder_test`. No dependency and no overlap with another
case.

## Commit scope and non-goals

Which encodings `--minimal` selects, and how one of them is chosen, is
unchanged. The pixel format of the capture is right as it is.

## Regression design and clean control

`TestPillow.test_rgbx` encodes a 2x2 `RGBX` image with every encoding of the
module and checks the colours of the png. The clean source fails with
`cannot write mode RGBX as PNG`, the error of the live log. The encoder is real;
the capture and the choice of the encoding are covered by the live gate.

## Durable live or package boundary

`program-gpu` of [`live-wayland-programs`](../../docs/runbooks/live-tests.md#ordinary-programs-on-native-wayland):
a pygame window with the encodings which `--minimal` selects. The check
`gpu_buffer_used` requires that the server really captured a GPU buffer. The
client window must be exactly the program's picture.

## Invariants not to simplify

Compare the modes instead of testing for `RGBX`: the requested mode is what the
rest of the function relies on.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`tests-only` (fails) and `patched` modes, the full legs, and
`live-wayland-programs` within the complete live suite.
