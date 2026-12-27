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
| `self-start` | the daemon, the commands, a client with default options, `upgrade`, `top`, the helpers, strict landlock (its refusal on a kernel which is too old) |
| `html5` | the bundled HTML5 client in a real browser |
| `sound`, `printing` | a tone and a document of an application reach the client |
| `logins` | file, PAM, OTP and the confirmation dialog accept the right answer and refuse a wrong one |
| `proxy`, `ssh-start` | a session through the proxy server; one command starts a session on another computer |
| `packages` | the required APT packages are enough for a session; every optional one is missed without it and works with it |
| `left-out` | login modules which are not included answer with an error, not a crash |
| `ssh`, `quic`, `quic-opengl` | window, input, detach, attach again, stop without leftovers, clean environment of the application |
| `quic-memory` | the memory of the server does not grow |
| `unit` | the unit tests of the cases and of QUIC, with the same Python and packages |
| `hardware-x11`, `hardware-wayland` | H.264 on the GPU on both sides; skipped without a render node |

The result directory holds the logs, pictures and `report.json`. A failure is
never explained away: fix the product through a case, or the check when it is
wrong.

## Publish

Publishing needs a command of the operator. The manual workflow
`standalone-release.yml` does everything, and its Make targets work only there:

1. build and check each executable in a job of its own, both at the same time and
   without the GPU scenarios (`ci-standalone-build`);
2. after both have passed, take their results, compare them with the recorded
   digests and the dispatched commit (`ci-standalone-release`, as all that follows);
3. create a draft release with the tag `standalone-<version>` at the dispatched
   commit: both executables, their manifests, `standalone.md` and `SHA256SUMS`;
4. compare names, sizes and digests on GitHub with the local files;
5. publish the draft, and compare once more;
6. keep the three newest releases of this program and delete older ones.

The text of each release carries a marker with its tag, commit and run. Nothing
without that marker is changed or deleted, so older DEB releases and manual ones
stay. When a step fails, the program takes its own release and tag back. A
version is published once: an existing release or tag is never replaced, except a
draft which an earlier attempt of the same workflow run left behind. Executables
are not signed.

Before asking for a release: raise the number of the fork if needed, run
`standalone-outdated`, prove that both builds are reproducible, and finish the
[acceptance](validation.md) with the GPU scenarios and the live suite. Afterwards
download both files on clean systems and follow [`docs/standalone.md`](../standalone.md).
