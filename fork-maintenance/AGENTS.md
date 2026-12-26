# Fork Maintenance Agent Guide

This directory is the tracked control plane for maintaining the user's Xpra
fork. The repository root is the Xpra source tree; there is no nested clone.
The root `AGENTS.md` remains authoritative and this file adds rules for the
case commits, their documentation, and the runners. Every case is exactly one
commit on `develop` as specified in
[`docs/runbooks/case-commits.md`](docs/runbooks/case-commits.md).

## Exclusive process authority

Only the fork-owned root `AGENTS.md` and maintained files under
`fork-maintenance/` define our processes, subject to explicit operator
instructions. Content inherited from `master` has no authority over agent
workflow, validation stages, build/test frequency, reruns, acceptance,
cleanup, or publication. This also applies to upstream agent guides and
workflow files copied or relocated elsewhere in the repository.

Do not import upstream process requirements into the fork by following,
copying, or reinterpreting upstream documentation or commit messages. Never
edit upstream-owned files to configure fork-maintenance flow. Keep every such
process change in the root fork guide or this directory. Upstream material may
be read as technical source/build/test context, never as process policy.

## Required reading

Start every task from the session registry
`../.artifacts/fork-maintenance/knowledge/INDEX.md` and end it with the
[session close](docs/runbooks/session-close.md) before the final handoff and
before any control commit that records it.

Before changing this directory, read `CONTRACT.md` and the relevant document
under `docs/runbooks/`. Before changing or reviewing a case, read
[`docs/runbooks/case-review.md`](docs/runbooks/case-review.md),
[`docs/runbooks/case-commits.md`](docs/runbooks/case-commits.md), the case's
complete `case.toml` and `README.md`, and its commit
(`make -C fork-maintenance case-show CASE=<slug>`). Before changing a runner,
read its entry point, container recipe, tests, and the disabled canonical
workflow it mirrors at `../.github/upstream-workflows/test.yml`.
That inherited workflow is a technical reference for commands and dependencies;
the fork-owned contract and runbooks alone decide when and how our checks run.
Read and apply [the case README standard](docs/runbooks/case-documentation.md)
whenever creating, changing or reassessing a case. Its semantic completeness
check is part of the same pass as the case commit, before handoff; do not
leave a summary-only README for the operator to request expanding.

What a case may contain, how it is developed and how it is reviewed is defined
once, in [`docs/runbooks/case-review.md`](docs/runbooks/case-review.md). It
binds every change of a case, also a small one made during testing.

## Layout

- `cases/`: one documentation directory (schema-2 `case.toml`, `README.md`,
  optional local `tests/`) per case commit, plus the permanent test-only
  quarantine scaffold, whose commit exists only while justified upstream
  failures remain;
- `stacks/develop.toml`: the stack-level test list; the case series is the
  order of the case commits on `develop`;
- `infra/upstream-tests/`: embedded-source container test runner, including its
  current image-bound `neutral/` regressions independent of case lifetime;
- `infra/live/`: direct-transport and physical-GPU runner;
- `infra/deb-packages/`: branch-agnostic Ubuntu/Debian package runner;
- `infra/standalone/`: Xpra as one executable file for Ubuntu and Debian, and
  its checks on clean systems; rules in
  [`docs/runbooks/standalone.md`](docs/runbooks/standalone.md);
- `bin/xpra`: starts the local build of that executable;
- `tools/background_job.py`: common owned process supervisor;
- `tools/container_payload.py`: common validated Podman tar transport;
- `tools/podman_policy.py`: common bounded user-namespace policy;
- `tools/contrib.py`: branch, sync, case-commit, and manifest safety gates;
- `artifacts.toml` and `tools/artifacts.py`: permanent artifact storage classes,
  digest-confirmed mid-session housekeeping and session close;
- `tools/knowledge.py`: distilled session records and their generated registry;
- `docs/runbooks/`: operator workflows;
- `CONTRACT.md`: machine and process invariants.

The only active GitHub workflows are `../.github/workflows/develop.yml`,
`../.github/workflows/master-sync.yml`, and
`../.github/workflows/deb-packages.yml`. Canonical upstream workflows are
byte-identical disabled renames below `../.github/upstream-workflows/`; they are
not editable fork templates or historical runner snapshots.

Historical results, retired case commits, publication drafts, and copied
runner snapshots are not part of this layout. Do not recreate the removed
`evidence/`, `investigations/`, or `communications/` history as tracked
content, and never store a case as a patch file.

## Current-state gates

Ordinary case investigation, case work, tests, CI, and live acceptance use
the unique merge base already embedded in current `develop`. They do not fetch,
query, or compare live master refs and do not require local `master` to be
current. `isolated-start-check` remains on `develop`, locates that embedded
base, refuses dirty product paths while allowing dirt in the control paths,
and changes no ref or file.

An operator-selected upstream adaptation cycle authorizes local
`develop-rebase` onto existing local `master` in the checkout, followed by
read-only `patch-start-check`, and the case-commit rewrites its adaptation
needs. Fetch, master updates, remote configuration, branch switches, control
commits and publication require separate explicit operator instructions. Local
gates do not validate remote URL spelling or live equality.
The single agent entry point for the canonical **Autonomous Upstream Refresh
and Full Queue Adaptation** procedure is:

