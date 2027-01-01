# Free the space of the mmap area in order

Code: the `Fork-Case: mmap-read-order` commit on `develop`
(`make -C fork-maintenance case-show CASE=mmap-read-order`).

Second review passed: 2027-01-01, on the upstream base `fca5591657`.

## Boundary

The client frees the space of an update by moving one position, `data_start`, behind it. This also frees everything before it, so it has to happen in the order of the updates. An
update in one chunk is freed when it is painted, in the main thread. One which wraps around the end of the area is copied, and was freed at once in the decode thread,
before the earlier ones were painted.

## What breaks without the case

The client paints an update from memory which the server has already used again: rows of newer pictures, also of another window, until the next update of this
window. No capture shows such a picture. It follows from the log of the client, which has the memory of each update and the time when it was painted.

It was caught with three windows of 3840x2160 which change with every frame, an area of 256 MB, and a client which is stopped for 0.3 seconds again and again: the
server saw an empty area while up to eight pictures were waiting to be painted. Both runs with three windows had it, in more than one of a hundred updates. With a single window the
position was wrong too, but nothing was overwritten, because its server does not write twice while the client paints.
[`program-mmap`](../../docs/runbooks/live-tests.md#a-client-which-stops-for-a-while) of `live-wayland-programs` finds it with the check `unread_pictures_kept`.

mmap is on by default for a local client on POSIX, but its area has at least 2 GB. A picture of this size then only wraps around when about 1 GB of updates waits
to be painted, so a default session hardly meets this. An area in an existing file or device has the size of that file, and can be much smaller.

## Embedded-source context

The maintainer described the same race in [#4271](https://github.com/Xpra-org/xpra/issues/4271): "It probably does not cause real problems because the mmap area is big
enough that we don't overlap reads and writes", and "we should wait until the memoryview is freed before allowing writes to this area". His `af709d936e` does this with the
callback of the paint, but only for an update in one chunk. The case does the same for the others. The code is unchanged in the current upstream `master`, and
`docs/Subsystems/MMAP.md` still allows to free an update once it has been copied. The case can go when `mmap_read()` of upstream no longer moves the position itself.

## Surrounding code and ownership map

| Who | What |
| --- | --- |
| `mmap_read()` in `xpra/net/mmap/io.py` | returns the pixels and the function which frees them |
| `MmapClient.free_packet_chunks()` | frees an update which is not painted at all, in the main thread |
| `WindowBackingBase.paint_mmap()` | adds this function to the callbacks of the paint, which run in the main thread in the order of the updates |
| the webcam, the encoder server and its client | call it themselves, after they have used the pixels |

## Mechanism and lifecycle

`mmap_read()` now returns the same kind of function for both kinds of updates. The position moves from the end of one update to the end of the next as
long as the updates are painted in their order. All callers already called what they got. While the client is behind, the server now sees how full the area really is, and more often
finds no room: `mmap-update-without-room`.

## Case-commit and integration ownership

One function and its test. `mmap-full-area` changes the writer in the same module, independent of this.

## Commit scope and non-goals

- The copy stays: the chunks are not contiguous.
- An update which is completely outside of a window that has just become smaller is still freed in the decode thread by `skip_outside()`, and
  the OpenGL client paints the updates of a window which is not mapped later than newer ones of other windows. Both are the same in upstream and were only seen in the code.

## Regression design and clean control

`test_read_frees_in_order` of `unit.net.mmap_io_test` reads an update which wraps around while an earlier one is still in use, on a real `mmap`. Without the case the whole area is free
at once, here 4088 bytes instead of 818.

## Durable live or package boundary

[`program-mmap`](../../docs/runbooks/live-tests.md#a-client-which-stops-for-a-while) of `live-wayland-programs`: `unread_pictures_kept` compares the chunks of each update
with those of the earlier ones which the client has not acknowledged yet, and `wrapped_while_unread` requires that an update wrapped around the end of the area while an earlier one waited to be painted. Both read the log, not the
picture, and only the client without OpenGL runs there.

## Invariants not to simplify

- `mmap_read()` does not move the position itself: the function which it returns does this, and the client calls it after the paint.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md): `case-check` and `stack-check`, the focused modules of the
manifest in the modes `tests-only` and `patched`, the three full legs, and the complete live suite.
