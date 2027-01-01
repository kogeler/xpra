# Never fill the mmap area completely

Code: the `Fork-Case: mmap-full-area` commit on `develop`
(`make -C fork-maintenance case-show CASE=mmap-full-area`).

## Boundary

The server and a client on the same computer share one mmap area, a ring buffer. The header holds two positions: how far the client has read, and how far the
server has written. Equal positions mean that the area is empty. An update which takes exactly the free space made them equal too, so a full area was taken for an
empty one. This needs updates whose size divides the area well, for example of a window which always changes completely, and a client which is behind.

## What breaks without the case

The window keeps an older picture for ever. It was caught with a window of 3840x2160 which changes with every frame, an area of 256 MB, and a client process
which is stopped for a few seconds: the client logged `invalid mmap chunks: ((232243208, 33177600), (8, 0))`, and the window froze in about half of the
attempts. [`program-mmap`](../../docs/runbooks/live-tests.md#a-client-which-stops-for-a-while) of `live-wayland-programs` freezes within its first stops. Without mmap the same program never fails. mmap is on by default for a local client, whose area has 2 GB, so a
default session needs more or larger windows to get there.

## Embedded-source context

`mmap_write()` and `mmap_free_size()` are the same in the current upstream `master`. `get_mmap_chunks()` refuses a chunk of no length since `951bd4eb2f`; older
clients accept it, and only suffer from the overwritten pictures.

## Surrounding code and ownership map

| Who | What |
| --- | --- |
| `mmap_write()` in `xpra/net/mmap/io.py` | the only writer of `data_end`: window updates, webcam frames, the encoder server |
| `mmap_read()` and `MmapClient.free_packet_chunks()` | move `data_start` |
| `mmap_free_size()` | the free space, for the statistics of the server |
| `WindowSource.mmap_encode()` | tries five times to find room |

## Mechanism and lifecycle

- **Behind the writer is the reader** (`end < start`): one byte stays free, so `end` never reaches `start`.
- **The writer is ahead** (`end >= start`): the space up to the end of the area can be used completely, because `end` is then larger than `start`. What wraps around
  must leave one byte before `start`.
- **An exact fit before the end** is one chunk: `size <= chunk`. The split into two chunks is only reached with something left for the second one.
- **Nothing left before the end** (`end == mmap_size`): the update starts again at the beginning as one chunk, otherwise the first chunk would be the empty one.

`mmap_free_size()` follows the same rules. An area which was never used has both positions at the start, and all of it is free. Since a full area is now found,
which is normal when a client is behind, the warning is shown once and not for each of the five attempts.

## Case-commit and integration ownership

The writer and its test. What happens with an update which finds no room belongs to `mmap-update-without-room`, the position of the reader to `mmap-read-order`. All
three apply alone.

## Commit scope and non-goals

- The layout of the area and the packets are unchanged: an old client reads the area of a new server, and the other way round.
- Exactly one free picture is not used any more, because of the one byte.

## Regression design and clean control

`test_full_area` of `unit.net.mmap_io_test` compares the real functions on a real `mmap` with a list of the unread chunks: eight equal pictures which fill the area
exactly, with the reader at the start, in the middle and right behind the writer, and random sizes. No chunk is empty or overlaps an unread one, and a write never makes the
free space larger. Without the case the free space jumps to the whole area.

## Durable live or package boundary

[`program-mmap`](../../docs/runbooks/live-tests.md#a-client-which-stops-for-a-while) of `live-wayland-programs`: the last picture is exact after each stop.

## Invariants not to simplify

- `data_end == data_start` means empty, everywhere.
- Do not return an empty chunk, also not as the first one.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md): `case-check` and `stack-check`, the focused modules of the
manifest in the modes `tests-only` and `patched`, the three full legs, and the complete live suite.
