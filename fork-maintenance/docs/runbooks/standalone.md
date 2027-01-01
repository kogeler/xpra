# Build And Check The Standalone Executable

Xpra with every case of `develop` as one file. A user downloads it, makes it
executable and starts it: no installation, no root, no fixed path, nothing in
`/opt`. Only the libraries of the system come from APT, because graphics must
match the drivers of the machine. These properties are requirements of the
operator, not preferences: a change which needs an installation step, root or
an absolute path is wrong, however convenient.

## What is inside

`scie-jump` starts the file. The first start unpacks a plain directory tree
into `~/.cache/xpra/<sha256>/`; later ones run from there. The tree holds
Python, the packages of `uv.lock`, Xpra, wlroots and the HTML5 client.

There is one executable for each distribution and architecture, `amd64` and
`arm64`. A build is made and checked only on a computer of its own architecture,
without emulation and without a cross compiler. This computer makes those for
amd64, servers of GitHub make those for arm64. The build for arm64 has no
hardware video: `libva` and `vpl` are left out, because the distributions have
no `libvpl` for arm64 and there is no computer to test it on. The `static`
scenario proves that they are not inside.

That Python always runs isolated (`-I`): the variables and packages which a user
has for another Python would break it. The launcher and the scripts pass the
option, and Xpra passes it on to the helpers which it starts.
So the live tests cannot use `PYTHONFAULTHANDLER` and `PYTHONWARNINGS`. They set
`XPRA_FAULTHANDLER=1`, which Xpra knows, and `XPRA_STANDALONE_WARNINGS`, which has the
same syntax as `PYTHONWARNINGS`.

`bundle/sitecustomize.py` runs in every process of that Python. It keeps the
variables of the launcher away from the programs of the session, and it cleans
the cache at every start of the user: a version goes when no process holds it and
nobody has started it for three days. Processes hold their version with a shared
kernel lock on `in-use.lock`, so a running session never loses its files; each start
renews the time of that file. Only directories which contain `xpra.tar.gz` are
versions, whatever else is there belongs to somebody else.

Two limits remain. A start can lose its files when that version was not started
for three days and another one cleans the cache in the same fraction of a second;
starting again repairs it. The releases up to `-5` clean by their old rule, which
removes every other version and also directories of others, as long as somebody
uses them.

## Where a version is pinned

| Input | File |
|---|---|
| Python packages, and the tools which compile them | `uv.lock`; the reason for an upper bound stands in `pyproject.toml` |
| Python, wlroots, `scie-jump`, HTML5 client, base images, APT snapshots | `distros.toml` |
| `uv` | `uv-requirements.txt` |
| Zed for the live tests on GitHub | `infra/live/zed.toml` |
| Number of the fork in the version | `tools/package_version.py` |

`distros.toml` also lists the APT packages which a user installs, by purpose
and role, and what differs between the architectures: compiler flags, build
options, downloads, packages, and the modules and tests which are left out.
Every library must fit to the largest pages of the kernels of its architecture
(`page_size`); the build fails when one does not.

Every command which downloads something for a build or a test runs through
`tools/retry.sh`, in all containers. Servers break off or send a damaged file,
and `apt`, `uv` and `pip` do not ask for a damaged one again. One of the servers
behind the name of a mirror can be very slow, so `apt` gets a new connection
every minute. The release prints the log of each job while it runs.

Use the newest versions. `make -C fork-maintenance standalone-outdated` names
what is older than its newest release and what has known vulnerabilities; it
sends only names and versions of public packages. It offers a new Python or
`scie-jump` only when it exists for every architecture, and fails when an update
would remove a vulnerability. `make -C fork-maintenance standalone-lock-upgrade`
moves all Python packages at once. Do both at every upstream refresh and before
every release, then run all checks. Hold a package back only when its new
version provably breaks Xpra.

### Downloads which GitHub keeps between the runs

The release and the CI of every branch keep what they download in the cache of
GitHub Actions: packages of APT, files of `uv.lock`, pinned archives and base
images. `tools/downloads.py` describes the directory. A release must not trust a
cache, so the name of a file is its SHA-256, and it is compared before every use
with a hash which does not come from the cache: from the signed package lists,
which are always downloaded, from `uv.lock`, or from `distros.toml`. A file with
another content is downloaded again.

