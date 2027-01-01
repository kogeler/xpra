# Show transparent windows with the OpenGL client on X11

Code: the `Fork-Case: opengl-window-transparency` commit on `develop`
(`make -C fork-maintenance case-show CASE=opengl-window-transparency`).

## Boundary

`GLXContext(alpha=True)` asks GLX for a framebuffer with 8 bits of alpha and takes the first match. An alpha channel in the framebuffer is not enough:
X11 shows a window as transparent only if its visual has 32 bits. Mesa lists the matches with a visual of 24 bits first.

## What breaks without the case

With OpenGL, the native client on X11 shows every transparent window as opaque: what should be transparent is black, and half transparent colours are darkened. This concerns menus
and dialogs with round corners or shadows, and any program with a transparent background. Without OpenGL the same windows are right.

It was found when the live suite got the profile `live-wayland-programs-opengl`, whose client has `--opengl=force:native`. A window with a transparent, a half
transparent and an opaque column had all pixels opaque in both runs. The opaque windows, the menu and the changes of the size in the same run were exact.

The order of the matches was the same wherever it was listed with the attributes of `GLXContext`, on Debian 13 and on Ubuntu 26.04:

| Display | Matches | First one with a visual of 32 bits |
| --- | --- | --- |
| Xwayland, AMD GPU, Debian 13 | 40 | 33rd |
| Xwayland, AMD GPU, Ubuntu 26.04 | 50 | 41st |
| Xvfb, software OpenGL, both | 16 | 9th |

Other drivers and a display server of Xorg were not tried. The default `--opengl=auto` uses the same class, but not for small windows, tooltips and windows with a parent.

## Embedded-source context

The cause is the same in the current upstream `master`. `set_visual()` already gives the drawing area exactly the visual of the framebuffer, so that both match; before, GTK's own
RGBA visual was used.

## Surrounding code and ownership map

| Who | What |
| --- | --- |
| `GLXContext.__init__()` | chooses the framebuffer and with it the visual |
| `GLDrawingArea.init_gl_config()` | asks for alpha if the window has it |
| `GLClientWindowBase.new_backing()` | gives the drawing area this visual |
| `ClientWindow.set_alpha()` | turns alpha off when the screen has no compositor |

## Mechanism and lifecycle

If alpha is wanted, the first match with a visual of 32 bits is taken. Without one it remains the first match, as before. Nothing changes for a context without alpha, which
includes every window on a screen without a compositor.

## Case-commit and integration ownership

One file, and a test in the module of the OpenGL contexts. No dependency.

## Commit scope and non-goals

- The clients for Windows and macOS choose their formats themselves, and the `glarea` backend leaves it to GTK.
- Which windows get OpenGL is not changed.

## Regression design and clean control

`test_alpha_visual` of `unit.platformtests.gl_context_test` makes a context with alpha on an Xvfb with software OpenGL and looks up its visual. Without the case it has 24 bits.

## Durable live or package boundary

`program-windows` of [`live-wayland-programs-opengl`](../../docs/runbooks/live-tests.md#windows-which-the-client-paints-with-opengl), on a real GPU. Without the case the checks
of the transparent window fail, and all others pass.

## Invariants not to simplify

- Do not test only `GLX_ALPHA_SIZE`: the matches with a visual of 24 bits also have 8 bits of alpha.
- Do not take `xwd` under Xwayland for the picture of the user: with equal depths Xwayland shows the OpenGL buffers without a copy, and X11 can keep an older
  picture ([numbers](../../docs/runbooks/live-tests.md#windows-which-the-client-paints-with-opengl)). The screen is right.
- Do not require 32 bits: a display without such a visual keeps its opaque windows.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md): `case-check` and `stack-check`, the focused modules of the
manifest in the modes `tests-only` and `patched`, the three full legs, and the complete live suite.
