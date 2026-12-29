# Hold back window updates while QUIC is busy

Code: the `Fork-Case: quic-unsent-updates` commit on `develop`
(`make -C fork-maintenance case-show CASE=quic-unsent-updates`).

## Boundary

A TCP socket stops the thread which writes to it when its buffer is full. aioquic never does:
it queues whatever it is given. When a window changes faster than the link can carry, every
update is encoded and queued behind all earlier ones. The queue belongs to the whole connection, so the
pings of the server wait in it as well, and their replies come too late.

This needs a QUIC client on a link which is slower than what the application draws, and an
application which goes on drawing. The options may be the default ones.

## What breaks without the case

The picture falls further and further behind, then the server disconnects the client with "client
ping timeout", although the link works.

It was caught by the check of the memory of our standalone server with a client on a slow link, which
showed tens of megabytes of waiting updates. In the scenario `quic-slow-link` one of two checks fails, `the
session survives 100 s` or `the client shows the last picture`. The table has its conditions: the default
network and encoding options, and an application which repaints a window of 1100x700 with noise, 30 times
each second, on a link of 2 Mbit/s.

| | QUIC without the case | QUIC with the case | TCP |
| --- | --- | --- | --- |
| Session lost | 5 of 7 runs | 0 of 10 | 0 of 6 |
| Longest queue | 8 to 26 MB | 2 to 6 MB | 3 to 4 MB |
| Last picture on the screen after the application stops | 35 and 45 s, in the two runs which survived | 4 to 15 s | 31 to 65 s |

What is queued is not all that is on its way: an update which has just been encoded reaches the queue only when
the asyncio thread takes it. A release run on a hosted runner lost the session after 67 seconds, because about 15 MB
had been sent in the first five while the queue still looked short. With an asyncio thread which sleeps
for two seconds after the first update, a limit for the queue alone lost 3 of 3 sessions after 64 seconds, with 18 to 20 MB in the
queue; with the limit for unacknowledged updates 3 of 3 survived, with 2 to 4 MB.

Nor is the size of an update known before it is encoded. On a server with a fifth of a processor the first
picture takes half a second and more, and `delayed_region_soft_timeout()` gave the encoder another one every 0.2 seconds. Up to
seven were there before the first one was finished, 2.3 MB each, and none could be stopped any more. Both limits
for bytes were in place, and still 5 of 16 sessions were lost after 63 to 70 seconds, with 14 to 17 MB in the queue at the start.
Now an update waits while a whole window is encoded: 10 of 10 survived, with 4 MB or less.

With 8 Mbit/s and default options nobody notices anything: the encoders adapt in time. With a client
which accepts only RGB the queue grows to 28 MB and more there, and to less than 5 MB with the case.

A fast link is not slowed down: three runs of each gave 29 to 32 frames per second without and
31 to 32 with the case, and 5 to 11 without and 7 to 13 with it when only RGB is allowed. The condition for the encoder
changed nothing in three more runs of each: 30 frames per second, and 8 to 10 with RGB only.

## Embedded-source context

