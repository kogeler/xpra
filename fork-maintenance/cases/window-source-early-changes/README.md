# Do not reconfigure a window source before it is ready

Code: the `Fork-Case: window-source-early-changes` commit on `develop`
(`make -C fork-maintenance case-show CASE=window-source-early-changes`).

Second review passed: 2027-01-01, on the upstream base `fca5591657`.

## Boundary

The constructor of `WindowSource` first connects to `notify::content-types`, and only much later sets `_current_speed`. On X11 the type of the content is guessed in another
thread, so the signal can arrive in between. Its handler calls `reconfigure()`, which needs the whole object.

## What breaks without the case

The server writes a traceback when a window appears: `AttributeError: 'WindowVideoSource' object has no attribute '_current_speed'`. The window itself is shown. The standalone
checks refuse a server which logs a traceback.

It was found by the CI of this fork: in `quic-opengl` on a hosted runner, with Debian 13, `gtk3-widget-factory` was started in a running X11 session, and its window had this
traceback. It happened once in about 400 such starts on hosted runners. Transport and OpenGL have no part in it.

Who meets it: any seamless X11 server with its default options and a client, when a program whose content type the rules know opens a window. On a fast computer the type is found before
the source is created. Nothing but the log shows it, the window also has the right type.

## Embedded-source context

The cause is the same in the current upstream `master`. `49b665dca6` connects before it reads the value, so that no change is lost between the two. That is right, and stays.

The precedent is `139b43eb964`: the same condition in `update_speed()` and `update_quality()`, for errors in the log when a source is closed meanwhile. The case can go when upstream no
longer uses an unfinished source.

Other solutions were rejected:

- the condition in `content_type_changed()` only: other handlers call `reconfigure()` too, and are connected as early;
- the signal from the main thread: it changes the thread for every listener of the property, for one which is made to be called from any;
- defaults for the missing fields: the next one fails, several are set after the connection.

## Surrounding code and ownership map

| Who | What |
| --- | --- |
| `BaseWindowModel.guess_content_type()` | runs in the background worker, and changes the property |
| `WindowSource.content_type_changed()` | keeps the new types and calls `reconfigure()` |
| `WindowSource.reconfigure()` | quality, speed, encoding options and the refresh |
| `WindowsConnection.make_window_source()` | creates the source, and calls `init_encoders()` after it |

## Mechanism and lifecycle

A source is cancelled from `init_vars()` until the last line of `WindowSource.__init__()`, and again after its cleanup. `update_quality()` and `update_speed()` already do nothing then,
but
`update_encoding_options()` and `update_refresh_attributes()` went on. Now `reconfigure()` returns at once, also after the cleanup. Nothing is lost: the handler has stored the types, and `init_encoders()` calculates everything.

## Case-commit and integration ownership

One condition, and a test in the module of the class. No dependency.

## Commit scope and non-goals

- The signal stays connected where it is.
- Handlers which do not use `reconfigure()` are not changed, no failure of them is known.

## Regression design and clean control

`test_content_types_found_while_the_source_is_created` of `unit.server.window.compress_test` creates a real `WindowSource`, whose window finds its type while the constructor
reads another property. The window and the other thread are replaced by this call. Without the case the constructor ends with the same `AttributeError`, which a real server
only logs, because there the exception stays in the other thread.

## Durable live or package boundary

The order of the threads is not forced by any profile: this needs delays inside the server. With such delays in a diagnostic build the scenario `quic-opengl` failed without the case and passed with it. The standalone scenarios with an X11 server start `gtk3-widget-factory` and refuse a traceback in the log of the server.

## Invariants not to simplify

- Do not connect the signal later: a type which is found before would be lost.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md): `case-check` and `stack-check`, the focused modules of the
manifest in the modes `tests-only` and `patched`, the three full legs, and the complete live suite.
