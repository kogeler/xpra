# Keep the VA display of the libva decoder open for decoding under seccomp

Code: the `Fork-Case: libva-decoder-display-lifetime` commit on `develop`
(`make -C fork-maintenance case-show CASE=libva-decoder-display-lifetime`).

## Boundary

On Linux the client installs a seccomp filter on its decode thread by default
(`--seccomp=default`, action `errno`). It denies `open` and `openat`, and is
installed once the codecs are loaded. The libva decoder opened the DRM render
node while it was loaded, closed it, and opened it again for each new decoder,
now under the filter. That fails, so libva is offered to the server and never
decodes a frame.

Necessary state: Linux, the `decode` filter with the `errno` action, a usable VA
device, and a stream for which the client chooses libva. Without the filter, or
with its `log` action, the same decoder works.

## What breaks without the case

A client whose H.264 decoder is libva gets no hardware decoding. Upstream does
not offer the decoder while the filter is enabled. If it is offered, the client
rejects the first frame with `failed to create libva h264 decoder ...
not_available`, and the server goes on with pictures: a window which played
continuously for 9 seconds got 1 h264 frame and 443 webp pictures; with the case
it got 438 h264 frames. It happens every time.

It was caught by the live profiles which ask for this decoder with
`--video-decoders=libva`: `live-h264`, `live-wayland-h264-hardware` and
`live-wayland-opengl-h264-hardware`. Without the case they fail at their probe,
which decodes on the GPU under the installed filter. With the default options it
is rarely seen: openh264 and vpx have a lower cost and are chosen first. A build
without openh264, or H.264 in 4:4:4, meets it too.

## Embedded-source context

`try_device()` in `xpra/codecs/libva/va_decode.c` terminates the display after a
successful probe, and `libva_decoder_create()` calls `libva_open_display()`. The
probe result is cached (`ec39a2eb2d`), the display is not. The case can be
dropped when upstream creates a decoder without opening a file.

### Known divergence

