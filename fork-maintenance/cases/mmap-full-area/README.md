# Never fill the mmap area completely

Code: the `Fork-Case: mmap-full-area` commit on `develop`
(`make -C fork-maintenance case-show CASE=mmap-full-area`).

Second review passed: 2027-01-01, on the upstream base `fca5591657`.

## Boundary

The server and a client on the same computer share one mmap area, a ring buffer. The header holds two positions: how far the client has read, and how far the
server has written. Equal positions mean that the area is empty. An update which takes exactly the free space must therefore be refused like one which is too large,
but it was written. This needs a client which is behind by almost the whole area, and updates of one size, for example of a window which always changes completely. The size does not have to divide the
area: while there is enough room the writer starts again at the beginning instead of wrapping around, so these updates always get the same places. Without mmap nothing of this exists.

## What breaks without the case

The client refuses updates with `invalid mmap chunks: ((232243208, 33177600), (8, 0))`, the window keeps an older picture, and after more than ten of these errors
the client disconnects and its windows close. The updates which are written next replace pixels which the client has not painted yet.

It was caught by the end-to-end tests of a product which embeds Xpra: a window of 3840x2160 which changes with every frame, an area of 256 MB, and a client process which is
stopped for a few seconds. About half of the attempts failed. [`program-mmap`](../../docs/runbooks/live-tests.md#a-client-which-stops-for-a-while) of
`live-wayland-programs` does the same and ends within its first stops of four seconds, with `window 0 behind the program is missing`, because the client has left.

mmap is on by default for a local client on POSIX. Its area has at least 2 GB, 64 such pictures, so a default session needs more or larger windows, or a longer stop; how
often this happens there was not measured. An area in an existing file or device has the size of that file: the 512 MB of the example in
`docs/Subsystems/MMAP.md` are 16 pictures.

## Embedded-source context

`mmap_write()` is the same in the current upstream `master`, and nobody has reported this there. `get_mmap_chunks()` refuses a chunk of no length in an
update since `fa5cdfb366`; older clients accept it, and only suffer from the overwritten pictures. `7e7b6a162e` made the server try five times when the area is full,
so a refusal is a normal result for the callers. The case can go when the writer of upstream never makes the positions equal while data is unread.

## Surrounding code and ownership map

| Who | What |
| --- | --- |
| `mmap_write()` in `xpra/net/mmap/io.py` | the only writer of `data_end`, and the only place which decides whether an update fits |
| `WindowSource.mmap_encode()` | window updates: tries five times to find room |
| `xpra/client/subsystem/webcam.py`, `xpra/client/base/encode.py`, `xpra/codecs/remote/encoder.py`, `xpra/server/encoder/server.py` | the other users of the writer |
| `mmap_read()` and `MmapClient.free_packet_chunks()` | move `data_start` |
| `mmap_free_size()` | the free space, for the statistics of the server; the same formulas as `available` in the writer |

## Mechanism and lifecycle

The existing check for a full area compares with `>=` instead of `>`. What it prevents depends on where the writer is:

- **Behind the reader** (`end < start`), the recorded failure: an update of `start - end` bytes did not pass `size < chunk`, so it was split in two: everything in the first chunk,
  nothing in the second one, and `data_end` went back to the start of the area, in front of everything unread.
- **Ahead of the reader** (`end >= start`): an update which fills the end of the area and everything up to `start` made `data_end` equal to `data_start`, and the full area
  looked empty.

`available` and the split are unchanged. An update which is refused now takes the path of every other one which finds no room, with the same warning; the warning then names
equal numbers of needed and free bytes.

## Case-commit and integration ownership

The writer and its test. What happens with an update which finds no room belongs to `mmap-update-without-room`, the position of the reader to `mmap-read-order`. All
three apply alone, but only together with `mmap-full-refresh` they make `program-mmap` pass.

## Commit scope and non-goals

- The layout of the area and the packets are unchanged: an old client reads the area of a new server, and the other way round.
- A new client is not protected against a server without the case.
- An update which takes exactly the free space waits until the client has read more. One of the size of the whole area never fits; no window has such a size.
- An update which ends exactly at the end of the area, with the writer ahead of the reader, still gets a second chunk of no length. This was only seen in the code. The updates of
  `program-mmap` cannot end there.
- The warning about a full area is shown for every attempt, as in upstream.

## Regression design and clean control

`test_full_area` of `unit.net.mmap_io_test` uses the real functions on a real `mmap`, once with the writer behind the reader and once ahead of it. Each time the last update would take
exactly what is left and must be refused. Without the case it is written, as `((2008, 500), (8, 0))` in the first state.

## Durable live or package boundary

[`program-mmap`](../../docs/runbooks/live-tests.md#a-client-which-stops-for-a-while) of `live-wayland-programs`: the last picture is exact after each stop.

## Invariants not to simplify

- `data_end == data_start` means empty, everywhere: a write never takes all of the free space.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md): `case-check` and `stack-check`, the focused modules of the
manifest in the modes `tests-only` and `patched`, the three full legs, and the complete live suite.
