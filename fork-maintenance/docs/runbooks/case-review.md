# Develop And Review Every Case By The Same Rules

## Scope and authority

This is the single canonical rule for what a case commit may contain and how
it is judged. It binds every change of product code in the fork: a new case, a
change of an existing one, the review of a case, and its reassessment during an
upstream refresh. Other fork documents link here and do not restate it. The
test quarantine changes no product code and follows
[its own runbook](test-quarantine.md).

Every case is written as a patch which could be offered to upstream Xpra, and
is judged the way its maintainer would judge it. The rules below are that
experience: what he said about this fork's patches, what he accepted from it,
and how his own code solves the same kind of problem. A case is good when:

- it rests on a failure which really happened: its scenario fails without the
  case and passes with it, and the effect on a user is stated;
- it contains only what that scenario needs;
- what remains is done the way the maintainer would do it in the current code,
  and works on the upstream source alone.

This also holds for a case which may never be offered: a patch written this way
is small and can be read without its history. Offering a case to upstream is a
separate task which only the operator starts. Nothing here authorizes a branch,
an issue, a pull request or a comment there.

These neighbors keep their own subject:

| Question | Canonical document |
| --- | --- |
| May this defect be fixed at all? What may be done with a failing test? | [test ownership and defects](../../../AGENTS.md#test-ownership-and-defects); it is applied first |
| How is a case stored, split, dropped? | [`case-commits.md`](case-commits.md) |
| Which checks run, when, and which results can be reused? | [`validation.md`](validation.md) |
| What does the case README contain? | [`case-documentation.md`](case-documentation.md) |

The criteria are the same everywhere; only the order of work differs:

| Work | Procedure |
| --- | --- |
| New case, or a change of an existing one | [Develop a case](#develop-a-case) |
| Review of a case, ordered by the operator | [Review a case](#review-a-case) |
| Reassessment on a new upstream base | [`upstream-refresh.md`](upstream-refresh.md), which implements each decision at once, with the criteria of this document |

When these rules do not decide something about a case, apply the
[order of priorities](#order-of-priorities). If two readings still pass it
equally, that is a
[question to the operator](#what-the-reviewer-decides-and-what-is-asked), not a
silent choice. A rule here which a case shows to be wrong or incomplete is
corrected in its own section, as control work and without a history of changes.

## Terms

- **Scenario**: the user's or application's actions and the result in a live
  profile of the fork, for which the case exists. Example: "the content of a
  subsurface is drawn at the right place and in the right order". The result is
  what the user sees, and what every run of the suite must deliver as well: no
  unhandled error in the logs of the peers, no leaked process, a clean exit. A
  marker which the case itself writes to a log, or an internal field, is not a
  result. For a case which no live profile reaches, the scenario is the run in
  which its failure was recorded, for example a leg of the upstream tests, and
  the same rules apply to it.
- **Failure**: the scenario does not deliver its result. A line in a log which
  no gate of the suite rejects is not a failure.
- **Part**: a group of hunks which changes one behavior for one reason. Every
  production hunk belongs to exactly one part, and shared plumbing belongs to
  the part which needs it.
- **Canon**: the way the current upstream code solves the same kind of
  problem, together with the [constraints from the maintainer's
  reviews](#the-canon-constraints-from-the-maintainer).
- **Ablation**: a diagnostic run of the scenario with a part, or the whole
  case, temporarily removed.
- **Review record**: the written result for one case, see
  [the review record](#the-review-record).

## Order of priorities

When two requirements disagree, the one with the smaller number wins. There is
no other way to resolve a contradiction.

1. **The operator's decision**, once it is recorded.
2. **The scenario passes.** A change after which it does not pass is not
   accepted, however well it satisfies the rest.
3. **Neighboring paths are not broken** (criterion D).
4. **The canon** (criteria B and C).
5. **Minimality** (criterion E).

Tests and the README are not priorities: they follow the code. No part is kept
because a test or a paragraph was written for it.

Consequences, so that they are not decided again each time:

- **Scenario against canon.** When the scenario passes only with a solution
  which contradicts the canon, that part stays. It is narrowed to the minimum
  and recorded in the README as a
  [known divergence](case-documentation.md#embedded-source-context).
- **Canon against the number of lines.** A solution on an existing upstream
  mechanism is preferred to an own one, even when it is a few lines longer.
  Minimality chooses between variants which are equal under the canon.
- **Neighboring paths against minimality.** A failure of a neighboring path
  which the case itself creates is removed by removing or narrowing its cause.
  Protective code is added only when the scenario needs that cause, and only at
  the same owner.
- **No proof of necessity.** No part is kept because it might be needed. When
  no failure is recorded and the scenario passes without the part, it goes. A
  test which it passes is not a proof.

## The five criteria

Every part gets exactly one verdict for each criterion, with evidence and
`path:symbol` references. The [outcome](#the-outcome-of-a-part) follows from
the table, not from the reviewer's preference.

### A. Necessity

Question: which observable failure happens on the current base without this
part?

Only the following is evidence:

- an **ablation**: without the part, a live profile fails or shows a visible
  defect ([diagnostic runs](#diagnostic-runs));
- a **recorded real failure** with its source: the log of a run, a session
  record, an issue or a PR, or the case README where it names the gate and the
  check which failed without the case. It counts while the code path of that
  failure is unchanged on the current base; after that it is a lead. A README
  which argues from the code is not a record;
- an **upstream path**: a named place in the base from which it follows
  directly that a step of the scenario cannot work without the part. It counts
  only when the conclusion is unambiguous and does not depend on the order of
  events, timing or state. It can justify one part of a case; the scenario of
  the case as a whole always needs the live proof which
  [the defect rule](../../../AGENTS.md#a-defect-visible-only-in-the-code-is-not-fixed)
  requires.

A failed run is evidence only when the check which failed observes the
scenario; a check of the case's own log lines or names fails without the case
by definition. A passed ablation says something only when the run really
reached the disputed state: a scenario which depends on an order of events
must force that order and check it.

These are not evidence: a unit test written together with the part, reasoning
about the code of the case itself ("without this check it could ..."),
protection "just in case", or a line in a log which no gate rejects.

State with the verdict:

- **who meets the failure**: with the default options or only with those of our
  profiles, on which platform, backend and hardware, and what the user sees;
- **how often**: failures per attempts in runs which force nothing, and what a
  scenario had to force in order to reach it every time;
- **whose defect it is**: whether it follows on the upstream source alone (the
  upstream path, and the `tests-only` control of the regression) or only
  together with another case of the fork. In the second case that case owns
  the fix.

Constraints M1, M5 and M6 are judged against this statement, and it is the
first thing the maintainer asks about.

| Verdict | Meaning |
| --- | --- |
| `A-scenario` | Without the part the scenario fails. State the evidence. |
| `A-other-failure` | The scenario passes, but another recorded real failure appears. State its source and whose scenario it is. |
| `A-upstream` | Upstream already solves the problem, [also in its own way](#when-upstream-has-solved-it-in-its-own-way). State the commit. |
| `A-none` | There is no failure: nothing happens, or only a line appears in a log which no gate rejects. |
| `A-unknown` | Neither the records nor a run can establish it, for example because the hardware is missing. State what prevents it. |

### B. Owner and layer

Question: who owns the state and the resource which the part changes on the
current base, and is the change made there?

Read the callers and the callees, the consumers, and the neighboring
implementations of the same subsystem (the other backends). Name the owner by
file and method.

Verdicts: `B-owner`, or `B-wrong-layer` with the right owner.

### C. The canon

Question: does upstream already solve such a problem somewhere, does the part
follow the maintainer's constraints, and does it look like the code around it?

- Find the existing mechanism: feature flags, lookups, scheduling, lifecycle,
  error handling, cleanup. Name the method and the place. Look for it in the
  whole project, not only in the edited subsystem.
- Read the maintainer's commits on the touched files and their follow-ups, and
  the related issues and PRs, closed and rejected ones included, up to the
  discussion and the resulting code. Titles, merge status or an old patch are
  not enough.
- Find what he has already said about this very case or this code: the item of
  #5037, the issue or the pull request, and his answer. Find out whether
  upstream has fixed it another way since the embedded base, on the local
  `master` and without a fetch: `git log <base>..master -- <files>`.
- Go through [M1 to M12](#the-canon-constraints-from-the-maintainer), and
  compare the part with the [patches which he accepted](#what-a-narrowed-patch-looks-like).
- List every new lock, timer, thread, state field, helper, public method,
  packet or protocol field, capability and environment variable separately,
  each with the answer to "what happens when it is removed?".
- Compare the form with the maintainer's code in the same module: naming,
  logging, the number and length of comments, line layout, error messages.
  Equal indentation alone does not make a part follow the style, and a new
  pattern beside an existing one does not either. Earlier reviews found, for
  example: a condition broken over two lines where his code uses a local
  variable, a defensive copy of a dictionary which his loops do not make, a
  check which no caller can reach, and a comment of two lines where his have
  one.

Verdicts: `C-canon`, `C-existing-mechanism` with what replaces the part, or
`C-violates` with the number of the constraint.

Do not invent a preference of the maintainer and do not present an analogy as
an approval. What could not be read is recorded as not read; what may be looked
up, and where, is limited by the root guide's
[research authority](../../../AGENTS.md#patch-design-and-upstream-xpra-maintainer-alignment).
An open objection under this criterion does not pass because the tests are
green. Whether upstream accepts a patch remains the maintainer's decision.

### D. Neighboring paths

Question: what does the part change for those who are not in our scenario?

Go through the list; each entry is "not affected", or what changes:

- the other server backend (X11 with Xvfb, when shared code below
  `xpra/server/` changes);
- the other clients: GTK on X11 and on Wayland, with and without OpenGL,
  non-GTK clients, HTML5;
- an unmodified upstream client or server against ours: protocol compatibility
  and capabilities;
- disabled features, the default options and codec discovery, because our live
  profiles run with a set of options which is not the default;
- several clients, sharing, reconnect, detach;
- error paths, cleanup and shutdown, the order of callbacks, threads and
  reentrancy;
- other platforms, when shared Python code changes, and the build and package
  variants, when those are touched;
- the cost on hot paths: encoding, damage, sending packets.

Verdicts: `D-clean`, `D-changes` (what and for whom, without a failure), or
`D-breaks` (what, and how it was confirmed).

### E. Size

Question: does the part contain anything without which it does the same?

The following is excess: an independent fix of another defect; protective code
without an observed failure; a generalization for cases which do not exist;
diagnostics and counters; refactoring, renames and formatting; an own model
where a condition at the owner is enough; a second mechanism where an existing
invariant already covers the path.

Minimal means sufficient and in the right place, not the fewest lines. The
installed package gets no preload tricks, import-order dependencies, polling,
application-specific workarounds or build-only logic, and pkg-config stays the
authority for native dependencies.

Verdicts: `E-minimal`, or `E-excess` with the list of what is superfluous.

### The outcome of a part

Take the first matching row from the top.

| Condition | Outcome | Meaning |
| --- | --- | --- |
| `A-upstream` | **replace by upstream** | The part is removed; the upstream mechanism works. |
| `A-none` | **remove** | The part is removed together with its tests. |
| `A-unknown` | **ask** | The record says what prevents the answer and what would give it. In a review the part stays untouched until the operator decides; in new code it is not written. |
| `A-other-failure` | **separate** | The part goes to the case whose scenario needs it, or becomes a new case with its own evidence, and is judged there from the top. |
| `D-breaks` | **rewrite** | Remove the cause of the neighbor's failure. |
| `C-existing-mechanism` or `B-wrong-layer` | **rewrite** | On the named mechanism, or at the named owner. |
| `C-violates`, and a variant without the violation exists | **rewrite** | Describe that variant. |
| `C-violates`, and no such variant exists | **narrow, divergence** | Keep the minimum and record a known divergence. |
| `E-excess` | **narrow** | Remove what was listed. |
| otherwise | **keep** | No change. |

"No such variant exists" means one of two things: the variant was tried and the
scenario failed, or the code shows why it is impossible. "I could not think of
one" is not a reason.

A case whose parts all end with "remove" or "replace by upstream" is retired as
a whole ([retire a case](case-commits.md#retire-a-case)).

### When upstream has solved it in its own way

The maintainer takes patches of this fork as they are, changes or extends them, or solves the same
problem differently. **When his version solves the problem of a case, the case is retired completely.** This is a
decision of the operator, and holds however much his code differs from ours. Our version is not kept because it
is ours, is smaller, or also does something which no scenario needs.

- **The problem counts, not the diff.** Every failure which the README of the case names must be gone with the code of
  upstream. That he has added something, or built it in another way, is no objection.
- **Read first, then prove it.** The decision follows from reading his code. The scenario of the case then has to
  pass on a product without the case; after a rebase the ordinary walk over the gates shows this. Reading alone has
  been wrong: `e135af4499` looked like the end of `disconnect-before-server-exit`, and its scenario still failed over QUIC.
- **A part which is left over** stays only with its own evidence (criterion A). The case shrinks to it, and it is
  written on top of the solution of upstream and in its terms. Our old implementation does not come back.
- **The scenario fails without the case**: find what his version leaves out, and restore only that.
- **He has decided against it**, for example by switching the feature off: that is no solution of the problem. The
  [order of priorities](#order-of-priorities) decides, and what stays is a known divergence.
- His tests replace those of the case. A live scenario stays, and now guards the code of upstream.

## The case as a whole

After its parts, judge the commit as the one patch which would be offered:

- **One defect.** A second fix, however small, is another case with its own
  evidence (M9).
- **It works alone.** Every import, method, field, flag and test fixture which
  the case uses exists on the upstream source or in the case itself. A
  dependency on another case is declared only when the behavior cannot exist
  without it. `case-check` proves that the diff applies alone, not that it
  works alone: the focused run of the case by itself
  (`test-start CASE=<slug> TARGET=focused PATCH_MODE=patched`) shows that.
- **Its origin can be told.** The README answers "how was this caught?" in a
  few plain sentences: the run, what the user or the application did, and what
  was visible ([standard](case-documentation.md#what-breaks-without-the-case)).
- **Its message fits.** The [commit message](case-commits.md#commit-message) is
  short and impersonal, like the maintainer's own.

## Tests of a case

Whose test it is, and what may be done with it, is decided by
[test ownership and defects](../../../AGENTS.md#test-ownership-and-defects).
The tests which a case owns are judged after its parts, each one separately. A
test stays when all of this holds:

- it belongs to a part which stays;
- it fails on the clean base for a behavioral reason, not because an import, a
  method or a field is missing, and passes with the case;
- it checks observable behavior, not the existence of a helper or the order of
  internal calls;
- it uses the real objects and the fixtures of the module which it extends. A
  mock stands only for what the test cannot reach.

Everything else is removed: tests of removed parts, combinations without a
connection to a risk of the change, checks of the code's structure, duplicates
of one scenario, and own test infrastructure where the existing one is enough.
A control for behavior which the case does not change is such an excess too,
and so is a comment in a test which repeats the one in the code.

A test goes into the upstream module which already tests the changed code; a
new file is created only when there is no such module. The accepted examples:
`e0be196c04` (a regression built into an existing module),
[#5192](https://github.com/Xpra-org/xpra/pull/5192) (a new file of 44 lines
became 7 lines in an existing module) and
[#5186](https://github.com/Xpra-org/xpra/pull/5186) (a test of 89 lines became
14).

Verdicts: `keep`, `move to <module>`, `shorten` with what goes, or `remove`
with the reason. When the last test which a case owns goes, the case names an
existing focused control and binds its real boundary in the README, as the
[case contract](../../CONTRACT.md#case-contract) requires.

## Live checks of a case

The scenario does not change: the user's actions and the visible result stay.
Weakening it, by dropping an action or a visible result or by loosening a
comparison, needs the operator's decision, and is never the way to make a
failing check pass.

A check below `fork-maintenance/infra/live/` which is bound to the internals of
the old implementation (a log marker, a packet name, an `xpra info` field) may
be replaced by an equivalent one when the implementation changes. For each
replacement, record the old check, why it is bound to the implementation, the
new check, and the run in which the new check fails without the case. A check
whose only subject is an internal entity (a child source, a transaction, the
owner of an acknowledgement) is removed together with that entity. Name every
such check in the review record.

This is not fitting a test to its result: the observed behavior is the same or
checked more strictly, and the failure without the case proves it.

Verdicts: `keep`, `replace by <check>`, or `remove` with the entity which it
belonged to.

## The canon: constraints from the maintainer

Derived from the words and the code of the main maintainer, Antoine Martin
(`totaam`). The quotes are verbatim. They show what the constraint was applied
to; they neither allow nor forbid other code by analogy. His review of the
whole fork is the meta-issue
[#5037](https://github.com/Xpra-org/xpra/issues/5037), about the state on
upstream `d95058b091` (2026-09-09). Compare every remark with the current code
first: `git log d95058b091..<base> -- <files>`.

| No. | Constraint | Source |
| --- | --- | --- |
| M1 | **The size is proportional to the benefit.** A large change for a rare or harmless symptom is not accepted. | "This change is too big for what it does - AI style. Please keep it simple" ([#5004](https://github.com/Xpra-org/xpra/pull/5004#issuecomment-5345592154)); "a harmless log stale timer warning is never worth 377 lines changed" (#5037, item 1); "absolutely not worth the complexity / window churn" (#5037, item 15); "large invasive changes should be raising red flags" ([#5037](https://github.com/Xpra-org/xpra/issues/5037#issuecomment-5661654682)). |
| M2 | **No new locks and no waiting on hot paths**: the encode thread, `make_data_packet`, `encode_scrolling`, `do_init_encoders`, sending packets, damage. | "introduce locking and makes the code much more fragile and inflexible" (#5037, item 1); "We can't add a lock here … encoder initialization can spend over 16 seconds in CUDA" ([#5218](https://github.com/Xpra-org/xpra/pull/5218#issuecomment-7699246232)); "`encode_scrolling`, `make_data_packet` cannot wait!" ([#5218](https://github.com/Xpra-org/xpra/pull/5218#issuecomment-7840531703)). |
| M3 | **Use the existing common mechanism, do not build an own one beside it.** | "the `WaylandTokenMixin` / reservation logic duplicated the generic scheduler" (#5037, item 7); "we have other libs that have fallbacks and they're not that hard to read" (#5004). |
| M4 | **Keep the owner's intent and order of operations.** The fix of a race does not change the policy for which the code is written that way. | "This may look like a good solution, but I don't think that it is. We don't want these csc and encoders to be used any more, so we clear them early. We have to do the actual clean from the encode thread, but clearing the reference early is what we want." ([#5019](https://github.com/Xpra-org/xpra/pull/5019#discussion_r3855149170)). |
| M5 | **Complexity only for a failure which reliably happens in real use.** A test is not enough. | "not worth the complexity that this code adds unless it can be proven to occur reliably (not just with a test case)" (#5037, item 4); "how reproducible is this? is it really worth the complexity?" (#5037, item 12); "a huge amount of code for something that should be extremely rare" ([#5023](https://github.com/Xpra-org/xpra/pull/5023#discussion_r3861431765)). |
| M6 | **Do not adapt the code to a configuration which upstream considers wrong**: a narrow set of encodings without a fallback, transparency through `h264`. | "specifying a very limited set of encodings is pathological and should never be done"; "`h264` does not and will not handle transparency"; "Trying to damage the xpra source code in order to make it so something that is fundamentally wrong will not be merged" ([#5023](https://github.com/Xpra-org/xpra/pull/5023#issuecomment-5434987572)). |
| M7 | **No delay which the user can see, for the sake of correctness.** | "Sending the damage later means that the window may appear blank for one whole roundtrip. And on a slow connection, this can take a while. Is this really needed? or can it be gated with `w==0 or h==0`?" ([#5023](https://github.com/Xpra-org/xpra/pull/5023#discussion_r3855094979)). |
| M8 | **Do not change the behavior of other supported configurations.** | A regression of old build hosts after a change of ours ([#5004](https://github.com/Xpra-org/xpra/pull/5004#issuecomment-5355056634)); "this kind of packaging tweaks usually worry me … will need testing on all supported DEB distros variants" (#5037, item 10). |
| M9 | **One fix is one change.** The valid part is separated from the disputed one. | "This looks valid, and may need separating out." ([#5019](https://github.com/Xpra-org/xpra/pull/5019#discussion_r3855128182)); "OK, this one makes sense - and I will happily merge this fix. On its own, without the rest." ([#5023](https://github.com/Xpra-org/xpra/pull/5023#discussion_r3869072662)). |
| M10 | **No workarounds for defects of other libraries which their owner has already fixed.** Such a defect is reported to the operator with a proposal ([rule](../../../AGENTS.md#a-defect-which-showed-itself-is-fixed)). | "I have no appetite for adding workarounds for bugs that have already been fixed, especially when they are this costly!" ([#5193](https://github.com/Xpra-org/xpra/issues/5193#issuecomment-7382082220), closed as `not_planned`); "we can't start overriding major system libraries" ([#5044](https://github.com/Xpra-org/xpra/issues/5044#issuecomment-5694617806)). In #5044 he added a workaround himself (`139ce16fe8`): for a leak which grows in a running session, only for the versions which have it, with a warning in the log. |
| M11 | **Follow the precedents in the code of the same area.** Finding them is part of every review. | Examples: close does not wait for a child process, the reaper collects it (`55d197dd07`); filtered protocols are closed on the main thread (`defd56fa8c`); a signal handler does not log (`e03b81abac`, `67708f9009`). |
| M12 | **Short texts**: comments, commit messages, documents. | "a 25000 characters essay for a bug description is unreal!" (#5037, item 12); "I don't have time read wall of AI generated text" ([#5023](https://github.com/Xpra-org/xpra/pull/5023#issuecomment-5428576758)). |

His overall assessment: "the findings are almost all valid (if not always
important), but the implementation of the fixes not so much" (#5037). The
symptom is usually real; the way of fixing it is what a review questions.

When the maintainer accepts, changes or refuses a patch of this fork, or
comments on one, the constraint or the example is added here in the same work,
with its source. An upstream refresh does this for every case which upstream
took, replaced or fixed in its own way.

### What a narrowed patch looks like

Patches of this fork which the maintainer accepted after they were narrowed:

| Patch | Before | Accepted | What was removed |
| --- | --- | --- | --- |
| Logging on exit by a signal ([#5186](https://github.com/Xpra-org/xpra/pull/5186)) | +3/-1, a test of 89 lines | +1/-1, a test of 14 lines | The own message; following the rule "do not log from the handler" remained. |
| Window factory metadata in Cython ([#5192](https://github.com/Xpra-org/xpra/pull/5192)) | +4/-2, a new test file of 44 lines | +3/-2, 7 lines in an existing module | The separate test file. |
| Closing the signal watcher's pipe ([#5161](https://github.com/Xpra-org/xpra/pull/5161)) | closing the pipe, collecting the status, waiting after SIGKILL | only the proven part | The paths without a proven origin. |
| Sending the disconnection when the server stops ([#5166](https://github.com/Xpra-org/xpra/pull/5166)) | three paths | the first one ("Nice catch!") | The two paths whose danger was not proven on real sockets. |
| Doubled scrolling in the GTK client ([#5183](https://github.com/Xpra-org/xpra/pull/5183)) | +46/-7, a native test of 450 lines | the minimal variant | Everything except the missing fallback of the first step. |
| Catching errors of packet handlers ([#5155](https://github.com/Xpra-org/xpra/pull/5155)) | catching, a lock, a limiter, counters | the rest | The limiter and the counters, which an upstream policy replaced (`72158ce577`). |

A narrowed patch can still be refused: a lock around the encoder registry
([#5218](https://github.com/Xpra-org/xpra/pull/5218)) was +8/-3, but a lock on
a hot path (M2). A small size does not outweigh a constraint of the canon.

### What the maintainer added to the patches which he took

He commits patches of this fork himself ([#5038](https://github.com/Xpra-org/xpra/issues/5038)). What he had to
add or do differently is what our review had missed. A review looks for the same in every case:

| Our patch | His version | What to look for |
| --- | --- | --- |
| The states of Wayland windows | `24f5e0b1e2` also reads the state from `window-map`, and does nothing for packets without a state | The other packets which carry the same information, and other clients, here HTML5 |
| Windows which a client does not show | `550cee6ed9` also resumes them for readonly clients, and suspends the subsurfaces | Readonly clients, and every source which paints into the window |
| Isolated helpers | `858d920dc9` has one helper for the flags, which also covers the fallbacks and macOS | One owner instead of two changed callers; the other platforms |
| The Wayland keyboard released before the compositor | `80852732e3` also keeps `focus()` from using the seat after the cleanup, which crashed in the same way | Every other use of the object after its cleanup, not only the order of the cleanup |
| The screen of `xpra top` | `525929d581` also quits if curses does not start | What becomes of an error which is now raised in another thread |
| The end by a signal | `e135af4499` lets the main loop run between the two halves of the end, which solved one of our cases, and another one for every transport except QUIC | A common cause behind several cases |
| Lost repaints of the client | `15520c9762` records the region again in the place where it is painted, without a new signature | The local change instead of a wider one |
| Pointer events for subsurfaces | `37bc4a0bb4` keeps the pointer on its surface while a button is held down or a constraint is active, and leaves out that the clients send the position as a property | What a drag and a pointer lock need; and for the reader of his version: its tests call the device directly, so run the real client |
| Subsurfaces painted by the server | `de3f8b140c` only blends the children which need it, the others keep their own stream | Whether a solution takes something away from the cases which were right before |
| Floats in `xpra info` over QUIC | `180eb266ae` and `1a6647a871` round the values where they are sent | The same |

## Develop a case

This is the order for a new case and for every change of an existing one.

1. **Prove the defect.** Decide under
   [test ownership and defects](../../../AGENTS.md#test-ownership-and-defects)
   whether it may be fixed. Without a failure which really happened no product
   code is written: a gate or a test which failed because of it, an error in
   the log of a run, or a live test which reproduces it. Record how it was
   caught and who meets it. A check which observes what the user gets, and
   fails without the change, stays as the gate of the case.
2. **Understand the place.** Answer the questions of criteria B, C and D for
   the current code before choosing a solution: the owner, the callers and
   consumers, the existing mechanism, the maintainer's history and what he has
   said about this code, a fix which upstream may already have, and the
   neighboring paths.
3. **Choose the solution.** Compare the plausible variants, and take the
   smallest coherent one at the owner by the
   [order of priorities](#order-of-priorities). Note the rejected ones with
   the reason. A wider repair needs a causal explanation, and a second fix its
   own case. A material change of the design later repeats this step for what it
   affects.
4. **Implement** the change with the smallest regression, in the case's single
   commit ([`case-commits.md`](case-commits.md#everyday-operations)). A new
   case starts with `case-new`, which creates its directory.
5. **Judge the result, not the plan.** Re-read the complete diff in its
   surrounding code as if for the first time, as the one commit which would be
   offered to upstream: split it into parts, give the verdicts A to E, judge
   every test and [the case as a whole](#the-case-as-a-whole). Every part must
   end with "keep" or with "narrow, divergence" already carried out; otherwise
   correct it and repeat this step.
6. **Check** by [the checks of one case](validation.md#checks-of-one-case),
   and finish the README: it describes the result of step 5.

Keep the verdicts in the session's notes while working. They do not outlive the
session, so everything which a reviewer or a later reader needs goes into the
README: the evidence of necessity, the owner, the precedent, the rejected
variants and the known divergences. A case at this point is **ready for
review**. The author's own verdicts are input for the review, not a replacement
of it.

## Review a case

A review has two stages, so that they can be done at different times and by
different agents. The operator's order names the case and starts a stage; an
order which covers both stages, or several cases, is carried out to its end
without asking again. Stage 2 of a case starts when the questions of its stage 1
are answered.

| Work | Who does it | Order |
| --- | --- | --- |
| Stage 1, judge | a new subagent with a clean context for each case, on Fable 5.2 with extra high effort | in parallel, at most three cases at once; the next batch starts when the reports of this one are complete |
| Reading the reports, questions to the operator | the main thread, the session which talks to the operator | one case after the other, in the order of the list |
| Stage 2, implement | the main thread | strictly one case after the other, each one finished before the next starts |

### The list of cases

A review of several cases has one temporary file in the git-ignored `local/` of the
main checkout, for example `local/xpra-case-review-20270101.md`. The main thread
writes it before stage 1: the cases in their order, a table with the state of both
stages, hints where to look, and for every case an empty block for its result:

```markdown
<!-- stage1:<slug>:begin -->
<!-- stage1:<slug>:end -->
```

Several subagents write to this file at the same time, so none of them edits it
directly. Each one writes its text to a file of its own, and this command puts it into
the block of its case, under a lock and without touching the other blocks. Give
absolute paths:

```bash
make -C fork-maintenance case-review-result CASE=<slug> LIST=<list> TEXT=<text>
```

The block has the table of parts with verdicts and outcomes, the verdicts on tests and
live checks, the proposals, the questions, the findings outside the case, what was not
checked, and the path of the [review record](#the-review-record), which stays the
complete result. The states in the table are changed by the main thread only. The file
goes when every case is reviewed and its conclusions are in the session record.

### Stage 1: judge

The code, the tests and the README on `develop` are the same after this stage
as before it.

**Who judges.** The main thread starts one new subagent for each case and does
not judge the case itself: whoever wrote a case, or followed its development,
repeats its own reasons.

- The model is Fable 5.2 (`claude-fable-5-2`, `fable` in the agent tool) with
  extra high effort. This is one level with two names: "Extra" in the
  application and its chats, `xhigh` in the agent tool and the CLI. Set both
  explicitly. When they are not available, tell the operator; do not take
  another model or level instead.
- The context is clean: no fork of the current session, and no subagent which
  has already worked on the case. The task names the case, this runbook, the
  path of the record and the limits which the operator has set. It contains no
  verdict or expected result of the main thread; a hint where to look is marked
  as a hint. A reviewer does not use the results of the others.
- **The rules are read first.** The task orders the subagent, as its first step and before
  it looks at the code of the case, to read the root `AGENTS.md` and this runbook
  completely, and to carry out every step of stage 1 by them: the parts, the five
  criteria with their verdicts, the outcome table, the constraints M1 to M12, the tests,
  the live checks and the case as a whole. What is judged, and how, is defined here
  only; the task does not retell or shorten it, and hints do not limit it. The documents
  linked here are read where a step needs them.
- The record names the rules which were read, with the commit of `develop` they were
  read at. A review without this, or with a step or a verdict missing, is not accepted:
  the main thread sends it back to the same subagent.
- It only reads in the main checkout, and changes something only in
  [an own worktree](#a-worktree-for-changes).
- The subagent carries out the steps below, writes the
  [review record](#the-review-record) and returns the results: the outcome of
  each part, the proposals, the questions to the operator, and the path of the
  record. It also puts them into [the list](#the-list-of-cases).
- The main thread checks that the record is complete, that the tree is
  unchanged and that no worktree or branch of the reviewer is left, and passes
  the questions and the recommended result to the operator. It does not change a verdict silently: an objection goes into the
  record as its own, next to the verdict.

1. **Entry.** Product paths are clean (`isolated-start-check`). Record the
   `develop` SHA, the commit of the case, the embedded base and the size of the
   production and of the test diff. Read the whole case commit (`case-show`),
   its README and `case.toml`, what the maintainer has said about this case or
   this code, and the history of the touched files since then.
2. **Scenario.** Name the live profile, the phase and the visible result. List
   the live checks which belong to the case, and mark those which are bound to
   the implementation. When the README names no profile, find it in
   `fork-maintenance/infra/live/` and in the session records; when there is
   none, say so and judge the necessity by the recorded failures.
3. **Parts.** Split the production diff: part, files, lines, which behavior it
   changes. The lines of the parts add up to the diff.
4. **Verdicts.** A to E for every part, with evidence and references, and the
   outcome from the table.
5. **Tests, live checks and the whole.** A verdict for each test and live
   check, and the points of [the case as a whole](#the-case-as-a-whole).
6. **Links in the stack.** Which cases depend on this one or share its files,
   and what each proposal would require of them.
7. **Proposals.** One for every part whose outcome is not "keep": what to do,
   where, what replaces it, the expected size, the risk for the scenario, and
   how it is checked. When a part has two really different ways, describe both
   and recommend one; never more than two.
8. **Plan for stage 2**: the ordered steps and the expected final size.
9. **Exit.** Close the review record and put the result into the list. Then
   remove the [worktree](#a-worktree-for-changes) with everything which was
   changed for a diagnostic run.

When there is nothing to object to, write exactly that. Do not invent problems
for the sake of a report. A defect found only by reading the code does not
enter the plan as a fix; the live test which must reproduce it does.

### A worktree for changes

In the main checkout the subagent only reads. For an ablation or another diagnostic
change it makes an own temporary worktree; this needs no further permission of the
operator:

```bash
git worktree add -b review/<slug> /home/agents/git/worktrees/review-<slug> develop
```

The [rules for worktrees](worktrees.md) hold in it. Nothing of it is pushed or brought
into `develop`. Its results disappear with it, so the lines, numbers and pictures which
carry a verdict are copied to the record first. When the record is complete and the
result is in the list, the subagent runs `workspace-clean` in the worktree and then, in
the main checkout, removes its own worktree and branch, and no others:

```bash
git worktree remove /home/agents/git/worktrees/review-<slug>
git branch -D review/<slug>
```

### What the reviewer decides and what is asked

The reviewer decides by the rules and records each decision with the rule which
decided it. A question goes to the operator only for one of these:

- **a choice**: at least two variants which solve the same task and pass the
  priorities and the criteria equally well, while the rules do not choose
  between them. The question contains the variants, the difference, and what
  each changes in the plan. A variant which the rules rate lower is a rejected
  one, not an alternative;
- **necessity which cannot be established** (`A-unknown`), with what prevents
  it and what would establish it;
- **material which a justified design needs and which cannot be reached**, for
  example a discussion which is not available offline;
- **in stage 2, a verdict of stage 1 which no longer holds**. It holds back
  only its own proposal; the others are carried out.

A request to approve the only solution is not a question and is not asked. In
particular, without asking:

- a part with the verdict `A-none` is proposed for removal; the operator can
  keep it by rejecting that item;
- the slug of a case does not change because its content was narrowed; its
  title and commit subject are brought in line with what it does.

The operator is told only these questions, or one line that there are none, and
the recommended result. The review itself is in the record and is not retold.

An order to start stage 2 means that the proposals are accepted as recorded,
except for those which the operator has rejected or changed.

### Diagnostic runs

A run is made to establish verdict A, not for general confidence. These rules
hold for every ablation: in a review, in development, in stage 2 and in an
upstream refresh.

- It is needed when the records and the upstream path leave verdict A open.
  Parts which can be tested together are removed in one ablation.
- It is not started when it cannot tell the outcomes apart: the profile fails
  on a check bound to the implementation before the visible result, or cases
  higher in the stack do not apply without the part. Record that in one line. It
  is a fact about the links, not a proof of necessity.
- The runners test committed `HEAD`. Record `git rev-parse HEAD` immediately
  before each ablation. Remove the production hunks of the part, or of the
  whole case, with a fixup and `develop-squash`. The tests of the case and its
  directory stay: a live profile may take its input from there. The live server
  image runs a few unit modules while it is built (`Containerfile`); mark the
  tests of the removed part there with `@unittest.skip` in the same fixup, or
  the image does not build and no scenario runs. A case which
  owns no test, no live input and no dependent can be removed with `case-drop`
  instead. For the unit tests, the ablation of a whole case is
  `PATCH_MODE=tests-only`. In stage 1 of a review the ablation is made in the
  [worktree of the reviewer](#a-worktree-for-changes), never in the main checkout.
- A change of the harness which a run needs, for example to force an order of
  events, is uncommitted control work. Name it in the record; at the exit take
  it back, or make it a proposal.
- Only the focused tests and the live profiles of this case run, with the
  standalone builds which the profile needs; no full legs. When the case names no profile
  and none follows from the code it changes, one walk over the live set without
  the case is the ablation. This is not a partial-stack run: the stack is
  changed in `develop` first, and every run then uses `STACK=develop` on both
  endpoints. The result is a negative control and accepts nothing.
- Record for every run: what was removed, the run's name, the result, and the
  verdict it gave.
- Make no other commit while an ablation is applied. Afterwards return the
  branch to the value recorded before it (`git reset --keep <recorded SHA>`,
  which keeps uncommitted control work) and compare `git rev-parse HEAD` with
  it. Nothing of an ablation is pushed.

### Stage 2: implement

1. **Entry.** Product paths are clean, and the commit of the case still has the
   diff which stage 1 judged: `git range-diff <recorded commit>^! <current
   commit>^!` shows no change. The SHA itself changes whenever an earlier case
   is rewritten. If the diff or the code around it changed, re-read the
   affected places and record what changed.
2. **Recheck.** Re-read the code which each accepted proposal refers to, and
   confirm the verdicts behind it. When they do not hold, record the
   difference, leave that proposal until the operator has answered, and carry
   out the others.
3. **Change**, one proposal at a time: edit, fixup, `develop-squash`,
   `case-check`, the nearest focused test. A part which becomes its own case
   goes through `case-new`, a retired case through `case-drop`.
4. **Tests and live checks** follow their verdicts. The control still works:
   `PATCH_MODE=tests-only` fails for the behavioral reason. Every changed line
   of an upstream test still meets
   [its rule](../../../AGENTS.md#upstream-tests).
5. **Keep the stack consistent.** No step leaves another case broken or
   described wrongly.
   - Code and tests of cases which depend on the change are adapted minimally,
     each in its own commit, so that they apply and behave as before. Several
     affected cases are handled strictly in stack order, and each one passes its
     `case-check` and nearest tests before the next.
   - Documents of those cases which became wrong are corrected in the same
     work, and only what became wrong: their own review is separate. The
     contract, the guides and the runbooks are corrected there too. This is
     control work: it is kept apart for each case, and committed as the operator
     has ordered ([authority](case-commits.md#commit-authority)).
6. **Check** by [the checks of one case](validation.md#checks-of-one-case).
7. **Documents.** The README and `case.toml` describe the result, and the
   record receives what was done, the size before and after, the runs and the
   divergences. When nothing of the review is left to do, the README gets
   [its mark](#the-mark-in-the-readme).
8. **Report** to the operator. A push follows its own
   [authority](publish-develop.md#authority) and
   [gate](publish-develop.md#no-known-defect-is-left-behind).

When the scenario does not pass, find the cause, fix it under the rule of
[the live loop](live-tests.md#the-live-loop-fix-and-continue-then-one-complete-pass)
and run that profile again; the walk over the whole set belongs to the
acceptance of the series.
When the accepted solution itself is the cause, return that part to its previous
state, record "not feasible" with the evidence, and carry out the rest. Do not
invent a third solution at this stage.

Stage 2 does not carry out what was rejected or not judged, does not improve
beyond the plan, does not repair upstream tests, and does not touch other cases
except for the adaptation above. A defect which showed itself on the way is not
"beyond the plan": it is fixed under
[its rule](../../../AGENTS.md#a-defect-which-showed-itself-is-fixed).

A case is **reviewed** when stage 2 is finished, when stage 1 ended with "keep"
for everything, or when every proposal has a recorded decision and none remains
to be carried out. The acceptance of the whole stack is a separate step which
[`validation.md`](validation.md) defines.

### The mark in the README

As the last step of a review, the main thread adds the line
[`Second review passed`](case-documentation.md#required-structure-and-depth) with the
date and the embedded base to the README of the case, and sets the state in
[the list](#the-list-of-cases). This is control work of this case.

- It is written when the case is **reviewed** as defined above and the checks of step 6
  have passed, also when stage 1 ended with "keep" for everything and there was no
  stage 2. It is not written after stage 1 alone while a proposal or a question is open,
  and never by the subagent.
- It says nothing about the acceptance of the whole stack.
- A later change of the product code or the tests of the case removes the line in the
  same work, until the case is reviewed again. A rebase which leaves the diff unchanged
  does not.
- A new review replaces the line; there is no list of earlier ones.
- A retired case has no README and needs no mark.

### The review record

The record is one file per case, `work/<session>/notes/<slug>.md` in the main checkout
([session layout](session-close.md#session-identity-and-working-area)), unless
the operator names another place. A review which waits for the operator or for
its second stage is a paused task. Its notes are lost when any session is
closed, so before a close which comes before stage 2 the result of stage 1 goes
into the [session record](session-close.md#write-the-session-record): the table
of parts, the proposals, the plan and the open questions. Stage 2 then starts
from that record. After stage 2 the lasting reasons are in the README and the
conclusions in the session record.

Stage 1 is closed only when the record is sufficient by itself: the operator and
the agent of stage 2 see everything that was found and decided without the chat
or the history of the session. A summary in the chat is not a record. It always
contains:

- all findings, also the incidental ones and those without a proposal;
- what was read completely, what only in outline, what was not read, and what
  no run has checked;
- every decision taken without a question, with its rule;
- the questions, the operator's answers, and what they changed;
- the result of stage 1: date, `develop` SHA, accepted decisions with their
  reasons, and what stays open.

Update it after every exchange with the operator about this case, not once at
the end. Use this outline and leave out what does not apply:

```markdown
# <slug>

Commit, `develop` and base at entry. Size: production +N/-M, K files; tests +N/-M.

## Stage 1
### Scenario
### What was read, and the limits of this review
### Parts
| Part | Files | Lines | What it changes | A | B | C | D | E | Outcome |
### Reasons for each verdict
### The maintainer's remarks: what still holds for the current code
### Diagnostic runs
| Run | Removed | Result | Conclusion |
### Tests and live checks
| Test or check | Verdict | Reason |
### Links in the stack
### Proposals
### Plan for stage 2 and expected size
### Known divergences from the canon
### Decided by the rules, without a question
### Questions to the operator, and the answers
### Result of stage 1

## Decisions of the operator
| Proposal | Decision | Comment |

## Stage 2
### Recheck
### What was done
### Checks
| Run | Mode | Result |
### Result: size before and after, divergences, what was not feasible
```
