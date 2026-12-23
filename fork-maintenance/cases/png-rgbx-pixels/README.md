# Save RGBX pixels as png

Code: the `Fork-Case: png-rgbx-pixels` commit on `develop`
(`make -C fork-maintenance case-show CASE=png-rgbx-pixels`).

## Boundary

The Pillow encoder cannot save an image whose pixels are `RGBX` as png: the
frame is lost with `OSError: cannot write mode RGBX as PNG`. The Wayland server
gets such pixels whenever it reads back the GPU buffer of an application which
has no alpha channel.

Smallest sequence: a server with `--backend=wayland` on a machine with a GPU,
`--minimal` on the server, and any opaque program which draws with the GPU.
`--minimal` is upstream's own set of encodings, `rgb,png,jpeg`: without webp
png is chosen for every lossless picture, and each one is lost.

| Options | Without the case |
| --- | --- |
| `--minimal` on the server, or on both sides | Nothing arrives, the window stays blank. |
| `--minimal` or `--encodings=rgb,png,jpeg` only on the client | A program which draws once stays blank. One which repaints all the time arrives as jpeg and never gets its exact picture. |
| Defaults on both sides | Not affected: webp is used instead of png. |

Applications which draw in shared memory (`BGRX`, `BGRA`) are not affected, and
neither is a GPU whose renderer prefers to read back `BGRX`.

## What breaks without the case

The window of a game, or of any other program which draws with the GPU, stays
blank with `--minimal` on the server, and the server logs `failed to create data
packet` for each frame. It happens every time, but not with the default options.
It was caught with an ordinary pygame window in the live gate: in the scenario
`program-gpu` of `live-wayland-programs` the checks `no_encode_error`,
`first_picture_exact` and `each_update_exact` fail.

## Embedded-source context

`encode()` (`xpra/codecs/pillow/encoder.py`) imports the pixels with
`Image.frombuffer("RGB", size, pixels, "raw", "RGBX", ...)`. For the raw modes
which Pillow can map without a copy (`RGBX` is one), `frombuffer` returns an
image in the raw mode and ignores the requested one. The result has the mode
`RGBX`, which jpeg and webp can save and png cannot. For every other opaque
format (`BGRX`, `XRGB`, `BGR`) Pillow converts the pixels, so the mode is `RGB`
as the code expects.

The gap in the encoder is older than the failure. `b0886b921b` ("use opaque
Wayland source formats") exposed it: since then the read-back of an opaque buffer
is labelled `RGBX`, before it was `RGBA`, which png can save. The label is right,
and the encoder lists `RGBX` among the formats which it accepts.

Precedents: `c0e2d75bd9` ("XRGB should work") and `a305cfc816` ("strip alpha in
one place") corrected the same import, and `d8b5039087` met the same mapping of
`RGBX` in `rgb_reformat()`. Pillow documents that `frombuffer` shares the memory
of such pixels, so this is not a defect of Pillow. No upstream report of this
error was found.

Rejected variants:

| Variant | Why not |
| --- | --- |
| `Image.frombytes()` for the import | Gives the same pixels, and is faster for `RGBX` (0.3 instead of 1.1 ms for 1920x1080). But it takes back upstream's deliberate choice of `frombuffer`, together with the comment which says why that is safe, and also copies `RLE8` pixels. |
| Convert only before saving png | Leaves an image whose mode is not the one the rest of the function works with. |
| Another format for the capture | The format is right, and other encoders use it. |

Retire the case when the upstream encoder always gets an `RGB` image from
`RGBX` pixels.

## Surrounding code and ownership map

| Step | Owner |
| --- | --- |
| Read back of a GPU buffer, `XRGB8888` becomes `RGBX` | `get_capture_pixel_format()`, `xpra/wayland/server/wayland_surface.pyx` |
| Choice of png | `select_auto_encoding()`, `xpra/server/window/encoding_policy.py`, from the common encodings |
| Import of the pixels, scaling, palettes, saving | `encode()`, `xpra/codecs/pillow/encoder.py` |

## Mechanism and lifecycle

After the import, an image which does not have the requested mode is converted
to it, and the rest of the function finds the mode it was written for. Only
`RGBX` pixels take this path, for all the encodings of the module. It is one
copy of the pixels, about 1 ms for 1920x1080, which is what the import of `BGRX`
costs too; saving that frame as png takes about 25 ms.

Without the case only plain `png` fails. `png/L` and `png/P` convert the image
themselves, and jpeg and webp can save the mode `RGBX`; their result is the same
with the case. The server prefers its native encoders for jpeg and webp, so
the extra copy is rarely paid there.

## Case-commit and integration ownership

The commit changes the import and adds one format to a test of the upstream
module `unit.codecs.pillow_encoder_test`. No dependency and no overlap with
another case.

## Commit scope and non-goals

Which encodings `--minimal` selects, and how one of them is chosen, is
unchanged. The pixel format of the capture is right as it is.

## Regression design and clean control

The upstream test `TestPillow.test_encode_image_formats` encodes a table of pixel
formats with every encoding of the module, in several sizes, qualities and
speeds, with and without alpha. The case adds `RGBX` to that table. The clean
source fails with `cannot write mode RGBX as PNG`, the error of the live log.
The encoder is real. The test does not look at the colours, and the capture and
the choice of the encoding are not part of it: the live gate covers all three.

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
