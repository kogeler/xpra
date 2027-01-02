# Work In A Branch Or In A Worktree

This is the one place which describes branches, worktrees and tests which run
at the same time. The other documents only link here.

## Rules

- **Work in `develop` in the main checkout.** Create a branch or a worktree only when the
  operator explicitly asks for it. Nothing else is a reason: not a taken checkout, a
  long test or a large change. Ask the operator then. The one standing permission is the
  temporary worktree of a reviewer ([rule](case-review.md#a-worktree-for-changes)).
- One checkout has one agent; only reviewers who read may share the main checkout. A
  worktree which the operator has asked for is in
  `/home/agents/git/worktrees/<name>`.
- Never clone the repository to work or to test in the clone. A worktree shares
  the refs and the objects, a clone does not, and its results belong to nobody.
- The commits of every branch follow the same model as those of `develop`:
  control commits and exactly one commit per case, without merge commits
  ([model](case-commits.md#model)).
- Every check and every test uses the committed `HEAD` of the current branch.
  They refuse `master` and a detached `HEAD`.
- A branch reaches `develop` only as
  [described below](#bring-a-branch-into-develop). The operator orders the last
  step, and every push.
- GitHub CI runs for every branch which is pushed. An own branch is published only when
  the operator asks for it. A green CI does not replace the local acceptance.
- An upstream refresh runs on `develop`, or in an own branch when the operator has
  explicitly asked for a branch before it
  ([steps](#refresh-in-an-own-branch)). It runs while no other checkout runs a test: it
  moves the shared `master`. Afterwards every other branch is rebased onto the
  refreshed one; until then `patch-start-check` refuses it.
- When its branch is merged, the agent removes its containers and images with
  `workspace-clean`, then its worktree and its branch. It never touches those of
  others.

These commands belong to `develop` itself and refuse another branch: `ci-master-sync`
and the standalone release. `develop-rebase` rebases the current branch, whatever its
name is.
`STACK=develop` is the name of the queue with all cases, not a branch: it is the
same in every branch.

## Settle the unmerged branches first

Before a rebase onto upstream and before the validation of a release, no branch may be
left whose fate is unknown. Work which waits in a branch is otherwise missing from the
release, and the whole acceptance has to be repeated.

1. List them:

   ```bash
   git branch --all --no-merged develop
   git worktree list
   ```

2. Read each branch, and tell the operator its name, what it changes and what has been
   tested. Ask for each one: merge, keep out, or delete. An assumption is no answer, also
   when a branch looks unrelated or belongs to another session.
3. Start only when every branch has an answer. [Bring](#bring-a-branch-into-develop) into
   `develop` what belongs in, without an acceptance of its own.
4. Run one complete acceptance on the result.

## Start

Only on an explicit request of the operator, or as a
[reviewer](case-review.md#a-worktree-for-changes):

```bash
git worktree add -b <branch> /home/agents/git/worktrees/<name> develop
cd /home/agents/git/worktrees/<name>
make -C fork-maintenance dev-venv
make -C fork-maintenance isolated-start-check
```

Take a commit of `develop` as the base whose case commits have their directories:
`stack-check STACK=develop` shows it. Case code can be committed before its control
commit, and until then `develop` is not a usable base.

Each checkout has its own `.artifacts/`: jobs, locks, results, caches and the
development environment. The [knowledge base](session-close.md) is the only
exception: there is one, in the main checkout, and every checkout reads and writes
that one. Its writers lock each other out.

## Tests at the same time

Several checkouts can run any tests at once, also with equal `RUN` names. Podman is
shared by all of them, so every object of a test belongs to one checkout:

- `tools/workspace.py` gives each checkout an identity: the first 12 characters of
  the SHA-256 of its full path. Do not move a checkout while it has objects.
- Every container, network and image has the label
  `io.xpra.fork-maintenance.workspace` with this identity, and
  `io.xpra.fork-maintenance.stand` with the name of the stand. The stands find,
  collect and remove only objects with their own identity.
- Names of containers and networks are random. `RUN` is the name of the job inside
  of its checkout, and a label.
- An image is used by the ID which its own build returned. Its tag has the identity
  too. The layers are shared, so a second checkout does not build them again.
- A live job takes the image which its checkout has already built from the same
  inputs and the same base image. The layer cache alone could return another ID when
  two checkouts build at the same time, and the members of a suite need equal images.
- `tools/workspace.py` is the only module which creates Podman objects.
  `tools/test_workspace.py` finds every other place which tries to.

Inside of one checkout run one live suite at a time: a second one refuses while the
first one starts or collects a member. Use another worktree for it.

The compiler cache of the upstream tests is shared on purpose: `ccache` is made for
concurrent use.

CPU and GPU are shared freely, without a queue. A test which fails only because of
the load of a neighbour is a defect of this test: it has to wait for an event, not
for a time which happens to be enough. Do not answer such a failure with another run.

### Fewer processors

`CPUS=<n>` gives a live job, or a whole live suite, that number of processors and no
more. This is how a hosted runner is reproduced:

```bash
make -C fork-maintenance live-without-gpu STACK=develop RUN=<name> CPUS=4 \
  STANDALONE_SERVER_RUN=<build> STANDALONE_CLIENT_RUN=<build>
```

The processors are taken from those which no other such job has. Locks in
`/run/user/<uid>/` hold them until the last process of the job ends, however it ends.
When too few are free, the job refuses at once and does not wait. Jobs without `CPUS`
take none, and may run on the same processors. A live suite with `CPUS` runs one test at a
time, unless `JOBS=<n>` says otherwise: several would share these processors.

## What a checkout leaves behind

```bash
make -C fork-maintenance workspace-list      # the objects of this checkout
make -C fork-maintenance workspace-clean     # remove those which no job owns
make -C fork-maintenance workspace-orphans   # main checkout only
```

`workspace-clean` keeps the containers and networks of each job which is not removed
yet, and all images while there is such a job. It removes the images of collected
builds as well, so later checks of these builds are not possible: run it at the end of
the task. Clean before you delete the worktree.

`workspace-orphans` removes the objects of checkouts which `git worktree list` does not
know any more. It leaves a checkout alone which still has a running container, and
names it.

## Refresh in an own branch

Only when the operator has explicitly asked for a branch before the refresh. Then
`develop` stays as it is, usable and published, until the new base is accepted.

1. [Settle](#settle-the-unmerged-branches-first) the other branches, then make the branch
   from the tip of `develop`, in the main checkout or in a worktree of its own.
2. Do the whole [refresh](upstream-refresh.md) there. Where it says `develop`, the
   branch is meant.
3. Commit nothing to `develop` meanwhile. Its new commits would be missing in the branch,
   and `land-check` refuses it then.
4. Accept the branch: the complete local [acceptance](validation.md#final-acceptance-phase),
   and a complete green CI of the branch on GitHub, both for its final commit. The push of
   the branch needs the order of the operator, like every push.

   ```bash
   gh run list --repo kogeler/xpra --workflow develop.yml --commit "$(git rev-parse <branch>)"
   ```
5. [Bring](#bring-a-branch-into-develop) it into `develop`. The commit is the same, so
   neither acceptance is repeated: the green CI of the branch
   [counts for `develop`](validation.md#when-a-release-is-possible).

## Bring a branch into develop

1. Rebase it when `develop` has got other commits since, also when its history was
   rewritten. A branch which has itself rewritten commits of an unchanged `develop`, by a
   refresh or by a change of a case, is not rebased:

   ```bash
   git -c commit.gpgsign=false rebase --onto develop <old-base> <branch>
   ```

2. Repeat the acceptance which the change needs
   ([validation](validation.md)). Results of the code before the rebase do not count.
   Before a refresh or a release this is the one acceptance of the whole `develop`,
   after step 4. A branch with a refresh brings its own
   ([steps](#refresh-in-an-own-branch)).
3. `make -C fork-maintenance land-check` requires a valid history without merge
   commits, a clean checkout, and that no commit of `develop` is lost. It prints how the
   branch gets there as `history`:
   - `fast-forward`: the branch stands on top of `develop`;
   - `rewritten`: the branch had every commit of the present `develop` before it rewrote
     them, which its reflog proves. `removed_cases` names the cases which it does not have
     any more. Each of them must have been retired on purpose.
4. On the order of the operator, in the main checkout, which has to be clean and on
   `develop`, by that answer:

   ```bash
   git merge --ff-only <branch>      # fast-forward
   git reset --keep <branch>         # rewritten; note the old tip of develop first
   ```

   After `rewritten`, a published `develop` needs a push with
   [an exact lease](publish-develop.md#explicit-publication).

5. `workspace-clean`, then close the session, then:

   ```bash
   git worktree remove /home/agents/git/worktrees/<name>
   git branch -d <branch>
   ```
