# Free the space of the mmap area in order

Code: the `Fork-Case: mmap-read-order` commit on `develop`
(`make -C fork-maintenance case-show CASE=mmap-read-order`).

## Boundary

The client frees the space of an update by moving one position, `data_start`, behind it. This also frees everything before it, so it has to happen in the order of the updates. An
update in one chunk is freed when it is painted, in the main thread. One which wraps around the end of the area is copied, and was freed at once in the decode thread,
before the earlier ones were painted.

## What breaks without the case

The client paints pictures which the server is already overwriting, so parts of a newer picture, also of another window, are visible in an older one. It was caught with three
windows of 3840x2160 which change with every frame, and a client which is stopped for 0.3 seconds again and again: the server saw an empty area while up to six pictures
were waiting to be painted, and wrote into their memory. With a single window only the wrong position was seen, not its effect. [`program-mmap`](../../docs/runbooks/live-tests.md#a-client-which-stops-for-a-while) of `live-wayland-programs` finds it with the check
`unread_pictures_kept`.

## Embedded-source context

Unchanged in the current upstream `master`.

## Surrounding code and ownership map

| Who | What |
| --- | --- |
| `mmap_read()` in `xpra/net/mmap/io.py` | returns the pixels and the function which frees them |
| `WindowBackingBase.paint_mmap()` | adds this function to the callbacks of the paint, which run in the main thread in the order of the updates |
| the webcam, the encoder server and its client | call it themselves, after they have used the pixels |

## Mechanism and lifecycle

`mmap_read()` now returns the same kind of function for both kinds of updates. The position moves from the end of one update to the end of the next, never forward and back again. All
callers already called what they got.

## Case-commit and integration ownership

One function and its test. `mmap-full-area` changes the writer in the same module, independent of this.

## Commit scope and non-goals

- The copy stays: the chunks are not contiguous.
- An update which is completely outside of a window that has just become smaller is still freed in the decode thread by `skip_outside()`. No failure of this is known.

## Regression design and clean control

`test_read_frees_in_order` of `unit.net.mmap_io_test` reads an update which wraps around while an earlier one is still in use, on a real `mmap`. Without the case the whole area is free
at once.

## Durable live or package boundary

[`program-mmap`](../../docs/runbooks/live-tests.md#a-client-which-stops-for-a-while) of `live-wayland-programs`: `unread_pictures_kept` compares the chunks of each update with those of the earlier ones which the client has not acknowledged yet.

## Invariants not to simplify

- Nothing but the function which `mmap_read()` returns may free an update, and it runs after the paint.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md): `case-check` and `stack-check`, the focused modules of the
manifest in the modes `tests-only` and `patched`, the three full legs, and the complete live suite.
