# Repaint the window after every update

Code: the `Fork-Case: client-lost-repaint` commit on `develop`
(`make -C fork-maintenance case-show CASE=client-lost-repaint`).

## Boundary

The GTK client decodes an update of a window in its decode thread and paints it in the UI thread. When
two updates arrive together, the second one is already being decoded while the first one is painted. The
window is then repainted twice for the first update and never for the second one: it is in the buffer
of the client, but not on the screen.

This needs a client without OpenGL on X11 or macOS, at the original scale. With OpenGL, with scaling and
on Wayland the client always repaints the whole window, and the clients for Windows and HTML5 have
their own code. Every transport and every kind of server is affected.

## What breaks without the case

The window keeps showing an old picture until the application draws again. A page which has finished
loading or a video which was stopped may never do that. The server cannot repair it, because the client has
confirmed the update.

It was caught by the checks of our standalone executables before a release: in `quic-slow-link` an application
stops repainting its window and leaves one colour. On one of four systems the client still showed the noise
after 25 seconds. On a slow link the last, small update waits behind a large one and arrives right
after it, so both are there at once. 4 of 11 further runs, in which nothing forced this order, kept the old
picture for good; the client had confirmed the colour each time.

The scenario `updates-together` makes them arrive together. 22 of 24 pairs were lost without the case and none
of 24 with it.

## Embedded-source context

`778c2f64ea` moved the reset of `pending_refresh` to the start of `after_draw_refresh()`, so that nothing old
stays in the list. It still takes the regions of updates which have not been painted. No report of
this failure was found upstream, and `master` has the same code.

Precedent: the client for the terminal repaints what its backing has recorded while painting, and the one for
Windows repaints the whole window after each update. Neither uses the list.

Rejected:

- To repaint the whole window every time, as with OpenGL: it costs more for each small update.
- To add the region when it is painted: an update of type `void` ends in the decode thread, before
  the parts which were sent with it are painted, and would not find them.
- A lock: the list would still hold regions of an update which is not painted yet.

Retire the case when upstream no longer shares one list between updates.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Receives an update | `WindowDraw._do_draw()` in `xpra/client/subsystem/window/draw.py`, in the decode thread |
| Collects the regions | `ClientWindowBase.draw_region()` in `xpra/client/gui/window_base.py`, in the same thread |
| Decodes and paints | the backing; `with_gfx_context()` moves the painting to the UI thread and then calls the callbacks |
| Asks for the repaint | `after_draw_refresh()`, one of these callbacks |
| Repaints | GTK, from the buffer, at its next frame |

## Mechanism and lifecycle

A screen update may consist of several packets; all but the last one have a `flush` above zero. Their
regions are collected in `pending_refresh`, and the last packet brings the callback which repaints them.

Before: that callback took whatever was in the list when it ran.

1. Update A: its region goes into the list, it is decoded, its painting is queued.
2. Update B: its region goes into the list, it is being decoded.
3. The UI thread paints A. The callback takes the regions of A and B and asks for the repaint.
4. GTK repaints, B is not in the buffer yet.
5. The UI thread paints B. The callback finds an empty list.

Now `draw_region()` takes the list when it creates the callback, and gives it to the callback. Only the
decode thread uses the list, and each callback repaints what was painted before it. Paintings and
repaints are queued in order in the same thread, so the repaint always comes after its update.

When an update cannot be decoded, the parts before it are not repainted by the next one any more. The
server refreshes the whole window after such an error.

## Case-commit and integration ownership

One hunk in `draw_region()` and the new argument of `after_draw_refresh()`. The client for the terminal
overrides that method, so it has the argument as well; it no longer clears the list, which is empty at that
point. No dependency, and no other case changes these files.

[`quic-unsent-updates`](../quic-unsent-updates/README.md) sends the newest picture as soon as the link is free,
right behind the previous one. Its scenario is where the failure appeared, but its code is not the cause.

## Commit scope and non-goals

What is painted, the order of painting, the acknowledgements and the number of repaints stay as they are.

## Regression design and clean control

`test_repaint_updates_received_together` in `backing_validation_test` gives two updates to a real window
class with a real Cairo backing and runs the queue of the UI thread afterwards. Each area must be repainted after
it was painted. On the clean source the second one is repainted before. The queue, the pixels and
GTK's repaint are replaced, so the test does not show what is on the screen.

`terminal_window_test` covers the changed override.

## Durable live or package boundary

`updates-together` of the standalone checks: the client is stopped for a second, meanwhile the application paints
noise and then one colour. When the client continues, a screenshot must show the colour within 3
seconds, twelve times. The connection is TCP, and the pictures have no losses: otherwise the automatic
refresh would follow as a third update and hide the failure.

It begins only when the client shows the first picture of the application. Until the client has reported its window, the
server hides it, and X11 forgets what is painted meanwhile. On a slow computer the client was once stopped before
that report, and the round failed although no update was lost. The application now repaints on `Expose`, as every other
one does.

`quic-slow-link` meets the same order now and then. No live profile creates it; the complete suite only shows that
nothing else changed.

## Invariants not to simplify

- The regions belong to the update which brings the callback.
- `pending_refresh` is used by the decode thread only.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): both modules in `tests-only` and `patched` mode, the full
legs, the scenarios `updates-together` and `quic-slow-link` on both distributions, and the complete live
suite.
