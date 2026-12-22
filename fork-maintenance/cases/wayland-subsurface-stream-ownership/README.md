# Compose Wayland subsurfaces into their toplevel

Code: the `Fork-Case: wayland-subsurface-stream-ownership` commit on `develop`
(`make -C fork-maintenance case-show CASE=wayland-subsurface-stream-ownership`).

## Boundary

A Wayland client can build one window from several surfaces: an
`xdg_toplevel` and `wl_subsurface` children which wlroots paints over it, in
their stacking order, blending translucent pixels. On the embedded source
(upstream `#387`, `0be3682f6f`) every child has its own `SubsurfaceWindowSource`
which encodes the child's pixels and sends them as draw packets for the parent
window. The client paints a draw packet over the backing with `CLEAR` then
`SOURCE` (`xpra/cairo/backing_base.py`, `cairo_paint_from_source`), in the
order the packets arrive. Therefore, with the native subsurface fixture of the
`live-wayland-subsurface` profile:

- a translucent child replaces the parent's pixels instead of being blended
  over them;
- where two children overlap, whichever packet arrives last wins, so an
  update to the lower child erases the upper one;
- a child moved by its parent's commit, without a new buffer, is not
  repainted at either position (`commit()` only updates the child source's
  geometry);
- a destroyed child, or one whose role is destroyed, leaves its pixels on the
  client;
- a surface which already has a buffer when it becomes a subsurface, for
  example one given a new parent, is not shown until it commits again;
- in a window with client-side margins, such as a shadow, a child is painted
  too far right and down by the size of the margins: wlroots gives its
  position in the parent's surface, and Xpra shows only the window part of it.

The expected result is what wlroots renders. Any client is affected, whatever
its encodings; windows without subsurfaces are not.

## What breaks without the case

An application which draws part of its window in a subsurface, as video
players, browsers and GTK4 applications do, shows that part wrong or not at
all on the client: translucent parts hide the window under them instead of
blending, overlapping parts erase each other, and moved or removed parts leave
stale pixels.

`live-wayland-subsurface` fails at its first phase without the case (observed:
`timed out waiting for subsurface initial client composites`, and the client
window shows the parent alone): the fixture's lower child is mapped by wlroots
after its parent's commit, so upstream drops its first image and the child is
missing from the client window until the parent commits again;
`initial_alpha_composite_exact` never holds. Each later phase reaches a
separate check of the same profile:
`changed_alpha_composite_exact` and `restored_alpha_composite_exact`
(replaced instead of blended pixels), `moved_alpha_composite_exact` (pixels
left at the old position), `overlapping_sibling_stack_exact` and
`lower_update_preserves_upper` (the lower child erasing the upper one),
`sibling_destroy_restores_parent_and_upper` and
`upper_detach_restores_primary` (stale pixels), `reparent_composite_exact`
(the reparented child not shown). These later phases were not reached without
the case; what they check follows from the upstream code path and the event
order which the live run records.

## Embedded-source context and design

