# Send an update again which found no room in the mmap area

Code: the `Fork-Case: mmap-update-without-room` commit on `develop`
(`make -C fork-maintenance case-show CASE=mmap-update-without-room`).

## Boundary

When the mmap area has no room for an update, `WindowSource.mmap_encode()` tries again for about 35 ms and then gives up. The update was dropped, and nobody sent this
area of the window again unless the application painted it again.

## What breaks without the case

The window keeps an older picture, without any error. It was caught with the scenario of `mmap-full-area` once that was fixed: a program stops changing its window of
3840x2160 while the client is stopped, and in one of four attempts the last picture never arrived. The log of the server ends with `mmap write failed!`. Who meets
it: a client which is behind by the size of the area, for example after a pause of the computer or a debugger.

## Embedded-source context

Unchanged in the current upstream `master`. The comment in `mmap_encode()` allows the short wait in the encode thread; a longer one is no solution, because it would
block all windows.

## Surrounding code and ownership map

| Who | What |
| --- | --- |
| `WindowSource.make_data_packet()` | runs in the encode thread and knows the sequence of the update |
| `WindowSource.mmap_encode()` | writes the pixels, the only one who knows that there was no room |
| `WindowSource.damage()` | main thread; collects damage and waits for the answers of the client |

## Mechanism and lifecycle

The area is damaged again from the main thread. From there it is ordinary damage: it is merged with newer damage, the picture is taken again when it is sent, and it waits
for the acknowledgements of the client when too many are missing. `damage_again()` checks the sequence, so an update of a window which was unmapped or closed meanwhile is not
sent. A scaled image uses the size of the window area, not its own.

An update which can never fit, because it is as large as the area, is still dropped: it would be tried for ever.

## Case-commit and integration ownership

`WindowSource` and its test. Without `mmap-full-area` the server often takes the full area for an empty one, so this path is rarely reached; the code does not depend on it.

## Commit scope and non-goals

- No other encoding is used instead: the client may not accept one, and the update would be large.
- The five attempts stay.

## Regression design and clean control

`test_update_without_room_in_the_mmap_area_is_sent_again` of `unit.server.window.compress_test` uses the real `make_data_packet()` with an area which refuses every write, with
and without scaling, and for a cancelled window. The main loop and the area are replaced. Without the case nothing is damaged.

## Durable live or package boundary

[`program-mmap`](../../docs/runbooks/live-tests.md#a-client-which-stops-for-a-while) of `live-wayland-programs`: ten stops of four seconds while the program draws its last picture.

## Invariants not to simplify

- `damage()` must run in the main thread.
- Do not wait in the encode thread until there is room.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md): `case-check` and `stack-check`, the focused modules of the
manifest in the modes `tests-only` and `patched`, the three full legs, and the complete live suite.
