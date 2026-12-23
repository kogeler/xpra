# Notify destruction of Wayland software output buffers

Code: the `Fork-Case: wayland-software-buffer-lifetime` commit on `develop`
(`make -C fork-maintenance case-show CASE=wayland-software-buffer-lifetime`).

## Boundary

The Wayland server (`xpra seamless --backend=wayland`) renders its headless
output with GLES2 on a DRM render node or, without a usable node, with the
pixman software renderer of wlroots. On the software path, once the output has
been resized, stopping the server corrupts the heap: wlroots 0.19 before
0.19.3 writes into output buffers which it has already freed.

Necessary state: the pixman renderer, one change of the output size
(`Output.resize()` does nothing when a client asks for the current size), then
`WaylandCompositor.cleanup()`. Without a resize, with a GPU renderer, or with
wlroots 0.19.3 or later nothing is wrong. Windows, clients' buffers, the keymap
and the cursor do not matter: a program which calls only wlroots reproduces it.

## What breaks without the case

A Wayland server without a usable GPU crashes when it stops, if a client has
changed the size of its screen. The exit status is 139 or 134 instead of 0, or
of 143 after SIGTERM, which a service manager reports as a failed service.

It was caught by the live detach gate: the server ran as a service of
`systemd --user`, which has no access to the render node, and aborted at exit
with `corrupted double-linked list` and `Fatal Python error: Aborted`. Without
the case the twelve `ssh-group-*` scenarios of `live-xpra-transport-loss`
which stop the server normally, in containers without a render node, end with
a segmentation fault of the server.

Containers and virtual machines without a GPU, `XPRA_WAYLAND_GPU=no` and
services without the rights to the render node meet it, on a distribution with
the affected library. Ubuntu 26.04 is one: it ships 0.19.2. The Wayland backend
itself is not the default. The damage only shows when something uses the
overwritten memory later: a small program often exits cleanly, but the real
server crashed in every one of the scenarios above.

## Embedded-source context

The defect belongs to wlroots. Since 0.19 the `destroy` callback of every
buffer must call `wlr_buffer_finish()`, which emits the buffer's destroy
signal. `buffer_destroy()` in `render/allocator/shm.c` does not. wlroots fixed
it with that one line in `16cb509a`, backported to the 0.19 branch as
`4279ee50` and released in 0.19.3; all 0.20 releases have it.

`WaylandCompositor.add_socket()` lets `wlr_allocator_autocreate()` choose the
allocator, and for a renderer without a DRM fd that is the shm one. Nothing in
upstream Xpra avoids the path.

### Known divergence

