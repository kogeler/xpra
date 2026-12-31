# Do not copy the rest of a packet after each partial write

Code: the `Fork-Case: partial-write-copies` commit on `develop`
(`make -C fork-maintenance case-show CASE=partial-write-copies`).

## Boundary

`SocketProtocol.write_buffers()` writes each buffer of a packet until nothing is left. The socket of a server
connection has a timeout of 0.1 seconds, and Python then sends with a non-blocking socket: `send()` returns as soon as the socket has
taken some of the data. The rest was `buf[written:]`, which for `bytes` is a copy of everything that is left. A packet
which goes out in `n` parts was copied about `n / 2` times.

An uncompressed update of a 3790x2084 window is one `bytes` object of 31.6 MB. A unix socket takes it in 120 to 160 parts,
so that about 2 GB are copied for each frame.

## What breaks without the case

A large window with the encoding `rgb` stutters when the client connects over SSH or through `xpra _proxy`: both read from the
unix socket of the server in steps of 64 KB. It was caught in real use, by scrolling a maximized Spotify window: the server
encoded a frame in 7 ms, and the client saw it 305 ms later.

Measured with a real server and client over `ssh://`, on a fast machine, with a window whose whole picture changes all the time: 6 frames per second
without the case and 16 to 18 with it. `write_buffers()` alone, on a unix socket: 27 ms for a frame, now 5 ms, when the reader is fast; with a slow
reader it used 140 ms of processor time, now 7 ms.

It was measured only with `--encodings=rgb` together with `--compressors=none`; then it happens with every frame. With the default
compressors the rate is the same with and without the case: 40 frames per second for a picture which compresses well, 17 for one which does
not. The default encodings (`jpeg` and `png` here) do not change either. Nor do small updates, video, and a direct TCP connection: the
send buffer of TCP is large enough for a few parts. No gate of the live suite has a window of this size over SSH.

## Embedded-source context

The line is the same in the embedded base and in the current upstream `master`. It is as old as the partial writes themselves. There is
no issue about it upstream. `write_file_data()` of `xpra/net/file_transfer.py` already writes from a view in the same way.
An upstream change replaces this case when a write no longer costs the size of what is left.

## Surrounding code and ownership map

| Who | What |
| --- | --- |
| `xpra/codecs/argb/encoder.py` | makes the `bytes` of an uncompressed update |
| `SocketProtocol.write_items()` | runs in the write thread, corks the socket |
| `SocketProtocol.write_buffers()` | owns the loop over the parts, and the counter `output_raw_packetcount` |
| `Connection.write()` | returns how much it has written |

## Mechanism and lifecycle

After a partial write the rest is `memoryview(buf)[written:]`. A view of a view does not nest: both refer to the same object. The
object lives as long as the view, and nothing changes it in the meantime.

The first write still receives the original object. This matters for the connections which take everything at once: QUIC, asyncssh and
the named pipes of MS Windows call `memoryview_to_bytes()`, which returns `bytes` as they are, but would have to copy a view.

| Connection | Write | Parts of a 31.6 MB packet |
| --- | --- | --- |
| unix socket | `send()` with a timeout | 120 to 160 |
| TCP | `send()` with a timeout | 2 to 12 |
| pipe (`TwoFileConnection`) | `os.write()`, blocking | 1 |
| SSL | `SSLSocket.send()`, non-blocking | 1; after `SSLWantWriteError` it is repeated with the same object |
| WebSocket | one of the above, the frame header is a part of the first item | the same |
| QUIC | queues everything | 1 |

A closed connection ends the loop as before, and `if buf` is also false for an empty view.

## Case-commit and integration ownership

One line of production code, and one test in the module which already tests this class. No dependency. `client-packet-size-limit` is
about the same large updates on the side of the client; neither needs the other.

## Commit scope and non-goals

- `rfb/protocol.py` and `scripts/fdproxy.py` have the same expression. The proxy never holds more than 64 KB. No large RFB update was
  observed to be slow, so both stay.
- The steps of 64 KB of the proxy stay: with the case, SSH and the proxy are what limits the transport.
- A socket without a timeout would also send everything at once, but the write thread could then not notice that the connection is closed.

## Regression design and clean control

`test_partial_writes_do_not_copy` of `unit.net.protocol_test` writes 16 MB through a real `SocketConnection` on a socket pair with the
timeout of the server. The reader starts after the first timeout and reads slowly. The data must arrive unchanged, in more than one
part, and the peak of the memory which Python allocates meanwhile must stay below half of the packet. Without the case it is twice
the packet. The test measures no time: the result is the same with a twentieth of a processor. The subclass for WebSocket runs it too.

## Durable live or package boundary

Every live profile sends its packets through this loop, and the RGB profiles compare the pixels exactly. They prove that nothing is lost, not
the speed: their windows are small, and only the detach profile uses SSH. There is no live check of the frame rate, because its limit would
depend on the machine; the unit test counts the copies instead, which are the cause.

## Invariants not to simplify

- Do not wrap the buffer before the first write: that adds a copy for QUIC and asyncssh.
- Do not join the header and the payload of a large packet to save a write: that is a copy as well.

## Required validation

[Canonical validation](../../docs/runbooks/validation.md): `case-check` and `stack-check`, the focused modules of the
manifest in the modes `tests-only` and `patched`, the three full legs, and the complete live suite.
