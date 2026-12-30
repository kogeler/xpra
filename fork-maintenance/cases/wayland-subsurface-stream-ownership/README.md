# Compose Wayland subsurfaces into their toplevel

Code: the `Fork-Case: wayland-subsurface-stream-ownership` commit on `develop`
(`make -C fork-maintenance case-show CASE=wayland-subsurface-stream-ownership`).

## Boundary

A Wayland client can build one window from several surfaces: an
`xdg_toplevel` or `xdg_popup`, and `wl_subsurface` children which wlroots paints over it, in
their stacking order, blending translucent pixels. Upstream gives every child its own
`SubsurfaceWindowSource`, which encodes the child's pixels and sends them as draw packets for the
window. The client paints a draw packet over the backing with `SOURCE`
(`xpra/cairo/backing_base.py`, `cairo_paint_from_source`), and only
`subsurface_image()`, for new pixels of a child, creates its source for the clients which are
connected at that time. Therefore:

- a client which attaches later, or again, does not get a child until the
  application draws it again, which it never does for a part which does not change;
- a translucent child replaces the pixels of the window instead of being blended
  over them;
- a child moved by the commit of its window, without a new buffer, is not
  repainted at either position: `update_geometry()` only changes the numbers;
- a child which is hidden or destroyed leaves its pixels on the client.

The expected result is what wlroots renders. Any client is affected, whatever
its encodings; windows without subsurfaces are not.

## What breaks without the case

An application which draws part of its window in a subsurface, as video
players, browsers and GTK4 applications do, shows that part wrong or not at
all on the client: parts which do not change are missing after a reconnect,
translucent parts hide the window under them instead of blending, overlapping parts erase each other, and moved or removed parts leave
stale pixels.

`live-wayland-subsurface` fails at its first phase without the case:
`initial_alpha_composite_exact` never holds, because the fixture has drawn its child before the client
attaches, and the client shows the window without it. The profile has a separate check for each of the other
defects, which follow from the code of upstream:
`changed_alpha_composite_exact` and `restored_alpha_composite_exact` (replaced
instead of blended pixels), `moved_alpha_composite_exact` (pixels left at the old
position), `sibling_destroy_restores_parent_and_upper` and
`upper_detach_restores_primary` (stale pixels).

## Embedded-source context and design