The maintainer rejected the previous version of this case, which composed the
tree on the client through a new protocol of atomic transactions:
"a definite NAK from me due to performance issues, lack of flexibility, and
code complexity - this is definitely the wrong approach"
([#5037](https://github.com/Xpra-org/xpra/issues/5037), item 3). Since then
upstream gave each child its own frame callbacks (`42c163be03`), stopped
re-encoding an undamaged child (`32f423fe6c`) and paced the answer to empty
commits (`8e6590188a`, `d77c6729dc`). None of these changes the painting
order or blending on the client.

This case composes on the server instead, inside the Wayland backend which
owns the surface tree: the toplevel's model hands out pixels which already
contain its subsurfaces. The protocol, the generic window sources and the
clients are unchanged, and a window without subsurfaces takes exactly the
upstream path. Compositing uses pixman, which wlroots already depends on and
which also does the blending in the Cairo client.

Known divergence from the upstream model: no `SubsurfaceWindowSource` is
created any more, so a child is encoded as part of its parent's pixels rather
than as a stream of its own. A video plane in a subsurface is therefore no
longer encoded separately from its parent. Upstream's per-child streams cannot
blend or order the layers without composition on one of the two sides. The
divergence can be removed if upstream gains a way to paint child layers with
blending and order, or by composing only where the per-child streams give a
wrong picture (translucent, overlapping, moved or removed children).

## Ownership map

| Owner | Responsibility in this case |
| --- | --- |
| `Subsurface.commit()` (`subsurface.pyx`, unchanged) | Captures a damaged child buffer and emits `subsurface-image`. |
| `Surface.commit()` (`surface.pyx`) | Emits the toplevel `commit` with the mapped subsurfaces in wlroots order, from `wlr_surface_for_each_surface`, at their position in the window (`collect_surfaces()` subtracts the window geometry). |
| `Surface.get_subsurfaces()` (`surface.pyx`) | Returns that same list on demand. |
| `WaylandWindowServer.subsurface_image()` | Stores the child's pixels in its `SubsurfaceWindow` facade, marks its frame pending and repaints the child's area of the parent. |
| `WaylandWindowServer.update_subsurface_tree()` | Records each child's offset and size from such a list, then passes the paint order to `update_subsurfaces()`; called by `commit()` and `subsurface_image()`. |
| `WaylandWindowServer.update_subsurfaces()` | Gives the parent model its layers and repaints every area where a layer appeared, moved, changed order or disappeared. |
| `WaylandWindowServer.new_subsurface()` | Captures a surface which already has a buffer when it gets the subsurface role. |
| `WaylandWindowServer.destroy()` | Drops a destroyed child or role from its parent's layers, which repaints its former area. |
| `Window.get_image()` (`models/window.py`) | Composites the layers over the requested area of the toplevel. |
| `Window.acknowledge_changes()` | Answers the frame callbacks of the children whose damage it is sending. |
| `composite_images()` (`wayland_surface.pyx`) | Paints the layers with pixman: the toplevel with `SRC`, each child with `OVER`, scaled to its logical size and transformed by its buffer transform. |

## Mechanism

1. A child commit with damage captures the child buffer's source box
   (unchanged upstream behaviour). `subsurface_image()` keeps the image in the
   facade, whose `surface` property is the native child, and lists its
   parent's subsurfaces again: wlroots emits the parent's commit before it
   maps a synchronized child, so the parent's own list may not contain it
   yet. Upstream dropped such an image ("no parent info").
2. A toplevel commit, or step 1, lists the mapped children bottom to top.
   `update_subsurfaces()` builds `(wid, facade, x, y, width, height)` layers
   and compares them position by position with the previous ones: wherever
   they differ, both the old and the new rectangle are repainted through
   `refresh_window_area()`, clipped to the window: a child can extend into the
   margins. This covers a new child, a move without a new buffer, a change of
   stacking and a removed or unmapped child.
3. The window source asks the model for pixels (`process_damage_region()`, on
   the main thread). `Window.get_image()` passes the toplevel image and every
   child image to `composite_images()`, offset by the requested area. A
   pixman transform maps the logical surface to the captured source box with
   the buffer scale and `wl_output_transform`, using the orientation wlroots
   renders with. The result is a new image of the requested size in the
   toplevel's pixel format, freed by the window source like any other.
4. A child's frame callback is marked pending when its pixels arrive. Sending
   the parent's damage calls `Window.acknowledge_changes()` before the pixels
   are extracted (`send_delayed_regions()`), which also answers the children
   with a pending frame. Upstream's one second timeout still answers a frame
   nobody sends. Empty child commits keep their paced answer.
5. A role destroyed and recreated under another parent, as the fixture does,
   destroys the old `Subsurface` wrapper (upstream behaviour) and creates a new
   one. `new_subsurface()` captures its existing buffer, and the new parent's
   commit paints it.

Everything runs on the GLib main thread, like the rest of the Wayland
backend; there is no new lock, timer, thread, capability or option.
Compositing costs one pixman call per layer, limited to the requested area.
If a pixel format is not one of the four 32-bit formats given to pixman, the
toplevel's own pixels are returned, as upstream would.

## Case-commit and integration ownership

The commit changes the Wayland window model and subsystem, adds
`Surface.get_subsurfaces()`, the pixman
image declarations to `pixman.pxd`, `composite_images()` and the
`buffer_transform` property to `wayland_surface.pyx`, and links that module
with `pixman-1` in `setup.py`. It has no manifest dependency.

`wayland-window-unmap` changes the same subsystem to stop sending a window
which a client has minimized; its subsurfaces stop with it.
`wayland-pointer-surface-target` sends pointer events to the child under the
pointer; together with this case it makes the fixture's click reach the upper
child. Neither depends on the other.

## Non-goals

- Children below their parent (`place_below`) are painted above it. No
  application was found which does this under Xpra: GTK4 only moves a video
  below its window when it draws with the GPU, and the server starts its
  children with `GSK_RENDERER=cairo`; with the GPU renderers forced, GTK4
  declined in every configuration that was tried and the picture was right.
- Nested subsurfaces: upstream does not track a child's own children.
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
  new, a moved and a destroyed child. The clean source repaints nothing.
- `test_repaint_only_inside_the_window`: a child which extends past the window.
- `test_a_surface_which_already_has_a_buffer`: a surface given a new parent.
- `test_a_subsurface_mapped_after_its_parent_commit`: the order of the live
  fixture's first child.
- `test_sending_the_parent_answers_the_subsurface_frame`.

Two upstream tests of `WaylandWindowServerCommitTest` state where the pixels
of a child go, which this case changes. Both are green on the clean source and
fail with the case; every other test of the module passes unchanged.

| Test | Upstream expectation | With the case | Production change |
| --- | --- | --- | --- |
| `test_mapped_empty_damage_acknowledges_after_subsurface_updates` | The child's window source gets the new geometry (`update_geometry`). | The window gets the layer with that geometry (`set_subsurfaces`). `subsurface_info`, the size of the facade, the order and the absence of a refresh are checked as before. | `commit()` calls `update_subsurface_tree()` instead of updating child sources. |
| `test_subsurface_damage_is_marked_before_it_can_be_sent` | The frame is marked pending before `make_subsurface_source().damage()`. | It is marked before `refresh_window_area()` of the parent, for the child's area. | `subsurface_image()` repaints the parent instead of damaging a child source. |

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
