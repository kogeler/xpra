# Ignore the changes of a window until its source is ready

Code: the `Fork-Case: window-source-early-changes` commit on `develop`
(`make -C fork-maintenance case-show CASE=window-source-early-changes`).

## Boundary

The constructor of `WindowSource` first connects to `notify::content-types`, and only much later sets `_current_speed`. On X11 the type of the content is guessed in another
thread, so the signal can arrive in between. Its handler calls `reconfigure()`, which needs the whole object.

## What breaks without the case

The server writes a traceback when a window appears: `AttributeError: 'WindowVideoSource' object has no attribute '_current_speed'`. The window itself is shown. The standalone
checks refuse a server which logs a traceback.

It was found by the CI of this fork: in `quic-opengl` on a hosted runner, with Debian 13, `gtk3-widget-factory` was started in a running X11 session, and its window had this
traceback. It happened once, no earlier record of it is known. Transport and OpenGL have no part in it.

## Embedded-source context

The cause is the same in the current upstream `master`. `49b665dca6` connects before it reads the value, so that no change is lost between the two. That is right, and stays.

## Surrounding code and ownership map

| Who | What |
| --- | --- |
| `BaseWindowModel.guess_content_type()` | runs in the background worker, and changes the property |
| `WindowSource.content_type_changed()` | keeps the new types and calls `reconfigure()` |
| `WindowSource.reconfigure()` | quality, speed, encoding options and the refresh |
| `WindowsConnection.make_window_source()` | creates the source, and calls `init_encoders()` after it |

## Mechanism and lifecycle

A source is cancelled from `init_vars()` until the last line of the constructor, and again after its cleanup. `update_quality()` and `update_speed()` already do nothing then,
only `update_encoding_options()` went on. Now `reconfigure()` returns at once. Nothing is lost: the handler has stored the types, and `init_encoders()` calculates everything.

## Case-commit and integration ownership

One condition, and a test in the module of the class. No dependency.

## Commit scope and non-goals

- The signal stays connected where it is.
- Handlers which do not use `reconfigure()` are not changed, no failure of them is known.

## Regression design and clean control

`test_content_types_found_while_the_source_is_created` of `unit.server.window.compress_test` creates a real `WindowSource`, whose window finds its type while the constructor
reads another property. Without the case the constructor ends with the same `AttributeError`.

## Durable live or package boundary

The order of the threads is not forced by any profile. The standalone scenarios with an X11 server start `gtk3-widget-factory` and refuse a traceback in the log of the server.

## Invariants not to simplify

- Do not connect the signal later: a type which is found before would be lost.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md): `case-check` and `stack-check`, the focused modules of the
manifest in the modes `tests-only` and `patched`, the three full legs, and the complete live suite.
