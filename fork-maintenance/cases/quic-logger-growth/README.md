# Remove the unused QUIC event trace

Code: the `Fork-Case: quic-logger-growth` commit on `develop`
(`make -C fork-maintenance case-show CASE=quic-logger-growth`).

## Boundary

The QUIC listener gives `aioquic` a `QuicLogger`. It records every event of every
connection (each packet sent and received, with its frames) in memory, for an
export in the `qlog` format. Xpra never exports it, and nothing ever removes the
events: not even the end of the connection.

## What breaks without the case

The memory of a server with a `quic` client grows as long as it sends data. With an
application which repaints without a pause it grew from 164 to 435 MiB in 56
seconds, about 5 MiB each second. The default options are enough.

It was caught by watching a server with a client on a slow link. The check `the
server does not collect memory` of the standalone scenario `quic-memory`
repeats it.

## Embedded-source context

The object came with the first HTTP/3 server (`6253654660`) from the example of
`aioquic`. Debug output of QUIC does not use it: `override_aioquic_logger()` in
`xpra/net/quic/common.py` handles the ordinary `quic` logger of Python. The
maintainer removed another unused logger from the same code in `7de3263a77`.

Rejected: creating it only for debugging, since even then nothing reads it.

Retire the case when upstream has no `QuicLogger` in the listener.

## Surrounding code and ownership map

`do_listen()` in `xpra/net/quic/listener.py` builds one `QuicConfiguration` for all
connections. `QuicConnection` of `aioquic` starts a trace for each connection if
the configuration has a logger, and appends to it for every packet.

## Mechanism and lifecycle

Without a logger `aioquic` starts no trace. This is its default, and what the
client side of Xpra always did.

## Case-commit and integration ownership

Three lines go from the listener. No dependency.
[`quic-info-floats`](../quic-info-floats/README.md) lets a client stay connected
long enough to see the growth, but the server collects the events without it as
well.

## Commit scope and non-goals

The log category `quic` works as before.

## Regression design and clean control

No unit test: the defect is the growth of a real process. `unit.net.quic.listener_test`
and `unit.net.quic.protocol_test` cover the listener and its configuration.

The upstream test container has the `aioquic` of Ubuntu, which is older than Xpra
accepts, and skips the QUIC modules. The scenario `unit` of the standalone checks runs
them, with the versions which a user gets.

## Durable live or package boundary

`quic-memory` of the standalone checks: an application repaints faster than a link of
8 Mbit/s with 200 ms of delay takes. The resident memory of the server is read
every 8 seconds for two minutes, and the lowest of the last five values may be less
than 150 MiB above the lowest of the first five. Single values say nothing: the frames
which wait for the link lift them by up to 100 MiB, and they fall again. Good runs gave
up to 55 MiB, and two runs with the trace put back 323 and 343 MiB.

## Invariants not to simplify

A `QuicLogger` needs somebody who empties it.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused modules in
`patched` mode, the full legs, and
the scenario `quic-memory` of the [standalone checks](../../docs/runbooks/standalone.md#check)
on both distributions. No live profile reaches this path; the complete live
suite only shows that nothing else changed.
