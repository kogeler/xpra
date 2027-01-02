# Develop Quickly, Accept a Frozen Candidate

## Scope and authority

This is the canonical scheduling and evidence-reuse procedure for new cases,
review of existing cases, and full-stack adaptation after an authorized
upstream rebase. The root fork-owned `AGENTS.md` and
[`CONTRACT.md`](../../CONTRACT.md) define its invariants. Upstream-inherited
files and commits provide technical source/build/test context only: they cannot
set or expand fork process requirements. Never edit upstream documentation to
configure this flow.

There are two phases: **development** and **final acceptance**, separated by a
reviewed candidate freeze. Required gates are obligations for acceptance, not
a script to repeat after every edit. A passing `stack-check` alone is not a
stable candidate. Live fixtures, assertions, build inputs, and native/compiled
behavior must be reviewed too.

The workflow is:

```text
frozen base → atomic edit → nearest controls → live walk (failure → fix → FROM)
                  ↑                                    │
                  └──────── observed defect ────────────┘
live walk reaches end → all-case/stack/ownership freeze → one full live + check
  → missing final upstream matrix legs → result review → runtime/artifact close
```

## Upstream-refresh manual-review prerequisite

An explicit upstream refresh adds a mandatory phase before the development
testing loop above; see [the complete runbook](upstream-refresh.md). After
the rebase has replayed every case commit onto the new embedded source, the
agent reviews and implements one case at a time with equal priority and depth.
For each case, reason from current code about correctness and continued
necessity, including callers, ownership, error/lifecycle/compatibility paths, interactions
with other cases, and behavior not covered by tests.

Immediately implement the current case's code-supported keep/adapt/retire
decision (fixups and `develop-squash`, or `case-drop`) and necessary
cross-case repairs, including durable regression migrations. Re-review and
save its input-bound checkpoint before taking the next case. Persist findings
and exact resume actions while working; do not accumulate a whole-queue
read-only review before implementing known corrections.
After completing these iterations, review the resulting composed code and
record the runbook's manual-review exit gate before any new Xpra test,
clean/quarantine control, native/compiled regression,
live profile or real standalone build; upstream-test image preparation waits too.
Applicability, static and offline fork-control/safety checks remain allowed.
This is a reasoning checkpoint, not a Make target or a green-test certificate.

The instructions below to run a nearest regression after each edit or start
live early apply only after that gate during a refresh, not between initial
review-driven case adaptations. Existing tests neither cover every state nor
replace manual reasoning; a passing suite cannot justify retaining redundant
code or accepting an unreviewed branch. Later runtime findings reopen the
affected reviews and require an updated exit record before further runtime
validation. Preserve unchanged reviews and exact independent results rather
than restarting the entire cycle. Ordinary unchanged-base case development
still uses the loop below without imposing a new whole-queue refresh review.

## Development phase

