# Serialize window encoder registry rebuilds with worker lookups

Code: the `Fork-Case: window-encoder-registry-rebuild` commit on `develop`
(`make -C fork-maintenance case-show CASE=window-encoder-registry-rebuild`).

## Boundary

A live connection may receive an encoding configuration after frames have
already entered its compression queue. `EncodingServer._process_config()`
reinitializes existing sources on the protocol parse thread; codec-discovery
completion uses the UI scheduler. Either can overlap a captured RGB frame on
the connection's encode worker. Rebuilding the
registry first publishes an empty `_encoders` dictionary; lookup in that gap
raises `BUG: no encoder found for 'rgb32'` and drops the frame. A subsequent
frame can render successfully, so visible output alone does not exclude this
failure. The same transition is used when slow codec discovery finishes.

This case serializes registry rebuilding and worker function lookup. It does
not hold that lock while encoding pixels, create a second compression worker,
or make unsupported encodings available. The demonstrated live trigger was
SSH detach churn on a native-Wayland server; the owning Python registry and
worker route are shared with other display and transport backends.

## Upstream status

The fix was proposed upstream as Xpra-org/xpra#5218 and closed without merge
on 2026-12-18: the maintainer does not want a lock in `do_init_encoders()`.
The fork keeps it permanently. Since that refresh the case commit is the
exact submitted variant: lock created once in `WindowSource.__init__()`, held
around the dynamic `do_init_encoders()` and both worker lookups, and the
regression lives in the existing `unit.server.window.compress_test` module.
The only difference from the submitted diff is the `threading` import lines
in `compress.py` and `compress_test.py`: the declared dependency
`window-source-timer-lifecycle` already imports `Lock` and `Event` there, so a
second import would be a redefinition.

The commit is a fork-only permanent case: it is not expected to disappear
through a later upstream merge, and every refresh replays and reviews it like
any other case.

Known accepted limitation: with threaded nvenc initialization disabled
(`XPRA_NVENC_THREADED_INIT=0` / `threaded-init=no`) an encoder destructor
running inside the rebuild may wait for the CUDA lock while holding
`_encoder_lock`, and the encode worker then waits with it. With the default
threaded initialization there is no such wait.

## Embedded-source context

The embedded source is `a07b426259a2447ce6eb2773d40dac7b9df72257` (refreshed
from `d2940c7ddc`). Upstream changes in between (`c07830f4cf` render-size
scaling, `5e537e3e1b` hardware encoder scaling, `ff8f2636c9` decoder loss)
do not touch the registry construction, `encode_ended()` or the two encode
lookups: `do_init_encoders()` still starts from empty dictionaries.
Antoine Martin's `984ebb8a03` ([issue #3382](https://github.com/Xpra-org/xpra/issues/3382))
introduced late encoder reinitialization after slower threaded setup. Its
actual diff reinitializes existing window sources and updates selection after
rebuilding encoders. Current `EncodingServer` still performs
that transition both after threaded discovery and on a client configuration.
The dictionary reset and unsynchronized worker lookup both predate the fork;
this is an additional upstream race exposed by the complete-stack live gate,
not another instance of the missing FakeClient interface.

The decision is to retain reinitialization and protect the shared registry at
its owner. The local maintainer-authored implementation and current callers
were read; the related public discussion could not be reread because anonymous
GitHub access was rate limited. No upstream approval is claimed. Retirement
requires upstream to make registry lookup safe throughout both base and
subclass rebuilding, including terminal clearing, without serializing actual
codec execution under the configuration lock.

## Surrounding code and ownership map

| Owner or caller | Responsibility |
| --- | --- |
| `server/subsystem/encoding.py` | Handles protocol-thread configuration and UI codec-discovery completion; asks each window connection to reinitialize its sources. |
| `server/source/window.py` | Creates and initializes window sources before admitting damage; `reinit_encoders()` revisits active ordinary and internal sources. |
| `server/window/compress.py:WindowSource` | Owns encoder registries, registry lock, packet construction and the worker's terminal `encode_ended()` barrier. |
| `server/window/video_compress.py:WindowVideoSource` | Extends the registry with video, auto, stream and scroll functions; preserves existing video-context cleanup before rebuilding. |
| `server/window/subsurface_source.py:SubsurfaceWindowSource` | Extends base initialization for the raw picture-only child policy, inheriting the same registry lock. |
| `server/source/client_connection.py` | Owns FIFO encode work and its terminal sentinel; this case does not change queue admission or resource cleanup ownership. |

The separate timer lifecycle and video-pipeline cases retain their terminal
admission, callback and native-resource guarantees. Registry serialization is
not a substitute for those boundaries.

## Mechanism and lifecycle

`WindowSource.__init__()` allocates one `_encoder_lock` before `init_vars()`
and before the source is published. Cleanup calls `init_vars()` again but not
the constructor, so the lock held or awaited by another thread is never
replaced.

`init_encoders()` holds that lock only across the dynamic
`self.do_init_encoders()` call. This includes the complete subclass extension,
not just the base RGB population. The configuration caller releases it before CSC parsing
and selection updates. Existing encoder priority and discovery remain intact.

The encode worker holds the same lock only while obtaining the callable in
`make_data_packet()` or the picture fallback in `WindowVideoSource.do_scroll()`.
It releases the lock before invoking the callable. A queued frame therefore
waits for a registry rebuild to finish instead of observing a partially empty
map. Slow native encoding cannot itself hold up another registry rebuild.
Terminal `encode_ended()` runs on the encode worker itself, after the last
queued frame, and replaces the map without the lock: no other lookup can run
concurrently on that worker, and a late `init_encoders()` after it only
rebuilds a registry nobody reads. Ordinary FIFO and cancellation checks still
own whether a terminal frame is allowed to run.

