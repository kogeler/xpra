# Give the first windows their video decoders

Code: the `Fork-Case: early-window-video-decoders` commit on `develop`
(`make -C fork-maintenance case-show CASE=early-window-video-decoders`).

## Boundary

A client which attaches to a server that already has windows rejects every
video frame, in every window, until some new window opens. Smallest sequence:
start a video or a game in a seamless server, then run `xpra attach` with the
default options. A window which opens after the client has loaded its codecs is
not affected, and repairs the others. A client whose decoders load before its
first window appears is not affected either: on the test host that takes a
client without a GPU, or `--video-decoders=openh264` alone. Pictures (webp,
png, jpeg, rgb) are not affected.

## What breaks without the case

The moving picture stutters after every attach, and the client prints
`Error: invalid encoding: 'h264'` for each frame. Observed with an animated
640x480 window and default client options: 8 different pictures in 5 seconds
instead of 220, with 382 of 440 updates rejected. The server only recovers a
little because it sends some of the updates as pictures after each decoding
error. With a GPU in the client it happened in 51 of 51 attaches, with and
without `--minimal`, and in none of 12 with the case. In the scenario `program-attach` of
`live-wayland-programs` the checks `no_decode_error` and
`picture_keeps_moving` fail.

## Embedded-source context

`load_video()` (`xpra/client/gui/window/backing.py`) copies the decoders of
the video helper into the module's `VIDEO_DECODERS`, which `draw_region()`
consults for every update. It only runs when a backing is created.
`fde8699338` made the client load its codecs in the background, and
`6a6a642668` and `2638fb3762` moved that work to the decode thread, so a
window can now be created before the decoders exist. `872f5c6a90` ("fix video
decoders not loaded when codecs init is deferred") handles the same race by
trying again, but only for the next backing: the windows which exist when the
client attaches are all created too early, and nothing runs the function
again. Meanwhile `Encodings.send_encoding_config()` tells the server that
h264, vp9 and the others can be used.

Retire the case when upstream refreshes the decoders once the codecs are
loaded, or looks them up when a frame arrives.

## Surrounding code and ownership map

| Step | Owner |
| --- | --- |
| Loading the codecs | decode thread: `Decode.preload()`, `Encodings.load_all_codecs()` |
| Waiting for them | the `encoding-config` thread: `Encodings.run()` |
| Telling the server | main thread, after the handshake: `send_encoding_config()` |
| Creating windows and their backings | main thread |
| `VIDEO_DECODERS`, `CSC_OPTIONS` | written by `load_video()` on the main thread; the decode thread reads them, and drops a mode which has lost its last decoder |

## Mechanism and lifecycle

`send_encoding_config()` calls `load_video()` before it builds the packet. At
that point the codecs are loaded, the call is on the main thread as
`load_video()` requires, and the server has not been told about any video
encoding, so no frame can arrive before its decoder is known. The server
applies the packet to the windows it already has (`reinit_encodings()`,
`reinit_encoders()`), which also replaces the empty list of video modes that
an early window sent when it was mapped. Later calls return at once.

There is no new state, thread or lock.

## Case-commit and integration ownership

The commit changes `xpra/client/subsystem/encoding.py`, the comment of
`load_video()`, and adds one test class to the upstream module
`unit.client.subsystem.encodings_test`. No dependency.
`libva-decoder-display-lifetime` makes one of these decoders work under
seccomp; it is independent, and does not help an early window.

## Commit scope and non-goals

The time at which the codecs are loaded and the `hello` are unchanged. A
backing also copies the picture decoders when it is created. They load before
the video decoders, and no attach with jpeg, png, webp or avif enabled has
rejected a picture, so that code is unchanged.

## Regression design and clean control

`EncodingConfigTest.test_windows_created_before_the_codecs_are_loaded` runs
the real `load_video()` while the video helper has no decoder yet, then adds
one and calls the real `send_encoding_config()`. When the packet is sent, the
decoder must be usable. On the clean source `VIDEO_DECODERS` is still empty.
The video helper and the client are mocks; the threads and the real order of
events are covered by the live gate.

## Durable live or package boundary

`program-attach` of [`live-wayland-programs`](../../docs/runbooks/live-tests.md#ordinary-programs-on-native-wayland):
the client attaches with its default decoders to a window which is already
playing. The scenario requires that video was used, so it cannot pass by
falling back to pictures, and that the window was created before the codecs
were loaded. The client in that gate has no GPU, so it would normally win the
race: `XPRA_CODEC_FULL_SELFTEST=1` makes it load its codecs slowly.

## Invariants not to simplify

- The decoders must be refreshed before the packet is sent, not after: the
  server may use video as soon as it has received it.
- Keep the call on the main thread. `load_video()` has no lock.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`tests-only` (fails) and `patched` modes, the full legs, and
`live-wayland-programs` within the complete live suite.
