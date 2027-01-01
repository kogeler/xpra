# Refresh a window whose update found no room in the mmap area

Code: the `Fork-Case: mmap-update-without-room` commit on `develop`
(`make -C fork-maintenance case-show CASE=mmap-update-without-room`).

Second review passed: 2027-01-01, on the upstream base `fca5591657`.

## Boundary

When the mmap area has no room for an update, `WindowSource.mmap_encode()` tries again for about 35 ms and then gives up. The update was dropped, and nobody sent this
area of the window again unless the application painted it again.

## What breaks without the case

The window keeps an older picture, without any error, until the program paints that area again. It was caught with the scenario of `mmap-full-area` once that was fixed: a program
stops changing its window of 3840x2160 while the client is stopped for four seconds, with an area of 256 MB. In the one run without the case the last picture was lost at the fourth stop; the log of the server ends with `mmap write failed!`.
[`program-mmap`](../../docs/runbooks/live-tests.md#a-client-which-stops-for-a-while) of `live-wayland-programs` finds it with the check `last_pictures_exact`.

Who meets it: a client on the same computer which is stopped or blocked, for example in a debugger, while it is behind by the size of the area. By default the area has at least
2 GB, so a default session needs several large windows which change at that moment; this was not measured.

## Embedded-source context

Unchanged in the current upstream `master`. `7e7b6a162e` added the five attempts, to send more slowly when the area is full, and its comment allows the short wait in
the encode thread. Nothing says what happens to the update afterwards. Until `54d3b62795` such an update went through the ordinary encoder.

`do_flush_video_encoder()` in `video_compress.py` is the precedent for the solution: an encoder which cannot deliver its picture asks the main thread for a `refresh()`.
The case can go when upstream sends such an update again.

## Surrounding code and ownership map

| Who | What |
| --- | --- |
| `WindowSource.mmap_encode()` | runs in the encode thread; writes the pixels, and is the only one who knows that there was no room |
| `WindowSource.refresh()` | main thread; damages the whole window |
| `WindowSource.damage()` | collects damage, and waits for the answers of the client when too many are missing |

## Mechanism and lifecycle

The window is refreshed from the main thread. From there it is ordinary damage: it is merged with newer damage, and the picture is taken again when it is sent. `damage()` ignores a
window which is suspended, and one which has been closed, because its dimensions are zero after the cleanup.

An update which can never fit, because it is as large as the area, is still dropped: it would be tried for ever.

How often this repeats depends on the window. One which waits for acknowledgements itself tries a few times, up to eight in a second in the recorded runs, and then waits for the
client. One which waits for nothing, because other windows have filled the area, tries about 25 times per second until there is room. This follows from the code and was
not measured. Each time upstream logs the full area in ten lines.

## Case-commit and integration ownership

`WindowSource` and its test. Without `mmap-full-area` the server often takes the full area for an empty one, so this path is rarely reached; the code does not depend on it.
When the client does not answer for 7.5 seconds the server gives the update up, and `mmap-full-refresh` sends the window again.

## Commit scope and non-goals

- No other encoding is used instead: it would send the same pixels through the socket, to a client which is already behind.
- The five attempts stay.
- The whole window needs more room than a part of it. When the window does not fit into the area at all, a part which was refused once does not come back. Such a window never shows its
  first picture either.

## Regression design and clean control

`test_update_without_room_in_the_mmap_area` of `unit.server.window.compress_test` uses the real `make_data_packet()` with an area which refuses every write, once for an update which
can fit later and once for one which never can. The main loop, the area and `damage()` are
replaced. Without the case the window is not damaged for the first.

## Durable live or package boundary

[`program-mmap`](../../docs/runbooks/live-tests.md#a-client-which-stops-for-a-while) of `live-wayland-programs`: ten stops of four seconds while the program draws its last
picture, which has to arrive after each of them.

## Invariants not to simplify

- `refresh()` must run in the main thread.
- Do not wait in the encode thread until there is room: it would block all windows.
- Without the condition on the size the refresh of a window which never fits does not end.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md): `case-check` and `stack-check`, the focused modules of the
manifest in the modes `tests-only` and `patched`, the three full legs, and the complete live suite.
