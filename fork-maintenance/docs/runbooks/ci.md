# Run The Fork GitHub Workflows

## Boundary

GitHub Actions is only a hosted launcher for the tracked container automation.
The executable workflows are `.github/workflows/develop.yml`,
`.github/workflows/master-sync.yml`, and
`.github/workflows/standalone-release.yml`. The develop workflow runs for pushes
to any branch, not for tags, on `ubuntu-26.04` with a six-hour job timeout. Its fixed matrix
contains `full`, `full-cython`, and `full-no-compat`. Each matrix job checks out
full history without persisting credentials, exports its leg as
`XPRA_CI_TARGET`, and calls the same command:

```bash
make -C fork-maintenance ci-upstream-tests
```

The hosted preflight requires that checkout to remain clean at its exact
`GITHUB_SHA` before it reads any queue or runner input.

The matrix uses `max-parallel: 3` and `fail-fast: false`, so all available jobs
start concurrently and one failed leg does not cancel the other two. Do not add
apt, Podman, Python, patch, retry, skip, dynamic test discovery, or test commands
to the YAML. Apart from the exact three-value fan-out, add or change behavior in
a public Make target and its Python helper, then keep the workflow command
unchanged.

The master-sync workflow is a separate write-scoped launcher. It runs every 12
hours or by operator dispatch and calls only
`make -C fork-maintenance ci-master-sync`. Its exact remote-master contract and
manual launch are documented in [`master-sync.md`](master-sync.md). It does
not run tests or change `develop`.

The same workflow tests the executables. Every job checks out the full history and
gets no token of GitHub. One job for each distribution and architecture, on
`ubuntu-26.04` or `ubuntu-26.04-arm`, builds the executable twice and runs every
scenario which needs no GPU:

```bash
make -C fork-maintenance ci-standalone-test
```