The maintainer publishes the length of the queue as `pending-bytes` and names this change as the next
step in [#4202](https://github.com/Xpra-org/xpra/issues/4202): keep the delayed region while the
queue exceeds a budget, try again after 20 ms, start with 64 KiB, and later use about 100 ms of the
throughput which was acknowledged recently, with a minimum.

Rejected:

- A fixed budget of 64 KiB. It more than halves the frame rate on a fast link with RGB only, where one
  frame has 3 MB.
- To make the write thread wait, as a socket does. The session survives as well, but updates which are
  already encoded still go out in their old order, and the last picture comes after 14 to more than 120
  seconds. It would also be a new wait on a path which all packets use.

Retire the case when upstream limits the queue itself.

## Surrounding code and ownership map

| Part | Owner |
| --- | --- |
| Length of the queue, throughput | `XpraRenoCongestionControl` in `xpra/net/quic/congestion.py`; a snapshot which every thread may read |
| Is the queue too long, or too much unacknowledged | its new method `has_backlog()` |
| Updates which the client has not acknowledged | `WindowPerformanceStatistics.get_unacked_bytes()` in `xpra/server/window/perfstats.py` |
| Updates which are not encoded yet | `WindowSource.is_transport_busy()`: the queue of the encode thread, and `encoding_pending` |
| Connection of a client | `WindowsConnection.has_transport_backlog()` in `xpra/server/source/window.py`; false for every other transport |
| When a window is sent | `WindowSource` in `xpra/server/window/compress.py`, on the main thread |

## Mechanism and lifecycle

Damage is collected in one delayed region per window until the time has come to send it. More damage
is merged with a region which still waits, and the pixels are taken from the window only when it is
sent. Holding the region back therefore drops the pictures which nobody would have seen in time, and
the newest one is sent next.

A region leaves in three ways, and each asks `has_transport_backlog()` first:

1. `may_send_delayed()`, the ordinary one: it tries again after 20 ms with the timer which it already
   has for its other conditions, and never with two of them.
2. `delayed_region_soft_timeout()`, which sends in spite of missing acknowledgements: the timer runs
   again. Without this check the queue reaches 9 MB, and the last picture takes up to 40 seconds. The first
   way has always waited for the encoder, this one did not.
3. `delayed_region_timeout()`, after 7.5 seconds: it would send the whole window without loss, just when
   the link is overloaded. The timer runs again as well. Without this check the queue reaches 8 MB and
   the last picture takes up to 38 seconds.

The answer is read from a snapshot which the asyncio thread publishes after every transmission, so the main
thread takes no lock. When the client leaves, `cancel_damage()` removes all three timers as before.

There are two budgets, both from the bytes which QUIC has delivered during the last second, and at least 64 KiB:
the queue may hold 100 ms of them, and the updates which the client has not acknowledged yet 500 ms. The second one
counts an update from the end of its encoding, so it also covers what has not reached the queue. An update which
was not acknowledged for 10 seconds does not count any more: a lost acknowledgement must not stop the window.
Until there are enough samples the minimum applies. Whatever the throughput is, nothing follows while work waits for the
encode thread or updates of a whole window are being encoded. One picture may be larger than the budget: it is
always sent whole, and the next one waits.

## Case-commit and integration ownership

One method in the transport, one in the source of the client, one in the statistics, one argument and three checks
in the window source. The argument has a default which reports no backlog. Subsurfaces have the same class and get the
same callback; all windows of a client share its queue, and other clients have their own. The
protocol does not change, so an unmodified client profits as well.

No dependency. Two neighbors change the same file elsewhere:
[`window-encoder-registry-rebuild`](../window-encoder-registry-rebuild/README.md) the list of encoders, and
[`window-debug-snapshot-lifetime`](../window-debug-snapshot-lifetime/README.md) the pictures for debugging.

## Commit scope and non-goals

- Files, the clipboard and other data are not held back; no failure was seen with them.
- The automatic refresh is not held back. It follows an update which has passed the check.
- With audio, updates may be delayed on purpose to match the sound. Those which wait for that are not counted: holding back
  the next one until they are sent would leave one picture for each delay. No failure was seen with them.
- The choice of the quality is not changed. When few pictures pass, Xpra takes the window for a static one
  and sends it without loss, which takes the slow link 9 seconds for this noise. TCP has the same.

## Regression design and clean control

`test_updates_wait_for_the_transport` in `compress_test` calls the three real methods of a
`WindowSource`. While the callback reports a backlog, nothing may be sent and exactly one timer must be
active, also after a second call; afterwards the region is sent. On the clean source each of the three
sends at once. GLib and what is sent are replaced.

`test_window_updates_wait_for_a_long_queue` in `congestion_test` covers the budget and the way to it: a real
QUIC connection with a known throughput and queue, the real source of its client, and the window source
which that one creates. A queue and unacknowledged updates of the largest allowed size must not hold the region, one more
byte of either must. On the clean source the region is sent in every case. The window and the network are replaced.

`test_window_updates_wait_for_the_encoder` in the same module does this for updates which are being encoded or wait for
that, and shows that another transport does not wait.

The upstream test container skips the QUIC modules, see
[`quic-webtransport-stream`](../quic-webtransport-stream/README.md#regression-design-and-clean-control).
Neither test shows how a session behaves with a slow link; the scenario does.

## Durable live or package boundary

`quic-slow-link` of the standalone checks is the run of the table. `tc` limits the link of the server once the
window is there. The session must survive 100 seconds, then the application paints one colour, and a
screenshot of the client must show it within 25 seconds. The report has the length of the queue every two seconds. That also needs
[`client-lost-repaint`](../client-lost-repaint/README.md): the last picture often arrives right behind another one.
`quic-memory` runs the RGB variant with 8 Mbit/s. The frame
rate on a fast link and the delay of the sound have no check.

The live tests use other transports. They show that the callback changes nothing there.

## Invariants not to simplify

- No thread may wait for the queue.
- All three ways in which a region leaves have the check.
- The budgets grow with the throughput.
- What is on its way to the queue counts as well, also before its size is known.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the modules in `tests-only` and `patched`
mode, `congestion_test` with [`standalone-check CASE=`](../../docs/runbooks/standalone.md#check),
the full legs, and the scenarios `quic-slow-link`, also with `THROTTLE=0.2`, and `quic-memory` on both distributions. The complete live
suite shows that the other transports send as before.
