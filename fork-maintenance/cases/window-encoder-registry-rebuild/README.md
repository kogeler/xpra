# Don't drop frames while the window encoders are rebuilt

Code: the `Fork-Case: window-encoder-registry-rebuild` commit on `develop`
(`make -C fork-maintenance case-show CASE=window-encoder-registry-rebuild`).

## Boundary

A client sends its `encoding-config` right after it has attached, while the
server already encodes the first frame of its windows. The server then builds
the table of encoders of every window again: it empties the table and fills it.
A frame which the encode thread picks up in between finds no encoder, and is
dropped with `Error: failed to create data packet` and
`BUG: no encoder found for 'rgb32'`.

It needs no option and concerns every server: Xpra's own client sends this
packet after each attach. The HTML5 client does not send it. The server also
rebuilds the tables of the connected clients once, when it has loaded its slower
codecs.

## What breaks without the case

A picture of a window is lost while a client attaches, and the server log has an
error with a traceback. No wrong window was seen: the pixels were right in all
31 attaches which had the error and were compared, because the server sends the
window again when the client's `window-map` arrives. What remains is the error
in the log.

It was caught by the end-to-end tests which detach and attach a client over ssh
again and again. `live-xpra-detach` failed because of it, in the scenario
`ssh-detach-churn-01`: check `no_rgb_encode_error`, first failed boundary
`rgb_encoder`. The audit of the logs reports it in every other gate.

The gap is a few lines of Python, so it is rare: two searches for it, of 100 and
of 750 attaches, lost nothing. Debug logging of the window categories widens the
gap, and then about one attach in three loses a frame.

## Embedded-source context

`WindowSource.do_init_encoders()` starts with two empty dictionaries,
`_all_encoders` and `_encoders`, and `WindowVideoSource` adds its own entries
after the base class. `_encoders` holds the first entry of each list of
`_all_encoders`, and the encode thread reads it in `make_data_packet()` and
`encode_scrolling()`.

[#5218](https://github.com/Xpra-org/xpra/pull/5218) proposed a lock around the
rebuild and the lookups. The maintainer declined it: "`encode_scrolling`,
`make_data_packet` cannot wait!", and the setup of the encoders can take many
seconds with several NVIDIA cards. The defect itself was not disputed. The
question whether the encode thread could do the rebuild was not answered.

Two places of the current code lead to this solution:

- `cf5dfd7ee5` made `init_encoders()` the step which runs after every class has
  added its encoders ("ensure we initialize all encoders before choosing an
  encoding"). The new table is assigned there.
- `cleanup()` leaves the table alone until `encode_ended()`, "after clearing the
  whole encoding queue": a frame in the queue must find its encoder.

## Surrounding code and ownership map

| Step | Owner |
| --- | --- |
| Rebuild for a new configuration, and once the codecs are loaded | `WindowsConnection.reinit_encoders()`, on the main thread with `encoding-packets-main-thread` |
| Table of all encoders, in order of preference | `_all_encoders`, filled by `insert_encoder()` and `append_encoder()`, main thread only |
| The encoder in use for each encoding | `_encoders`, published by `init_encoders()`, read by the encode thread |
| Back to the first encoder of each list when the client's window properties change | `do_set_client_properties()`, on the main thread; it replaces values in place, so no entry is ever missing |
| Clearing it at the end | `encode_ended()`, in the encode thread |

## Mechanism and lifecycle

`insert_encoder()` and `append_encoder()` fill `_all_encoders` only, which the
encode thread never reads. When every class has added its encoders,
`init_encoders()` makes the new `_encoders` from it and assigns it in one step.
The encode thread sees the previous table or the new one, both complete, and
never waits. A frame which it picks up during the rebuild is encoded from the
previous table, and one which it picks up later from the new table.

`WindowVideoSource.do_init_encoders()` needs the names of the picture encoders
while the table is being built, and reads them from `_all_encoders`.

Rejected variants:

| Variant | Why not |
| --- | --- |
| A lock | Declined upstream, see above. |
| Rebuild in the encode thread | It would move the selection of the encoding there too, and it would have to skip windows which are cleaned up meanwhile. |
| Keep the old table and overwrite its entries one by one | Encodings which are no longer available would stay in it. |

## Case-commit and integration ownership

The commit changes `compress.py` and `video_compress.py` in
`xpra/server/window`, and adds one test to the upstream module
`unit.server.window.compress_test`. No dependency.
`encoding-packets-main-thread` moves the rebuild to the main thread, so that two
rebuilds cannot overlap; this case is about the reader in the encode thread.

## Commit scope and non-goals

- `WindowVideoSource.do_init_encoders()` also resets `_video_encoder` and
  `_csc_encoder` while the encode thread may use them. No failure from that was
  seen.
- A frame whose encoding is not in the new table any more is still dropped. The
  picture encoders are those of the server, which do not disappear. A video
  encoding leaves the table when the client's new configuration lacks it.
- `WindowVideoSource.do_init_encoders()` assigns `non_video_encodings` a few
  statements before the new table is in place. `encode_scrolling()` chooses from
  that list, so it could choose a picture encoding which only the new table has.
  This needs an encoding whose codec was loaded after the window was created,
  today only avif, and a selection which can take neither webp nor jpeg. It is
  known from the code only and was never seen.

## Regression design and clean control

`CompressTest.test_encoders_are_replaced_at_once` rebuilds the encoders of a
real `WindowSource` and encodes a frame at each step of the rebuild, when the
source asks for the next codec. Every frame must reach the encoder. On the
clean source the first one raises `BUG: no encoder found for 'rgb32'`, the error
of the failed gate. The order is fixed, no thread is needed.

The encoder, the image and the selection of the encoding are mocks; the tables,
the rebuild and `make_data_packet()` are real. The test does not cover
`WindowVideoSource`, and with it the line in `video_compress.py`. The live gates
do: every window of a server is one, and if that line read `_encoders` again, the
first `init_encoders()` of a window would raise `AttributeError`.

## Durable live or package boundary

`live-xpra-detach` and `live-xpra-transport-loss` attach many times and check
the server log for this error; the audit of the logs does so in every gate. The
race is rare, so one pass does not prove the fix. It was compared by hand, with
`-d window,metadata,wayland` and eight idle windows: 19 frames lost in 60
attaches without the case, none in 60 with it.

## Invariants not to simplify

- Assign `_encoders` once, after the last class has added its encoders.
- Do not read `_encoders` in `do_init_encoders()`: it is still the previous
  table, and does not exist the first time.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`tests-only` (the test fails) and `patched` modes, the full legs, and
`live-xpra-detach` and `live-xpra-transport-loss` within the complete live suite.
