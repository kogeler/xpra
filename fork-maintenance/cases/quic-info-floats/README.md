# Don't send floats in the QUIC connection information

Code: the `Fork-Case: quic-info-floats` commit on `develop`
(`make -C fork-maintenance case-show CASE=quic-info-floats`).

## Boundary

A server describes each connection in its `info` packets. For a QUIC connection
this contains round trip times, a loss fraction and the idle timeout as floats.
Every peer rejects a packet with a float and closes the connection.

Smallest sequence: attach a client with `quic://`. It happens with the default
options, every time, as soon as the client receives the first `info` packet.

## What breaks without the case

A client which attaches with `quic://` shows its window and is disconnected right
after it: `Received invalid packet: invalid packet structure: packet contains
unsupported type <class 'float'> at
packet[1]['client'][0]['connection']['quic']['congestion']['rtt-smoothed-ms']`.
`xpra info quic://...` fails in the same way.

It was caught by the standalone scenario `quic`: its checks of the input, of
the picture and of the second connection fail.

## Embedded-source context

The statistics came with `03f29aba59` and `192e1c5325`; a week later `e58d502e97`
made the receiver reject unsafe structures, floats included, and its test says
so. The maintainer then fixed the same mistake for the XI2 devices in
`188b0ece13`, on the sending side, with the function `without_floats()`. The case
uses this function; it moves from the client's `xi2` module to
`xpra/util/objects.py`, because the network code cannot import a client module.

Rejected variants:

| Variant | Why not |
| --- | --- |
| Accept floats in `packet_structure_error()` | It rejects them on purpose, and released peers would still disconnect. |
| Integers in the statistics themselves | A round trip below one millisecond becomes 0, and the loss fraction always. |

Retire the case when upstream sends no floats here.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Statistics | `XpraRenoCongestionControl.get_info()`, also used by the debug log |
| Description of the connection | `XpraQuicConnection.get_info()` in `xpra/net/quic/connection.py` |
| Packet | `ClientConnection.send_info_response()` |
| Rejection | `packet_structure_error()` in `xpra/net/protocol/check.py` |

## Mechanism and lifecycle

`XpraQuicConnection.get_info()` converts its own part of the description. A whole
number becomes an integer, any other value a fraction with the denominator
1000000, like the values of XI2 events. The statistics keep their floats for
the code which computes with them: the batch delay reads them before this
conversion, from the congestion control itself or as the integers
`pending-bytes` and `acked-bitrate`, which do not change.

## Case-commit and integration ownership

The commit changes the connection, moves the function, and extends one upstream
test. `unit.client.subsystem.xi2_test` still finds the function in its old
module. No dependency.

## Commit scope and non-goals

Other senders of floats are not searched for. The packet check and the keys of the
statistics do not change.

## Regression design and clean control

`test_connection_snapshots` measures one round trip and passes the statistics of the
connection to the check which the receiver uses. On the clean source it
reports the unsupported type. The idle timeout is only covered by the
scenarios: the connection of this test has no complete configuration.

The upstream test container has the `aioquic` of Ubuntu, which is older than Xpra
accepts, and skips the QUIC modules. The scenario `unit` of the standalone checks runs
them, with the versions which a user gets.

## Durable live or package boundary

`quic` and `quic-opengl` of the standalone checks: a real client and server on two
systems; window, input, detach and a second connection.

## Invariants not to simplify

Convert at the connection, not in the statistics: a client may read these values
as numbers of its own.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused modules in
`tests-only` (the changed test fails) and `patched` modes, the full legs, and
the scenarios `quic` and `quic-opengl` of the [standalone checks](../../docs/runbooks/standalone.md#check)
on both distributions. No live profile reaches this path; the complete live
suite only shows that nothing else changed.
