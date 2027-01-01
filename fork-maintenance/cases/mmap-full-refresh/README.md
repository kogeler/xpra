# Refresh a window which uses mmap

Code: the `Fork-Case: mmap-full-refresh` commit on `develop`
(`make -C fork-maintenance case-show CASE=mmap-full-refresh`).

## Boundary

`WindowSource.full_quality_refresh()` is the last resort of the server: for an update which could not be sent for 7.5 seconds, for an update which the client could not
paint, and for the control command `refresh`. With mmap it returned without doing anything.

## What breaks without the case

The window keeps an older picture after a client did not answer for longer than 7.5 seconds. It was caught in [`program-mmap`](../../docs/runbooks/live-tests.md#a-client-which-stops-for-a-while) of `live-wayland-programs`: after ten exact pictures, the one after a stop of 12 seconds
never arrived. The server logs `Warning: delayed region timeout ... will retry`, drops the delayed damage and retries nothing. mmap is the default of a local client.

## Embedded-source context

Unchanged in the current upstream `master`. With mmap `update_encoding_selection()` leaves `auto_refresh_encodings` empty on purpose: mmap is lossless, so there
is nothing to improve later. The check for an empty list in `full_quality_refresh()` is meant for the cleanup.

## Surrounding code and ownership map

| Who | What |
| --- | --- |
| `delayed_region_timeout()` | cancels what is pending and asks for the refresh |
| `client_decode_error()` | asks for it after a short delay |
| `full_quality_refresh()` | sends the whole window |

## Mechanism and lifecycle

`is_cancelled()` already covers the cleanup, so it is the only condition left. Without an encoding for auto-refresh the one of the window is used, which is `mmap`. All
other windows have at least one refresh encoding, and nothing changes for them. `can_refresh()` still sees the empty list, so there is no automatic refresh with mmap.

## Case-commit and integration ownership

One method and its test. `mmap-update-without-room` keeps an update alive until this timeout; `refused-draw-ack` lets the server know about an update which was not painted. Both use
this refresh, and none depends on it.

## Commit scope and non-goals

- The timeout and its warning stay.

## Regression design and clean control

`test_full_quality_refresh_with_mmap` of `unit.server.window.refresh_source_test` calls the real method with the encodings of a window with mmap, and expects the whole window.
Without the case nothing is sent.

## Durable live or package boundary

[`program-mmap`](../../docs/runbooks/live-tests.md#a-client-which-stops-for-a-while) of `live-wayland-programs`: the last stop takes 12 seconds.

## Invariants not to simplify

- Do not fill `auto_refresh_encodings` for mmap: it would switch on the automatic refresh.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md): `case-check` and `stack-check`, the focused modules of the
manifest in the modes `tests-only` and `patched`, the three full legs, and the complete live suite.