Upstream's way for hardware decoders under this filter is to disable them:
`SECCOMP_HARDWARE_DECODERS` in `xpra/client/subsystem/encoding.py` lists `libva`,
`nvdec`, `nvjpeg` and `vpl`. libva is there since `e6ef1e7ae7`, for the reason which
this case removes: it loaded its driver for every decoder, on the decode thread. The
case takes libva out of the list again. The maintainer, in
[#622](https://github.com/Xpra-org/xpra/issues/622#issuecomment-5972499066):
"The only big restriction is that seccomp is currently incompatible with
hardware decoders, as those require much broader access to resources (GPU via
syscalls and filesystem devices) - fixing this is non-trivial."

The case goes against this policy: it makes libva work under the filter. The
scenario needs it, because to disable libva is to give the scenario up. The
filter itself is unchanged: the driver uses the descriptor which is already open
and `ioctl`. The divergence ends when upstream makes libva work under the
filter. That the fork keeps this scenario is a decision of the operator.

## Surrounding code and ownership map

| Owner | Role |
| --- | --- |
| `Decode._decode_thread_loop()` (`xpra/client/subsystem/decode.py`) | Loads all codecs on the decode thread, then installs the filter on it |
| `init_module()` (`decoder.pyx`) → `libva_decode_startup()` | Probes the adapters once |
| `try_device()` | Opens a display; keeps it in `g_display` when it has a usable profile, closes it otherwise |
| `libva_decoder_create()` / `libva_decoder_destroy()` | Create and free the config, the surfaces and the context of one decoder on that display |
| `WindowBackingBase` (`xpra/client/gui/window/backing.py`) | Owns a window's decoder, and its lock |
| `cleanup_module()` → `libva_decode_shutdown()` | Forgets the result of the probe; the display stays open |

## Mechanism and lifecycle

1. The probe runs while the codecs are loaded, before the filter. It opens the
   render node and initializes the driver, which loads its libraries. The
   first display with a usable profile stays in `g_display`.
2. A new decoder uses `g_display`. It opens nothing, so the filter does not
   matter. Destroying it frees only what it has created.
3. `libva_decode_shutdown()` clears `g_probed` and `g_available`, as before. A
   client which starts again in the same process (the GTK launcher does this)
   calls `libva_decode_startup()` again, which finds `g_display` and opens no
   second one.
4. The kernel closes the descriptors when the process exits.

The display is not closed at shutdown because a decoder can outlive it:
`Decode.cleanup()` waits only 0.1 s for its thread, and closing a backing does
not wait for a decoder which is in use. Such a decoder would be left with
invalid IDs.

What changes for others: every client which loads libva with a usable device
now keeps the display open until it exits (4 descriptors of the render node with
radeonsi), also when it never decodes with it. All decoders of a process share
one display; each one had its own. `libva_decoder_create()` no longer
initializes the driver. If a driver loses its display, new decoders get the same
lost one until the client is restarted. This is read from the code, not tried;
under the filter a new display could not be opened before either.

## Case-commit and integration ownership

The commit changes `va_decode.c`, takes libva out of the list of the client and out
of `docs/Usage/Seccomp.md`, and adds the test. It has no dependency. The encoder
(`va_encode.c`) opens its own displays, and runs on no filtered thread.

## Commit scope and non-goals

Unchanged: the allowed system calls, the order and the cost of the decoders, the
choice of the adapter, and the decoding itself.

Rejected:

- closing the display in `libva_decode_shutdown()`: a decoder which outlives it
  fails with `invalid VAContextID`;
- a reference count, with a lock around it, which closes the display with the
  last decoder: nothing which was observed needs the display to be closed
  earlier than at exit;
- keeping only the descriptor: `vaInitialize()` loads the driver from files;
- allowing `open` in the filter: it gives up what the filter is for.

## Regression design and clean control

`unit.codecs.libva_display_test` compiles the real `va_decode.c` with a VA driver
which needs no GPU (`libva_display_test.c`), and opens `/dev/null` as the device.
A subprocess probes, installs the real `decode` filter with the `errno` action,
checks that `open` is denied, then creates and destroys a decoder.

On the clean source it fails with `libva_decoder_create returned -2`
(`LIBVA_DEC_NOT_AVAILABLE`). The test has its own file because no upstream
module tests `va_decode.c`. It needs a compiler, the headers of libva and the
native seccomp module, and fails without them.

`assert_decoder_exclusions()` of the upstream modules `unit.seccomp.encoding_test` and
`unit.seccomp.seccomp_test` names the decoders which the filter disables. Unchanged, both
are green on the clean source and fail with the case, because `no-libva` is not added any
more. Only that name is removed; the other exclusions are checked as before.

Blind spots: the test decodes nothing, and says nothing about the system calls
of a real driver. The live gates cover that for radeonsi only. Other drivers and
`--seccomp=strict` were not tried.

## Durable live or package boundary

The three H.264 gates run the client from its package, with the default filter
and `--video-decoders=libva`, on the physical render node. They check:

- the probe `libva_seccomp_probe.py`: decoders are created and decode on the GPU
  under the filter, while `open` is denied;
- the client's log: the libva decoder is created and decodes after the filter
  was installed;
- the h264 frames which the window receives, and their pixels;
- the exit of the client, which now leaves the display to the kernel.

## Invariants not to simplify

- The probe keeps the display itself, not only the device path or the
  descriptor: nothing can be opened later.
- `libva_decode_startup()` looks at `g_display` first: without it every restart
  in the same process leaks a display.
- `libva_decoder_destroy()` must not terminate the display: others use it.

## Required validation

Follow [the checks of one case](../../docs/runbooks/validation.md#checks-of-one-case):
the focused module in `patched` and `tests-only` modes, and the three live gates
above with packages built from the change.