The registry lock is distinct from timer, image, codec and video lifecycle
locks. `WindowVideoSource.video_context_clean()` runs before the base registry
critical section; registry construction does not execute pixel encoders or
wait for the encode worker. Neither lookup site executes codec callbacks
while holding the lock. This avoids introducing a registry/video lock inversion
or a configuration wait on an encoder that is itself waiting for registry access.

Initialization exceptions still propagate and release the lock. This patch
does not promise rollback to a previous registry after a discovery exception,
retain removed encodings, replay rejected frames or alter codec failure policy.
It protects complete successful rebuilds, and leaves existing cancellation,
missing-encoder diagnostics and picture/video fallback behavior meaningful.

## Case-commit and integration ownership

The case changes the two real lookup sites, the base rebuild and the lock's
constructor initialization, and adds one regression to
`unit.server.window.compress_test`. The existing
`VideoPipelineLifecycleTest` synthetic resource factory provides the private
lock field because it deliberately bypasses the owning constructor. That
fixture adaptation belongs to its owning `video-pipeline-cleanup-race`
commit; this case does not edit the dependency's tests. It is an explicit
fixture contract, not an optional production lookup, and preserves independent
removal of each case's diff.

The dependency on `window-source-timer-lifecycle` binds the persistent source
lifecycle and its terminal barrier, including the shared `Lock` import.
The dependency on `video-pipeline-cleanup-race` supplies that initialized
fixture and its pipeline reinitialization regressions. The production
registry mechanism does not replace the dependency's native-resource fences.
WSSO remains separately owned: its raw sources inherit base initialization;
the complete-stack focused and native gates retain its composition coverage.
No application, driver or transport-specific exception is added.

## Commit scope and non-goals

Registry configuration and callable acquisition are the atomic behavior here.
Negotiation, CSC capability retirement, codec choice, queue order, wire data,
security filters and package ownership keep their current contracts. This does
not claim a general snapshot of every mutable encoding policy attribute.

Suppressing the missing-encoder error or retrying/polling would hide a dropped
frame. Keeping stale dictionary keys would preserve encodings that were meant
to be removed. A base-only dictionary swap would not cover subclass auto/stream
registration. Locking around the whole encode operation would couple
configuration to native pixel execution. The short owner lock handles the
demonstrated race without changing those policies or extension interfaces.

## Regression design and clean control

`CompressTest.test_encode_thread_waits_for_the_encoders` in
`unit.server.window.compress_test` pauses codec lookup inside
`init_encoders()` after `do_init_encoders()` has cleared the registry, then
submits `make_data_packet()` for `rgb32` from a second thread. The packet
must still be pending after 100ms (waiting for the registry, not failing with
`no encoder found`), and once the rebuild resumes it must complete and call
the encoder exactly once. On clean upstream the lookup runs into the empty
registry at once and raises `RuntimeError("BUG: no encoder found for
'rgb32' ...")` instead of waiting, so the pending-packet assertion fails.

The test sets `_encoder_lock` on its fixture because `make_source()` bypasses
the constructor; on clean upstream that attribute is simply unused. The
encoder is a mock: the test controls the interleaving, not the codec. It
covers the base `WindowSource` path only; the subclass scroll-fallback lookup
and the subclass registry extension are covered by code review and the
complete-stack live boundary. It does not prove that codec execution stays
outside the lock; that is established by reading both lookup sites.
The test does not exhaust every configuration change, codec backend, or native
window lifecycle.

Known control limitation: the `tests-only` focused control applies the
declared dependency `window-source-timer-lifecycle` too, whose `load_tests()`
in the same module runs its own clean-source control first under
`failfast`. On clean source that dependency regression therefore fails first
and this case's test is not reached, so the automated control does not show
this case's own failure. The refresh onto `a07b426259` checked it separately
(diagnostic, not acceptance): clean `a07b426259` plus only the submitted test
hunk, running `CompressTest.test_encode_thread_waits_for_the_encoders` alone
in the upstream-test image, fails with `RuntimeError: BUG: no encoder found
for 'rgb32'`. Existing compression, video cleanup and full-stack native
regressions cover adjacent paths; physical profiles remain mandatory.

## Durable live or package boundary

`live-xpra-detach` includes repeated SSH detach, concurrent pointer/window
churn and retained complete server logs. Its RGB encoder boundary rejects
`failed to create data packet` even when later frames render successfully.
This observed negative demonstrates why a successful screenshot cannot waive
the encoder assertion. No warning ignore or oracle relaxation is introduced.
All nine positive live profiles must ultimately pass on both endpoints with
the complete current stack and the exact newly validated Ubuntu server and
Debian client DEBs. Existing package imports and pixel checks complement that
runtime proof; no installed-source build hook is added.

## Invariants not to simplify

- Preserve one registry lock for the lifetime of the source (constructor only).
- Protect the entire dynamic rebuild, including subclass registrations.
- Release the lock before selection updates and pixel encoder invocation.
- Keep both ordinary packet and scroll-fallback lookups protected.
- Keep codec discovery, unavailable-mode diagnostics and terminal admission real.

## Required validation

Run the behavioral tests-only clean control, composed focused tests including
compression and video-pipeline lifecycle coverage, the native Wayland gate,
all three full upstream legs and the complete offline controls. Validate both
real DEB builds and finish the live fix-and-continue loop from the failed
detach gate, then obtain one complete nine-profile pass without a fix. Runtime
results and current package identities belong in the ignored session ledger.