| Cache | Used by |
|---|---|
| `downloads-<distribution>-<architecture>-<hash>` | the builds and checks of one executable, in the CI and in the release; the upstream tests share the one of `ubuntu-26.04-amd64` |
| `downloads-live-<architecture>-<hash>` | the live tests, which need both distributions |

The last part of the key is the hash of all names in the directory, so a new
cache is saved only when something was added or dropped, also after a failed job.
A successful job drops what nobody has used for 14 days. A job of its own then deletes all but the newest
cache of each kind; only this job may delete caches. Outside of GitHub nothing is
kept, unless `XPRA_DOWNLOADS` names a directory; that needs `skopeo`.

`apt-get update` and the installation of `uv` itself still need the network.

## Run Xpra on this computer

```bash
make -C fork-maintenance standalone-local
fork-maintenance/bin/xpra --version
```

The first command builds `HEAD` into
`.artifacts/fork-maintenance/standalone/local/`, which holds one build. The
wrapper passes its arguments to it, warns when the product of `HEAD` has
changed since, and never falls back to an installed Xpra.

Do not run Xpra from its Python sources or from a virtual environment. Only the
upstream tests and the unit tests of the cases execute them with an ordinary
interpreter. The live suite uses the same executables.

## Version

`tools/package_version.py` makes the version
`<upstream version>-r<upstream revision>-<number of the fork>`. The upstream
version comes from `xpra/__init__.py`, the revision is the first-parent commit
count of the embedded upstream base plus 5014, as upstream numbers its own.
`FORK_REVISION` holds the number of the fork: raise it before a release with
another content on the same upstream base. Builds which are not published share
the next number; do not raise it for each of them.

## Build

```bash
make -C fork-maintenance standalone-start DISTRO=ubuntu-26.04 RUN=mybuild-ubuntu
make -C fork-maintenance standalone-wait RUN=mybuild-ubuntu
make -C fork-maintenance standalone-remove RUN=mybuild-ubuntu
```

`DISTRO` is `ubuntu-26.04` or `debian-13`. The source is the committed product
of `HEAD`: the upstream base with all cases. Control files do not change it.
Everything is compiled in containers, sources and results travel as tar
streams, and nothing on the host is changed.

`wait` collects the result into `standalone/results/<RUN>/` after it has
compared every file inside of the executable with the manifest. `remove`
deletes the runtime of a collected job and keeps the result; `abort` discards
a job which was not collected.

Equal inputs give equal bytes. The release proves it for every file by building
it twice. Prove it here when the inputs or the builder change: build once more
with `SCRATCH=1`, which reuses no layer, then

```bash
make -C fork-maintenance standalone-compare BUILD=mybuild-ubuntu RUN=mybuild-ubuntu-again
```

## Check

```bash
make -C fork-maintenance standalone-check BUILD=mybuild-ubuntu RUN=mycheck-ubuntu
make -C fork-maintenance standalone-wait RUN=mycheck-ubuntu
```

The checks run on clean systems with only the documented packages: no Python of
the system, an ordinary user, an empty `/opt`. `ONLY=ssh,quic` selects
scenarios while developing; acceptance needs all of them on both distributions
here, and the CI of `develop` runs all without a GPU on every file.

| Scenario | What it proves |
|---|---|
| `static` | every module loads and finds its libraries; nothing comes from a Python of the system; JPH is lossless |
| `cache` | what is used or was started lately stays, and what belongs to others |
| `environment` | variables, packages and warnings of a user for another Python do not reach Xpra |
| `self-start` | the daemon, the commands, a client with default options, `upgrade`, `top`, the helpers, strict landlock (its refusal on a kernel which is too old) |
| `updates-together` | the window shows the second of two updates which reach the client at the same time |
| `signal-end` | a server which gets SIGTERM while its background thread is busy cleans up, and exits with 143 |
| `close-dialogs` | a key which closes a window works at once in the next one, with a Wayland and an X11 server |
| `html5` | the bundled HTML5 client in a real browser |
| `sound`, `printing` | a tone and a document of an application reach the client |
| `logins` | file, PAM, OTP and the confirmation dialog accept the right answer and refuse a wrong one |
| `proxy`, `ssh-start` | a session through the proxy server; one command starts a session on another computer |
| `packages` | the required APT packages are enough for a session; every optional one is missed without it and works with it |
| `left-out` | login modules which are not included answer with an error, not a crash |
| `ssh`, `quic`, `quic-opengl` | window, input, detach, attach again, stop without leftovers, clean environment of the application |
| `quic-webtransport` | every request on a QUIC connection is answered, and each session ends alone; a client with `wt://` |
| `quic-end` | without pings, each side learns that the other one is gone |
| `quic-handshake` | a client whose event loop is late keeps its session after the timeout of the handshake |
| `quic-idle` | a key arrives after a minute of silence |
| `quic-slow-link` | with default options, a session survives an application which draws more than the link carries |
| `quic-memory` | the memory of the server does not grow |
| `unit` | the unit tests of the cases and of QUIC, with the same Python and packages; those which need a GPU may only be skipped on a computer without one |
| `hardware-x11`, `hardware-wayland` | H.264 on the GPU on both sides; skipped without a render node |

