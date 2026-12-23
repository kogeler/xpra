# Accept scaled rgb updates

Code: the `Fork-Case: scaled-rgb-updates` commit on `develop`
(`make -C fork-maintenance case-show CASE=scaled-rgb-updates`).

## Boundary

The server can send an update whose pixels have another size than the area which
they cover, with the size of the pixels in the option `scaled_size`. The client
ignores that option when the encoding is `rgb24` or `rgb32`: it checks and
paints the pixels as if they had the size of the area. The Wayland server sends
such updates for every window whose buffer is scaled, by a viewport or by the
buffer scale.

Smallest sequence: a server with `--backend=wayland`, a client with
`--encodings=rgb`, and an SDL2 game in fullscreen mode at less than the
resolution of the client's screen.

| Pixels | Without the case |
| --- | --- |
| Fewer than the window has, ie: a 640x480 game on a larger screen | Every update is refused, the window stays blank. |
| More than the window has, ie: the same game on a smaller screen | The window shows the top left part of the picture in its original size, without an error. Pixels which compress badly are refused. |

A client which accepts other encodings gets rgb only for small windows: the
server chooses it below a limit of a few thousand pixels, which it adapts. With
the default options, a window of 60x30 whose buffer has twice that size shows a
quarter of its picture. Larger windows are sent as webp, jpeg, png or video,
which use `scaled_size` correctly, and so does `mmap`.

## What breaks without the case

With a client limited to rgb, the window of a fullscreen game stays blank for as
long as the game scales its picture, and the server sends every frame again. The
server logs a `client decoding error` for each. It happens every time. It was
caught with an ordinary pygame program at 640x480 in the live gate: in the
scenario `program-fullscreen` of `live-wayland-programs` the checks
`no_decode_error` and `first_picture_shown` fail, on a blank window. The small
window with the default options was only tried with a test program.

## Embedded-source context

[#4878](https://github.com/Xpra-org/xpra/issues/4878) is the maintainer's design:
"We can handle / compress video at its native resolution and upscale it client
side to the desired size". `4d41510997` lets a backend return the native pixels
of a scaled surface, and `b0408c8200` ("mmap should support scaled pixel data")
taught the client to paint them from mmap. The packets of the other encodings
carry the same option, but `paint_rgb()` (`xpra/client/gui/window/backing.py`)
never used it. Later, `fa5cdfb366` ("validate window-draw packets and the images
decoded from them") added checks of the size of every buffer. They use
`scaled_size` for mmap, video and compressed images, but not for plain rgb:
neither in `check_draw_request()` (`xpra/net/draw_packet.py`) nor through
`paint_rgb()`. No upstream report of this error was found.

The renderers already scale: `do_paint_rgb()` has separate arguments for the
size of the pixels and the size to render, used by the mmap path. The cairo and
the OpenGL backing were both seen to paint such updates correctly.

Rejected variants:

| Variant | Why not |
| --- | --- |
| Scale the pixels on the server | Against the design of #4878, and more data for a scaled up window. |
| Correct only the packet check | The backing still refuses every such update. |
| Correct only the backing | Uncompressed rgb is still refused. |
| No size check for a scaled update | The server is not trusted. |

Retire the case when the upstream client accepts rgb updates with
`scaled_size`.

## Surrounding code and ownership map

| Step | Owner |
| --- | --- |
| Native pixels for a scaled window | `Surface.capture_surface_pixels()`, `Window.get_image()` |
| `scaled_size` in the packet | `WindowSource.process_damage_region()`, `scaled_damage_packet_size()` |
| Validation of the packet | `check_draw_request()` |
| Decompression, validation of the pixels | `WindowBackingBase.paint_rgb()`, `ui_paint_rgb()` |
| Painting and scaling | `do_paint_rgb()` of the cairo and OpenGL backings |

## Mechanism and lifecycle

Two checks refuse the pixels, and which one comes first depends on the
compression:

- Uncompressed rgb stops at `check_draw_request()`: `invalid RGBX rgb24
  rowstride 2560 for 1920 pixels of 4 bytes`.
- For compressed rgb, the ordinary case, that check only knows an upper bound of
  the size. The update passes, and `ui_paint_rgb()` refuses the decompressed
  pixels: `Error drawing on window`, `invalid RGBX rgb rowstride ...`.

Both now use the size of the pixels: `scaled_size` when the packet has it, the
size of the update otherwise. `check_draw_request()` derives a missing rowstride
and the bound of compressed data from the same size: without the latter, a
buffer larger than the window is refused when it compresses badly. The Xpra
server always sends a rowstride. `paint_rgb()` passes both sizes to
`ui_paint_rgb()`, as `paint_mmap()` does. An update without `scaled_size` is
checked and painted exactly as before, and a scaled one whose buffer is too small
is still rejected. `scaled_size` itself has already been bounded by
`validate_draw_options()`.

## Case-commit and integration ownership

The commit changes the two checks and adds one test to each of the upstream
modules `unit.client.subsystem.window_draw_test` and
`unit.client.backing_validation_test`. No dependency.
`wayland-window-states` makes a fullscreen program keep on scaling its
surface after the first frame, and `wayland-damage-window-coordinates` makes the
server send the later updates of a scaled window.

## Commit scope and non-goals

The server, the protocol and the filter which is used for scaling are
unchanged. The tray and the terminal do not scale any encoding: they answer such
an update with an error, as before. Not tried: win32, where the code of the GDI
backing ignores the size to render for every encoding.

## Regression design and clean control

`DrawValidationTest.test_scaled_rgb` sends rgb packets with `scaled_size` through
the real parser and draw method: with a rowstride, without one, with too few
pixels, and compressed with more pixels than the update has. Each changed line of
`check_draw_request()` has one packet which fails without it.
`BackingValidationTest.test_scaled_rgb` paints one update through the real
`draw_region()` and checks both sizes at the renderer. The clean source refuses
both with its rowstride error. The renderer is a recording stub; real painting
is covered by the live gate.

## Durable live or package boundary

`program-fullscreen` of [`live-wayland-programs`](../../docs/runbooks/live-tests.md#ordinary-programs-on-native-wayland):
a fullscreen pygame program with the strict rgb transport and the cairo
renderer. The check `surface_fills_the_client_window` requires that the size of
the window is not the one of its buffer. The gate's client disables compression,
so its rgb reaches the packet check uncompressed. No gate covers compressed
rgb, a buffer larger than the window, or OpenGL.

## Invariants not to simplify

Do not drop the checks for scaled updates: the server is not trusted, and the
renderers read as many bytes as the size of the pixels says.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): both focused modules in
`tests-only` (fail) and `patched` modes, the full legs, and
`live-wayland-programs` within the complete live suite.
