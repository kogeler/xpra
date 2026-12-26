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

`bundle/sitecustomize.py` runs in every process of that Python. It keeps the
variables of the launcher away from the programs of the session, and it keeps
**one version** in the cache: a start removes every other version which no
process holds. Processes hold their version with a shared kernel lock, so a
running session never loses its files; its version goes away at the first start
after its end. A version younger than a minute stays, because it may have been
unpacked just now.

## Where a version is pinned

| Input | File |
|---|---|
| Python packages, and the tools which compile them | `uv.lock`; the reason for an upper bound stands in `pyproject.toml` |
| Python, wlroots, `scie-jump`, HTML5 client, base images, APT snapshots | `distros.toml` |
| `uv` | `uv-requirements.txt` |
| Number of the fork in the version | `tools/package_version.py` |

`distros.toml` also lists the APT packages which a user installs, by purpose
and role.

Use the newest versions. `make -C fork-maintenance standalone-outdated` names
what is older than its newest release and what has known vulnerabilities; it
sends only names and versions of public packages. It fails when an update would
remove a vulnerability. `make -C fork-maintenance standalone-lock-upgrade`
moves all Python packages at once. Do both at every upstream refresh and before
every release, then run all checks. Hold a package back only when its new
version provably breaks Xpra.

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
interpreter. The live suite still installs the DEB packages; this is the one
exception until it is moved to the executable.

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

Equal inputs give equal bytes. Prove it when the inputs or the builder change,
and before a release: build once more with `SCRATCH=1`, which reuses no layer,
then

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
scenarios while developing; acceptance needs all of them on both
distributions.

| Scenario | What it proves |
|---|---|
| `static` | every module loads and finds its libraries; nothing comes from a Python of the system; JPH is lossless |
| `cache` | one version stays, and a running session keeps its own |
| `self-start` | the daemon, the commands, a client with default options, `upgrade`, the helpers, strict landlock |
| `packages` | the required APT packages are enough for a session; every optional one is missed without it and works with it |
| `left-out` | login modules which are not included answer with an error, not a crash |
| `ssh`, `quic`, `quic-opengl` | window, input, detach, attach again, stop without leftovers, clean environment of the application |
| `quic-memory` | the memory of the server does not grow |
| `unit` | the unit tests of the cases and of QUIC, with the same Python and packages |
| `hardware-x11`, `hardware-wayland` | H.264 on the GPU on both sides; skipped without a render node |

The result directory holds the logs, pictures and `report.json`. A failure is
never explained away: fix the product through a case, or the check when it is
wrong.
