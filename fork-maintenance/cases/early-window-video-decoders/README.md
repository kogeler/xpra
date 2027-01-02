# Give the first windows their video decoders

Code: the `Fork-Case: early-window-video-decoders` commit on `develop`
(`make -C fork-maintenance case-show CASE=early-window-video-decoders`).

Second review passed: 2027-01-02, on the upstream base `fca5591657`.

## Boundary

A client which attaches to a server that already has windows rejects every
video frame, in every window, until some new window opens. Smallest sequence:
start a video or a game in a seamless server, then run `xpra attach` with a
client whose codecs take longer to load than its first window. A window which opens after the client has loaded its codecs is
not affected, and repairs the others. A client whose decoders load before its
first window appears is not affected either: on the test host that takes a
client without a GPU, or `--video-decoders=openh264` alone. An explicit
`--encoding=h264` is not affected: the client then waits for its codecs before
it starts. Pictures (webp, png, jpeg, rgb) are not affected.

Which client is that slow depends on its decoders. On the test host `libva` makes the
difference. Since `e6ef1e7ae7` upstream does not load it under seccomp, so its client
has the failure with `--seccomp=no` and a GPU, and not with the default options. The
client of this fork loads it by default, because of
`libva-decoder-display-lifetime`, and has the failure there. Clients for MS Windows
and macOS, which have no seccomp, were not tested.

The defect is in the client, and it also shows with an X11 server.

## What breaks without the case

The moving picture stutters after the attach, and the client prints
`Error: invalid encoding: 'h264'` for each frame. The server only recovers a
little because it sends some of the updates as pictures after each decoding
error. Measured on 2027-01-02 with the client and the server of upstream
`fca5591657`, over TCP, with an AMD GPU and a 640x480 window of an X11 server which
changes 50 times per second; pictures which the client showed in 6 seconds:

| Client | Without the case | With the case |
| --- | --- | --- |
| `--seccomp=no` | 5 of 6 attaches failed: 8 to 11 pictures, 432 to 463 errors | 0 of 6 failed: 276 to 293 pictures |
| default options | 0 of 6 failed: 274 to 289 pictures | |
| default options, one processor | 0 of 5 failed: 224 to 261 pictures | |

The client of the fork with a GPU had the order of events in 51 of 51 attaches with its
default options (2026-12-22). In the scenario `program-attach` of
`live-wayland-programs`, which forces this order, the checks
`no_decode_error` and `picture_keeps_moving` fail.

## Embedded-source context

`load_video()` (`xpra/client/gui/window/backing.py`) copies the decoders of
the video helper into the module's `VIDEO_DECODERS`, which `draw_region()`
consults for every update. It only runs when a backing is created.
`fde8699338` made the client load its codecs in the background, and
`6a6a642668` and `2638fb3762` moved that work to the decode thread. Until
`f538ec11ac` the `hello` still waited for the codecs; since then a
window can be created before the decoders exist. `8a5bbedb4c` made the server send
video to the windows which exist when the encodings arrive, which is the other half of
the same problem. `872f5c6a90` ("fix video
decoders not loaded when codecs init is deferred") handles the same race by
trying again, but only for the next backing: the windows which exist when the
client attaches are all created too early, and nothing runs the function
again. Meanwhile `Encodings.send_encoding_config()` tells the server that
h264, vp9 and the others can be used.

The maintainer made the loading asynchronous on purpose, so that the client
connects faster
([#4557](https://github.com/Xpra-org/xpra/issues/4557)). In
[#4862](https://github.com/Xpra-org/xpra/pull/4862), the retry, the windows which
already exist were not discussed. `d679561917` requires `load_video()` to run on
the main thread. `ff8f2636c9`
([#5198](https://github.com/Xpra-org/xpra/pull/5198)) handles the opposite
event on the same table: a mode which loses its last decoder.

Rejected variants:

| Variant | Why not |
| --- | --- |
| Look the decoders up when a frame arrives | Frames are painted on the decode thread, where `load_video()` must not run. |
| The `preload_decode()` hook of the window subsystem | It runs on the decode thread too, and the packet may be sent before it. |
| Remove the `VIDEO_DECODERS` cache | A lookup for every frame, and another way to drop a mode which has lost its decoders. |
| Create the windows, or send the `hello`, after the codecs are loaded | It undoes the faster start of #4557. |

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
encoding, so no frame can arrive before its decoder is known. Later calls
return at once.

An early window has also computed its own `encoding.full_csc_modes` without any
video mode, and sends them with its first `window-map` or `window-configure`.
The server applies the config to the windows it already has
(`reinit_encodings()`, `reinit_encoders()`), which replaces that list. This
needs the window's packet to arrive before the config; see the limit below.

There is no new state, thread or lock.

## Case-commit and integration ownership

The commit changes `xpra/client/subsystem/encoding.py`, the comment of
`load_video()`, and adds one test to the upstream module
`unit.client.subsystem.encodings_test`. No dependency.
`libva-decoder-display-lifetime` makes one of these decoders work under
seccomp; it is independent, and does not help an early window.

## Commit scope and non-goals

The time at which the codecs are loaded and the `hello` are unchanged. A
backing also copies the picture decoders when it is created, and nothing
refreshes them. They are loaded first, 30 to 45 ms before the first window
appeared on the test host, and no attach with jpeg, png or webp has rejected a
picture, so that code is unchanged. avif, and a client whose slow NVIDIA
libraries load before webp, were not tested.

Known limit: when the first packet of an early window arrives after the
config, the server keeps the window's list without video modes and sends it
pictures instead of video, without an error. Upstream does the same, after a
few rejected frames. It was only reached by stopping the client's window
manager for two seconds during the attach. In 222 attaches which forced nothing
it never happened, but the order was once decided by only 8 ms. These used openbox
on Xvfb; other window managers and a client on a Wayland display were not
tried. If it shows itself, `send_video_csc_modes()` of the client's `window`
subsystem already sends the current list of every window.

## Regression design and clean control

`EncodingClientTest.test_windows_created_before_the_codecs_are_loaded` runs
the real `load_video()` while the video helper has no decoder yet, then adds
one and calls the real `send_encoding_config()`. When the packet is sent, the
decoder must be usable. On the clean source `VIDEO_DECODERS` is still empty.
The video helper is a stand-in and the client is the fixture of the module; the
threads and the real order of events are covered by the live gate. No line of
the upstream module is changed.

## Durable live or package boundary

`program-attach` of [`live-wayland-programs`](../../docs/runbooks/live-tests.md#ordinary-programs-on-native-wayland):
the client attaches with its default decoders to a window which is already
playing. The scenario requires that the window was created before the codecs
were loaded, and that the client received video. One h264 frame is enough for
that check (`video_used`): it does not show that the window stays with video,
so the gate would not notice the known limit above. The client in that gate has
no GPU, so it would normally win the race: `late_codecs_fixture.py` lets it load
its converters and video decoders only when its first window is complete. The picture
decoders are loaded before that, so the gate does not test their order.

## Invariants not to simplify

- The decoders must be refreshed before the packet is sent, not after: the
  server may use video as soon as it has received it.
- Keep the call on the main thread. `load_video()` has no lock.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`tests-only` (fails) and `patched` modes, the full legs, and
`live-wayland-programs` within the complete live suite.