1. Inspect and preserve current work. Run `isolated-start-check` and use its
   embedded source boundary. Do not fetch or rebase onto a new base during
   ordinary case work. Product edits are made in the checkout of the [current branch](worktrees.md) and
   recorded as the case's single commit (a new case commit, or a fixup folded
   by `develop-squash`); runners test committed `HEAD`, so commit before each
   named run. See [case commits](case-commits.md#everyday-operations).
2. Map the changed behavior to its caller, resource owner, downstream consumers,
   cleanup and policy boundaries, and judge the resulting diff, under
   [`case-review.md`](case-review.md).
   Establish a non-vacuous clean control before
   claiming a defect. For case-owned tests use `PATCH_MODE=tests-only`; missing
   APIs, a preflight rejection or an unrelated crash are not the expected
   behavioral failure. Cases without owned tests require the documented
   semantic substitute and durable real boundary, not an invented green control.
3. After each atomic semantic edit, run the nearest real regression immediately.
   Select affected existing upstream modules as well as downstream regressions.
   Maintain those durable `unit.*` entries in the case's `[tests].list`; do not
   shrink that list temporarily to obtain a green run. Include relevant
   dependent/overlapping case tests when a shared interface changes. Use
   composed stack focused checks when case-only execution cannot observe the
   interaction; do not fold several cases into one commit.
4. Exercise additional dimensions according to the boundary being changed:
   native linkage/events for native code, compiled Python for Cythonization
   semantics, compatibility disabled for compatibility policy, and a relevant
   real live profile for runtime behavior. A mock cannot replace the disputed
   display, codec, packet, or event route. Subject modules must fail, not skip,
   if unavailable. Start the live loop early after its prerequisite
   focused/native checks; full upstream suites are **not** its prerequisite.
5. Review and commit the candidate, pass `case-check` and `stack-check`; run
   whitespace, applicable lint and affected fork-control tests. Continue this
   loop until code, tests and the oracle are stable. A negative live run can
   diagnose the next edit but cannot satisfy a positive gate. Stop escalation
   at an unexplained failure; isolate it rather than starting broader jobs in
   the hope they explain it. What may be changed to resolve it, the test, the
   case or neither, follows
   [test ownership and defects](../../../AGENTS.md#test-ownership-and-defects).

Do not run all three full upstream legs or both standalone builds automatically after
each edit, and never rerun the whole live set to test a fix. Live validation
follows [the live loop](live-tests.md#the-live-loop-fix-and-continue-then-one-complete-pass):
every live profile runs with all case commits on both endpoints; at a failure,
diagnose and fix (under
[test ownership and defects](../../../AGENTS.md#test-ownership-and-defects)), then continue from that same gate (`live-all FROM=<gate>`)
to the last one; once every failure is fixed, one complete pass from the first
gate, repeated with the same fix-and-continue rule until a complete pass
succeeds without a fix. The same principle holds for upstream tests: prove a
fix with the failing module (a focused run) before a complete leg. Full builds
are useful early only when their actual build/package boundary is the subject,
or when a narrower control cannot reproduce a demonstrated failure. Record that
reason before launching one. This permits the necessary package/build diagnostic,
not the final upstream matrix before the required live entry gate.
Independent diagnosis and code review can continue
while a gate is unresolved, without presenting the candidate as accepted.

The three clean quarantine gates depend on the embedded source, environment,
module union and per-leg assignments. Reassess when those inputs change and
before accepting a stack containing the quarantine. After rebase, reassess
after the manual-review exit gate and before using the duty commit in runtime
validation as required by [the quarantine runbook](test-quarantine.md).
Replaying the commit in the rebase or inspecting it is not quarantine
acceptance.
Do not block independent reviewed production-case tests on unrelated quarantine
results, or repeat them for an unrelated production-only edit.

### Checks of one case

When one case is finished, in development or as one case of a
[review](case-review.md#stage-2-implement), steps 2 to 5 above must hold for it
and for every case it touched:

- `case-check` for each changed case, and `stack-check`;
- the focused and native tests in both modes: `tests-only` fails for the
  behavioral reason, `patched` passes;
- the affected fork-control tests, when the harness, a manifest or the tooling
  changed;
- the live profile of the case and of every case whose files were touched, on
  packages built from the changed source
  ([runtime acceptance](#runtime-acceptance-represents-the-shipped-product)).

This decides whether the next case can be taken; it accepts nothing. The
complete offline `check`, the candidate freeze and the final acceptance below
cover the whole series once, before its publication.

### Narrow test execution and its cost

Use the typed named modes documented in [upstream tests](upstream-tests.md).
The focused family selects only manifest unit modules, preserves native gate
requirements, and records its execution mode and module inventory. The compiled
and no-compat focused modes exercise those dimensions without selecting the
entire upstream suite. They supplement, not replace, the final three full legs.

For each named test, live or package run use a new `RUN`. Check image availability
through `test-image`; build a missing image only through the named `IMAGE_RUN`
lifecycle in [bootstrap](bootstrap.md). Reuse the verified dependency image and
ccache where their actual keys match. Never change owner labels, remove a cache
lease, or force a stale image to pass validation.

Focused does not mean build-free. The current runner creates fresh source and
`setup.py unittests` installs Xpra before running the selected modules. Broad
native/Cython compilation can still dominate a narrow run. The dependency image
and ccache are not an incremental installed-Xpra cache. The live and
standalone runners have their own input keys. Record actual dependency versions
when comparing failures. Do not promise a cache optimization before its
invalidation, installed-module and real-run behavior are implemented and tested.

## Candidate freeze

### Required order and entry gate

The local acceptance order is binding:

1. Finish review and atomic implementation; prove changes with the nearest
   clean/focused/native controls. Check every changed case immediately, including
   the owner of any edited fixture and affected dependencies/dependents.
2. Walk the complete-stack live gates. At failure, stop escalation, diagnose,
   fix under [test ownership and defects](../../../AGENTS.md#test-ownership-and-defects)
   and prove the fix narrowly, then continue from that same gate with
   `FROM=<gate>` and a fresh prefix. Build new executables only when their
   inputs changed; reuse unchanged validated ones.
3. After the walk reaches `live-rgb`, close the implementation and structural
   review below. Only then start one complete pass and its
   `live-suite-check`.
4. After that pass succeeds and functional work is closed, fill missing final
   `full`, `full-cython`, and `full-no-compat` evidence. Do not run this matrix
   before own live acceptance or between live corrections. Necessary clean or
   quarantine controls remain development controls, with the narrowest supported
   scope and a recorded reason; they do not authorize an early final matrix.
5. Review results, finish owned runtime cleanup, distill knowledge and close
   artifacts. Do not repeat accepted gates to mark a phase transition.

Before step 3, record a freeze checkpoint proving ALL of the following:

- no known production, test, fixture/oracle, package or case-ownership repair
  remains; no planned case split, hunk relocation or squash is deferred;
- every active `case-check` and the complete `stack-check` pass, including
  independent removability of fixture owners, not just the newest case;
- case documentation, CI layout, whitespace and applicable offline/static checks
  are complete; `develop-check` alone may await an authorized control commit;
- the live walk reached its end, all failed owners were repaired and their
  narrow controls passed; source, selection, harness and exact package inputs
  are recorded and frozen.

A green focused/native run or `stack-check` alone cannot establish this gate.
Never call a pass "final" while one of these items is still pending. A new
failure reopens its owning boundary, not the whole queue by default. A genuinely
changed exercised input may invalidate affected evidence; a new commit ID alone
does not. Apply the reuse rules below before scheduling anything expensive.

### Runtime acceptance represents the shipped product

This is the canonical harness-design rule. A matching source/queue digest is
necessary but does not prove equivalent installed features or active policies.
For every affected boundary:

1. Run the positive live suite from the exact validated Ubuntu server and
   Debian client executables, supplied by successful, collected standalone
   builds through `STANDALONE_SERVER_RUN` and `STANDALONE_CLIENT_RUN`. Freeze
   their digests and manifests with the live context. Never substitute a second
   source build, an equal version string or image tag. A source change needs new
   executables before its live check; a harness-only change may reuse exact
   still-valid ones.
2. Prove required capabilities at the actual unprivileged runtime boundary:
   the digest of the executable, every unpacked file, the loaded module paths
   and hashes, native
   security modules, role-specific backends and codec modules. Required means
   fail on absence, not skip, silently disable or fall back. Verify active
   policy and the subsequent exercised operation, not just a requested option.
   In particular every live client must install the default errno decode
   filter, and H.264 must create its libva context and decode after installation.
3. Test transitions and failure propagation, not only successful steady state:
   initialization before/after policy installation, replacement, permanent
   capability loss, peer notification/fallback and owned teardown. Establish a
   behavioral negative control for each oracle; a missing API is not one.
   Transport-specific claims require that transport, not a TCP substitute.
4. Audit complete stdout/stderr through workload exit and collection.
   Uncaught worker exceptions, unraisable finalizers, logging-format failures
   and Python fatal errors fail even with exit zero. Positive live sessions
   additionally reject resource-leak warnings and native heap corruption
   diagnostics. A caught debug traceback alone is not an unhandled failure:
   codec discovery deliberately probes unsupported encodings. Preserve these
   probes and diagnostics; do not disable them or maintain driver-specific
   traceback allowlists. Escaping main-thread failures and signal crashes must
   fail both peers' independently captured exit-status gates, even after a
   disconnect was sent. Caught diagnostics never exempt unhandled asynchronous
   failures or a failure of the profile's codec/pixel/transition oracle. Do not
   add blanket diagnostic ignores to make a positive gate green.
   Capture descendant identities before teardown and distinguish exit from
   reaping: peers must reap their own direct children, and no captured live
   descendant may survive. Preserve observations of exited orphan grandchildren
   awaiting container init; Xpra cannot `wait()` for another process's children.
   Never add a process-name allowlist or an init reaper to hide a peer-owned
   direct-child leak.
5. Bind these observations to reports and independently recheck retained raw
   authorities during collection/suite verification. Reject stale/missing,
   changed or partial inputs. Compare the executed immutable image IDs across
   the suite too: equal source context hashes alone do not prove equal resolved
   runtime dependencies. State actual hardware/driver families, transport,
   scenario and iteration coverage; an unavailable required family remains a
   missing gate until tested or explicitly descoped by the operator. Never
   turn an unknown or an out-of-scope path into an implicit pass.

The implementation belongs to the existing package/live/unit runners, not a
production-only workaround or a second release framework. Keep specific module
inventories and oracle tests with their runner, CLI values only in the shared
YAML, and scheduling/evidence reuse in this runbook. Package import/link tests,
unit matrix and real-session tests are complementary, not interchangeable.

Complete each affected README's
[semantic documentation review](case-documentation.md) alongside the candidate.
A short summary or generated outline is not a finished case explanation;
source necessity, ownership, failure paths and oracle limits must be recorded
before freeze, without waiting for another operator request.

Freeze only after reviewing production source, tests, composed queue, native
and compiled risks, relevant live fixtures/oracles, and package/build changes.
Every changed case must have passed the
[criteria](case-review.md#the-five-criteria) in its final form.
An unresolved runtime oracle or a
[defect which showed itself](../../../AGENTS.md#a-defect-which-showed-itself-is-fixed)
means development continues.
Create the current ignored cycle ledger at
`.artifacts/fork-maintenance/work/<session>/ledger.md`, not a
tracked research archive. It lives only as long as the
[session](session-close.md). For each requirement record:

- case/stack selection, patch mode, embedded source and the tested `develop`
  commit (a point-in-time record; tracked files never store it);
- selection/resolution digests and dependencies;
- test mode, exact ordered modules or exact live profile and acceptance oracle;
- runner/entrypoint, image ID and input identity, relevant installed toolchain,
  endpoint/application/hardware/configuration inputs;
- named run, result/log identity and outcome; whether it is current, invalidated,
  diagnostic-only, missing, or reused with a specific equivalence proof.

The ledger is a review index into immutable runner evidence, not a replacement
for it and not a mechanism for making a rejected result pass. Preserve original
digests and errors. Do not relabel old evidence with new candidate identities.

Before launching expensive final work, list the missing or invalidated gates.
Reuse a valid development-stage named result when it already proves the exact
final requirement. A change of phase or a later date is not invalidation.
For each proposed full leg, standalone build or complete live pass, record the
requirement, last valid named result, exact changed exercised inputs (or missing
coverage), why reuse cannot satisfy it, and the narrower check already completed.
For a live continuation also record the failed gate and `FROM` value. If that
justification is absent, do not launch the job. A different HEAD, case SHA,
selection serialization, or cache key is not by itself such a justification.

Freeze shared runner, fixture, selector, manifest and other bound inputs while
their named job is running **and until collection/removal completes**. Parallel
independent jobs are allowed when they do not compete for an exclusive physical
display/device or mutate shared bound inputs. Review/edit unrelated files only
when they are demonstrably outside those jobs' input boundaries. Never evade a
current-runner collection guard to permit concurrent edits.

Keep the handoff on the critical path short. After a positive physical run,
collect and verify its result and owned cleanup, record the run/result/log
identities, then remove its runtime through the normal targets. Start the next
required non-competing job on the same frozen inputs before writing a long
narrative report; that report can be completed alongside the next run. Assign
one lifecycle owner so parallel reviewers never collect/remove or start the
same jobs independently. A failed or unexplained result still stops escalation.

## When a release is possible

Only when all of this holds for one and the same commit of `develop`, apart from later
[changes of documentation](#changes-of-documentation-only):

1. **Everything planned is in.** No task, fix or case review which was started is open, every unmerged branch has the
   operator's answer, and no known defect is left.
2. **The complete local acceptance has passed** on that final state, as the next section describes. The checks of single
   cases and the live runs of a review are no part of it, however many there were.
3. **The complete CI of this commit is green**, for both architectures. The commit counts, not the branch: when a branch
   passed its CI and `develop` was moved to exactly that commit, this condition holds already. The run which the push of
   `develop` starts repeats it, and nobody waits for it. Compare the full SHA of the green run with that of `develop`.
   If a job of the repeated run fails nevertheless, its cause is found like that of every other failure.

Any other change after that, also a small one, makes it open again: what the change touches is accepted once more, by the rules
below, and the CI has to be green for the new commit. Work in an own branch is accepted there, and a release still needs it in `develop`.

The operator starts the release. Before the three conditions hold, an agent does not offer, plan or announce one, does not ask about it, and
does not give it as the time when a fix reaches the users; it says what is still open. When they hold, it says so at once.

### Changes of documentation only

A change of documentation does not invalidate the local acceptance or the green CI. Both stay valid for the new commit,
a release included, and nobody waits for the CI which its push starts. This holds when every file changed since the accepted
commit is a text of the fork which no build and no test run takes in: `AGENTS.md`, and the Markdown files below
`fork-maintenance/`. List them, nothing else may appear:

```bash
git diff --name-only <accepted-commit> develop
```

One of these files is read by a check of the builds and published with each release: `fork-maintenance/docs/standalone.md`. After a
change of it only the [tests of the builds](standalone.md) are repeated, locally or by the CI.

The commit still has to pass `make -C fork-maintenance check`, which reads these files. Code, tests, workflows, scripts and
configuration are not documentation, also when only a comment in them changes, and neither is the `docs/` directory of Xpra, which is a part of the product.

## Final acceptance phase

Before the acceptance of a release, the operator has decided about
[every unmerged branch](worktrees.md#settle-the-unmerged-branches-first).

Run the local acceptance and the CI of `develop` at the same time. When the operator has
ordered the push, push the candidate as soon as it is committed and the
[publication gate](publish-develop.md#final-local-gate) passes, start the local runs, and
watch both. Do not wait for one to begin the other.

Quarantine reassessment below applies only to an active duty case. With none,
record that there are no assignments, preserve the permanent inactive case
directory with its commented gate names, and do not test-select the inactive
case or restore retired skips. Never delete quarantine infrastructure because
its assignments are empty. This changes none of the production, full-suite or
live gates.

Fill the ledger's gaps on the reviewed stable candidate:

1. Required non-vacuous clean controls, case/dependency and composed focused
   checks, affected native/subsystem gates, current clean quarantine proof and
   complete offline fork-control checks.
2. All positive live profiles with the complete `stacks/develop` stack on
   both endpoints, for every case validation, including an unchanged-base fix.
   Reach it through the live loop; the acceptance is one complete
   `live-all STACK=develop RUN=<fresh-prefix>` pass without a fix in between,
   and `live-suite-check` on that prefix rejects missing profiles, failed or
   stale results and mixed candidate inputs.
   Developing or accepting case-only, partial-stack or clean-endpoint live tests
   is forbidden. Case ownership describes the regression oracle, never a live
   selection. The runtime rule requires both matching executables;
   reuse unchanged validated ones rather than rebuilding at phase changes.
3. After own live acceptance and functional closure, all three missing full
   Ubuntu upstream legs: `full`, `full-cython`, `full-no-compat`. Retain any
   already valid result with equivalent inputs; this is not an instruction to
   repeat the matrix after history-only changes.
4. Final `stack-check` (and `develop-check` once the tree is clean),
   whitespace/lint, documentation and result review; publication/clean-host
   checks only under their existing authority and preconditions. Do not create
   an unrequested control commit to obtain a clean checkout.

This is the acceptance on this computer, with the amd64 executables. Those for
arm64 cannot run here: the CI of `develop` accepts them. It runs the scenarios, the
[throttled ones](standalone.md#throttled-checks) and
[every live gate which needs no GPU](live-tests.md#the-gates-which-need-no-gpu)
on servers of GitHub, for both architectures. It replaces no step of this list.

This list specifies coverage; the binding local order is the
[entry gate above](#required-order-and-entry-gate), not the numbering here.
Relevant live may already be complete from development. Compatible independent
final jobs may run concurrently after the shared-input freeze. The three hosted
CI legs and fixed local live profiles are not weakened or replaced by focused
development modes.

For a tooling-only task, apply this coverage principle to the affected automation
boundary. Pure scheduling/documentation changes do not require functional Xpra
jobs. A new focused mode needs infrastructure tests and a real named focused
run, not unchanged full-suite execution. Run complete fork-control checks on
the stable tooling candidate. Do not invent a full Xpra/package acceptance
obligation merely because the tooling task has reached its final phase.

An explicit rebase invalidates acceptance from the previous embedded source.
The complete new-base acceptance set remains mandatory even if every case
commit replays without conflict. Complete the initial whole-queue manual review
and its implemented decisions before the runtime development loop; do not run
the complete final set after every adaptation.

If a final gate finds a defect, return its owning boundary to development,
implement the atomic correction under
[test ownership and defects](../../../AGENTS.md#test-ownership-and-defects)
and run the nearest regression. Stabilize that
correction before rescheduling affected final gates. Preserve independent valid
results; do not automatically restart the whole acceptance cycle.

## Evidence invalidation and reuse

Determine reuse from actual inputs and assertions, not filenames, commit subjects
or an assumption that a small diff is harmless.

| Change | Required decision |
| --- | --- |
| Embedded source changes | Old-base results cannot accept the new base; complete the new-base final set. |
| Exercised production behavior changes | Recheck its regression and affected native consumers and composed stack. All live results bind the entire applied product: a semantic product change invalidates the complete live suite, not merely its topical profile. Resume the development walk before another full pass. |
| Case history/ownership changes, applied product and tests unchanged | Check affected case owners/dependencies and the whole stack. Prove old/new applied-tree equality and unchanged test inventories, assertions, harness, build/runtime inputs. Retain completed full, standalone and live results under the exact equivalence rule below; do not rebuild merely to obtain new provenance IDs. |
| Regression or oracle changes | Recheck that assertion against its subject; redo the clean control if its trigger/assertion changes. Do not reuse the old weaker assertion as proof of the new one. |
| Production-only edit with identical clean control | Retain the clean result only with exact tests-only applied-tree, commands, mode, image and relevant environment equivalence; equality of the case diff alone is not the criterion. |
| Runner preflight guard only | Narrow runner regression and direct preflight reproduction; no full Xpra run when the downstream source, selection, entrypoint, image inputs and commands are unchanged. |
| Live harness only | Test the affected control behavior (replay an oracle change on the retained evidence), continue the live loop from the affected gate, then finish with one complete pass. Do not rerun upstream suites or standalone builds when their inputs are unchanged. Rebuild an image only when its actual input key changes. |
| Non-semantic source/documentation refresh | Resolve, check whitespace and affected fork controls. Reuse unchanged focused/native/full/standalone/live evidence under the strict rule. Complete coverage remains mandatory, but an equivalent already accepted pass satisfies it. |
| Build/ABI/toolchain/installed-module composition | Exercise the actual affected build/import boundary; image tag equality alone cannot justify reuse. |

Raw provenance and semantic equivalence are distinct. If a raw digest changes,
record old and new identities, the exact diff and consumer map proving every
exercised input unchanged before reusing an already collected result under the
contract's per-requirement equivalence rule. A change confined to another live
profile need not invalidate this profile's completed result. This rule requires
unchanged applied source, test inventory/mode or profile, assertions, executed
paths, image, relevant installed toolchain, configuration and environment; it
cannot reclassify a negative run using a newly weakened assertion.
Do not forge reports or bypass runner admission/collection guards. Uncertainty
requires the affected check, not an unsupported equivalence assertion.

In particular, moving an existing hunk into its proper case commit is not a
functional change when the resulting applied product AND tests are identical.
Record both trees and raw identities, the exact patch redistribution and the
consumer map. Tree equality alone is insufficient if fixtures, test inventories,
assertions, build inputs, runtime policy, image/dependency resolution or hardware
configuration changed. Verify those separately. Case-only scopes whose applied
inputs did change receive their own narrow controls; that does not invalidate
an unchanged complete-stack result.

One successful uninterrupted full live pass accepts one functional candidate.
After it and `live-suite-check` pass, retain that evidence and move on. Another
complete pass requires a demonstrated change to exercised inputs or newly missing
coverage, recorded before launch. Rewording, squash, moving a test hunk between
owners, finishing documentation or saying "final" again cannot trigger it.
Do not attribute avoidance of redundant work to an operator cancellation: the
agent must apply this contract itself and record its own scheduling mistakes.

The selection digest covers `case.toml` and `tests/**`, including
`tests/README.md`, plus each selected case commit's diff frozen at run start
(the payload's generated `fix.patch`); the main case README is excluded. A
changed commit therefore has new raw selection provenance. Some image
contexts contain full selection provenance. A documentation-only edit can
therefore change an actual cache key. Do not silently remove files from hashes
or execute new jobs with mismatched images. A new cache key governs a NEW run;
it does not invalidate a completed result whose exercised inputs are proved
equivalent. Do not start a new run solely to make its raw IDs match a rewritten
history, and do not relabel the retained result. Separating provenance from
build identity requires its own reviewed tooling change and tests for every
consumer.

## Improve the flow during case work

A reproduced workflow defect or measured bottleneck is repaired alongside
case development; only its control commit waits for the operator's
instruction. Keep those
edits in fork-owned control paths, never in a case commit, state the observed
cost/failure and test the narrow automation boundary first. Do not move
production fixes into tooling or weaken acceptance assertions to obtain a
faster green result.

Before editing shared tooling, collect/remove its active named jobs or use the
exact supported abort procedure where appropriate. Preserve their result and
the next case task in the cycle ledger, change and verify the tool, then resume
the original task. Do not rebuild unrelated Xpra inputs just to validate a
control-plane edit. Cache or scheduling changes require a real representative
named run in addition to infrastructure tests before claiming the new path works.

At handoff distinguish development checks passed, final acceptance complete,
remaining failed/missing gates, and external prerequisites. Keep case READMEs
about current architecture, invariants, ownership and tests; keep transient
research history and pause/resume notes in the ignored cycle ledger. Before the
handoff of a finished task, distill the ledger's lasting conclusions into the
session record and [close the session](session-close.md#close-the-session);
the ledger and every named result are then deleted.
