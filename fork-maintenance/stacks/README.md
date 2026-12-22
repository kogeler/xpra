# Patch stacks

`develop.toml` keeps only the stack-level test list of the complete downstream
queue. The queue itself is the order of the case commits on `develop`
([model](../docs/runbooks/case-commits.md#model)), and every case declares its
own tests and gates in its `case.toml`. `develop` is the stable queue slug, not
a Git-branch requirement for branch-agnostic consumers.

Add another stack only when a durable integration scenario requires a strict
subset or a different dependency-safe composition. A stack never replaces an
atomic case and never becomes a committed applied-source diff on `develop`.