```text
Execute autonomous-upstream-refresh against the current fork master.
```

This is an agent directive, not a Make target. Its complete queue-wide
procedure is
[`docs/runbooks/upstream-refresh.md`](docs/runbooks/upstream-refresh.md).
Every active case receives equally deep manual correctness and necessity
review after the rebase has replayed its commit. Review one case, immediately
implement its justified changes (including necessary cross-case repairs) in the
case commits, then re-review and checkpoint before the next case. A defect
seen only in the code is not such a change
([rule](../AGENTS.md#a-defect-visible-only-in-the-code-is-not-fixed)). Persist
findings and concrete resume actions during work; do not accumulate a
whole-queue read-only review
before implementing. The older optional `PRIMARY_CASE=<slug>` spelling affects
only starting order, never review depth or scope. All initial
review-driven adaptations, removals and regression migrations must be complete
and re-reviewed before any runtime validation, including clean controls and
quarantine. The control plane, both package builds, and complete test/live
ladder remain in scope after that gate. The runbook derives its own
unique cycle identifier and self-corrects any in-scope procedural or harness
defect without restarting expensive evidence whose frozen semantic inputs are
unchanged.

The runbook requires a clean `develop` before its local rebase
(`develop-rebase` refuses any uncommitted change); after the rebase, case
rewrites carry uncommitted control work across with `--autostash`. It records the case map
(`case-list`) and the old tip first, and reviews and preserves other dirty work
without committing or discarding it. The operator performs prerequisite Git
operations or explicitly delegates them. The agent owns correct execution of
delegated Git work and of its own case-commit work; no other mutation is
implicit. Read-only inspection and the runners' private test Git internals
remain part of authorized local work. Case adaptations are stored in their
case commits; control-plane results remain uncommitted unless the operator
requests a control commit.

There is no other branch and no Git worktree. Every case operation, check, and
rewrite runs in the single `develop` checkout; never create a per-case, topic,
or temporary branch and never run `git worktree`.

`develop-check` validates the committed `develop` model and requires:

- a clean tree;
- one unique embedded source boundary against local `master` (cached
  `origin/master` only when local `master` is absent);
- only valid control commits (control paths, no trailer) and case commits
  (product paths, exactly one `Fork-Case: <slug>` trailer) above that
  boundary, with no merge commits and no pending `fixup!`/`squash!`/`amend!`
  commits;
- a one-to-one correspondence of case directories and case commits (except the
  inactive quarantine directory), with declared dependencies preceding their
  consumers;
- every `case-check`, `stack-check STACK=develop`, and `ci-layout-check`;
- an effective ignore boundary for `.artifacts/fork-maintenance/`.

`case-check CASE=<slug>` proves one case: its schema-2 manifest is valid,
exactly one commit carries its trailer and touches only product paths, its diff
applies to the upstream base on its own after its declared dependencies and is
neither already present nor ambiguous, and reverting it from `HEAD` is
conflict-free with no other case depending on it. `stack-check STACK=develop`
proves that every case commit resolves in order on the base and that base plus
all case diffs reproduces exactly the product tree of `HEAD`. These proofs are
in-memory merges; they never check out another tree or create a branch.

Cached or live master freshness is deliberately not part of these checks; the
operator owns the decision to start a separate upstream refresh.

## Developing cases

Run `isolated-start-check`, then work directly in the `develop` checkout, which
is the patched product. The order of the work is
[develop a case](docs/runbooks/case-review.md#develop-a-case) or
[review a case](docs/runbooks/case-review.md#review-a-case); the commands are
those of [everyday operations](docs/runbooks/case-commits.md#everyday-operations):

```bash
# change a case: edit its product files, then
git add -- <paths>
git -c commit.gpgsign=false commit \
  --fixup="$(make -s -C fork-maintenance case-commit CASE=<slug>)"
make -C fork-maintenance develop-squash
make -C fork-maintenance case-check CASE=<slug>
```

`git commit --fixup=amend:<sha>` also replaces the message. `develop-squash`
folds every pending `fixup!`/`amend!`/`squash!` commit into its target with a
non-interactive `git rebase --autosquash` from the upstream base; the commits
above the target are replayed, so their SHAs change. A conflict while squashing
means the edit overlaps another case: the cases are not independent, which is
resolved in the design, not by a merge. A new case starts with
`case-new CASE=<slug>` (schema-2 manifest template and README skeleton only);
complete its documentation as control work, then create its one commit with
the `Fork-Case: <slug>` trailer and run `case-check`. Retire a case with
`case-drop CASE=<slug>` and remove its directory and every reference to the
slug in the same change; never revert it. Split, merge, or reword cases with an
explicit non-interactive `git rebase -i` sequence (`GIT_SEQUENCE_EDITOR`
writing the prepared todo list) and update the case directories in the same
change.

Product paths must be clean before any rewrite or runner start; runners test
committed `HEAD`. Uncommitted control work survives `develop-squash` and
`case-drop` through `--autostash`; `develop-rebase` requires a clean tree. Resolve case SHAs only when needed (`case-list`, `case-show`,
`case-commit`); never store one in a tracked file. The scoped
`make -C fork-maintenance typecheck` gate also runs on the `develop` checkout
while its scope is not empty ([typecheck](docs/runbooks/typecheck.md)).

Before committing, inspect every `new file mode` entry of the case diff. Each
new downstream-authored source or test file must carry
`Copyright (C) <current-year> kogeler` in its native comment syntax; never
substitute an upstream maintainer's authorship. Retain required notices on
copied or derived content and add the `kogeler` line. Commit messages follow
[the case commit message format](docs/runbooks/case-commits.md#commit-message).

For integration diagnosis, the `develop` checkout itself is the complete
stack; for acceptance use the embedded-source runners with `STACK=develop`.
Never fold several cases into one case commit.

What may be done with a failing test, and whether a found defect is fixed at
all, is decided by the root guide's
[test ownership and defects](../AGENTS.md#test-ownership-and-defects) before
anything in this section applies. This guide does not restate that rule.

An upstream failure which that rule sends to `upstream-test-quarantine` is
added only after a clean-source reproduction in every affected matrix leg.
After each
explicitly selected upstream rebase, complete the whole-queue manual-review
exit gate, then run the three clean `quarantine*` gates before using that case
in runtime validation. Inspecting or replaying its commit is not quarantine
acceptance. Every gate runs the complete ordered module union:
its exact gate-specific assignment must be the ignored-failure set, while the
complement must pass without skips. A newly green assigned module makes that
leg assignment stale; remove the module and its test-file change from the
quarantine commit only after it has no remaining failing-leg assignment.
Resolve every stale or newly failing leg before the patched full matrix is
accepted.

The case README states whether a duty is currently active. While none is,
preserve `cases/upstream-test-quarantine/` with
its README and manifest as the inactive scaffold: no
`Fork-Case: upstream-test-quarantine` commit, empty `quarantine.modules`, empty
gate lists and an empty `tests.list`, so it is not selectable. Activation fills
the manifest lists and creates one quarantine commit changing exactly those
test files. Never delete this infrastructure or its supporting gates/runbook
because the module union is empty. Deactivate obsolete assignments through
[`docs/runbooks/test-quarantine.md`](docs/runbooks/test-quarantine.md)
(`case-drop`, then empty the lists again), not the production-case deletion
flow. While inactive, record reassessment as not applicable, skip its case-specific
commands and keep every production and final matrix gate. Do not restore
retired skips.

When upstream absorbs a case's diff byte for byte, `develop-rebase` drops its
commit by itself; any other fully upstream case is retired with `case-drop`,
and `case-check` refuses a case which is already present. Removing a case
from the stack still requires a current code review of all its invariants and
durable replacement regression ownership, and removal of its directory in the
same change. During a refresh, implement the retirement in the manual review
phase, then confirm it with equivalent clean-source and resulting-stack checks
after the whole-queue review gate; never lose the only useful test when
deleting its old case owner. The dropped commit stays reviewable through the
recorded case map and the reflog. Since run output is local-only, record the
conclusion in the session record and handoff; a later control commit may
summarize it, but no tracked evidence archive is created.

## Development and final acceptance

For an explicit upstream refresh, the mandatory whole-queue manual-review exit
gate in [upstream refresh](docs/runbooks/upstream-refresh.md) precedes this
testing loop. Applicability and green tests cannot establish correctness or
continued necessity. Analyze uncovered paths, implement the review decisions
(within [test ownership and defects](../AGENTS.md#test-ownership-and-defects)),
and re-review affected consumers within each case iteration, saving the
updated case commit and a checkpoint before moving on. The final composed
review closes these incremental records before runtime validation starts. Narrow
offline fork-control checks may run while review is still in progress.

Follow [the canonical validation flow](docs/runbooks/validation.md). Develop,
review and adapt cases with the nearest real regression after each atomic edit,
affected existing upstream and downstream modules, risk-directed native,
compiled and no-compat checks, and early relevant live acceptance. Do not put
the full upstream matrix before the live boundary under development.
The [required order and entry gate](docs/runbooks/validation.md#required-order-and-entry-gate)
are mandatory: finish the failure/`FROM` walk and known implementation work,
pass every active case's independence/removability checks and the stack check,
then one complete live pass plus suite-check, then missing final upstream legs.
Do not leave case/fixture ownership or structural checks until after that pass.
After a successful complete pass, rerun only for demonstrated changes to actual
exercised inputs or missing coverage. Do not rebuild or repeat acceptance merely
because history, selection serialization or cache identities changed; apply the
canonical equivalence proof and retain the original evidence.
Apply its single [runtime acceptance rule](docs/runbooks/validation.md#runtime-acceptance-represents-the-shipped-product)
for package/runtime fidelity and fail-closed diagnostic/transition oracles;
this guide does not define a second harness-design policy.

Keep full-suite, package and complete-profile obligations separate from that
iteration loop. Review and freeze source, tests, fixtures/oracles and build
inputs before filling the final acceptance ledger's missing/invalidated gates.
Valid named development results can satisfy final requirements on the same
inputs. A rebase requires complete acceptance on the new base, not a complete
rerun after every case adaptation. A final failure returns its owning boundary
to development before affected expensive gates restart; its resolution
follows [test ownership and defects](../AGENTS.md#test-ownership-and-defects).

Flow improvements stay in fork-owned files and use narrow infrastructure tests
first. Preserve pending case work and named evidence; finish collection/removal
before changing a shared runner or another bound input. Cache reuse follows
actual verified input keys, never renamed labels or an assumption that focused
tests avoid building Xpra.

## Runners and artifacts

Local acceptance runners and hosted develop test CI freeze the unique source
merge base already embedded in their `develop` checkout. Local jobs use local
`master`, falling back to cached `origin/master` only when it is absent. Hosted
CI explicitly uses cached `origin/master`. These refs are history anchors;
their freshness and equality with upstream are irrelevant to the run. Neither path
fetches, syncs, switches, merges, or rebases. Selectors and modes stay
`CASE=<slug>` or `STACK=develop` with `PATCH_MODE=clean`, `tests-only`, or
`patched`. At start each runner freezes the manifests plus, for every selected
case, the diff of its commit in committed `HEAD`
(`git diff --binary --full-index`) into its private payload, where it is
written as that case's generated `fix.patch`; the selection digest binds those
bytes, so a changed commit has new raw provenance, whose effect on retained
evidence follows the canonical equivalence rule. `tests-only` applies only the
`tests/` part of that diff to the clean base. Product paths must be clean at
start; control paths may be dirty. Runners apply the selection in an isolated context and never
package the develop working tree, `.git`, credentials, ignored files, or Git
configuration. See [runners](docs/runbooks/case-commits.md#runners).

The fixed multi-window hardware gate is `APPLICATION=hardware`,
`ENCODING=h264`, `H264_CLIENT_POLICY=adaptive-alpha`,
`ALPHA_SCENARIOS=default`, with application-exit lifecycle. Resolve the exact
title-bound `vkcube` and GTK Xpra window IDs separately. The primary's first
saved `window.info` is only an initial `BGRX`/`RGBX` snapshot; exact frame-state
logs prove its dynamic opaque state. Startup layout packets remain reviewed
input but cannot establish acceptance. With both title-bound windows stable,
the runner binds the active IDR group to its exact saved source geometry and an
exact input interval ending before the auxiliary exits. Only positive H.264
main regions plus exact one-pixel lossless RGB24/RGB32 codec edges are
production. Every observed crop signature must gain one complete required edge
set, but an unchanged edge need not be resent with every H.264 frame. H.264
must dominate that interval and prove stable VA-API encode/decode and hardware
presentation. Safe startup and post-exit resize packets remain validated but
do not dilute or satisfy the production gate. Every collected source screenshot
for the deterministic native-Wayland GTK auxiliary's exact window must expose
transparent and opaque pixels. The window must remain `BGRA`/`RGBA` and use
only positive WebP or alpha-bearing RGB32 packets with exact contained
geometry; H.264, RGB24, and non-alpha RGB32 fail acceptance. Its client
captures prove visible composition and input response rather than preservation
of source alpha.

The fixed `APPLICATION=opengl` multi-window gate reuses this complete H.264,
auxiliary, input, lifecycle, and cleanup contract. Its primary is instead the
native-Wayland `glmark2-wayland` synthetic OpenGL `jellyfish` benchmark with a
no-alpha EGL visual. Its fixed source viewport may be smaller than the tiled
client backing; exact logged placement binds the source crop used by the pixel
gate. The server application must expose a live OpenGL context, selected
render-node descriptor, AMD Mesa/Radeon mapping, non-software renderer metadata,
and changing nonuniform forwarded frames. The Vulkan and OpenGL primary gates
are independent positive proofs.

The exact complete-stack live suite has ten profiles: Zed RGB, adaptive-alpha
Zed H.264, RGB detach, RGB transport loss, keymap input, Vulkan hardware,
OpenGL hardware, X11 clipboard, Wayland subsurface composition and ordinary
Wayland programs. Every live
test MUST run the entire current `stacks/develop` on both endpoints.
Developing or running case-only, partial-stack or clean-endpoint live tests
is forbidden. For every case validation follow the live loop of
`docs/runbooks/live-tests.md`: fix each failing gate (under
[test ownership and defects](../AGENTS.md#test-ownership-and-defects)) and continue from it
(`live-all ... FROM=<gate>`) to the last gate, then one complete
`live-all STACK=develop RUN=<prefix>` pass, repeated the same way until a
complete pass succeeds without a fix; never rerun the whole set to test a fix.
`live-suite-check` must verify that complete current ten-profile pass.
An already accepted pass with proved equivalent exercised inputs satisfies
this requirement; metadata-only history repair does not demand another pass.
Topical fixtures and case `required_gates` metadata do not waive this policy.

The clipboard profile retains its private-command-armed, real-F8 reverse
takeover and compositor confirmation; the same XFixes monitor covers the two
forward takeovers, allowed reverse transfer, controlled client exit and event
drain. Only a bound shutdown-only zero-owner event may be classified separately;
late nonzero takeover fails. Subsurface composition retains its independent
client-pixel and continuous-producer oracle.

Their fixed Make wrappers require the
complete `stacks/develop` selection on both endpoints. `profiles.yml` alone
supplies the selectable client network/quality overlay and its default;
`live-cli.yml` alone supplies static server/client Xpra arguments. Do not
duplicate their concrete values in Python, Make, or unit-test assertions.
Clean-source and picture-fallback diagnostics cannot publish acceptance; every
public target is a positive Xpra behavior proof rather than an expected-failure
result.

DEB builds are a separate branch-agnostic source path. They use `HEAD` and
enumerate refs whose final component is `master`, require one uniquely latest
clean merge base, and never fetch, sync, or require a current branch name or
remote name. Downstream merge commits, product changes outside valid case
commits, and dirty product paths after that boundary are forbidden. The
selected master ref is recorded as frozen provenance only. The clean boundary
receives the frozen case commit diffs of `HEAD`, the complete stack, inside
the package container; `stacks/develop` is the stack slug, not a checked-out
branch requirement. Builds are unsigned, force xz Debian members, and validate
each xz stream with a 256 MiB decoder memory limit. Builder images are cached by their
complete input digest and verified labels; each package container executes the
immutable image ID, and each accepted package result binds it. The immutable queue cache
is `selections/<selection-sha>-<metadata-sha>/{lab,selection.json}`; a package
owner binds the exact selection-state path, semantic queue digest, and metadata
digest before its worker starts. It also publishes a retained prelaunch owner
before creating the local `RUN`. `deb-abort` publishes
`deb-packages/runs/<RUN>.abort.json` before its first destructive step and
deletes that transaction only after an exact retry completes; `deb-remove`
publishes an immutable removal transaction before changing runtime or final
evidence. Per-image-key locks are retained below
`deb-packages/locks/images/`; Podman build children inherit them through
immutable-ID handoff. Deterministic output-validation scratch is marker-bound
to the exact tar device/inode/size. Named local scratch may be recovered only
by validation, `deb-remove`, or `deb-abort`; hosted scratch remains in its
release-attempt staging for review.

The Debian package sequence uses `dh_missing --fail-missing`: every staged
result must be assigned to one binary package or match the exact reviewed
`packaging/debian/xpra/not-installed` set. Validation is package-set based, not
a source-manifest text check. The builder inventories every actual DEB, rejects
duplicate package identities and overlapping regular payload paths, resolves
the five required native modules (libva encoder/decoder, libyuv converter and
JPH encoder/decoder) to exactly one matching amd64 CPython ABI in ordinary
`xpra-codecs`, then imports them from an extracted private package root. The
JPH pair must complete a deterministic 32x32 quality-100 lossless RGB roundtrip;
compare all RGB channels using the decoded stride, ignoring BGRX padding rather
than claiming alpha preservation. `dpkg-shlibdeps` over all five packaged ELF
objects must produce dependencies represented by the final `xpra-codecs`
control data; do not guess distribution-specific OpenJPH library names.
The host independently parses the returned ar, control, and data archives and
repeats payload ownership, filename ABI, and declared dependency-name checks.
Native imports, roundtrip execution and ELF dependency resolution remain
container-side checks for the supported Ubuntu 26.04 and Debian 13 builds.
Do not replace this with a test for selected `.files` lines or trust the emitted manifest as package
content authority.

The builder resolves build dependencies only from the configured target
Ubuntu or Debian archives. It does not enable the Xpra APT repository from the
source tree, trust an Xpra repository signing key, or install prebuilt Xpra
packages; the only Xpra program source is the frozen fork source payload.

Hosted package publication creates its draft through authenticated REST and
records the immutable release ID directly from that response. It never tries to
discover a draft through the published-only tag endpoint. Current-tag absence,
prior-attempt recovery, and malformed-create recovery use a bounded paginated
release listing and require one unique exact transaction; ambiguous state fails
closed. After publication, the same listing selects only canonical ordinary DEB
releases owned by this workflow, orders them by publication time and immutable
ID, keeps the three newest, and removes every older owned release in exact
tag-first and recorded-release-ID-last order. Drafts and unrelated or manual
releases are not retention targets. A retry may resume retention from an exact
published release left by a failed or cancelled earlier attempt of the same
hosted run without publishing a duplicate.

Durable runtime, build, result, publication, and cache state is rooted at
repository-level `.artifacts/fork-maintenance/`. It is private, no-clobber, and
ignored; transient interpreter/tool caches may use another explicitly ignored
local path. Long container tests use detached Podman containers; standalone
upstream-test image builds, live runs, and DEB runs use the owned Python process
supervisor. A test, live, or DEB attempt owns a unique `RUN`; only a standalone
upstream-test image build owns an `IMAGE_RUN`. Images built within live and DEB
jobs belong to their parent `RUN`. The lifecycle creates no systemd unit and
never invokes `systemctl`. Collection validates a real completion record,
complete log hash, runner provenance, and exact owned-object cleanup. Reports
and status files remain local even when they are final. Podman objects remain
outside the filesystem root but are bound by immutable IDs and exact ownership
labels.
DEB removal finalizes an immutable status and matching log for both successful
and failed builds; only a validated successful build also retains its output
tar. Test, standalone-image, live, and DEB remove transactions remain with
those collected results until cycle cleanup.

Every explicit allocating rootless namespace is bounded: `keep-id`, `nomap`,
and `auto` require a positive `size`, the reviewed live/upstream-test span is
2048 IDs, and `--userns=host` is forbidden. Do not alter host subordinate-ID
ranges to work around exhaustion. Common command validation must reject an
unbounded namespace before Podman runs.

Immutable runner-record publication requires filesystem `O_TMPFILE` plus
`linkat(AT_EMPTY_PATH)` and has no named temporary fallback.

Give every run in one work cycle a common lowercase prefix. After the case
commits and validation are final and reviewed, use `cycle-clean-plan` and pass
its exact digest to `cycle-clean`. The planner must reject active or unremoved
runtime state and incomplete evidence. Ordinary cycle cleanup retains shared
content-verified frozen source bundles and archives, immutable DEB selection
snapshots, input-keyed build contexts and images, ccache, and virtual
environments. Retained source/cache/lifecycle lock files are validated; any
source, selection, matching DEB validation, DEB abort transaction, or
live-freeze prelaunch/abort transaction/partial blocks cleanup. Plan and
execution acquire the retained upstream-test lifecycle, upstream image-cache,
live lifecycle, and DEB terminal locks in that fixed order. Before its first
deletion, execution publishes
the schema-2 `cycle-cleanups/<CYCLE>.remove.json`, binding each directory's
device, inode, and fingerprint. Directory targets are atomically staged at
`cycle-cleanups/.<CYCLE>.<index>.remove`; schema-1
`.<CYCLE>.<index>.rmtree.json` authorizes an exact device/inode-bound retry after
recursive deletion has changed that staged tree. An interruption is resumed
only with the same cycle and confirmation digest. Cleanup is branch-agnostic
and does not require or mutate a named remote or ref.

Whole-root `artifacts-clean` (mid-session) and `artifacts-close` (session end)
are the separate explicit discard flows described in
[the artifact runbook](docs/runbooks/artifacts.md) and
[the session runbook](docs/runbooks/session-close.md). `artifacts.toml` is
their permanent structural allowlist; never populate it with current
run/cycle/session names, dates, success statuses, or age heuristics. Its only
`permanent` class is `knowledge/`; `infrastructure` holds lifecycle/recovery
authorities; `task` holds session work (`work/`) and every filesystem cache.
`artifacts-clean` keeps all three classes plus runtime-bound results;
remaining safe output is disposable regardless of historical report schema.
`artifacts-close` refuses to delete anything while runtime, recovery state,
non-idle infrastructure, an invalid or stale knowledge record, or an entry
outside `.artifacts/fork-maintenance/` remains; it then discards session work
and caches and leaves only `knowledge/` and idle lock files. Both reuse the
cycle-cleanup locks and resumable removal engine but perform no job lifecycle
transition or result acceptance. Cleanup ends reuse of deleted named
evidence. Durable experience is distilled into
`knowledge/sessions/<session>.md` and indexed by `knowledge-index`; never
preserve generated logs, reports or archives instead. Require `artifacts-check`
or `artifacts-close-check` to report no leftovers. Report every protected
exception explicitly; never silently discard protected state to obtain an
empty directory.

Keep direct Xpra behavior separate from parent-product
orchestration. The live runner owns all ten profiles itself: direct-TCP and
OpenSSH-mux detach and transport loss, RGB, adaptive Wayland H.264, both
multi-window hardware profiles, keymap input, the full-stack
X11-to-native-Wayland clipboard gate and Wayland subsurface composition. Do not replace these with foreground one-off commands when
deciding whether a case is ready.

Invoke job lifecycle operations only through the root Makefile targets. Never
signal recorded process groups or call destructive Podman commands directly for
a named job; `test-abort`, `test-remove`, and the corresponding live, image, and
package targets must own the exact process, container, and record transition.
If a required transition has no target, add and test it before acting.
Abort is limited to running or lost uncollected state or completed uncollected
state whose recorded runner has become stale. `lost` requires no valid
completion and no remaining exact owned runtime; a dead process-group leader
with a live owned member remains running. Host process owners also bind a
private 256-bit token in the owner/completion records and every inherited
payload environment. If the leader is gone, an extant member with a missing,
duplicate, or mismatched token fails closed and preserves state; a legacy
tokenless orphan is not signaled. A current completed job must be collected;
collected evidence uses the matching remove target. Detached tests publish an
exact prelaunch owner before `podman create`; active starters are refused and
inactive orphaned prelaunch state is reclaimed only through `test-abort`. Live
start first publishes `jobs/live/<RUN>.freeze-prelaunch.json`, then its owned
input-freeze process. Before discarding its input directories, `live-abort`
publishes `jobs/live/<RUN>.freeze-abort.json` and atomically moves them to exact
`live-results/.<RUN>.freeze-abort-{staging,result}` siblings; retry completes
that transaction. Local DEB start publishes
`deb-packages/runs/<RUN>.prelaunch.json`; `deb-abort` publishes
`deb-packages/runs/<RUN>.abort.json` before discarding owned state and removes
that marker only after an exact retry completes.

A standalone image start first publishes
`image-builds/.<IMAGE_RUN>.image-prelaunch.json`; image status/abort handle that
boundary and normal remove/abort deletes it. Upstream-test and live terminal
transitions each use one retained subsystem `.lifecycle.lock`; DEB
start/collect/remove/abort uses retained `deb-packages/locks/terminal.lock`.
Retained upstream foreground payload
and image-cache locks serialize deterministic staging and mutable-tag handoff;
retained DEB per-key image locks provide the same handoff guarantee. Their
children inherit the open kernel lock. Live start holds its lifecycle lock from
before freeze through main-owner publication; upstream test start holds both
lifecycle and image-cache locks through create, start, and payload delivery.
Create/start inherit only the lifecycle descriptor; the Python starter keeps
the image-cache descriptor through payload delivery without leaking it to
Podman's long-lived helpers. Selection and payload streaming inherit the
lifecycle descriptor. Each collected test, standalone-image, live,
or DEB remove target publishes its evidence-bound transaction before the first
destructive step and reuses it for an idempotent retry after interruption.
After a live main owner is gone, its exact schema-1 removal transaction alone
authorizes read-only inspection: `live-status` validates it and reports
`phase=removing` while bound runtime remains or `phase=removed` otherwise, and
`live-logs` returns only its validated digest-bound final log. Pre-main freeze
routing remains separate, and any transaction or evidence mismatch fails closed.

GitHub CI is a thin caller, not a second automation implementation. Its YAML may
select the `develop` push trigger, Ubuntu 26.04 runner, minimal permissions,
six-hour timeout, a full-SHA-pinned full-history checkout without persisted
credentials, a clean worktree at the exact hosted `GITHUB_SHA`, and the exact fixed matrix of
`full`, `full-cython`, and `full-no-compat`. Each matrix job passes its value as
`XPRA_CI_TARGET`; its only command is
`make -C fork-maintenance ci-upstream-tests`. All source freezing, image
building, case-diff application, target validation, and test implementation stay
behind that Make target. Do not put apt, Podman, Python, retries, skips, dynamic
test discovery, or test commands into the workflow. Matrix fail-fast remains
disabled and `max-parallel` remains three so all three independent results are
collected concurrently when hosted runners are available. CI never invokes
`live-*` targets.

The separate thin `master-sync.yml` workflow may declare only its 12-hour
schedule, operator `workflow_dispatch`, Ubuntu 26.04 runner, ten-minute timeout,
full-SHA-pinned depth-one checkout of `develop` without persisted credentials,
and job-scoped `contents: write`. Its only command is
`make -C fork-maintenance ci-master-sync`. The target rejects local,
push-triggered, wrong-ref, wrong-repository, or wrong-workflow execution and may
only perform an exact non-forced fast-forward of fork `master`; it never updates
local refs or rebases, merges, commits, signs, or publishes `develop`.

The thin `deb-packages.yml` workflow is manual-only, checks out the dispatched
branch or tag revision without hard-coding its name, pins checkout to the
reviewed full SHA with full history and no persisted credentials, uses a
six-hour timeout, and invokes only
`make -C fork-maintenance ci-deb-release`. Its job-scoped `contents: write`
permission may stage one draft with `prerelease=false`, upload and verify the
validated Ubuntu 26.04 and Debian 13 tar assets, publish an ordinary release
whose title is exactly the Debian version, publish its unique transaction tag
at the checkout SHA, and bind the immutable release ID. Automatic dbgsym
generation is disabled and either side of the container boundary rejects a
debug-symbol package. Failed publication may delete only that just-created
release and its exact tag while the tag still points at the checkout SHA: it
deletes and verifies the tag first, then deletes and verifies the immutable
release ID last. All source selection, Podman builds, packaging, validation,
and publication preflight remain behind Make/Python. A rerun may apply the same
tag-first/release-last rollback only to an exact orphan draft from an earlier
failed attempt of the same hosted run. After successful publication it keeps
the three newest canonical owned DEB releases and removes older owned releases
in the same tag-first/release-ID-last order. A rerun may instead resume that
retention from an exact published release left by a failed or cancelled prior
attempt; unrelated or manual releases, drafts outside exact orphan recovery,
tag-only state, and ambiguous state remain untouched. Agent dispatch requires
a separate explicit operator publication request.

Every container build context, source tree, patch selection, application input,
and returned artifact uses `tools/container_payload.py` over stdin/stdout. Do
not use bind mounts, bind-style `--mount`, or `podman cp` for transfer. The
upstream-test ccache named volume is cache-only; render-node `--device` access
is not a transfer channel. Upstream unit tests return no artifact archive: the
normal container log carries their resolution digest and test output.
The common extractor accepts only plain, uncompressed tar and separately bounds
raw archive bytes, members, expanded content, and extended metadata.
Reverse output without an exact caller-owned partial is staged with anonymous
`O_TMPFILE` publication and has no named generic fallback.
Their container entry process waits on the pre-created validated payload-ready
FIFO and begins only after extraction writes its ready byte. The sender makes
bounded non-blocking open retries until the reader is attached; do not replace
this handshake with process signals. Extraction uses only the deterministic
`.<destination>.partial` sibling, rejects a pre-existing partial, and publishes
by atomic no-replace rename.

Do not invoke `ci-layout-check` from the hosted develop test entry point. It is
an explicit publication audit; GitHub workflow selection must not become
a self-referential prerequisite for running the upstream tests.

The hosted test and package targets may use foreground containers because the
GitHub job owns the outer lifecycle and log. Local test, live, and package work
continues to use the named Make lifecycles; a CI run does not replace physical
live gates or their local evidence.

## Change boundary

Use `apply_patch` for edits. Preserve upstream style in Python, shell,
Containerfiles, TOML, and Make. Update tests whenever path, manifest, lifecycle,
or safety behavior changes. Run the narrow unit tests after each atomic change;
run the full offline `make -C fork-maintenance check` on the stable control-plane
candidate before final acceptance, not after each documentation or two-line edit.

A refresh proven by exact applied-tree comparison to have an empty diff, or
change only comments, copyright notices, or documentation does not rerun
unchanged Xpra focused, native, full, package or live jobs. Complete live coverage
is still required; an already accepted equivalent pass satisfies it.
The embedded source, paths, modes, executable data, configuration, test
assertions, and runner behavior must all be unchanged. Run `case-check`,
`stack-check`, whitespace, and fork-control checks and report the
non-semantic proof. Any uncertainty falls back to the affected development
checks and final gates. This exception is only for a case/documentation
refresh on an unchanged embedded source. It never applies after
`develop-rebase`: a changed base requires every clean quarantine,
fork-control, tests-only clean control or documented no-test semantic
substitute, patched focused/native gate, durable package boundary on the
resulting stack, full-matrix leg and all ten positive live gates with the
complete stack selection even if no case commit needed modification.
That is the final new-base acceptance set, not a per-edit development sequence.

When a run fails before entering an expensive test target, validate a fix to
that pre-test guard with the narrow control-plane unit test and direct preflight
command. Do not launch the downstream matrix merely to test removal of the
guard when its exact frozen fork source commit, selection and case-diff
digests, image inputs, entrypoint, and test commands are unchanged. This is a
proportional-validation rule, not permission to skip tests whose inputs or
execution behavior changed.

No target in this directory creates a new commit, pushes the checked-out
branch, creates a pull request, or changes the default branch. The rewriting
targets `develop-squash`, `case-drop`, and `develop-rebase` only fold, drop, or
replay existing local commits of `develop` in the checkout, unsigned. The first
two carry uncommitted control work with `--autostash`; `develop-rebase`
refuses any uncommitted change. The hosted-only
`ci-master-sync` target may fast-forward fork `master`; `ci-deb-release` may
create its unique draft, ordinary release with the exact version title, tag,
and two assets and may perform only its exact just-created
tag-first/release-last rollback while the tag still targets the dispatched
checkout. A retry may also apply that ordered rollback only to the exact
draft/tag left by an earlier failed attempt of the same hosted workflow run
after validating its Actions attempt and embedded transaction; published,
tag-only, or ambiguous state is otherwise preserved. On successful package
publication it may additionally keep the three newest canonical owned DEB
releases and delete older owned releases in exact tag-first/release-ID-last
order; an exact published release from a failed or cancelled earlier attempt
may resume only this retention. Agent dispatch of either workflow requires
separate explicit operator instructions.

Case commits are the storage of case work: the agent creates, fixes up,
squashes, drops, splits, and rebases them itself, always unsigned, as part of
the task, including the refresh runbook's local `develop` rebase onto existing
local `master` with its conflict continuation or abort (see
[commit authority](docs/runbooks/case-commits.md#commit-authority)). Every
Git command of the agent that creates or rewrites a commit passes
`-c commit.gpgsign=false`: the operator's global configuration signs with a
hardware security token that an agent cannot operate, and that configuration is
never changed. Agent commits and pull-request texts never name an agent as
author or co-author ([agent commits](docs/runbooks/case-commits.md#agent-commits)).
No runbook implies authority for a control commit: control commits follow the
operator's instructions, and uncommitted control work survives every rewrite
through `--autostash`. Every other Git change is performed by the operator or
by the agent on explicit operator instruction. That includes a push: the agent
pushes only when the operator asks for it, and after any
case rewrite `develop` is published with an exact-SHA `--force-with-lease`
([authority](docs/runbooks/publish-develop.md#authority)). Read-only
inspection and the runners' private test indexes do not change host Git state.