The case violates
[M10](../../docs/runbooks/case-review.md#the-canon-constraints-from-the-maintainer),
no workarounds for defects which the owner of a library has already fixed. The
maintainer refused this very workaround in
[#5193](https://github.com/Xpra-org/xpra/issues/5193): "I have no appetite for
adding workarounds for bugs that have already been fixed, especially when they
are this costly!" That version copied the whole allocator; the present one
wraps it, which lowers the cost and does not answer the objection.

The scenario needs the part: without it the server crashes in the gates named
above. The divergence ends, and the case is dropped, when the server image has
wlroots 0.19.3 or later.

He has added a workaround for a library himself (`139ce16fe8`,
[#5044](https://github.com/Xpra-org/xpra/issues/5044)), for a leak in a running
session and only for the versions which have it. That is no approval of this
one. wlroots 0.19 cannot tell its version at run time, and the wrapper is
harmless on a fixed library, so it has no such condition.

## Surrounding code and ownership map

| Owner | Role |
| --- | --- |
| `WaylandCompositor.add_socket()` (`compositor.pyx`) | Creates the headless backend, the renderer and the allocator; wraps the allocator when the renderer is pixman |
| `WaylandCompositor.new_output()` | `wlr_output_init_render()`: the allocator only serves the output's swapchains |
| `Output.resize()` (`output.pyx`) | Commits a custom mode; wlroots creates a swapchain of the new size and frees the buffers of the old one |
| pixman renderer (`render/pixman/renderer.c`) | Keeps an entry for every buffer which it has rendered to, until the buffer's destroy signal |
| damage ring of the scene output (`types/wlr_damage_ring.c`) | Keeps an entry for every buffer which it has seen, until the same signal |
| `WaylandCompositor.cleanup()` | Destroys the scene, then the allocator, the renderer and the backend |

Clients' `wl_shm` buffers come from `types/wlr_shm.c`, which emits the signal;
they never pass through this allocator.

## Mechanism and lifecycle

Without the case:

1. The renderer and the damage ring add an entry for each output buffer and
   listen for its destruction.
2. A resize frees the old buffers without the signal. The entries stay, and
   their listeners are linked into freed memory, which the interpreter reuses.
3. `cleanup()` destroys the damage ring and the renderer. Both unlink their
   listeners, which writes pointers into objects of Python.
4. Releasing these objects crashes the process.

With the case, `add_socket()` wraps the allocator which wlroots has chosen.
`xpra_shm_allocator_create_buffer()` takes a buffer from it and returns an
`xpra_shm_buffer` which forwards the access to the pixels. When wlroots
destroys that one, `xpra_shm_buffer_destroy()` first calls
`wlr_buffer_finish()`, so every entry is removed while the memory is still
valid, and then drops the inner buffer. Nothing ever listens on the inner
buffer, so its missing signal does no harm.

The wrapper declares `WLR_BUFFER_CAP_DATA_PTR` alone: pixman needs nothing
else, `wlr_output_init_render()` asks for one common capability, and the
headless backend never asks for the shm file. The buffers do not refer to the
allocator, so the order in `cleanup()` stays as it is. Everything runs on the
main thread, inside calls of wlroots.

## Case-commit and integration ownership

The commit changes `compositor.pyx`, declares `wlr_renderer_is_pixman()` in
`wlroots.pxd`, and adds the test. It has no dependency, and no other case edits
`compositor.pyx`.

## Commit scope and non-goals

Unchanged: the choice of the renderer, the allocators of GPU renderers, the
formats and sizes of the output, the teardown order, and clients' buffers.

Rejected:

- an own shm allocator: it copies the allocator of wlroots for one line;
- skipping `wlr_renderer_destroy()`, or destroying the backend first: both still
  crash;
- leaking the compositor at exit: it leaves the socket and its lock behind;
- replacing the `impl` of the buffers of wlroots: its functions assert it;
- access to the GPU for the live fixtures: it hides the defect from the only
  scenarios which render in software.

## Regression design and clean control

`unit.wayland.software_allocator_test` runs the real compositor with the pixman
renderer in a fresh interpreter, resizes the real output twelve times through
`Output.resize()`, keeps Python objects allocated in between, calls `cleanup()`
and releases them. glibc's `libc_malloc_debug.so.0` with `MALLOC_CHECK_=3` and
`PYTHONMALLOC=malloc` make the damage fatal; without them the failure is not
reliable, so the test also fails when that library could not be loaded.

On the clean source the probe ends with a segmentation fault when the objects
are released. The test has its own file because no upstream module runs the real
`WaylandCompositor`.

Blind spot: neither the test nor the live gates read the pixels of the output.
Clients of Xpra get the surfaces of the applications; the output itself is only
seen by an application which captures it (`grim`, a desktop portal), and such a
capture is not a part of the suite.

## Durable live or package boundary

- `live-xpra-transport-loss`, the scenarios `ssh-group-*`: no render node in the
  container. `ssh-group-abort-control-*` aborts the server on purpose and says
  nothing about the case.
- `live-xpra-detach`, the scenarios `ssh-detach-persistent-*`: a service of
  `systemd --user` without access to the render node.

In both, a client attaches and resizes the output, and the server is stopped.
Its exit status and the audit of its output (`fatal-python-error`,
`native-memory-error`) are the checks. The other scenarios of these gates use
the GPU and do not reach this path.

## Invariants not to simplify

- `wlr_buffer_finish()` comes before the inner buffer is dropped: its listeners
  still use the memory.
- Wrap only for pixman: GPU renderers need the DMA-BUF buffers of their
  allocators.
- Never hand the inner buffer to wlroots: whatever listens on it is left with a
  dangling entry again.

## Required validation

Follow [the checks of one case](../../docs/runbooks/validation.md#checks-of-one-case):
the focused module in `patched` and `tests-only` modes, the native `wayland`
target, and the two live gates above with packages built from the change.
