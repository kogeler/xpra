# Accept scaled rgb updates

Code: the `Fork-Case: scaled-rgb-updates` commit on `develop`
(`make -C fork-maintenance case-show CASE=scaled-rgb-updates`).

## Boundary

The server can send an update whose pixels are smaller than the area which they
cover, with the option `scaled_size`. The client rejects such an update when
its encoding is `rgb24` or `rgb32`: it checks the pixel buffer against the size
of the area. The Wayland server sends these updates for every window which
scales its surface with a viewport.

Smallest sequence: a server with `--backend=wayland`, a client which receives
rgb (`--encodings=rgb`, or small updates with any options), and an SDL2 game in
fullscreen mode at less than the resolution of the output. Compressed encodings
and `mmap` accept the same updates.

## What breaks without the case

The window of a fullscreen game stays blank, for as long as the game scales its
picture. The client reports `invalid RGBX rgb24 rowstride 2560 for 1920 pixels
of 4 bytes` for every such frame, and the server repeats the frame for ever. In the scenario `program-fullscreen` of
`live-wayland-programs` the check `first_picture_shown` fails, on a blank window
(observed on the embedded source with an ordinary pygame program at 640x480).

## Embedded-source context

`4d41510997` (#4878, "preserve buffer damage size to expose scaled size") lets
a backend return the native pixels of a scaled surface, and `b0408c8200`
("mmap should support scaled pixel data") taught the client to paint them from
mmap. The packets of the other encodings carry the same option. Later,
`fa5cdfb366` ("validate window-draw packets and the images decoded from them")
added checks of the size of every buffer. They use `scaled_size` for mmap,
video and compressed images, but not for plain rgb: neither in
`check_draw_request()` (`xpra/net/draw_packet.py`) nor in `paint_rgb()`
(`xpra/client/gui/window/backing.py`).

Both renderers already scale: `do_paint_rgb()` has separate arguments for the
size of the pixels and the size to render, used by the mmap path.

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

Both checks now use the size of the pixels: `scaled_size` when the packet has
it, the size of the update otherwise. `check_draw_request()` derives a missing
rowstride and the bound of compressed data from the same size. `paint_rgb()`
passes both sizes to `ui_paint_rgb()`, as `paint_mmap()` does. An update without
`scaled_size` is checked and painted exactly as before, and a scaled one whose
buffer is too small is still rejected. `scaled_size` itself has already been
bounded by `validate_draw_options()`.

## Case-commit and integration ownership

The commit changes the two checks and adds one test to each of the upstream
modules `unit.client.subsystem.window_draw_test` and
`unit.client.backing_validation_test`. No dependency.
`wayland-fullscreen-state` makes a fullscreen program keep on scaling its
surface after the first frame, and `wayland-damage-window-coordinates` makes the
server send the later updates of a scaled window.

## Commit scope and non-goals

The server, the protocol and the filter which is used for scaling are
unchanged.

## Regression design and clean control

`DrawValidationTest.test_scaled_rgb` sends rgb packets with `scaled_size`,
plain, tightly packed and compressed, through the real parser and draw method,
and one whose buffer is too small. `BackingValidationTest.test_scaled_rgb`
paints one through the real `draw_region()` and checks both sizes at the
renderer. The clean source rejects both with its rowstride error. The renderer
is a recording stub; real painting is covered by the live gate.

## Durable live or package boundary

`program-fullscreen` of [`live-wayland-programs`](../../docs/runbooks/live-tests.md#ordinary-programs-on-native-wayland):
a fullscreen pygame program with the strict rgb transport and the cairo
renderer. The check `surface_fills_the_client_window` requires that the size of
the window is not the one of its buffer. OpenGL scaling of rgb is not exercised.

## Invariants not to simplify

Do not drop the checks for scaled updates: the server is not trusted, and the
renderers read as many bytes as the size of the pixels says.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): both focused modules in
`tests-only` (fail) and `patched` modes, the full legs, and
`live-wayland-programs` within the complete live suite.