After these have passed, two kinds of jobs take the executables. One for each of them
repeats the scenarios with [little of a processor](standalone.md#throttled-checks) for
each container, and one for each [live test which needs no GPU](live-tests.md#the-gates-which-need-no-gpu),
on both architectures, runs it:

```bash
make -C fork-maintenance ci-standalone-throttled
make -C fork-maintenance ci-live-test
```

The release workflow is manual-only and runs from `develop`. It runs no tests, so it is started only when
[a release is possible](validation.md#when-a-release-is-possible). One
read-only job for each distribution and architecture builds, and after all of
them the publishing job takes the four builds:

```bash
make -C fork-maintenance ci-standalone-build
make -C fork-maintenance ci-standalone-release
```

The jobs of both workflows restore the cache of downloads before their
command and save it afterwards, also when they fail:
`make -C fork-maintenance ci-downloads-finish` drops what is not used any more and
names the content. A last job deletes the superseded caches with
`make -C fork-maintenance ci-downloads-clean`. See the
[standalone runbook](standalone.md#downloads-which-github-keeps-between-the-runs).

"Re-run failed jobs" on GitHub keeps the build of a job which has passed. What
the publication may create and delete is defined in the [standalone runbook](standalone.md#publish).

The hosted develop test entry point does not call `ci-layout-check`. GitHub has
already selected this workflow, so the publication audit must never prevent the
actual upstream tests from starting.

If CI stops in `ci-prepare` before `ci_target=` appears, treat it as a pre-test
control-plane failure. After changing only that guard, run its narrow unit test
and reproduce `ci-prepare` with the GitHub environment variables. Do not spend
the three-leg container matrix on that verification when the exact frozen fork
source commit, selection digests, image inputs, entrypoint, and test commands
did not change; the matrix has no coverage of a guard that has already returned.

The CI target uses the checkout's cached `origin/master` only to locate the
merge base already embedded in the pushed branch. It freezes that exact commit
without querying moving live master refs, validates `XPRA_CI_TARGET`, the
selection, and the source bundle before building or verifying the input-keyed,
label-verified Ubuntu 26.04 container image, applies the frozen diffs of all
case commits of `STACK=develop` from the pushed checkout (see
[`case-commits.md`](case-commits.md#runners)), and runs exactly one of these
upstream-authored unit-test modes:

1. `full`;
2. `full-cython`;
3. `full-no-compat`.

The three matrix jobs run on independent hosted runners in parallel. An
unexplained failure stops only its job because matrix fail-fast is disabled.
Container output goes directly to the corresponding Actions log. Each hosted
job owns its timeout and cancellation; disposable test containers use
`podman run --rm`. When the input-keyed image is absent, the foreground CI image
helper streams the tracked build inputs directly to Podman and creates no
`.ci-image.*` host context; it then verifies the resulting immutable image ID
and labels. The foreground test selection uses exact
`.foreground-payload{,.owner.json}` staging under retained
`.foreground-payload.lock`; image creation and immutable-ID handoff use retained
`image-builds/.image-cache.lock`. Any interrupted marker-backed payload is
recovered only by a later foreground invocation and blocks cycle cleanup.

The local publication audit and hosted job both keep the source commit already
embedded in `develop`, even if a master ref advances later. Neither ordinary
testing nor publication requires live fork/canonical equality or a new rebase.
The hosted job does not add an `upstream` remote and never fetches, syncs,
switches, merges, or rebases after `actions/checkout`. If the operator chooses
to adapt the case commits to a different upstream base, that is a separate
local refresh cycle; CI cannot and must not select or rewrite the base.

## Disabled upstream workflows

GitHub executes YAML only below `.github/workflows/`. To avoid editing upstream
logic and to let Git rename detection carry upstream changes across rebases,
each canonical workflow is relocated without content changes to the same
relative filename below `.github/upstream-workflows/`.

During every explicit upstream-refresh rebase:

1. resolve rename/modify conflicts by preserving the new upstream bytes at the
   disabled destination;
2. relocate every newly added upstream `.yml` or `.yaml` workflow;
3. remove a disabled file only when the newly selected source no longer contains its
   source;
4. leave only `develop.yml`, `master-sync.yml`, and `standalone-release.yml` in the
   executable directory;
5. run:

```bash
make -C fork-maintenance ci-layout-check
make -C fork-maintenance check
```

`ci-layout-check` compares every disabled file byte-for-byte with the source
boundary embedded in current `develop`, rejects missing or extra files, and
verifies all exact thin fork workflows. It performs no fetch or freshness
check. Never adapt or clean up the disabled copies; they are relocated
canonical inputs, not fork templates.

## Action pins

Every `uses:` reference in the executable fork workflows is a full 40-character
commit SHA. Put the corresponding release immediately after it as an inline
comment. The current checkout pin is:

```yaml
uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1  # v7.0.1
```

Before changing a pin, inspect the latest release in the action's official
GitHub repository and resolve that exact tag from the official Git remote, for
example:

```bash
git ls-remote --tags https://github.com/actions/checkout.git \
  refs/tags/v7.0.1 refs/tags/v7.0.1^{}
```

Record only the reviewed release commit, update the version comment and the CI
layout checker together, and rerun the offline checks. A moving major tag such
as `@v7`, a branch, or an unversioned SHA comment is forbidden.

## Local reproduction

Each hosted matrix leg can be reproduced from any branch with Git, Python, GNU
Make, Podman, and network access:

```bash
XPRA_CI_TARGET=full make -C fork-maintenance ci-upstream-tests
XPRA_CI_TARGET=full-cython make -C fork-maintenance ci-upstream-tests
XPRA_CI_TARGET=full-no-compat make -C fork-maintenance ci-upstream-tests
```

Each invocation deliberately runs one heavy leg and may build the container
image. For ordinary case acceptance use the named `test-start`/`test-wait`
lifecycle from [`upstream-tests.md`](upstream-tests.md); the CI foreground
target is not durable local evidence.

Do not invoke `ci-standalone-*` or `ci-live-test` as local reproduction: they refuse to run outside of their
workflow. Reproduce a build or a check with the named `standalone-start` and
`standalone-check` jobs, and a live test with `live-without-gpu`.

## Live tests

Live tests run on GitHub only through `ci-live-test`. Its
matrix must hold exactly `WITHOUT_GPU_GATES` of `infra/live/profiles.py`: every
gate which can run without a GPU, on both architectures. `ci-layout-check` compares them. The gates whose client uses the GPU stay local: a hosted
runner has no render node, no GPU and no hardware encoder.

They do not replace the complete live suite with a GPU, which every case change
and every release needs here. Never call another `live-*` target from CI, and
report the local suite separately from the hosted results.

One complete green run on GitHub, on the final code, is enough. Do not start a
hosted run again to look for a test which passes only sometimes: that is done
here, with [`live-without-gpu CPUS=4`](worktrees.md#fewer-processors), as many
processors as a hosted runner has, three passes of the set in a row. A test which failed on GitHub is still
explained and fixed; a pass of a later run explains nothing.
