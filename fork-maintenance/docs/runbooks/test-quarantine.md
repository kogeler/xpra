# Maintain The Upstream Test Quarantine

## Scope

The [case README](../../cases/upstream-test-quarantine/README.md) states whether
the duty is currently active. Its infrastructure is permanent. Preserve
`cases/upstream-test-quarantine/` with its manifest and README, and retain the
supporting gates and this runbook. Never delete them because no upstream tests
are broken. With no active assignments, record reassessment as not applicable
and do not invoke its case gates. Do not restore old skips just to activate the
case; all production and final upstream-suite gates remain mandatory.

`cases/upstream-test-quarantine/` is the only duty case for upstream unit-test
modules that are reproducibly non-green in the fork's frozen Ubuntu 26.04
matrix. It may disable tests only. Never put a production workaround, a fork
regression, or an unrelated cleanup in this case, and never hide a foreign
failure inside a production case.

The quarantine is the fork's whole treatment of an upstream test which is red
on the clean source, as the root guide's
[upstream tests](../../../AGENTS.md#upstream-tests) rule defines. Nothing else
enters it: not a fork test, and not an upstream test which is red only with
the fork's cases.

Its slug and `kind = "test-quarantine"` are one reserved identity. No other
case may adopt that kind, and `upstream-test-quarantine` may not be rewritten
as production.

The quarantine unit is a complete `unit.*` module. This matches Xpra's
`--skip-fail` boundary and remains stable when the methods that fail differ
between matrix legs. `[quarantine].modules` is the authoritative ordered union;
every entry maps exactly to one `tests/unittests/<module>.py` path changed by
the quarantine commit, and the commit changes no other path.
`[quarantine.gates]` has exactly `quarantine`, `quarantine-cython`, and
`quarantine-no-compat`. Each value is an ordered unique subset of the union,
preserves union order, and the three subsets together must name every module.
Use a narrow subset when a failure exists in only one build mode; never disable
that module in a leg where the clean test is green.

## Permanent inactive state

Inactive means that the case directory exists without a commit. It is the one
exception to "a case directory exists if and only if its commit exists" in
[`case-commits.md`](case-commits.md#model):

- no `Fork-Case: upstream-test-quarantine` commit exists in `develop`, so the
  case is not part of the stack series;
- `case.toml` keeps schema 2, the reserved slug and kind, a meaningful title,
  and empty `dependencies`;
- it retains `[tests]`, `[quarantine]`, `[quarantine.gates]` and `[evidence]`,
  with an empty `tests.list`, empty `quarantine.modules`, all three empty
  gate-assignment arrays and empty `required_gates`;
- the full/quarantine gate names stay commented inside the manifest arrays.
  Each comment must explain that activation is only for currently broken
  upstream tests with clean-source proof;
- a current README explains ownership, admission, activation, deactivation and
  validation. Do not preserve obsolete modules or disabled test bodies as a
  history archive.

The inactive case is not selectable: direct case test selection must fail,
not accept a zero-test run. The directory must survive both upstream refresh
and ordinary cleanup when inactive. The production-case retirement procedure
never authorizes deleting it.

## Admission

Before adding a module:

1. freeze and record the source embedded in current `develop` with
   `isolated-start-check`;
2. reproduce the module failure on that clean source in every affected matrix
   leg;
3. confirm that build/setup completed and that the failure belongs to the
   named module;
4. compare the exact canonical Actions run when available;
5. quarantine the module without a separate request for scope; it is not
   repaired.

A module which fails only sometimes on the clean source is the same
situation, but the gates below accept only a reproducible failure. Do not
repair it: report it to the operator with the clean-source runs, as the root
guide requires for
[what cannot be fixed here](../../../AGENTS.md#a-defect-which-showed-itself-is-fixed).

Update the existing duty case; do not create one quarantine case per module.
When it is inactive, do not call `case-new`: the directory already exists.
Populate `tests.list` with the complete current module union and uncomment its
three full legs, set `[quarantine].modules` and the per-leg assignments,
uncomment all three `required_gates`, and document the current failure
boundaries in the case README. Then disable exactly those modules in the
checkout and record them as the single quarantine commit:

```bash
# edit only the admitted tests/unittests/<module>.py files
git add -- <admitted test paths>
git -c commit.gpgsign=false commit \
  -m "Quarantine failing upstream test modules" -m "<body>" \
  --trailer "Fork-Case: upstream-test-quarantine"
make -C fork-maintenance case-check CASE=upstream-test-quarantine
```

The body follows the [commit message](case-commits.md#commit-message) format.
Review with `case-show` that the commit changes exactly the module-derived
path union and disables tests only. Update the active-case inventory checks
and documentation in the same change. Then follow the clean reassessment and
patched acceptance below.

For an already active duty, change the union and the disabled tests together:
update `tests.list`, `[quarantine].modules`, every `[quarantine.gates]` subset
and the case README, and fold the test edits into the existing commit:

```bash
# edit only the listed upstream test modules
git add -- <changed test paths>
git -c commit.gpgsign=false commit \
  --fixup="$(make -s -C fork-maintenance case-commit CASE=upstream-test-quarantine)"
make -C fork-maintenance develop-squash
make -C fork-maintenance case-check CASE=upstream-test-quarantine
```

Never add a second commit with the same trailer. The manifest union and the
commit's paths describe the same set: a module added to or removed from one is
added to or removed from the other in the same change.

## Mandatory reassessment after an explicit upstream refresh

After every operator-selected upstream rebase, first complete the whole-queue
manual-review exit gate in [upstream refresh](upstream-refresh.md). This
includes reading the duty commit, each disabled test and its current production
subject, and recording the rationale and clean verification plan for every
per-leg assignment. Do not use quarantine runs to bypass review of other
cases or infer empirical failures from code reading alone.

Then, before using the quarantine commit in runtime validation on the new base,
run all three gates against clean production and clean tests. Replaying the
commit during the rebase or reviewing it does not certify an assignment.
Merely observing that a master ref advanced does not trigger a rebase or block
testing the existing `develop` stack.

Follow [`validation.md`](validation.md): reassess once for the actual source,
image/environment, module union, and per-leg expectations, reusing current
collected proof while those inputs remain unchanged. After the review gate,
do not block independent reviewed production-case tests on unrelated quarantine
results or repeat clean quarantine for an unrelated production-only edit.
Any changed input requires its affected gate proof before
the quarantined stack can be accepted.

```bash
make -C fork-maintenance test-start \
  CASE=upstream-test-quarantine PATCH_MODE=clean \
  TARGET=quarantine RUN=rebase-quarantine-01
make -C fork-maintenance test-start \
  CASE=upstream-test-quarantine PATCH_MODE=clean \
  TARGET=quarantine-cython RUN=rebase-quarantine-cython-01
make -C fork-maintenance test-start \
  CASE=upstream-test-quarantine PATCH_MODE=clean \
  TARGET=quarantine-no-compat RUN=rebase-quarantine-no-compat-01
```

Wait for and review every named job. Each gate runs every module in the union,
but supplies `--skip-fail` only for that gate's declared subset. It passes only
when the successful count equals the complement, failed and skipped counts are
zero, and the exact ordered ignored-failure set equals that subset. An expected
failure which passes is stale; a complement failure means the manifest's leg
mapping is incomplete. Neither is permission to weaken the checker.

If all three clean gates are green, every declared per-leg failure remains
required in the frozen environment and every deliberately unassigned leg has
also proved green. If a module passes in an assigned leg, the same named gate
confirms it directly without `--skip-fail`, reusing the clean source and
upstream incremental build/install in the identical build mode. This repeat
selects only now-green assigned modules after the first union summary passes
structural, contamination and accounting checks. Its log binds the exact
executed inventory and requires those modules to pass without ignored or
skipped modules. A failed repeat is unresolved, not permission to remove a
skip. Even a successful repeat leaves the named gate **failed as stale**:
review both outputs and remove the obsolete assignment. Do not invoke the
unsupported clean focused mode or weaken the expected-failure checker.
Remove its disabling change (a fixup of the quarantine commit) and union entry
only after it has no remaining gate assignments. If all entries are fixed,
deactivate the duty through the following section. Remove the obsolete
disabling changes, never the permanent case infrastructure.

Complete this reassessment after every upstream rebase even when the quarantine
commit and every production case commit replayed without conflict. A new
failure from the patched full matrix is not quarantine authority by itself:
rerun the exact module on the clean rebased source in the same mode and admit
it only when that control reproduces the same author-owned failure
([upstream tests](../../../AGENTS.md#upstream-tests)).

## Deactivate the last assignment without deleting infrastructure

First review every obsolete assignment's current clean/direct confirmation and
record the conclusion in the ignored cycle ledger. No still-failing assignment
may be cleared merely to obtain a green matrix. Finish collection/removal of
jobs bound to the old inputs before dropping the commit. Do not hand-delete
runtime objects.

In one reviewed maintenance change:

1. Drop the commit from history:

   ```bash
   make -C fork-maintenance case-drop CASE=upstream-test-quarantine
   ```

   Unlike a production retirement, keep the case directory.
2. Empty `tests.list`, `[quarantine].modules`, all three gate assignments and
   `required_gates`, and comment the gate names as in the permanent inactive
   state above. Preserve the manifest tables and README.
3. Update active-case lists/checks and the README's current status without
   removing the permanent scaffold check. Run `develop-check` and the offline
   fork-control checks. No case-specific runtime command may select the
   inactive case; the resulting full three-leg matrix must run without the
   removed disabling changes. All production acceptance requirements remain
   unchanged.

`case-drop` removes only the commit; the manifest reset is manual control
work. Do not run selection or build commands midway through this edit. The
tracked files must end in the complete inactive state together. Historical
clean results remain evidence only while their exact retained records remain
available; the inactive case itself proves nothing about upstream test health.

## Patched acceptance

After the clean reassessment, run the case focused gate with the quarantine
commit applied:

```bash
make -C fork-maintenance test-start \
  CASE=upstream-test-quarantine PATCH_MODE=patched \
  TARGET=focused RUN=rebase-quarantine-patched-01
```

The complete stack still requires all three full legs for final acceptance.
Wait for the reviewed candidate freeze and fill only missing or invalidated
results; do not start this matrix after each intermediate duty-case edit:

```bash
make -C fork-maintenance test-start \
  STACK=develop PATCH_MODE=patched TARGET=full RUN=rebase-full-01
make -C fork-maintenance test-start \
  STACK=develop PATCH_MODE=patched TARGET=full-cython RUN=rebase-full-cython-01
make -C fork-maintenance test-start \
  STACK=develop PATCH_MODE=patched TARGET=full-no-compat RUN=rebase-full-no-compat-01
```

The quarantine case owns no production or live behavior, so adding or removing
only its test paths does not replace the production cases' focused, native, or
live gates. The final full matrix must nevertheless use the current complete
stack and be green.
