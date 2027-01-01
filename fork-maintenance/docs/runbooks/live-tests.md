# Run Direct Xpra And Physical-GPU Tests

Use [`validation.md`](validation.md) to schedule these fixed positive gates.
During development, start the live loop below after the nearest focused/native
checks; all three full upstream suites are not a prerequisite. Final acceptance
requires one complete pass of all current full-stack results after
candidate freeze. Never rerun the whole set just to test a fix: follow
[the live loop](#the-live-loop-fix-and-continue-then-one-complete-pass).

## Preconditions

Follow the canonical
[runtime acceptance rule](validation.md#runtime-acceptance-represents-the-shipped-product).
Before starting live work, build the executables of the complete stack for Ubuntu
26.04 and Debian 13 ([standalone runbook](standalone.md#build)) and select these
exact results (shell exports apply to every example below):

```bash
export STANDALONE_SERVER_RUN=<collected-ubuntu-build>
export STANDALONE_CLIENT_RUN=<collected-debian-build>
```

Live input freeze rejects a missing or failed build, one for another distribution,
one which was not made from the current product, and changed files. The runtime
images have only the documented APT packages of the role and the fixtures;
nothing of Xpra is compiled or installed there. The ordinary user puts the
executable into the home directory and starts it, as any user does. The harness
compares the executable and every unpacked file with the manifest of the build,
imports the required codec, security and backend modules, and records their
digests for each scenario. Collection checks these records again against the
frozen build.
After peer exit and the independent product-child reaping checks, the harness
stops its own desktop log writers before final artifact transfer. Fixture PIDs
and birth times are captured at desktop startup and signalled through verified
pidfds; all captured writers must exit. An exited helper zombie cannot write,
but this fixture quiescence never waives Xpra's stricter direct-child wait.
Complete final logs remain subject to the unchanged streaming integrity check;
do not retry a changing log or relax that boundary to conceal an active writer.
H.264 additionally requires actual default errno decode-filter installation,
context creation and frames after installation, plus physical filtered decode
and cleanup probes. A prefilter self-test cannot satisfy those assertions.
The separately named [injected-recovery scenario](#permanent-decoder-loss-recovery) is not a positive
H.264 decoder result and cannot replace its uninjected sibling.

Create the development environment, which the live runner uses to analyze
pictures:

```bash
make -C fork-maintenance dev-venv
```

Verify Podman and the private process-supervisor state, inspect the default
render-node and Zed-path availability, and prove repository identity plus
current complete stack resolution. Always use the complete stack, including
early live diagnosis; no case-selected live product is admitted:

```bash
make -C fork-maintenance doctor
make -C fork-maintenance isolated-start-check
make -C fork-maintenance stack-check STACK=develop
```

`doctor` reports optional hardware/input-path availability; it does not turn
those paths into global prerequisites for unrelated profiles. The selected live
run itself fails closed unless its render node is a readable/writable character
device, or `RENDER_NODE=none` was given for a [gate which needs no GPU](#the-gates-which-need-no-gpu), and, for Zed, its chosen application input can be frozen and executed.

Both live containers run as UID/GID 1001 in
`--userns=keep-id:uid=1001,gid=1001,size=2048`. The explicit bound was verified
against the real Ubuntu 26.04 server and Debian 13 client images, including
writes to `/artifacts`, `/home/lab`, and `/run/user/1001`. It prevents an idle
or running live container pair from reserving the user's complete
subordinate-ID range.
Never replace it with `--userns=host`, omit `size`, or enlarge the host
`/etc/subuid` or `/etc/subgid` allocation. A coexistence audit keeps both live
containers alive while a separately owned `--userns=auto:size=2048` container
is created and run, then removes only those explicitly labelled test objects.

The runner freezes the unique source merge base already embedded in current
`develop` and applies the frozen diffs of the selected case commits in its
build context (see [`case-commits.md`](case-commits.md#runners)); the examples
use the complete `STACK=develop` selection. It performs no fetch or live
master comparison, and cached/upstream master freshness is not a live-test
precondition. It tests committed `HEAD`: product paths must be clean at start,
while uncommitted control paths are allowed.

Before publishing the main live owner, `live-start` first publishes inspectable
`jobs/live/<RUN>.freeze-prelaunch.json`, then launches and durably publishes
`jobs/live/<RUN>.freeze.json` for the separate input-freeze process. That
process creates one private staging tree containing the content-verified
embedded-source archive, a complete frozen harness, server and client
selection snapshots with their resolutions, validated server/client build-
context tar archives and tree digests, and a Zed archive when selected. A
manifest and `SHA256SUMS` bind the complete input tree. Only after validation is
that tree atomically renamed to `live-results/<RUN>/inputs` and the main live
owner is launched from its frozen harness.

The retained `jobs/live/.lifecycle.lock` is acquired before this freeze starts
and held until the durable main owner is published. Status, abort, or removal
therefore cannot interleave with the freeze-to-main ownership handoff.

## Tracked client profiles and static CLI blocks

[`profiles.yml`](../../profiles.yml) is the sole source of client-side network
and quality profile names, values, and the default. Omitting `NETWORK_PROFILE`
uses its declared `default_profile`. List the names without parsing the file in
shell code:

```bash
make -C fork-maintenance live-profile-list
```

Pass any listed name to the full suite or to its member wrappers:

```bash
make -C fork-maintenance live-h264 \
  STACK=develop NETWORK_PROFILE=<listed-name> RUN=develop-h264-profile-01
```

The selected profile supplies only the Xpra client minimum quality, minimum
speed, auto-refresh delay, refresh rate, and bandwidth limit. These controls
are not server options and are never added to the server command. The common
client bandwidth-detection setting is intentionally static rather than
repeated in every profile.

[`live-cli.yml`](../../live-cli.yml) is the sole source of all other static
Xpra arguments. It groups them by server/client role, then by base, lifecycle,
diagnostics, subcommand, clipboard direction, or transport, with encoding and
policy below each transport. The runner adds only genuinely dynamic values
such as endpoint, session name, child command, display, and selected device. Do
not duplicate a tracked YAML value in Python, Make, or a unit-test assertion.

Both peers have `--compressors=lz4`, which is lossless. It compresses the pixels of `rgb` and, like upstream does, cursors and
the clipboard which the server sends. The other packets stay as they are, because `--minimal` sets the compression level to 0, and a `png`, `jpeg` or
`h264` update is never compressed again. Do not add `zstd`: below a speed of 90 the encoder prefers it. For a scrolling window of 3790x2084,
in three sessions each:

| Transport, picture | Compressor | Update | Frames/s | Latency | CPU for a frame, all processes |
| --- | --- | --- | --- | --- | --- |
| TCP, text | `none` | 31.6 MB | 34 | 14 ms | 31 ms |
| TCP, text | `lz4` | 2.1 MB | 38 | 1 ms | 25 ms |
| SSH, text | `none` | 31.6 MB | 23 | 317 ms | 122 ms |
| SSH, text | `lz4` | 2.1 MB | 37 | 4 ms | 34 ms |
| SSH, noise | `none` | 31.6 MB | 22 | 319 ms | 122 ms |
| SSH, noise | `lz4` | 31.6 MB | 24 | 226 ms | 121 ms |

A picture which does not compress is sent as it is, and costs nothing measurable. The server saves its updates as it sends them, so
`lz4_pixels` of `infra/live/run.py` unpacks them before it compares pixels.

The final complete-queue coverage includes each complete-stack wrapper with the
YAML default and runs every case-owned wrapper declared by a retained
production manifest separately. Reuse input-verified completed results rather
than rerunning them at a phase transition. Selecting the other network profiles is
optional coverage, not a larger mandatory release matrix. It changes only
client tuning: all codec, hardware, pixel, input, lifecycle, and cleanup gates
remain identical and must still pass. The strict loader, both YAML files, and
the selected profile name are frozen and hash-bound before the worker starts.

The main worker reads only those run-owned inputs, so later source, harness,
queue, or application-directory edits cannot change the run. Image cache tags
are keyed by each complete context digest and verified labels; containers are
created from the inspected immutable server/client image IDs, not from mutable
tag names. The final report and status bind the source, both selections and
resolution digests, context archives/trees, Zed and harness/input digests, and
the actual image IDs with their complete ownership labels.

The build stages compile only the C fixtures and the trace library. The executable
is the last layer, so that a new build of Xpra does not repeat them. Do not drop
any input from the context hashes.

Live image build contexts use the common validated stdin tar transport. The
optional Zed directory is first frozen into the run-owned input snapshot and
then streamed into the server container after start.
Server/client `/artifacts` directories are container-local. During a workload,
the runner probes active logs in place through bounded metadata or suffix reads
and pulls only immutable one-shot artifacts such as completed screenshots. The
complete artifact set crosses the validated stdout-tar boundary once, after the
application and Xpra client/server workloads have exited; a failed active
workload is not repackaged concurrently. No host artifact or application-input
path is mounted and `podman cp` is not used. Render nodes remain explicit
`--device` access and are not a file-transfer channel.

Live image builds are embedded in and owned by the live job's unique `RUN`;
they do not use a separate `IMAGE_RUN`. A retry therefore uses a new live
`RUN`, including any image-build work it triggers.

## Mandatory complete production suite

Every live test applies the entire current `stacks/develop` queue to BOTH
endpoints. Developing or running isolated-case, partial-stack or clean-endpoint
live tests is forbidden. Atomic case commits and focused unit controls remain
useful; isolated live product configurations do not represent production. An
[ablation](case-review.md#diagnostic-runs) takes a part or a case out of the
stack first and then runs everything which remains on both endpoints; it is a
negative control and accepts nothing.

For validation of any case change, including an unchanged-base repair, every
member must pass in one complete pass:

```bash
make -C fork-maintenance live-all STACK=develop RUN=<fresh-prefix>
make -C fork-maintenance live-suite-check STACK=develop RUN=<fresh-prefix>
```

The controller calls the existing named `live-start`, `live-wait` (including
collection) and `live-remove` for each member. Four members run at the same time;
`JOBS=<n>` changes that, and `JOBS=1` runs them one after another in the order of
the table. The first member of each direction runs before the others of that
direction, because it builds the images which they have to share. With
[`CPUS=`](worktrees.md#fewer-processors) the default is one member.

Every profile has two directions, which are next to each other, so that a failure
shows at once whether it belongs to one of them:

| Server on Ubuntu 26.04, client on Debian 13 | Server on Debian 13, client on Ubuntu 26.04 |
|---|---|
| `live-x11-clipboard` | `live-debian-server-x11-clipboard` |
| `live-wayland-subsurface` | `live-debian-server-wayland-subsurface` |
| `live-xpra-detach` | `live-debian-server-xpra-detach` |
| `live-xpra-transport-loss` | `live-debian-server-xpra-transport-loss` |
| `live-wayland-h264-hardware` (Vulkan, target `live-xpra-hardware`) | `live-debian-server-wayland-h264-hardware` |
| `live-wayland-keyboard` | `live-debian-server-wayland-keyboard` |
| `live-wayland-opengl-h264-hardware` (target `live-xpra-opengl-hardware`) | `live-debian-server-wayland-opengl-h264-hardware` |
| `live-wayland-programs` | `live-debian-server-wayland-programs` |
| `live-wayland-programs-opengl` | `live-debian-server-wayland-programs-opengl` |
| `live-h264` | `live-debian-server-h264` |
| `live-rgb` | `live-debian-server-rgb` |

The name of the second direction is always `live-debian-server-` and the ordinary
name without `live-`, for the gates and for the targets of Make. Its target swaps
`STANDALONE_SERVER_RUN` and `STANDALONE_CLIENT_RUN` itself: give both as for the
ordinary one. The assertions are the same in both directions: no threshold is lower
and no check is skipped on Debian. `profiles.py` computes the second direction, so a
new profile always has both. The `required_gates` of a case name only the ordinary
gates; the suite covers both directions of every profile.

The run name is `<prefix>-<gate>`, where the gate is defined in
`infra/live/profiles.py` (hardware gate names retain their `live-wayland-*`
spelling). No workloads run in the control shell itself. If interrupted, inspect
the current member with `live-status`/`live-logs` and complete its lifecycle;
never launch a duplicate under an existing name. After a failure the controller
starts no further member. Those which are running still end, and are collected and
removed; only the failed one is kept. It then lists what has passed, what has
failed and what was not run. `FROM=<gate>` starts it at that gate instead of the
first one and runs it and every later gate; such a continuation never prints or
implies a suite result.

### The live loop: fix and continue, then one complete pass

A live profile takes minutes and the complete set about 40 minutes (about two
hours with `JOBS=1`), so a fix is never tested by rerunning the whole set. Every
failure is fixed where it appears, and the walk continues from that gate. Run the
gates which a change touches first, each by its own target; only then start the
walk. When several members have failed, continue from the first of them in the
order of the table.

1. **Walk.** Start `live-all` under a fresh prefix. When a gate fails, stop
   there: read its evidence, decide from evidence whether the product or the
   test is at fault (a failing gate is never a handoff), fix it under
   [test ownership and defects](../../../AGENTS.md#test-ownership-and-defects), and prove the
   fix offline first (its focused/unit test, and for an oracle change a replay
   on the retained evidence of the failed run). Then remove the failed member
   and continue from the same gate under the next fresh prefix:

   ```bash
   make -C fork-maintenance live-remove RUN=<prefix>-<gate>
   make -C fork-maintenance live-all STACK=develop RUN=<next-prefix> FROM=<gate>
   ```

   If that gate fails again, repeat this step for it; otherwise the
   continuation goes on to the following gates. Keep walking until the last
   gate (`live-debian-server-rgb`) has passed. Record each failure, its classification, fix
   and continuation prefix in the session ledger.
   Live fixtures, scenarios and oracles are
   [fork tests](../../../AGENTS.md#fork-tests) under that rule. A check bound to
   a replaced implementation follows the
   [rule for live checks](case-review.md#live-checks-of-a-case).
2. **Complete pass.** Once the walk has reached the end, every problem found so
   far is fixed. First satisfy the
   [required order and entry gate](validation.md#required-order-and-entry-gate):
   finish all known code, fixture ownership, oracle, package and documentation
   repairs; every active `case-check` and the complete `stack-check` must pass.
   Do not defer these structural checks or a planned case rewrite until after
   acceptance. Start a complete `live-all` from the first gate under a fresh
   prefix. If every member passes without any change in between, it is the
   acceptance pass: run `live-suite-check` on its prefix.
3. **Around again.** If a gate of the complete pass fails, fix it and continue
   from that gate exactly as in step 1 until the last gate has passed, then go
   back to step 2 with a new complete pass. Repeat until one complete pass
   succeeds without a fix.

One successful uninterrupted complete pass is sufficient for the same
functional candidate. After suite-check passes, move to missing final upstream
legs and handoff; do not schedule another full pass as a precaution or phase
transition. A further pass requires a recorded change to exercised inputs or
newly missing coverage. A different HEAD/case SHA, completed documentation or
redistribution of an existing test hunk between owners is not such a change.
Use the [exact equivalence rule](validation.md#evidence-invalidation-and-reuse)
to retain completed live/package results when the applied source/tests,
profiles/assertions, harness, images/dependencies, hardware/configuration and
exact endpoint packages are unchanged. Keep original reports and identities;
never weaken assertions, rewrite provenance or bypass a new run's input guards.

Only that uninterrupted pass is acceptance: a fix which changes exercised
product or harness inputs makes all earlier members stale, and `live-suite-check`
rejects stale, mixed and missing members. Continuations are the diagnostic
walk; they keep their own prefixes so no name is ever reused. Do not replace a
continuation with repeated reruns of a gate that already passes, and do not
launch a new complete pass while any gate is still failing.

Per-profile wrappers are
member-level lifecycle interfaces, not independent case acceptance.
`live-suite-check` recomputes all retained reports, checks the current
complete queue and harness, and rejects missing, failed, stale or mixed inputs:

| What | Has to be equal in |
|---|---|
| source, case queue, GPU, network profile | all members |
| build context and executed immutable image IDs | the members of one direction |
| executables | the members of one direction; the other one has the same two, exchanged |
| Zed payload | the four members with Zed |

Equal source context digests alone do not prove equal runtime dependencies.
After each collected/removed member, and again during suite verification, the
controller scans complete report-bound server/client stdout/stderr and required
detach, SSH and churn helper streams in every scenario. Missing, changed,
symlinked or oversized logs fail closed.
Explicit packet-handler reports, tracebacks from `save_screenshot` or `_show_notification`,
undeclared Wayland `display-name`,
decode-codec startup timeouts, clipboard rate
warnings and CLIPBOARD/PRIMARY/SECONDARY selection timeouts stop the suite before
another profile starts. Diagnostics identify the file and warning category,
never reproduce a possibly clipboard-bearing log line. These checks complement
the application and per-profile oracles; they do not replace them.
Uncaught worker/finalizer exceptions, logging-format failures, fatal Python
errors, resource-leak warnings and native heap-corruption diagnostics in positive peer streams
also fail. Caught debug tracebacks from codec capability probes are not
automatically failures; both peers' exit statuses and the required profile
oracles must independently pass. Exit zero or
an earlier successful frame/paste is not an exception allowance.

Every other error or warning in these logs is a
[defect which showed itself](../../../AGENTS.md#a-defect-which-showed-itself-is-fixed)
until it is explained. After each member the controller prints the ones which
nothing explains, with the run, scenario, file and line, and goes on, so that
one walk shows all of them; the suite check then rejects the pass, and a
continuation exits non-zero. Quoted text is masked: open the named line in the
retained log. One collected run is read the same way with

```bash
make -C fork-maintenance live-log-audit RUN=<run>
```

Find the cause of each line first. A defect is fixed under the live loop. Only a
message which the lab itself provokes (its options, its virtual display, what a
fixture does) gets an entry in `EXPLAINED` of `infra/live/log_audit.py`: the
message, the scenario and file where it belongs, and the reason. An entry is
never written for a message whose cause is unknown. The audit only reads
retained logs, always with the current entries, and is not a harness input: a
corrected entry is checked with `live-suite-check` on the same pass and needs no
new run. The logs carry no level, so a message is recognized by its beginning
(`Error`, `Warning`, a GLib or library prefix); a bare debug traceback is not
listed.

Review/save the summary in the
session ledger (`work/<session>/`) before cleanup removes its underlying
evidence; only its distilled conclusion survives the session close.
A changed case commit invalidates the whole live suite. Unchanged exact-input
evidence may be reread; the old clean-client/case-only architecture never
qualifies.

### The gates which need no GPU

Only H.264 and the client of `live-wayland-programs-opengl` need one. Every other gate also runs on a computer without a GPU,
and that is how the CI tests the executables on servers of GitHub:

```bash
make -C fork-maintenance live-without-gpu STACK=develop RUN=<fresh-prefix>
make -C fork-maintenance live-without-gpu STACK=develop RUN=<fresh-prefix> GATE=live-xpra-detach
```

`WITHOUT_GPU_GATES` in `infra/live/profiles.py` is the only list of them: both
directions of every profile whose client does not use the GPU, fourteen gates.
[`CPUS=4`](worktrees.md#fewer-processors) gives them as many processors as a hosted
runner has.

The target starts each member with `RENDER_NODE=none`. The containers get no
render node, and every member is collected, recomputed and audited like one of
the complete suite. Three things differ, and only in such a run:

- Zed must draw with the software Vulkan driver of Mesa instead of RADV;
- the picture of `program-gpu` must come from memory instead of a GPU buffer;
- `WITHOUT_RENDER_NODE` of `infra/live/log_audit.py` explains what the server
  and its libraries say about the missing render node.

A missing render node without `RENDER_NODE=none` stays an error, and the gates
which need the GPU refuse to start with it. On this computer the target only prepares a
release: it is never acceptance, `live-all` refuses `RENDER_NODE=none` and
`live-suite-check` refuses such members.

## Client keymap synchronization with a native-Wayland server

Run the required keyboard profile on the full stack; do not substitute `live-rgb`, whose Zed
scenario intentionally exercises the unrelated empty-damage scenario:

```bash
make -C fork-maintenance live-wayland-keyboard \
  STACK=develop RUN=wayland-keyboard-01
make -C fork-maintenance live-wait RUN=wayland-keyboard-01
make -C fork-maintenance live-remove RUN=wayland-keyboard-01
```

The selected case must provide exactly one
`tests/live-wayland-keyboard.json`. Input freeze validates and binds its exact
schema, digest, two distinct RMLVO configurations, aligned layout/variant
groups, options, and for every input a physical keycode, a group and the
expected character; every group of a phase is exercised. These values are
scenario data; the runner and production code contain no language or country
choices. The scenario is owned by `wayland-keysym-level`; retiring that case
first requires moving the scenario to another owner together with the runner,
provenance checks and mutation tests.

The full-stack client uses `setxkbmap` on its actual X11 display. The bound
scenario first uses model `pc104` with four ordered groups (`us,fr,ru,ara`),
then replaces it with model `pc105` and `ge,am,us,fr` without reconnecting.
Key AD01 exercises Latin, Cyrillic, Arabic, Georgian and Armenian text in every
group; `&` and `!` are typed in the `fr` group, where they sit on base-level
keys which are `Shift` levels in `us`. For each phase the runner verifies the
queried RMLVO values and waits for the server to log the installation of a
keymap starting with those layouts; that log line is synchronisation only.
The native driver focuses the forwarded fixture window, locks each real XKB
group, and uses XTEST for one complete physical press/release pair. It never
types text, pastes, constructs an Xpra packet, or sends Unicode directly.
For every injection the report freezes and reparses a bounded `client.stdout`
interval with exactly one Xpra-client `keyboard-event` press and release,
using its current five-field shape and exact attribute dictionary,
matching the driver's keycode, group, keysym, name, and Unicode string, and the
fixture's exact internal Xpra window ID, and a bounded server interval with one
wlroots press and release of the same server key. Which server key and group
the server chooses is not part of the result. The driver's XTEST success
booleans cannot substitute for these observations.

The native-Wayland fixture is an ordinary focused `Gtk.Entry`. It receives no
scenario or expected string and emits only bounded ordered JSON events with its
actual UTF-8 buffer. Acceptance requires the entry's complete cumulative text
with no missing, extra, duplicate, or reordered event. The replacement map is
installed while the same client and server processes and the same established
TCP connection remain active. The fixture must close through the forwarded
window, exit zero, and drive the normal application-exit lifecycle. A
plausible packet-only report without the entry observations fails closed.

## X11 client to native-Wayland clipboard synchronization

The clipboard member uses its fixed wrapper with the full stack; all case selections are rejected:

```bash
make -C fork-maintenance live-x11-clipboard \
  STACK=develop RUN=x11-clipboard-live-01
make -C fork-maintenance live-wait \
  RUN=x11-clipboard-live-01
make -C fork-maintenance live-status \
  RUN=x11-clipboard-live-01
make -C fork-maintenance live-logs \
  RUN=x11-clipboard-live-01
make -C fork-maintenance live-remove \
  RUN=x11-clipboard-live-01
make -C fork-maintenance live-status \
  RUN=x11-clipboard-live-01
```

The wrapper fixes RGB, application-exit, strict H.264 policy, and the default
alpha scenario. Like every live profile, it runs the exact complete-stack executables on both
the Debian 13 X11 client and Ubuntu 26.04 native-Wayland server. Input freeze and final
collection require identical selection, resolution, and source context at both
endpoints. The Ubuntu and Debian images have independently bound immutable
image IDs and verified role labels; their IDs are not required to match.
The client CLI is taken only from
`live-cli.yml` and fixes `xsettings=no` and `input-devices=noxi2`; this keeps
unrelated XSettings and XI2 filter owners from masking a missing clipboard
filter lease.

One named run owns three fresh Xpra sessions, in fixed `both`, `to-server`, and
`off` order. In each session the X11 fixture first owns `CLIPBOARD`, while an
independent raw X11 converter proves `TARGETS` and the exact first marker
without using Xpra. Updating the same owner object to the second marker must
retain its owner XID, advance the XFixes ownership timestamp, and remain
locally convertible. The owner then restores the first marker through the same
XID, proving that repeated updates do not return stale data. The
native-Wayland GTK fixture observes all three forward policy results. `both`
and `to-server` must deliver the initial, changed, and restored markers without
reconnecting; `off` must deliver none. A separate third marker owned by the
native-Wayland fixture must return to X11 only under `both`: `to-server` and
`off` must not enable the reverse direction. An exact procfs identity artifact
must prove that the same Xpra client process survives both owner changes in
every session.

For the reverse phase, the private command only arms the Wayland owner. The
runner sends F8 through the forwarded Xpra window, the fixture claims inside
that key callback with a current Wayland input serial, and a compositor-driven
`owner-change` record confirms the claim. Keep the root XFixes monitor running
through the raw reverse conversion and until the Xpra client has exited, then
drain a real X-server round trip before publishing the terminal record. Require
the explicit stop and drain: the monitor's bounded 120-second lifetime is a
safety watchdog covering the whole multi-step scenario, not an individual
transfer deadline or a sleep before acceptance. A short fixed lifetime can
expire during healthy input and Podman operations on slower hosts. Transfer
waits keep their own unchanged deadlines; watchdog expiry still fails the gate.

Require the third production owner transition and the same new owner XID in `both`,
followed only by its zero-owner release/destroy after the fixture closes.
`to-server` and `off` retain exactly the two original same-XID forward
transitions and the original raw owner through client termination. A delayed
forbidden takeover after the first reverse read fails the gate.

Before every allowed forward paste, the runner observes the compositor's new
non-NULL selection event without sending input or running a diagnostic command
through Xpra. The retained `clipboard-transitions.json` binds four contiguous
server-log intervals, their observation times, and the final client-exit
observation. Collection reparses the existing safe compositor logs: each
forward phase has at least one source publication (`off` has none; the server
may announce one owner change twice), and the reverse phase has exactly one
non-NULL source after its real F8 event. Adjacent source identities must
differ; later pointer reuse remains valid. This proves each restored marker
belongs to a fresh publication. Clipboard payload logging remains disabled.

The fixture records the input callback before calling the ownership API. Its
confirmation callback is bound to that request, deduplicated, and cancelled at
close. Collection compares cross-peer monotonic event times, including every
local update, paste request/result, reverse conversion, and monitor closure.
GTK confirmation and the reverse XFixes event are independent deliveries of
the same compositor transition; both must follow the owned input and precede
the raw reverse read. Their relative process scheduling is not authority.
Do not replace these event and terminal-process boundaries with a settle delay.

The fixture accepts only fixed, non-sensitive marker identifiers. Retained
runtime evidence contains event sequence, advertised targets, owner XIDs and
timestamps, policy decisions, lengths, SHA-256 digests, and equality booleans;
it must not contain marker plaintext or sample the operator's clipboard. The
ordinary rendering/pixel, input, application-exit, container/network, and
owned-cleanup checks still apply. A local conversion alone, an empty initial
token, a reconnect, a longer timeout, or polling cannot satisfy the gate.

Forward pastes now cross the real GTK text-buffer path: Ctrl+V, context-menu
Paste, then Ctrl+V. Only `off` uses the asynchronous no-offer conversion
control. The fixture then selects and shrinks its one 29-character line with
real keyboard input. Its GTK callbacks record first and last key timestamps;
the 59-key stimulus must span less than two seconds of actual native input.
The earlier arm command and host/Podman setup are not the input interval.
Missing or unordered key timestamps fail, and final delivery retains its
2.5-second deadline after the last key. An owner-change-driven X11 PRIMARY consumer requests
TARGETS and text, never taking ownership or polling. Under `both`, the final
one-character selection must arrive after the last native key; denied reverse
policies must retain their local content. `native-paste-input.jsonl` and
`native-primary-consumer.jsonl` retain only bounded event metadata and content
digests. Collection recomputes the stimulus, final-value and request-drain
oracles, and checks both complete stdout/stderr streams of both peers for
clipboard rate warnings and timeouts. Missing records or late failures cannot
be accepted merely because the earlier paste succeeded.

## Native-Wayland subsurface composition

The subsurface member uses its fixed wrapper with the full stack; all case selections are rejected:

```bash
make -C fork-maintenance live-wayland-subsurface \
  STACK=develop \
  RUN=wayland-subsurface-live-01
make -C fork-maintenance live-wait RUN=wayland-subsurface-live-01
make -C fork-maintenance live-status RUN=wayland-subsurface-live-01
make -C fork-maintenance live-logs RUN=wayland-subsurface-live-01
make -C fork-maintenance live-remove RUN=wayland-subsurface-live-01
```

Upstream paints the children: the server blends those which are translucent or below their parent, and sends the
others as separate updates. This gate guards that, and `wayland-pointer-surface-target` for the click.

The wrapper fixes RGB, application-exit, strict H.264 policy, and the default
alpha scenario. The complete stack is applied to both the Ubuntu 26.04
native-Wayland server and the Debian 13 GTK X11 client, which uses Cairo.

The dedicated C fixture creates a 420x300 primary and 360x260 secondary
`xdg_toplevel`. Its 220x140 lower and 160x100 upper children use real ARGB
`wl_subsurface` buffers with fixed partial alpha and premultiplied patterned
channels over heterogeneous parent pixels. The lower uses a 440x280 scale-2
buffer; the upper uses transform 180 and is committed before its first
subsurface role exists. The fixture emits schema 6. For `2 <= N <= 256`
continuous generations its exact `15 + N` event sequence is:

```text
ready
lower-state
lower-state
lower-moved
sibling-created
lower-updated-under-upper
lower-frame-generation
lower-frame-generation
continuous-start
continuous-generation x N
continuous-stop
sibling-click
lower-destroyed
upper-detached
upper-reparented
exit
```

The runner publishes one marker file per phase, waits for the fixture's event,
then captures both client windows (`subsurface-client-<parent>-<phase>`) until
they are exactly the composite it computes from the fixture's pixel patterns,
and writes `server-info-subsurface-<phase>.txt` once both wire windows have no
packet left to encode or acknowledge. During continuous production it keeps
capturing the primary until both lower states have been seen, within five
seconds of `continuous-start` and before it publishes the stop marker, and
retains `subsurface-client-primary-continuous-lower-3` and `-4`. The click on
the upper child is timed in `subsurface-pointer-timing.json`.
`subsurface-continuous-liveness.json` keeps the active observation.
Collection recomputes every check of `SUBSURFACE_LIVE_CHECK_NAMES` from those
artifacts and the fixture's stdout, stderr, PID and exit status.

## Ordinary programs on native Wayland

This gate runs programs the way a person uses them, one per scenario, and
requires that everything they draw or receive goes through Xpra. It keeps the
defects which were found this way fixed; the case which owns each of them is
named below, or `upstream` when the fix is there by now.

```bash
make -C fork-maintenance live-wayland-programs \
  STACK=develop RUN=wayland-programs-live-01
make -C fork-maintenance live-wait RUN=wayland-programs-live-01
make -C fork-maintenance live-remove RUN=wayland-programs-live-01
```

The programs are the modes of `infra/live/program_fixture.py`: GTK3 windows and
pygame (SDL2) windows of the server image's own distribution packages. Real
keys drive them, and each one records what it has drawn or received, never what
the client should show. `infra/live/programs.py` computes the expected picture
from that record and compares it with the client window; the collector repeats
the whole verdict from the retained artifacts.

| Scenario | Program and action | Must hold | Case |
| --- | --- | --- | --- |
| `program-minimized` | An animated window is minimized on the client for three seconds and then restored. | No update of it is sent while it is minimized, the application keeps drawing, updates resume, and the last picture is exact. | upstream |
| `program-fullscreen` | A 640x480 game runs fullscreen: SDL scales its surface to the client's screen with a viewport. Two keys repaint one box. | The surface has the size of the client window, and the first picture and each repainted box appear at their scaled position. | upstream |
| `program-states` | A window which starts maximized is maximized, made fullscreen, minimized and restored, alternately with its own buttons and with the client's window manager. | After every step the client window has the expected state, the program knows the state and the size of that window, and after every restore its picture moves again. | upstream |
| `program-gpu` | The same game in a window, with the encodings which `--minimal` selects: rgb, png and jpeg. | The window's GPU buffer ([without a GPU](#the-gates-which-need-no-gpu) its memory buffer) reaches the client exactly, before and after each update. | upstream |
| `program-attach` | The client attaches, with its default video decoders, to a window which is already playing. The program then pauses. | The window was there before the codecs were loaded, video was used and no frame was rejected, the client shows at least a third of the frames which the program draws, and the last picture is exact. | `early-window-video-decoders` |
| `program-video` | A player shows video, pauses, then draws ten lines which are one pixel wide. | Video was used, and every line is on the client. | upstream |
| `program-odd-h264`, `program-odd-vp9`, `program-odd-webp` | A window of 641x481 shows a still picture, the user changes the encoding to `stream` and the quality to 80 (not with WebP, which stays exact), and a key changes the whole picture, also its last column and row. | The first video frame is sent alone, and the client shows the right last column and row before and after it. | `video-first-frame-edges` |
| `program-paste` | `xclip` copies 2.3 MB of text on the client, Ctrl+V pastes it into a text editor. | The editor receives the whole text. | upstream |
| `program-layouts` | A user with the layouts `us,ru` types into a text editor. A second client with `de,fr` attaches to the same session, both type. | Every key gives the letter which it has in the layout of its own client, also the first client's after the second one has attached. | upstream |
| `program-frames` | A program opens five windows, each of which settles in another way who draws its frame, and changes its mind about one of them. The user clicks into a framed window, a second client with the option `--readonly` attaches, then the user closes windows with Alt+F4. | On both clients a window has a title bar exactly when the program relies on Xpra for it. The picture in the frame is exact and the clicks arrive in place. A request to close reaches the program, a window which refuses it stays, and the second client cannot close anything. | `wayland-window-frame`; upstream for the requests to close |
| `program-large` | A client with a screen of 3840x2160 attaches over WebSocket to a window of 3790x2084. | The first update is larger than the 16 MB which a client accepts at first, and the picture is exact. | `client-packet-size-limit` |
| `program-stalled` | Three windows of 3840x2160 change completely with every frame, and the client is [stopped for a while](#a-client-which-stops-for-a-while). | The last picture of every window is exact. | upstream |
| `program-mmap` | The same with shared memory, and more often. | The same, and no update is written over one which the client has not painted yet. | `mmap-full-area`, `mmap-update-without-room`, `mmap-full-refresh`, `mmap-read-order` |

The client of `program-fullscreen` attaches when the game has its window. The
server then takes the size of the client's screen, and SDL 2.32 does not ask for
fullscreen when this happens while it creates the window; the game ends up in a
corner of the screen. This is a defect of SDL, which any compositor would show.

`program-minimized`, `program-fullscreen`, `program-states`, `program-stalled` and `program-paste`
use the strict RGB transport. The others take their encodings from the `programs` block of
[`live-cli.yml`](../../live-cli.yml): `pictures` is what `--minimal` selects
without an `--encodings` option, and `video` is software x264 and OpenH264 with
WebP and RGB, so that no scenario depends on a hardware encoder. `shared` is
the strict RGB transport for two clients; the second one runs on a display of
its own, which has no compositor. Unlike the other servers of the lab, this one
does not save its updates (`XPRA_SCREEN_UPDATES_DIRECTORY`): two clients would
write to the same file names, and the later one would lose the update. `attach` is
the same server with a client which loads every video decoder of a default
installation. `late_codecs_fixture.py` starts that client: it loads its video codecs
only when its first window is complete, as it happens on a slow or
busy computer. The full self test of the codecs is no way to get this order: it took more than
the 30 seconds which the client waits for its codecs on a hosted runner. The check
`window_before_codecs` requires that order, because the scenario proves nothing
without it. A picture is captured until it matches,
within the ordinary deadline of a wait; it is never compared with a tolerance.
Only the video area of `program-video` is not compared, because it is lossy. `program-odd-h264`,
`program-odd-vp9` and `program-odd-webp` compare the last column and row, with a small tolerance, because a whole frame of VP9 is lossy there too. H.264 needs even
sizes and gets these edges as pictures, VP9 and WebP accept odd ones. `one_first_video_frame` requires that the first video frame is the one which the scenario is about, and that
no second one could repair it. For that, `video-vp9` is `video` with VP9 by libvpx, and `video-webp` has WebP in the
place of the video encoder: it encodes the picture which it is given, where the others encode the size of their pipeline.
The moving picture of `program-attach` is captured as fast as possible for five
seconds, and the number of its changes is compared with the number of frames
which the program has drawn meanwhile. A picture which never
matches fails its check, and the remaining scenarios still run, so one run
reports the verdict of every program.

The windows of `program-frames`, except for one of GTK, write the Wayland protocol themselves (`FrameWindows` in
`program_fixture.py`): no toolkit negotiates its frame in all these ways. The clients of the lab have `--headerbar=no`, so that Openbox
draws the frames and a window of the client holds nothing but its picture. The transport `shared` has the
default instead: the first client draws the title bars itself, inside of its windows, and the scenario looks for the
picture below them. When the second client attaches, the server fixes the size of the windows, and a client which finds
this leaves the title bars to Openbox. So both kinds are tested.

Zed draws its frame itself, which is its default, in `live-rgb`. Its window then has round corners, an alpha channel and a
shadow around it: the server has to take the window without the shadow, and the pointer arrives with this offset. Xpra does not
use H.264 for a window with alpha, so in `live-h264` Zed leaves the frame to Xpra (`start_zed.sh server`) and is opaque.

`program-large` is the only scenario over WebSocket. It has a client screen of 3840x2160, like the two of the [next section](#a-client-which-stops-for-a-while). The server has
`--html=off`, which also refuses WebSocket on its TCP port, so it gets a port of its own with `--bind-ws`, and `--http-hosts` names its host. Its client has the block `uncompressed`, so the
picture has 31.6 MB whatever it shows; with lz4 every client would accept it. A client which refuses it exits, so the run then ends with "Xpra client exited before the application window".

Do not judge the frames of Openbox by the screen of the first client. Picom sometimes does not
repaint the title bar of a new window with an alpha channel, also for ordinary GTK windows without Xpra; it is there
once the window changes or Picom ends. The scenario reads the size of the frame instead.

`program-states` follows the lists `STATE_STEPS` of `programs.py`, one for each
state. Its program decides from the state which it has been told, like a title
bar button or F11, so an application which is not told the truth does the wrong
thing at the next step. A step which does not reach its state within five
seconds is recorded as it is, and the next one follows; the report keeps the
state of both sides after every step and marks the wrong ones. Each list has its
own check, `<state>_steps_right`, and starts with a normal window whatever the
previous one has left. The user's actions go through the client's window
manager, with the messages which a title bar or a task bar sends. The step `d`
forces what a slow network does to a double click on a minimize button: both
requests are sent before the client can answer the first one.

### A client which stops for a while

`program-stalled` and `program-mmap` run the program `burst`: three windows of 3840x2160 behind each other, whose pictures all have the same 33 MB. The process of the client gets
`SIGSTOP` and `SIGCONT`, like on a computer which is busy or was paused:

- 30 times for 0.3 seconds, while the program keeps drawing;
- then again and again for four seconds, once in `program-stalled` and ten times in `program-mmap`. Each time the program draws for a second, goes on for another one when the client
  has been stopped, and then gets a signal to pause, so nothing but the server can bring the last picture;
- at last for 12 seconds, longer than the server waits before it gives up an update (7.5 seconds).

In `program-mmap` `server_gave_up_an_update` requires that the server really gave one up: without this the last stop shows nothing about the refresh which follows.

After each of them the window in front must have exactly the last picture, and at the end the other two as well. A picture which does not come ends the scenario, because a
window which has frozen would only repeat it.

Both use the strict RGB transport. In `program-mmap` the two containers share their `/dev/shm`, and `--mmap` names the same file on both sides. The area has 256 MB
(`XPRA_MMAP_MIN_SIZE`; the default is 2 GB), which is eight pictures: the size has to divide the area well, because an exact fit is the difficult case. `shared_memory_used`
requires that every update went through it. `unread_pictures_kept` reads the log of the client: no update may use memory of an earlier one which the client has
not acknowledged yet. `wrapped_while_unread` requires that the run could show this: at least one update wrapped around the end of the area while an earlier one waited to
be painted. One window is not enough for this, because its server does not write twice while the client paints. The server does not save its updates here, the files would slow it down too much to fill the area.

## Windows which the client paints with OpenGL

The policy `strict-opengl` of `rgb` sends the same exact pixels as `strict`, and only the
client differs: `--opengl=force:native` instead of `--opengl=no`. For a window of 3790x2084
it needed 101% of a processor instead of 160%, and Xorg 14% instead of 32%. Elsewindow
uses it where the OpenGL of the client works, so its `transports.rgb` blocks must stay
equal to ours.

```bash
make -C fork-maintenance live-wayland-programs-opengl \
  STACK=develop RUN=wayland-programs-opengl-01
make -C fork-maintenance live-wait RUN=wayland-programs-opengl-01
make -C fork-maintenance live-remove RUN=wayland-programs-opengl-01
```

The client runs on the desktop of the H.264 profiles, headless Sway with Xwayland on the
GPU, where its windows float without frames. The only scenario, `program-windows`, drives the
program `windows`, which has three windows and a menu. It keeps `opengl-window-transparency` fixed:

- `main` and `second` are opaque and change at the same click, `main` only in the box which is clicked;
- `glass` is completely transparent, half transparent and opaque in three columns. It is shown over the black desktop,
  over the coloured part of `main` and over its white part, and must let exactly the right amount of each through;
- a click opens the menu. Its picture is exact, a click on its second item chooses that item, and nothing of it is left afterwards;
- the user makes `main` larger and smaller, and the other two windows still have their pictures.

`every_window_painted_with_opengl` reads the log of the client: all four windows which received
pixels were painted and presented by their OpenGL backing, and none by Cairo. The renderer must be the GPU, not
a software driver. Every comparison is exact, like in the other scenarios.

On this desktop, also for the H.264 profiles, `capture_xwd` takes the colours of a window from the screen with `grim`, and only its alpha
from `xwd`. Xwayland shows the OpenGL buffers of a window which has the depth of its parent without a copy, and X11 then can keep an older
picture: in a small program which drew single frames after bursts, `xwd` was wrong in 81 of 280 attempts, and the screen in none. With a
visual of 24 bits in a parent of 32 bits Xwayland has to copy, and both were right. So a window must not be covered when it is captured, and the cursor is in the picture.

## RGB control

Run RGB before H.264 when isolating transport and presentation:

```bash
make -C fork-maintenance live-rgb \
  STACK=develop RUN=develop-rgb-01
make -C fork-maintenance live-wait RUN=develop-rgb-01
make -C fork-maintenance live-remove RUN=develop-rgb-01
```

The profile requires direct RGB transport, visible nonuniform pixels, real
input response, ordered lifecycle, and complete owned-object cleanup. RGB must
not silently become video.

The opaque Zed RGB control retains a byte-exact single-server-frame oracle.
Its direct-window and composited-screen XWD requests run consecutively in one
container command, before transferring or analysing either capture. Because
even an onboarding status indicator can change between those requests, the
existing bounded readiness wait requires a nonuniform opaque window and an
identical RGB pair; it retries the pair as a whole, never mixes attempts. The
retained pair must still match one saved server frame at zero pixel error.
Zero-limit source comparisons require actual byte equality; rounded mean-error
diagnostics are not an acceptance predicate. A one-channel change in one pixel
of a large image must fail even when its displayed mean error is `0.0`. The
GTK RGB fixtures have the same zero limit: a tolerance there once hid stale
areas of the client window.
Zed animates its status row, and the server saves its screenshots after the
packets, so they can skip the frame which was captured. Only for Zed, the
pair may instead equal a frame rebuilt from the RGB packets which were sent,
provided that the server's own pixels equal those sent at that frame or later.
A perpetually changing/mismatched pair times out and fails. No source screenshot
is substituted for either client capture, no UI region is masked, and the
moving-content two-frame alternative is not enabled for this static control.
`Static capture pair attempts` records readiness retries in the normal log.
The same preparation applies to the Zed RGB detach/transport-loss profiles;
alpha-bearing fixtures and H.264 keep their existing capture contracts.

After the established Zed main-window pointer control, this profile also runs
the native `xpra-empty-damage-fixture`. The fixture creates two independently
forwarded `xdg_toplevel` surfaces, makes the second a child of the first, and
waits for the runner to bind distinct GTK/X11 and Xpra server window IDs plus
their current geometries. It then drives both surfaces through at least 60
mapped frame callbacks followed by empty commits before the runner sends one
real click to the child. Acceptance requires the GTK client, Xpra server, and
the child's Wayland pointer listener to observe that input within three
seconds, followed by clean destruction of both client and server windows and a
zero fixture exit. The bounded JSON event stream, before/after server window
inventories, per-window screenshots, and process logs are retained as
`empty-damage.*`, `server-info-empty-damage-*.txt`, and
`empty-damage-{parent,child}.*` in the normal scenario artifacts.

## Adaptive Wayland H.264

The publication-grade graphics boundary checks the alpha of every frame:

```bash
make -C fork-maintenance live-h264 \
  STACK=develop \
  RUN=develop-h264-adaptive-01
make -C fork-maintenance live-wait RUN=develop-h264-adaptive-01
make -C fork-maintenance live-remove RUN=develop-h264-adaptive-01
```

Both endpoints advertise H.264 and alpha-capable picture encodings while
preferring H.264. Exact saved-packet records bind H.264 and non-alpha codec
edges to an opaque frame state. Alpha-bearing RGB32 must instead bind to an
alpha state. WebP is alpha-capable and may occur in either
state, so its presence alone is not alpha evidence. An odd dimension may
produce only the exact positive one-pixel, non-alpha lossless RGB edge tied to
its H.264 damage group. Full-window, interior, larger, or unbound RGB fallback
fails.

The H.264 profiles intentionally use asymmetric CSC configuration:

- the server uses `--csc-modules=libyuv` to convert Wayland `BGRX`/`RGBX` to
  the `NV12` input accepted by its libva encoder;
- the client uses `--csc-modules=none`, because its libva decoder already
  returns `NV12` and the forced native OpenGL backing must render those planes
  directly with its GPU shader.

Do not enable client-side libyuv to make an acceptance profile easier to pass.
That diagnostic variant can add a CPU `NV12`-to-RGB fallback or broaden the
per-window CSC modes, masking the direct decode-to-OpenGL boundary. It cannot
recover transparency lost through H.264 and cannot affect the server cleanup
race. The `--encodings` allowlist is a separate control: selecting a CSC module
does not discover or enable a codec.

`start_zed.sh` publishes its PID, then waits until `xpra info` (the tracked
`live-cli.yml` info options) reports `client.0.connection.active=True` before it
executes Zed; it exits with an error after 120 s without a client. Zed redraws
only while its startup work (fonts, theme, welcome page) lands and then idles.
Without a client the server answers its frame callbacks only after
`XPRA_WAYLAND_FRAME_TIMEOUT` (1 s), so that startup could finish before the
client attached; the client then only received the initial and resize
refreshes, which the server always sends as pictures (`no recent updates`,
`resized recently`), and the first-H.264 readiness timed out. Waiting for the
client streams Zed's whole startup to it. Do not use
`--start-child-after-connect` instead: this server records that option twice
and starts two Zed instances, and the second, short-lived one overwrites
`zed.pid`.

`RGBA`/`BGRA` frames must use an alpha-capable picture encoding and must never
pass silently through H.264. The runner waits for initial picture activity,
then records a stable-geometry interval owned by repeated real Zed input. Every
packet in that interval remains structurally and frame-state validated. Its
selected H.264 production groups must bind to complete VA-API encode/decode
contexts, contain at least ten H.264 frames over at least one second, cover at
least 99% of each production window, and use H.264 for at least 90% of their
encoded packet-region pixels; only their exact required one-pixel edges share
those groups. Every observed crop signature must gain one complete edge set,
but an unchanged edge need not repeat with every frame. Picture groups remain
valid adaptive behavior, are kept outside these H.264 production metrics, and
do not satisfy or replace the sustained dominant-H.264 proof. The profile also
proves the real Zed Vulkan path, selected GPU presentation, visible pixels,
input, lifecycle, and cleanup. A software H.264 encoder or decoder, software
presentation renderer, reconnect, or transport fallback is not acceptance.

Fallback classifiers remain unit-diagnostic helpers only. They are not
accepted live profiles, cannot be started as named live jobs, and cannot
produce acceptance evidence.

### Lossless native VA trace capture

Both live image builders obtain the exact installed `libva2` source version from
their existing signed distribution archives. After Xpra's build/native checks,
`build_libva_trace.py` applies only `libva_trace.patch` to the general trace-file
writer. A new per-display log uses an atomic private unique filename; reopening
that same log still appends. The original seconds/thread suffix can collide on
rapid codec recreation and overwrite a startup context before collection.
Encoding/decoding, drivers and release packages are unchanged.

`libva_trace_test.c` compiles the distribution's actual writer with fixed wall
time and real file I/O. Its clean run must demonstrate the overwrite, not an
unrelated failure. Its patched run must preserve both independent displays'
contents, append on reopen, reject a busy foreign thread, and release failed
opens without leaking files or descriptors. Each runtime image verifies the
source/binary package versions, library digest and exact ABI loader path against
the retained build record at `/opt/xpra-fork-maintenance/libva-trace.json`.
Both image IDs and all three build inputs remain bound to the frozen run.

The parser still reads every native trace file and the adaptive-alpha Zed gate
still requires a complete VA encoder/decoder context for **every** H.264 stream,
including startup. Missing traces or initial frames are never excluded to make
the gate pass. Revalidate this boundary through the full suite.

## H.264 packet-sequence authority

Damage packet IDs are allocated per window. Each saved window history must
remain positive, ordered, and numerically dense; a gap is never attributed to
another window. Every H.264 consumer (startup and IDR selection, damage
groups, stimulus intervals, full stream suffixes and client packet-chain
checks) uses the actual IDs. H.264 context frame indexes remain contiguous;
storage bucket indexes and each descending `flush` countdown remain exact.
Production may consume an ID for cancelled stale work; do not change that
behavior or reuse the ID merely to make a trace numerically dense.

The client draw log may bracket the decode/ACK callback with backing-lifetime
callbacks from the complete stack. Identify exactly one
`WindowDraw._do_draw.<locals>.record_decode_time` callback anywhere in that
list, then bind its address to the decoded NV12 paint and exact packet ACK.
Never assume it is first, accept duplicate or missing decode callbacks, or
replace packet identity with a generic successful paint. Retain the ordinary
dimensions/options, payload, hardware presentation and ordering assertions.

The decode thread may decode several frames before the UI thread paints the
first of them, so the first decode success after a packet's decode can belong
to an earlier frame. Bind the UI-thread part backwards from the packet's own
ACK: its decode success is the last `record_decode_time` line before that ACK
and must repeat the ACK's decode time (truncated to 0.1 ms, as `draw.py` logs
it), and its GL render is the last `render_planar_update` of the window before
that line with no other decode success in between. One paint callback logs
render, decode success and ACK in that order; other threads only interleave.

Bind presentation to one complete FBO blit/swap/completion transaction for the
exact window and backing size, with a blit covering the selected H.264 region.
The prefix in `N.do_gl_show(...)` is the rectangle count, not the window ID.
An intervening same-window ACK does not necessarily replace the H.264 pixels:
only an exactly saved and client-log-bound, nonoverlapping one-pixel lossless
RGB codec edge may pass before the swap. Its window size and backing epoch must
match. Reject overlapping, unknown, duplicate or unbound ACKs and incomplete or
cross-window presentation transactions. A queued `process_draw` alone is not a
completed paint. The report records `presented_before_overwrite` and the exact
intervening edge sequences; a correct screenshot alone cannot establish this
packet-specific proof.

The first packet of the matched stream (its IDR) keeps the complete chain,
including libva decoder selection. Its decode also creates the hardware decoder,
so the stream's next frames are often queued behind it and painted in the same
UI iteration, before GTK's frame clock presents anything. In that case the harness
follows the matched stream. Each exact successor must carry its own
process_draw, draw region, decode callback, NV12 paint, libva decode, decode
success and ACK, with no presentation of the window between the two ACKs. The
presentation proof then binds to the first frame which is actually presented.
At most `H264_PRESENTATION_SUPERSEDE_LIMIT` (8) frames may be superseded this
way. The report records `superseded_sequences` and `presented_sequence`. A
successor outside the matched stream, a broken successor chain or an
intervening presentation fails closed.

The frozen host runner checks these H.264 packets from the saved packet
metadata and payloads of the final artifact inventory. Named-job collection
independently verifies the frozen source/input/harness provenance, artifact
digests and report embedding; it does not independently replay these checks.
Neither a report boolean nor a
reinterpretation of an old negative run replaces the required positive runtime
observation.

This shared observer covers ordinary-root H.264 and its picture auxiliary.

## Xpra-only lifecycle profiles

These profiles own their direct TCP and OpenSSH transports independently of
any parent-product orchestration.

### Owned SSH-mux lifecycle coverage

Each lifecycle wrapper keeps its original direct-TCP scenario and additionally
runs four fresh-container external OpenSSH-mux scenarios. The fixture generates
ephemeral keys inside the containers, pins the server host key, and uses neither
host credentials nor agent forwarding. Xpra's real SSH `_proxy` carries attach
and detach; TCP forwarding is disabled, and channels have `ProxyCommand=false`
so a missing mux cannot silently fall back to a new connection. Readiness binds
the mux check to the owned master PID; complete channel logs must prove mux use.
The collector requires the exact ordered inventory, transport configuration,
raw helper statuses, and owned process reaping. Detacher stdout/stderr/exit are
retained separately and audited even when its exit status is zero.

Normal fixture shutdown retains the separate `ssh -O exit` controller's
stdout/stderr/status and requires its status 0 acknowledgement. The no-session
`ssh -M -N` master itself returns 255 (`Exit status -1`), because no remote
command supplied a status. Collection requires both raw authorities and exact
owned-process reaping; 255 alone cannot pass. This follows OpenSSH's
[`client_loop`](https://github.com/openssh/openssh-portable/blob/V_10_0_P2/clientloop.c)
and [mux termination](https://github.com/openssh/openssh-portable/blob/V_10_0_P2/mux.c).
It does not relax the separate Xpra detach-command/client/server status 0 checks.

The SSH transport-loss iterations kill only the exact owned master through a
start-time-verified pidfd. Its intentional status 137 is a fixture result, not
an allowed Xpra peer crash. Both peers retain their normal lifecycle assertions.
These original scenarios cover transport shutdown, not remote group teardown.
The additional private-group scenarios below cover that distinct boundary.
Four repeats are a fixed detection floor, not a statistical claim that an
unreproduced intermittent bug has been fixed.

#### Detach churn and persistent user services

The detach profile adds two SSH-mux scenario families; the ordinary
`detach` and `ssh-detach-NN` scenarios keep their composited single-window
oracles unchanged.

`ssh-detach-churn-NN` (four scenarios) runs the ordinary SSH detach first.
The server is started with the `server.churn` block (`--notifications=yes`,
its own `--dbus=yes` session bus, no D-Bus control). After the main detach
the runner starts owned fixtures and runs six cycles:

- a second client desktop, `Xvfb :1` with `openbox` and no compositor; the
  probe must report RGBA visuals and `composited=False`, the reported
  non-composited transparency boundary;
- `churn_fixture.py server`, a native-Wayland GTK client of the session which
  keeps four translucent RGBA windows, replaces one every 50 ms and sends a
  notification through Xpra's session bus (read from its `dbus.env`) every
  250 ms;
- per cycle, a real client attaches through the same mux with the
  `client.churn` block (notifications shown), `churn_fixture.py pointer`
  keeps warping the pointer over the churn display, and `xpra detach` runs
  while the client is still sending.

Each cycle keeps the detach command's stdout/stderr/status and the attached
client's stdout/stderr/status separately (`client.churn-NN.*`); both must be
0, the client must log the `detach request` reason and must not log
`Connection lost`, the server must survive and the pointer generator must have
moved. Cycle clients and the pointer generator must reap their own children;
the GTK churn fixture and the churn desktop only need every descendant gone,
because image-loader sandboxes they spawn exit as orphans of the non-reaping
container init. The fixture and the
churn desktop are stopped by exact identity before artifact transfer, also on
failure. The collector re-reads every raw status and log, and the suite audits
the cycle logs like peer logs.

`ssh-detach-persistent-NN` (four scenarios) boots systemd in the server
container (`--systemd=always`, init as container root, every runner exec as
`lab`). `xpra-live-user-manager.service` runs the real `systemd --user`
manager for `lab`; a login session through PAM and logind cannot be opened in
the user-namespaced container, so only that layer differs from a host. The
Xpra server is the user unit `xpra-live.service` (`persistent_fixture.py`):
no SSH session or exec shell owns it. The runner records the service state
when started, before and after the detach (active, same main process, parent
is the user manager, `app.slice/xpra-live.service` cgroup, no restart) and
after the server's exit; `ExecStopPost` writes the service's own exit receipt
(`server.systemd-exit.json`, bound to `server.exit`).

The scenario counts are detection floors chosen from the measured ad hoc
baseline recorded in the session ledger, not a statistical guarantee.

#### Private-bus group shutdown and native failure evidence

The RGB transport-loss profile also runs four fresh-container repetitions of
each explicit shutdown order: `together`, `bus-first`, and `server-first`,
plus one `ssh-group-abort-control-01` positive control.
The server container receives no render node in these scenarios. An owned
heartbeat channel uses the same mandatory SSH mux as the actual Xpra client.
Killing that exact master ends the lease; the remote supervisor sends SIGTERM
to its private group, waits a bounded grace period, and sends SIGKILL only if
needed. Neither the supervisor nor the SSH daemon belongs to that group.

The group contains Xpra, a foreground private `dbus-daemon`,
`xdg-desktop-portal` and its GTK backend. Explicit bus configuration
has no service-activation directories and uses no inherited user bus. Readiness
requires actual notification/portal bus names and independently queried Unix
owner PIDs matching the exact process identities, through the fixture's own
short-lived Gio connection (the image has no `gdbus` tool). All four peers'
group IDs must agree. Xpra's real native-Wayland GTK child is outside that
group: since upstream #5128 (`XPRA_KILL_CHILD_PROCESS_GROUP`, on by default)
the server starts every command as the leader of its own session and
terminates that process group itself. Readiness therefore requires the
application to be Xpra's direct child leading its own session, and every
teardown order except the abort control must end it through Xpra; the
aborted server cannot, so the control's supervisor terminates that exact
group after the group signal (`application-SIGTERM`). The `server.shutdown` YAML block alone enables notification
forwarding and disables Xpra D-Bus control / dbus-launch for this topology.
Consumers which mirror `live-cli.yml` must add this block together with the
`server.churn`/`client.churn` blocks, the client base `--seccomp=default` and
the `seccomp` client debug category; `profiles.yml` is unchanged. Only the portal helpers receive the Wayland display
and portal configuration; Xpra keeps the ordinary server environment plus the
private bus address.

The shipped server runs uninstrumented: it is the supervisor's own child, so
the supervisor's wait status is the exact native outcome (`exit` with a status,
or `signal` with its number), published as `server.native-exit.json` and the
shell-style `server.exit`. A debugger is not used: Xpra marks its server
non-dumpable at startup, so even a tracing parent loses procfs and library
access, and weakening that hardening or host core/sysctl settings is not an
acceptable diagnostic. The supported native evidence is CPython's fault handler
(`XPRA_FAULTHANDLER=1`, already part of the live environment, because the
[isolated Python of the build](standalone.md#what-is-inside) ignores `PYTHONFAULTHANDLER`): on the
Ubuntu 26.04 server's CPython 3.14 a fatal signal also prints the aborting
thread's native C stack with library and symbol offsets
([faulthandler](https://docs.python.org/3.14/library/faulthandler.html)).
`ServerCore.signal_quit` exits with `128 + SIGTERM`, so a healthy teardown is
exactly `exit 143`; with the bus stopped first the application may end the
session first through `--exit-with-children`, so `bus-first` also admits
`exit 0`. Between the two, the group signal can reach a server which has already
shut down while its process still ends: Python has given SIGTERM back to the
system by then, and the outcome is `signal 15`. `bus-first` admits it only when
the session directory and the sockets are gone, which only the server's own
cleanup does. Any other signal outcome fails these orders.

The abort control sends SIGABRT to the exact, still unreaped Xpra child at
lease end. It must record `signal 6` / status 134, leave the session directory
and socket in place, and produce one fault-handler report containing the real
server's Python stacks and the native frames of the code which the signal has
interrupted, wherever that was. This proves on the actual
hardened packaged server that an abort is detected and inspectable. Only that
scenario's `server.stderr` may contain that exact report; any other fatal
error, memory-corruption message or helper diagnostic still fails, and its
aborted server is the only peer exempt from reaping its own direct children
(they must still have exited).

Normal orders require the session directory and socket observed at readiness
to be gone after exit; the fixture only observes them and never removes a
leftover. Helpers may end themselves only after their own dependency was
deliberately stopped first (bus, or the GTK backend's Wayland display); a
fatal signal or the forced SIGKILL fails. No recorded group member may remain
running. The supervisor writes its own diagnostics to
`server.shutdown-supervisor.stderr`, which must stay empty in a passing result.

On any failure the runner first keeps a bounded `server.shutdown-diagnostic-*`
record (helper stdout/stderr suffixes, receipts and the container process
table), ends the lease and keeps its own stdout/stderr once that writer has
exited, then waits for the server container to contain only init and exited
zombies, stopping only the exact supervisor identity if it does not finish.
Full immutable artifact transfer is attempted only after that quiescence;
an exited zombie is not a writer, while any live process keeps the transfer
skipped.

The collector reparses readiness, group identities, bus ownership, lease reason,
ordered signal/wait events, the exit receipt, session files and separate helper
statuses; forged report booleans cannot hide an inferior abort. Positive
acceptance requires the exact per-order server receipt bound to `server.exit`,
exact Xpra connection-lost client status 1, reaped lease/peer processes, and no
forced group kill. Both peer streams and all helper/supervisor streams remain
subject to the diagnostic audit. An unexpected abort in a teardown order is a
failed result with retained native evidence. Record the actual observed
baseline and iteration count in the ignored session ledger.

### Running and inspecting the lifecycle profiles

Real detach:

```bash
make -C fork-maintenance live-xpra-detach \
  STACK=develop RUN=xpra-detach-01
make -C fork-maintenance live-wait RUN=xpra-detach-01
make -C fork-maintenance live-remove RUN=xpra-detach-01
```

The transport-loss client must exit with Xpra's `CONNECTION_LOST` status (1),
not merely a nonzero value. Signal aborts/segfaults, timeout, internal errors
and other unrelated failures cannot satisfy this expected-failure boundary. The
detach profile independently requires command status 0 and attached-client
status 0.

Abrupt established transport loss through a run-owned single-connection TCP
proxy:

```bash
make -C fork-maintenance live-xpra-transport-loss \
  STACK=develop RUN=xpra-transport-loss-01
make -C fork-maintenance live-wait RUN=xpra-transport-loss-01
make -C fork-maintenance live-remove RUN=xpra-transport-loss-01
```

For both lifecycle profiles, inspect the scenario report rather than accepting
only the high-level survival booleans. `application_identity_at_capture`, the
corresponding `application_identity_after_*`, and
`application_identity_before_termination` must be identical and must contain
the fixture's exact Python/script argv, PID, procfs start ticks, and command-line
digest. The corresponding `server_identity_at_capture`,
`server_identity_after_*`, and
`server_identity_before_application_termination` must likewise be the same
bounded PID/start-ticks/argv/digest identity, its PID must equal `server_pid`,
and it must differ from the fixture PID. `application_termination` must bind
both identities, record both successful pidfd opens, and record a successful
fixture-pidfd `SIGTERM`. The in-container termination probe must reject a dead
or zombie server, double-snapshot both identities, and poll the server pidfd
again immediately before the signal. The report must then show the exact
fixture gone and only afterward the server exit. This prevents
`pgrep --full` from mistaking the older Xpra server for the child merely because
the server argv contains `--start-child=...interaction_fixture.py`. Named-job
collection must independently reparse the retained private
`interaction.identity.json` and `server.pid` files and bind them to the raw
exact-live application activity, its hardware PID/argv, lifecycle capture, and
server identity/PID fields, even if all report and artifact digests are
internally refreshed.

The GTK detach/transport-loss and both multi-window hardware profiles also
exercise a fixed six-step scroll sequence: down twice, up twice, right, left.
The hardware clients use a Sway virtual pointer through real Xwayland;
the RGB GTK clients use XTEST discrete wheel clicks. Headless Sway retains one
test-only virtual pointer from before Xwayland startup until owned container
cleanup; otherwise its seat has no pointer capability. The device helper
receives six bounded, ordered private commands and emits ordinary protocol
wheel steps, retaining the stimulus ledger in `sway-pointer.stdout`. Do not use
Sway 1.10.1's cursor-button emulation, which sends value-120 of 1 rather than 120.
The click and the key of these clients also go through Sway (`swaymsg ... cursor
press` and `wtype`): under Sway 1.11 with Xwayland 24.1.10, as on Ubuntu 26.04, XTEST
moves the pointer, but its clicks and keys reach no program, with or without Xpra.
Only for the pre-Xpra baseline, the test compositor hides its idle cursor after
100 ms; bounded capture readiness still requires a completely black frame.
The runner restores `hide_cursor 0` before Xpra startup, since Sway hiding also
clears pointer focus. It must not alter focus during the scroll workload.
Never inject Xpra packets or expected application values. Axis tests require
exactly six remote scroll operations, including the first step. Each may use
one smooth packet or one discrete press/release pair, but never both. Discrete
tests require six press/release pairs. No downstream GTK filter or override of
upstream XI2 selection is required by the oracle. Both require matching native
Wayland axis/value-120 values and the exact cumulative displacement recorded
by the ordinary remote GTK fixture in `interaction.scroll.jsonl`.

The oracle binds the target to the retained server title inventory, reparses
both log suffixes from the pre-input boundary through workload exit, and
checks all six visible client responses from retained RGB captures. Late extra
input, wrong directions, scale, targets, inconsistent
fixture counters and unchanged pixels fail. Collection independently rebuilds
the evidence from the raw artifacts; report booleans are not an authority.
This is part of the same mandatory complete-stack suite, not an
isolated scroll product or a gate of its own.

### Multi-window hardware profiles

Run both fixed multi-window hardware acceptance profiles with adaptive alpha:

```bash
make -C fork-maintenance live-xpra-hardware \
  STACK=develop RUN=xpra-hardware-01
make -C fork-maintenance live-wait RUN=xpra-hardware-01
make -C fork-maintenance live-remove RUN=xpra-hardware-01

make -C fork-maintenance live-xpra-opengl-hardware \
  STACK=develop RUN=xpra-opengl-hardware-01
make -C fork-maintenance live-wait RUN=xpra-opengl-hardware-01
make -C fork-maintenance live-remove RUN=xpra-opengl-hardware-01
```

The targets fix `APPLICATION=hardware` and `APPLICATION=opengl` respectively;
both also fix `ENCODING=h264`, `H264_CLIENT_POLICY=adaptive-alpha`,
`ALPHA_SCENARIOS=default`, and the application-exit lifecycle. Both endpoints
advertise only the reviewed H.264/WebP/RGB set while preferring H.264. Each run
resolves its primary and auxiliary GTK Xpra window IDs independently from their
exact titles; window registration order is not evidence.

The declarative manifest gates `live-wayland-h264-hardware` and
`live-wayland-opengl-h264-hardware` map to these two Make wrappers respectively.
The manifest strings are evidence requirements, not additional executable
targets.

Each opaque primary's first saved `window.info` is explicitly an initial
snapshot and must report `BGRX` or `RGBX`; it is not final/per-frame evidence.
Every frame state of that exact window must stay opaque with `want_alpha=False`.
The states are read from what the server itself logs: the pixel format of each
`new surface image` (a byte order, or the DRM format of a GPU buffer), then the
`want_alpha` of `update_encoding_options`. A state whose alpha is not updated
after its image fails. The saved packet history must have positive sequence
numbers in recorded order and be dense per window
([packet IDs](#h264-packet-sequence-authority)). Rounded damage-time directories are
storage buckets, not group identity: several real damage groups may share one
millisecond bucket. Delayed video may publish after newer non-video damage,
so directory timestamps do not order packets. The descending `flush` countdown
reconstructs each exact group; bucket-local indexes remain contiguous from
zero and completed buckets cannot recur. Startup layout and picture
groups are structurally validated but cannot satisfy the gate. After both
title-bound windows are stable, the runner records a baseline tied to the active
exact IDR group and its saved source geometry. It closes the primary interval
only after the thresholds below pass and before sending Escape to the
auxiliary window. A production group contains exactly one terminal positive
H.264 main region, optionally preceded by the unique exact one-pixel right
and/or bottom lossless RGB24/RGB32 codec edges allowed by that region's crop.
Every observed `(window-size, main-region-size)` crop signature must gain one
complete required edge set in the interval; an unchanged edge need not be
resent with every H.264 frame. Missing signature coverage, duplicate, dangling,
cross-group, arbitrary, interior, larger, or alpha-bearing RGB fails.

The matched H.264 main stream—not its safe warmup—must contain at least ten
frames spanning at least one second, cover at least 99% of each window, and
account for at least 90% of all encoded pixels in that owned interval. Startup
or post-auxiliary resize WebP/RGB packets do not count for or against these
thresholds, but remain structurally validated. The complete H.264 context
suffix through final quiescence must satisfy the exact VA-API encoder,
saved-packet, client libva decoder, hardware OpenGL presentation,
source-to-client pixel, and primary-motion checks. Normally client decoded
frames equal transmitted H.264 packets. When the program closes its window
while the server encodes the last post-stimulus frame, that frame reaches a
client which has already closed the window: its log must show the closing, then
the packet, then the refusal `window not found`, and exactly this frame is
missing in the decoder. If the window was resized just before, this frame can be
the only one of a new encoder, for which the client then has no decoder; such a
stream never serves as the proof of decoding. Ordered shutdown may also leave one additional
completed server encode untransmitted. Both exceptions require an
otherwise exact complete packet sequence; larger or in-production differences
fail.

The bound context suffix may be preceded by an earlier complete stream of the
same window and surface size. This happens when the client's map refresh
reaches the server after production H.264 has started: upstream
`cancel_damage` cleans the video context so that the refresh restarts from a
key frame, and a slower client (the OpenGL profile) makes this ordering
likely. Each such earlier stream must start with an IDR, have contiguous
frames and positive payloads, and own exactly one distinct server encoder
context and one client decoder context whose completed frames equal its packet
count. Only then are those contexts excluded from the production totals, and
they are reported as preceding contexts rather than unmatched ones. Anything
short of that exact one-to-one accounting on both sides leaves every context in
the production totals, which then fail closed.

The same `cancel_damage` may also come while the first frame is still being
encoded, so that nothing of the earlier stream is sent. Such an encoder is left
out only if the server log marks each of its frames `cancelled after encoding`
and one server context of that size has exactly this number of frames. It is
reported as a cancelled context. The server may close it only after the next
encoder has been created: each frame belongs to the encoder created last, and an
encoder whose frame numbers contradict that is not left out.

The Vulkan profile runs `vkcube` through native Wayland and requires its live
process to hold the selected render node, map RADV, and produce changing
nonuniform forwarded frames. The OpenGL profile uses the same launcher and
evidence path but selects the native-Wayland `glmark2-wayland` synthetic OpenGL
`jellyfish` benchmark with an explicit no-alpha EGL visual. Its fixed 640x480
source may occupy a larger tiled client backing; the exact logged OpenGL
viewport binds the north-west source crop used by the pixel comparison. The
direct window capture and the composited screen capture are taken one after the
other while `glmark2` or `vkcube` keeps animating. For these two applications the
pixel check therefore binds each capture to its own server frame of the
window, within the same error limit, in capture order: the composited frame is
the same as or later than the direct one, and at most
`MOVING_CONTENT_CAPTURE_INTERVAL_MS` (2000) later. A single frame matching both
remains the ordinary case. Static RGB profiles keep the single-frame requirement,
and the report records the chosen `capture_ordered_server_frames`. After
quiescence its stdout must contain one exact vendor, renderer, and version
identity from the live GL context; the process must hold the selected render node, map the AMD
Mesa/Radeon driver, reject `llvmpipe`, `softpipe`, `swrast`, and other software
renderers, and produce changing nonuniform forwarded frames. This is
server-application rendering evidence. Both profiles independently prove the
client's hardware OpenGL presentation of libva-decoded H.264, so neither
server-side graphics API substitutes for that client boundary. Since upstream
#4962 the Linux client disables ptrace (`PR_SET_DUMPABLE=0`), so its fd table
and mappings are no longer readable by a peer: the client's own libva log must
select exactly the chosen render node with the Mesa `radeonsi` vendor, and its
live GL context must name the AMD device (`client_render_node_selected`,
`client_gpu_driver_active`). Procfs evidence remains recorded for diagnosis.

The auxiliary fixture runs through native Wayland, requires an RGBA visual,
and paints a deterministic transparent border around its opaque interactive
button before publishing main-loop readiness. Its initial `window.info` and
every exact-window frame-state record must report `BGRA` or `RGBA` with
`want-alpha=True`. Every collected server-side source screenshot scoped to
that window must contain both nonopaque and fully opaque pixels. Xpra writes
these screenshots from a GLib idle callback against the then-current window;
they are window-level alpha samples and are not associated with an individual
saved packet. The ordered saved-packet and frame-state log records provide that
separate packet-to-state proof. Its before/after client captures instead prove
visible composition and input response; X11 composition may make their alpha
channel opaque. It must produce a nonempty set containing only positive WebP or
RGB32 packets, each with valid contained geometry and window size. Every RGB32
packet must identify `BGRA` or `RGBA`; H.264, RGB24, non-alpha RGB32, an opaque
source format, or an unreviewed codec fails. Its visible pointer response and
Escape handling remain mandatory, as do ordered application/server/client exit
and exact owned-object cleanup.

Do not weaken either per-window contract, substitute a picture-fallback
diagnostic, or encode a known failure as expected success. Every retry uses a
new run identity.

#### Permanent decoder-loss recovery

The physical `hardware` H.264 profile runs its unchanged positive scenario,
then an additional `decoder-loss` scenario on the same exact complete-stack
package images. Only that second client's test launcher replaces the backing's
H.264 factory specifications with a permanent initialization refusal. Real
libva module discovery and startup self-tests remain intact: H.264 must first
be advertised and sent, and the refusal must execute on the real decode thread
after its default errno filter is installed. No package file is rewritten.
The fault marker is one newline-terminated JSON record emitted in one stream
write, so concurrent GL painting logs cannot split it. Mixed or malformed
records still fail strict parsing; accepting only their JSON prefix is forbidden.

The recovery oracle requires the real peer's minimal CSC-only property delta,
retained `xpra info` for the exact source window showing H.264 excluded, at
least three subsequent full-size negotiated picture frames (RGB edges do not
count), native picture decode acknowledgement, pixels, input and clean peer
exit/reaping. H.264 must not resume after full-picture recovery; the errors of the
H.264 frames which were already on their way, before the picture acknowledgement, are not an
endless fallback loop. Every other paint error fails.
Collection independently reparses fault logs, native filter policy, server
info and saved packet metadata, rather than trusting report booleans.

This is the permanent first-live-context failure boundary, not a claim to
simulate a physical GPU reset after a long-running stream. The uninjected
scenario still requires post-filter libva context creation/decode, complete VA
packet/presentation evidence and its unchanged H.264 dominance thresholds.
Neither a normal successful H.264 run nor a pre-negotiated picture-only session
satisfies the injected transition.

## Evidence boundary

Only named-job execution is acceptance-capable. Foreground `run.py` output is
diagnostic. `live-wait` requires successful supervisor completion, hashed log,
exact report binding, current runner/supervisor digests, and no run-owned
Podman objects.

Keep every harness input unchanged until the run has been collected and its
owned runtime removed. Input freezing isolates the worker from later host
edits; it does not authorize collection with a different current harness.
Parallel work may inspect the harness or edit unrelated documentation, but
must not change a shared harness input while any live job still owns it.

Every report, screenshot, trace, status, and log remains under ignored
`.artifacts/fork-maintenance/`. Never copy a final-looking report into the
tracked tree.

Use `live-status`, `live-logs`, `live-wait`, `live-collect`, and `live-remove`
for the normal lifecycle. Use `make -C fork-maintenance live-abort RUN=name` to
discard a running or lost uncollected run, or a completed uncollected run only
when its recorded runner is stale. A current completed run must be collected.
`lost` means that no valid completion exists and the exact owned process group
is gone; a dead leader whose owned group still has a live member remains
`running`. The owner and completion bind a private 256-bit token inherited by
the supervised payload. If the leader is gone, every live same-session member
must expose exactly that token or cleanup fails closed and preserves the state;
a legacy tokenless orphan is not signaled. Before the freeze owner exists,
status and abort route through the exact freeze-prelaunch marker; an active
starter is refused and only inactive, unambiguous owned staging can be
recovered. Before the main owner exists, status and logs route to the
input-freeze owner, and abort may terminate and remove that exact freeze plus
its staging/input tree. Before the directories are changed, abort publishes
the schema-1 `kind=live-input-freeze-abort` transaction at
`jobs/live/<RUN>.freeze-abort.json`, binds each device/inode, and atomically
moves it to `live-results/.<RUN>.freeze-abort-{staging,result}` before deletion.
An interrupted transaction is completed only by retrying `live-abort`, which
removes its marker last. Abort verifies the recorded process identity, stops
only a running process group, removes exact labelled Podman objects and partial
results, and publishes no acceptance evidence.

After collection, `live-remove` first publishes retained
`jobs/live/<RUN>.remove.json`. It binds the complete main owner, final log/status
hashes, and hashes of every still-present prelaunch/main/freeze runtime record
before any destructive step. Reinvoking `live-remove` validates that transaction
and finishes only the exact old cleanup; the result tree, log, status, and
transaction remain until cycle cleanup.

Once the main owner is gone, that exact schema-1 transaction is the sole
read-only authority for the removed run. `live-status` validates the transaction,
retained log/status, and every still-present bound runtime record, then reports
`phase=removing` while any such runtime remains or `phase=removed` otherwise.
`live-logs` performs the same validation before returning the digest-bound final
log. A changed schema, evidence digest, or unexpected runtime file fails closed.
This post-remove route does not fall back to input-freeze state; the pre-main
freeze routing above is unchanged.

One retained `jobs/live/.lifecycle.lock` serializes live terminal transitions
with a crash-releasing kernel lock. It is a subsystem lock rather than a
per-`RUN` artifact and remains after normal cleanup. Cycle cleanup blocks any
freeze prelaunch/owner/abort transaction, completion/runtime/result record, or
hidden freeze/abort staging tree; it never guesses that an interrupted input
snapshot is disposable. It requires the removal transaction with every
otherwise finalized live result.

Prefix every live `RUN` with the current cycle identity. After all profiles are
collected, reviewed, and individually removed, use the final two-phase cleanup
in [`cycle-cleanup.md`](cycle-cleanup.md) to delete the retained cycle results.
