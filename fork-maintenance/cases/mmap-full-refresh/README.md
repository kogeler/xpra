# Refresh a window which uses mmap

Code: the `Fork-Case: mmap-full-refresh` commit on `develop`
(`make -C fork-maintenance case-show CASE=mmap-full-refresh`).

Second review passed: 2027-01-01, on the upstream base `fca5591657`.

## Boundary

`WindowSource.full_quality_refresh()` is the last resort of the server: for an update which could not be sent for 7.5 seconds, for an update which the client could not
paint, and for the control command `refresh`. With mmap it returned without doing anything.

## What breaks without the case

The window keeps an intact picture which is some frames old, until the application draws again, when a client did not answer for longer than 7.5 seconds and the application stopped drawing meanwhile. It was caught in [`program-mmap`](../../docs/runbooks/live-tests.md#a-client-which-stops-for-a-while) of `live-wayland-programs`: after ten exact pictures, the one after a stop of 12 seconds
never arrived. The server logs `Warning: delayed region timeout ... will retry`, drops the delayed damage and retries nothing.
The check `last_pictures_exact` fails, and in the list `stalls` of the report only the last entry is not exact; the earlier stops belong to other cases.

mmap is the default of a local client on POSIX, and the size of the area does not matter: with the default of 2 GB, where every update finds room, the picture was lost too when the
application kept drawing for two seconds after the client was stopped. Stopped for 12 seconds, it was lost in all three runs without the case. How often a client is silent that long in real use is not known.

## Embedded-source context

Unchanged in the current upstream `master`. With mmap `update_encoding_selection()` leaves `auto_refresh_encodings` empty on purpose: mmap is lossless, so there
is nothing to improve later. The check for an empty list in `full_quality_refresh()` is from `7216225bf1`
(2014), for a timer which fires after the cleanup. `62d7415029` (2021) emptied the list for mmap, and since then the refresh does nothing there.

Two other solutions were rejected. Filling the list for mmap changes what upstream emptied on purpose, and `can_refresh()` and three other readers use it. Going through `damage()` was
taken out of this method by `42779d8a0d`, and would wait for the same answers again. The case can go when the refresh of upstream sends a window which uses mmap.

## Surrounding code and ownership map

| Who | What |
| --- | --- |
| `delayed_region_timeout()` | cancels what is pending and asks for the refresh |
| `client_decode_error()` | asks for it after a short delay |
| `full_quality_refresh()` | sends the whole window |

## Mechanism and lifecycle

`is_cancelled()` already covers the cleanup, so it is the only condition left. Without an encoding for auto-refresh the one of the window is used, which is `mmap`. All
other windows have at least one refresh encoding, and nothing changes for them. `can_refresh()` still sees the empty list, so there is no automatic refresh with mmap.

Two other requests end in the same method, and now work with mmap as with every other encoding: the window is sent again after a decoding error of the client, and by
`xpra control refresh`. No run covers them.

## Case-commit and integration ownership

One method and its test. `mmap-update-without-room` keeps an update alive until this timeout. Neither depends on the other, but
`program-mmap` needs both: in its area of 256 MB the refresh finds no room either, and `mmap-update-without-room` repeats it until the client continues. When there is room, the
refresh arrives by itself.

## Commit scope and non-goals

- The timeout and its warning stay.

## Regression design and clean control

`test_full_quality_refresh_with_mmap` of `unit.server.window.refresh_source_test` selects the encodings of a window with mmap by the real
`update_encoding_selection()`, calls the real method, and expects the whole window. Without the case nothing is sent. `send_delayed_regions()` is replaced, so the encoder and the area are
not reached; the live scenario does that.

## Durable live or package boundary

[`program-mmap`](../../docs/runbooks/live-tests.md#a-client-which-stops-for-a-while) of `live-wayland-programs`: the last stop takes 12 seconds, and
`server_gave_up_an_update` requires that the server gave an update up.

## Invariants not to simplify

- Do not fill `auto_refresh_encodings` for mmap: other methods read the empty list too.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md): `case-check` and `stack-check`, the focused modules of the
manifest in the modes `tests-only` and `patched`, the three full legs, and the complete live suite.