`CASE=<slug>` runs only the unit tests of one case, on the upstream source with that
case and its dependencies; `PATCH_MODE=tests-only` leaves out what the case changes in the product:

```bash
make -C fork-maintenance standalone-check BUILD=mybuild-ubuntu RUN=mycase-clean CASE=quic-keepalive PATCH_MODE=tests-only
```

This is the clean control for the QUIC modules, which the [upstream tests](upstream-tests.md) skip
because their container has an older aioquic than Xpra accepts. The compiled
modules are those of the build, so a case which changes them is refused.

### Throttled checks

```bash
make -C fork-maintenance standalone-check BUILD=mybuild-ubuntu RUN=mycheck-slow THROTTLE=0.2 ONLY=ssh,quic
```

`THROTTLE` gives each container so many processors, 0.2 is a fifth of one. A hosted runner is
several times slower than this computer, and an order of events which never occurs
here failed there one release after the other. The CI repeats all scenarios except `unit` and
the measurement `quic-memory` in this way, with 0.5 of its slower processors. Use 0.2 here for every new or
changed scenario, on both distributions. That is what it takes: a fault of `updates-together` which had stopped a
release appeared in 2 of 4 runs with 0.2, and in none with 0.3. A failure has a cause like every other: a step which waits for a time
instead of an event, or a defect of Xpra.

A wait for an event ends after `DEADLINE` (60 s) in `checks/lab.py`. This limit only ends a scenario which hangs. A
scenario gives a limit of its own only where the time itself is checked, and says what the time is measured against.

A scenario never waits for a time where it can wait for an event. A window of the client is not enough before input or
drawing: the server hides a window until the client has reported it. Wait for its first picture with `lab.picture()`.

The result directory holds the logs, pictures and `report.json`. A failure is
never explained away: fix the product through a case, or the check when it is
wrong.

## Publish

Publishing needs a command of the operator. The manual workflow
`standalone-release.yml` does everything, and its Make targets work only there:

1. build the four executables, each in a job of its own on a runner of its
   architecture, all at the same time (`ci-standalone-build`);
2. take the four builds, compare them with the recorded digests and the
   dispatched commit (`ci-standalone-release`, as all that follows);
3. create a draft release with the tag `standalone-<version>` at the dispatched
   commit: the four executables, their manifests, `standalone.md` and `SHA256SUMS`;
4. compare names, sizes and digests on GitHub with the local files;
5. publish the draft, and compare once more;
6. keep the ten newest releases of this program and delete older ones.

It runs only from `develop` and tests nothing. The [CI](ci.md) of the same commit has
built the same bytes and tested them on hosted runners, so the operator starts the
release only when the complete CI is green. The live tests which need a GPU run here.

The text of each release carries a marker with its tag, commit and run. Nothing
without that marker is changed or deleted, so older DEB releases and manual ones
stay. When a step fails, the program takes its own release and tag back. A
version is published once: an existing release or tag is never replaced, except a
draft which an earlier attempt of the same workflow run left behind. Executables
are not signed.

`ci-standalone-assemble` makes the same directory of release files and stops
there: it proves a change of the release without publishing anything.

Before asking for a release: raise the number of the fork if needed, run
`standalone-outdated`, and finish the [acceptance](validation.md) of the amd64
executables here, with the GPU scenarios and the live suite. Afterwards download
the amd64 files on clean systems and follow [`docs/standalone.md`](../standalone.md);
the arm64 files cannot be started here, the CI has tested them.