The maintainer rejected the previous version of this case, which composed the
tree on the client through a new protocol of atomic transactions:
"a definite NAK from me due to performance issues, lack of flexibility, and
code complexity - this is definitely the wrong approach"
([#5037](https://github.com/Xpra-org/xpra/issues/5037), item 3). Since then
upstream has improved its own streams: their position (`7558843a6f`), nested children, children of popups and
children drawn before their window is committed (`f1479b0c13`), the children above a repainted area are
sent again (`ecdad1f347`), one video decoder for each window (`1a3cd5c97b`). None of these changes the
blending on the client, or repaints a place which a child has left.

This case composes on the server instead, inside the Wayland backend which
owns the surface tree: the toplevel's model hands out pixels which already
contain its subsurfaces. The protocol, the generic window sources and the
clients are unchanged, and a window without subsurfaces takes exactly the
upstream path. Compositing uses pixman, which wlroots already depends on and
which also does the blending in the Cairo client.

Known divergence from the upstream model: no `SubsurfaceWindowSource` is
created any more, so a child is encoded as part of its window's pixels rather
than as a stream of its own. A video plane in a subsurface is therefore no
longer encoded separately. Upstream's streams cannot blend the layers without composition on one of the two
sides. The divergence can be removed if upstream gains a way to paint child layers with
blending, or by composing only where the streams give a wrong picture (translucent, moved, hidden or
removed children).

## Ownership map

| Owner | Responsibility in this case |
| --- | --- |
| `subsurface.pyx` (unchanged) | Tracks the children at every level and captures a damaged child buffer, once the position of the child is known (`subsurface-image`). Lists the mapped children bottom to top, with their position in the window: with every `commit` of a toplevel, and as `update-subsurfaces` for popups and nested children. |
| `WaylandWindowServer.update_subsurfaces()` | Keeps that list in `subsurface_info`, in stacking order, and forgets the children which are not in it any more. |
| `WaylandWindowServer.stack_subsurfaces()` | Gives the window model its layers and repaints every area where a layer appeared, moved, changed order, got new pixels or disappeared. |
| `WaylandWindowServer.subsurface_image()` | Stores the child's pixels in its `SubsurfaceWindow` facade, marks its frame pending and restacks the window. |
| `WaylandWindowServer.destroy()` | Drops a destroyed child or role from the layers, which repaints its former area. |
| `Window.get_image()` (`models/window.py`) | Composites the layers over the requested area of the window. |
| `Window.acknowledge_changes()` | Answers the frame callbacks of the children whose damage it is sending. |
| `composite_images()` (`wayland_surface.pyx`) | Paints the layers with pixman: the window with `SRC`, each child with `OVER`, scaled to its logical size and transformed by its buffer transform. |

## Mechanism

1. Upstream lists the children of a window, then captures those which have new pixels.
   `update_subsurfaces()` rebuilds the part of `subsurface_info` which belongs to this window. A child
   without pixels has no facade yet and is no layer.
2. `subsurface_image()` keeps the image in the facade, whose `surface` property is the native child, and
   calls `stack_subsurfaces()`, which builds `(wid, facade, x, y, width, height)` layers and compares them position
   by position with the previous ones: wherever they differ, both the old and the new rectangle are repainted
   through `refresh_window_area()`, clipped to the window, since a child can extend into the
   margins. The layer with new pixels is repainted even if it is the same. This covers a new child, a move without
   a new buffer, a change of stacking and a removed or hidden child.
3. The window source asks the model for pixels (`process_damage_region()`, on
   the main thread). `Window.get_image()` passes the image of the window and every
   child image to `composite_images()`, offset by the requested area. A
   pixman transform maps the logical surface to the captured source box with
   the buffer scale and `wl_output_transform`, using the orientation wlroots
   renders with. The result is a new image of the requested size in the
   window's pixel format, freed by the window source like any other. An application may only show
   subsurfaces and have no pixels of its own in the window: then the layers are painted over transparent ones.
4. A child's frame callback is marked pending when its pixels arrive. Sending
   the window's damage calls `Window.acknowledge_changes()` before the pixels
   are extracted (`send_delayed_regions()`), which also answers the children
   with a pending frame. Upstream's one second timeout still answers a frame
   nobody sends. Empty child commits keep their paced answer.

Everything runs on the GLib main thread, like the rest of the Wayland
backend; there is no new lock, timer, thread, capability or option.
Compositing costs one pixman call per layer, limited to the requested area.
If a pixel format is not one of the four 32-bit formats given to pixman, the
toplevel's own pixels are returned, as upstream would.

## Case-commit and integration ownership

The commit changes the Wayland window model and subsystem, adds the pixman
image declarations to `pixman.pxd`, `composite_images()` and the
`buffer_transform` property to `wayland_surface.pyx`, and links that module
with `pixman-1` in `setup.py`. It has no manifest dependency.

What upstream does with a `SubsurfaceWindowSource` (tuning, video, suspending) has nothing to work on any more, since
none is created. A minimized window stops with its subsurfaces, because they are its pixels.
`wayland-pointer-surface-target` sends pointer events to the child under the
pointer; together with this case it makes the fixture's click reach the upper
child. Neither depends on the other.

## Non-goals

- Children below their parent (`place_below`) are painted above it. No
  application was found which does this under Xpra: GTK4 only moves a video
  below its window when it draws with the GPU, and the server starts its
  children with `GSK_RENDERER=cairo`; with the GPU renderers forced, GTK4
  declined in every configuration that was tried and the picture was right.
- Separate encoding of a child, for example a video plane (see the known
  divergence above).

## Regression design

`unit.wayland.window_test` drives a real `WaylandWindowServer`, real
`Window` and `SubsurfaceWindow` models and the compiled `composite_images()`;
the native surfaces and the client connection are mocks.

- `test_subsurfaces_are_painted_over_their_parent_in_order`: a translucent
  child and an opaque one above it. The clean source returns the parent's
  pixels only.
- `test_buffer_scale_and_transform`: a buffer with a scale of 2 and a 180
  degree transform.
- `test_repaint_where_a_subsurface_was_and_is`: the repainted rectangles of a
  new, an updated, a moved, a hidden and a destroyed child. The clean source repaints nothing.
- `test_repaint_only_inside_the_window`: a child which extends past the window.
- `test_window_which_only_shows_subsurfaces`: a window without pixels of its own.
- `test_sending_the_parent_answers_the_subsurface_frame`.

Upstream tests in two modules state where the pixels of a child go, which this
case changes. They are green on the clean source and fail with the case; every
other test of these modules passes unchanged.

| Test | Upstream expectation | With the case | Production change |
| --- | --- | --- | --- |
| `test_mapped_empty_damage_acknowledges_after_subsurface_updates` | The child's window source gets the new geometry (`update_geometry`). | The window gets the layer with that geometry (`set_subsurfaces`). `subsurface_info`, the size of the facade, the order and the absence of a refresh are checked as before. | `update_subsurfaces()` calls `stack_subsurfaces()` instead of updating child sources. |
| `CompositorTest.track_subsurfaces()`, the helper of `test_subsurface_drawn_once`, `test_nested_subsurfaces`, `test_nested_subsurface_without_contents`, `test_popup_subsurface` and `test_subsurface_position_is_relative_to_the_window` | What is shown is what has a child source (`make_subsurface_source`, `update_geometry`, `cleanup_subsurface_source`). | What is shown is what the window paints (`set_subsurfaces`). The tests and the positions which they expect are not changed. | There are no child sources any more. |
| `test_subsurface_damage_is_marked_before_it_can_be_sent` | The frame is marked pending before `make_subsurface_source().damage()`. | It is marked before `refresh_window_area()` of the parent, for the child's area. | `subsurface_image()` repaints the window instead of damaging a child source. |

## Durable live boundary

`live-wayland-subsurface` runs the C fixture
`fork-maintenance/infra/live/subsurface_fixture.c` on the native Wayland
server with the GTK X11 client. Its two parent windows have client-side
margins, so a position error of that size shows in every phase. For every phase (alpha, change, restore, move
without a new buffer, stacking, updates under the upper child, two frame
generations, continuous callback-driven frames, destruction, role detach and
reparent) the runner captures both client windows until they are exactly the
composite it computes itself from the fixture's pixel patterns, then waits for
both windows to have no packet left to encode or acknowledge. While the
continuous producer runs, both of its lower states must reach the client
before the producer is stopped. A click on the upper child must reach it, and
both parents must stay alive until the fixture exits cleanly.

## Invariants not to simplify

- A window without subsurfaces never goes through `composite_images()`.
- Layers are compared by position, so a change of order repaints the areas
  concerned even if every child keeps its geometry.
- Both the old and the new rectangle of a changed layer are repainted.
- A child's frame is answered when its parent's damage is sent, not when its
  pixels are captured.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused
`unit.wayland.window_test` and the `wayland` gate in `patched` and
`tests-only` modes, the full legs, and the `live-wayland-subsurface` gate
within the complete live suite.
