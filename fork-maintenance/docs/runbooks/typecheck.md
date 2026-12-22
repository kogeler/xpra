# Scoped downstream type checking

Mypy is a development tool, not an installed Xpra dependency. It checks only
the explicit downstream-owned Python files in `infra/typecheck/mypy.ini`, in
the `develop` checkout, which already contains the complete stack of case
commits. Imported upstream modules supply type context
with `follow_imports=silent`; their own diagnostics are not emitted. We do not
run mypy across the upstream project, maintain a global error baseline, add
blanket ignores, or repair unrelated upstream typing to obtain a green check.
This uses mypy's documented [explicit file scopes and import handling](https://mypy.readthedocs.io/en/stable/running_mypy.html).

The scope is currently empty: no case owns a typed module, so the gate is
inactive. `make -C fork-maintenance typecheck` then fails closed and says so.
It is not a required gate in that state and no result is reported for it. The
infrastructure stays, like the inactive quarantine scaffold: the wrapper, its
configuration, the pinned tool version and the offline control-plane tests.

Activate the gate by naming explicit files of a case commit in `files`. A
scoped module must be a small production boundary which can be checked
strictly. This is deliberately partial coverage: the rest of the case commits,
dynamic mixin interfaces, GI/Cython bindings and OpenGL code are **not**
claimed to be type-checked. In particular, ndarray truth-value errors, event
ordering and cleanup races still need real regression/native/live tests.

While a scope is active, create the separate tool environment, then check the
checkout:

```bash
python3 -m venv .artifacts/fork-maintenance/venvs/typecheck
.artifacts/fork-maintenance/venvs/typecheck/bin/python -m pip install \
  -r fork-maintenance/infra/typecheck/requirements.txt
make -C fork-maintenance typecheck
```

The tool environment is session state: [`artifacts-close`](session-close.md)
removes it with the rest of `.artifacts/fork-maintenance/` except the knowledge
base, so a later session provisions it again with the first two commands.

The wrapper requires mypy 2.3.1, requires clean product paths before and after
checking so that it examines exactly the committed `HEAD`, validates that every
scope path is changed by a case commit, and reports the exact embedded source
and `HEAD` identities. It modifies no file in the checkout. A missing file or
tool is a failure, not a skip.
`MYPY_PYTHON=/absolute/path/to/python` may select an existing matching environment.

A scope is admitted together with a negative control: a script beside the
configuration which uses mypy's shadow-file facility against the actual
module, restores the mistake which the types are meant to reject, and requires
mypy to fail on it. Add its invocation to the `typecheck` target. The control
does not modify the checkout or installed code, and changing the module
requires maintaining it.
The ordinary offline `check` also exercises scope ownership, the empty scope,
the real configuration, dirty product paths, missing/unsafe source paths,
input mutation and mypy failure propagation without requiring the optional
typecheck environment.

Expand the explicit scope only when the real implementation can be checked
without upstream-wide repairs or untyped stand-ins. Do not report success for
an unexamined file merely because its functions became `Any`. New typed modules
must remain small production boundaries, not test-only replicas. Run this gate
when a scoped file, its imported type contract, or the checking infrastructure
changes. It supplements focused/native checks and the mandatory complete
nine-profile live suite; it never replaces them.
