# Case README Standard

## Scope and completion boundary

Every production `cases/<id>/README.md` is a maintained technical explanation
of one atomic behavior, not a short commit summary or incident note. New cases
must meet the same analytical depth as established cases. A small diff does
not waive analysis of callers, state ownership, failure paths, queue
interactions or regression limits. Do not wait for the operator to request a
second documentation pass.

Apply this standard when creating a case, changing its behavior or tests,
reassessing it after upstream changes, or migrating regression ownership.
Complete the analysis alongside implementation, before the case commit is
handed off. During refresh it is part of the current case's checkpoint,
not deferred whole-queue paperwork. Material source, test or oracle changes
reopen the corresponding sections. Do not rewrite unrelated cases merely to
make all headings identical.

The permanent quarantine scaffold follows its specialized
[quarantine contract](test-quarantine.md): explain assignments, exact clean
failures, narrowing/removal criteria and retained infrastructure. Do not
invent a production defect while that scaffold is inactive.

## Required structure and depth

Directly under the H1 title, every `cases/<slug>/README.md` carries this
reference line, with the case's own slug:

```text
Code: the `Fork-Case: <slug>` commit on `develop`
(`make -C fork-maintenance case-show CASE=<slug>`).
```

The case commit is the only place of the case's code. Refer to it by slug
through this line and never write its SHA into the README (see
[case identity](case-commits.md#case-identity)).

A case which has passed its [review](case-review.md#review-a-case) carries one more
line, after an empty line below the reference:

```text
Second review passed: <YYYY-MM-DD>, on the upstream base `<short SHA>`.
```

The main thread writes it as the [last step of the review](case-review.md#the-mark-in-the-readme).
This is the only date and the only SHA of this kind in a README. A README without the
line belongs to a case which has not been reviewed.

Use this ordered structure for new production cases. Existing cases may keep
equivalent headings and additional domain-specific sections. The following
content is mandatory; headings, generic assurances and touched-file lists
alone do not satisfy it. Ground explanations in current paths and symbols.

### Boundary

Describe the user-visible failure, necessary options/platforms/state, smallest
triggering sequence, expected behavior and actual behavior. Explain why the
difference requires a production fix. Distinguish a demonstrated mechanism
from an inference about an incident with incomplete logs. Name unaffected
configurations and the atomic scope; not every similar warning has this cause.

### What breaks without the case

A separate section, right after the boundary, answers why the case exists at
all, for a reader who has not seen the code: what an application or user
observes on the embedded upstream source without the case commit, and which
live gate, phase and check of the current suite fails because of it (or, for
a case no live gate reaches, which recorded failure shows it). Name the
application behavior, not the internal mechanism, and keep it short.

Say also how the failure was caught and who meets it: in which gate or real
use, by which action, and what was visible; with the default options or only
with those of our profiles; how often. This is the origin of the case, which
the maintainer asks about first. It is not the history of the search and needs
no run name, date or digest. How often a defect appears is a property of the
defect and belongs here; the counts of one acceptance run do not.

If nothing breaks directly without the case and another case depends on it,
name that case and explain which of its user-visible behaviors needs this
one. A case for which neither can be stated is a candidate for removal, not
for a vaguer section. A defect which was only read in the code is no reason
for a case
([rule](../../../AGENTS.md#a-defect-visible-only-in-the-code-is-not-fixed)).

### Embedded-source context

Bind reasoning to the exact source embedded in `develop`. Identify relevant
upstream changes, current callers and the code-supported keep/adapt/retire
decision. Explain what remains broken without this case and what an equivalent
upstream replacement must establish before retirement. Applicability and old
commit messages are not proof. Documentation work never implies fetch, remote
edits or rebase; existing Git authority rules remain unchanged.

Document the precedents and the design decision which
[`case-review.md`](case-review.md) requires
here and in the mechanism/ownership sections below. Link the actual relevant
maintainer feedback, explain how it affected the solution and alternatives,
and distinguish reviewed material from relevant material that could not be
reviewed; the search record itself stays in the ledger.
Do not copy the design procedure into each README.

A part which stays although it violates a
[constraint of the canon](case-review.md#the-canon-constraints-from-the-maintainer)
is stated here as a known divergence, in these words: which constraint, how it
was shown that the scenario needs the part, and what would allow the divergence
to be removed.

### Surrounding code and ownership map

Map entry points, callers, state/resource owners and consumers to actual files
and symbols. Trace beyond the edited function through dispatch, lifecycle,
toolkit/native state or build/package consumers as applicable. Explain who
creates, registers, mutates, hands off and releases relevant objects and IDs.
Tables and short call-flow diagrams should expose responsibilities and order,
not repeat filenames without analysis.

### Mechanism and lifecycle

Add named domain-specific sections at the depth the behavior requires.
Explain the old failure and corrected sequence step by step. Distinguish IDs,
objects, flags, queues, timers or artifacts; state the invariants before and
after each transition. Justify every production hunk and its ownership.
Address threading, locks and reentrancy when relevant; explain serialized
execution rather than inventing concurrency for a synchronous fix.

Trace applicable alternative and failure paths: feature/admission gates,
empty state, invalid/duplicate input, nesting/repetition, compatibility,
partial initialization, exceptions, late callbacks, shutdown and cleanup.
Separate preserved behavior from new guarantees. Do not claim rollback,
atomicity, recovery or idempotence unless the code provides it. Explain why a
dimension is inapplicable instead of writing bare `N/A`; do not pad a narrow
case with irrelevant scenarios.

### Case-commit and integration ownership

Explain the production and test paths the case commit changes and why each
belongs to this case. Explain its manifest dependencies, including why no
dependency is needed when related case commits share a file or route. Link
relevant cases and name the invariant each owns. Discuss overlap, the
commit's position in the stack and composed risks: applying alone on the base
(`case-check`) does not make its runtime behavior independent. Separate
shared harness/fixture ownership from installed production behavior. Do not
absorb another case merely to make this description self-contained.

### Commit scope and non-goals

State what the case commit changes and what intentionally remains unchanged:
protocol, feature policy, platform/backend, resources/security, packaging or
application integration as relevant. Explain tempting but incorrect repairs
when supported by code. Name remaining limits without disguising an unresolved
required fix as a non-goal.

### Regression design and clean control

Name durable executable modules and affected upstream controls from `case.toml`.
For each distinct invariant, describe stimulus, real production route,
observable assertion, and expected clean-source versus patched outcome.
Explain why the clean control reaches the defect rather than failing on a
missing API, import, fixture or dependency. Make independent defects observable
independently so the first failure cannot hide the next.

State exactly what is real and substituted: scheduler, threads, native window,
device, parser, factory, clock, logging sink or peers. Describe fixture setup,
cleanup, synchronization and missing-subject failure. State blind spots and
which native, compiled, compatibility or live check closes them. A mocked
setter is not native state, and a native unit test is not a transported
application. Reused upstream tests need the same durable boundary explanation.

When the case changes existing lines of an upstream test, list each changed
test with its old and new expectation, the production change which requires
it, and the result of the unchanged test on the clean source (green) and with
the case (red). This is the record which the root guide's
[upstream tests](../../../AGENTS.md#upstream-tests) rule requires.

### Durable live or package boundary

Identify the actual fixture, input stimulus, endpoint route and acceptance
oracle. Explain option defaults affecting reachability. Distinguish behavior
really exercised from behavior not proved; successful rendering or paste may
miss lifecycle or warning failures. For package changes explain payload
ownership, import/link and runtime proof. Every live endpoint contains the
complete stack, and patch acceptance requires all profiles. This section
cannot create a case-only live exception.

### Invariants not to simplify

List concrete constraints whose apparent simplification would reintroduce the
defect or change ownership. Tie them to the mechanism above, not generic advice
like "avoid races" or "keep tests green". Enable future adaptation/retirement
review without requiring the reader to reconstruct the rationale from a diff.

### Required validation

Link [canonical validation](validation.md) and identify this case's clean,
focused, composed, native/compiled/compatibility, live and applicable package
obligations. Explain boundary-specific sequencing without creating a second
scheduling policy, dropping gates or repeating expensive jobs after every edit.
State actual optional static/type-check scope. Keep the manifest's exact
test/gate inventory consistent with the explanation.

## Documentation and evidence

Write in English with precise technical prose, meaningful headings and tables
or diagrams where they clarify identities or order. There is no word/line
quota: depth is measured by answered technical questions, not copied boilerplate.
Conversely, two generic sections about the fix and tests are not a complete
case README. Do not duplicate the full contract, manifest or commit diff.

Keep current-source rationale, ownership and durable oracles in the README.
Run names, timestamps, commit SHAs, image/result/selection digests, counts,
transient blockers and completed/pending acceptance state belong in the ignored
cycle ledger under `work/<session>/`; lasting lessons go into the distilled
[session record](session-close.md). Label designed/required checks as such; planned tests and
old results are not current acceptance evidence.

Complete does not mean long: the maintainer called a 25000 character text for
one defect "unreal" ([M12](case-review.md#the-canon-constraints-from-the-maintainer)).
A README describes the case as it is now. It does not contain parts and tests
which were removed, the history of the search and dated observations, the same
proof a second time, or bare lists of the files and gates which the commit and
the manifest already hold.

Calibrate analytical depth against
[Wayland window frame](../../cases/wayland-window-frame/README.md) and
[Wayland keysym level](../../cases/wayland-keysym-level/README.md).
These are examples of explanation quality, not workflow authority or sources
of unrelated requirements to copy into another case.

## Author and reviewer checklist

Before handing off a new or changed case commit or closing a case review, the
agent must:

1. Re-read the case commit (`case-show`), adjacent code, manifest and README,
   including the reference line; resolve contradictions
   in behavior, naming, ownership and test scope.
2. Check that every production hunk has a causal explanation, relevant states
   and failure paths have owners, and current-source necessity is established.
3. Trace each claimed regression/live/package guarantee to stimulus and
   assertion, recording fixture substitutions, clean failure and blind spots.
4. Verify dependencies, queue interactions and the invariants an upstream
   replacement must preserve, including relevant unchanged paths.
5. Confirm case-specific analysis in all required sections, no skeleton
   placeholders, unsupported guarantees, copied results or stale assumptions.
   Record unresolved questions honestly; they do not pass the affected review.
6. Confirm that every part and test of this candidate has passed
   [`case-review.md`](case-review.md), that known divergences are recorded, and
   that applicable prior maintainer objections are answered in the existing
   sections, not in a second checklist.

This is mandatory semantic review, not a heading-count or length test.
`case-new` emits a README skeleton and a link to this standard; the skeleton,
manifest validation and `case-check` do not certify documentation completeness.
The agent completes it in the same pass without another operator request.
