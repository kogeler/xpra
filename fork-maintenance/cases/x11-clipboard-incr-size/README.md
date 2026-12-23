# Accept incremental selection transfers without a size

Code: the `Fork-Case: x11-clipboard-incr-size` commit on `develop`
(`make -C fork-maintenance case-show CASE=x11-clipboard-incr-size`).

## Boundary

An X11 program which owns a large selection delivers it in chunks (`INCR`,
ICCCM 2.7.2): it first writes a property of type `INCR`, then one chunk each
time the reader deletes the property. The first property should carry a lower
bound of the size. `xclip` writes it empty. Xpra fails on that empty property,
and the selection never arrives whole.

Smallest sequence: `xclip -selection clipboard < file` with a file of more than
1 MiB on one side of the connection, then paste on the other side. It happens
every time and with the default options, with `xclip` on an X11 client as well
as in a session of the X11 server, with text and with images
(`xclip -t image/png`). `xclip` changes to chunks above 1048575 bytes, a
quarter of the largest X11 request: smaller selections arrive whole, and so do
large ones from programs which set the size (GTK).

## What breaks without the case

Whoever puts more than 1 MiB into the clipboard with `xclip`, for example a
long log or a screenshot, cannot paste it on the other side. The first paste
usually gives nothing, and the next ones give single pieces from the middle or
the end of the data, as if they were the whole. The user sees no error; the log
has a `struct.error` and warnings that the selection request timed out. With
the case every paste is complete, also two at the same time.

In the scenario `program-paste` of `live-wayland-programs` the check
`large_text_pasted_whole` fails: a text editor receives 1048575 of 2320000
characters.

## Embedded-source context

`ClipboardProxy.do_property_notify()` (`xpra/x11/selection/proxy.py`) reads the
size with `struct.unpack("@L", data)`, which raises `struct.error` for an empty
property. The event dispatcher logs the exception and carries on: the transfer
is not registered, the property is not deleted, and the conversion times out.

`xclip` still waits for its reader, and takes the deletion of any property of
the reader's window as the request for the next chunk. Every further
conversion causes one, because `get_server_time()` writes and deletes a
property of its own on that window. So each new request pushes out one chunk,
with the final type and without a registered transfer. When it lands on the
property which this request waits for, it is taken for the complete answer;
otherwise it is lost. Which piece a paste gets depends only on the number of
requests before it.

The size is used only to print the `IncrTransfer` record. Since `e6cf67171f`
the record itself marks a transfer in progress; before that the size did, and
0 meant that there was none. `f78110d1f8` and `bd5bab8892` handle slow and
abandoned transfers, always for owners which set the size.
[#4322](https://github.com/Xpra-org/xpra/pull/4322), a contributor's fix of two
lines for the same method (the missing deletion of the property), was merged.
No report of this defect and no statement of the maintainer about it was found.
The current source of `xclip` still writes the empty property.

Rejected variants:

| Variant | Why not |
| --- | --- |
| Catch `struct.error` | Needs the same default for the size, and more lines. |
| Remove the size from `IncrTransfer` | Changes more of upstream's code and loses a useful line of the debug log. |

Retire the case when upstream accepts an `INCR` property without a size.

## Surrounding code and ownership map

| Step | Owner |
| --- | --- |
| Conversion request, its timer | `ClipboardProxy.get_contents()`, `local_requests` |
| Every property written by the owner | `do_property_notify()` |
| Chunks of one transfer, its timer | `IncrTransfer` in `incr_transfers`, `reschedule_incr_timer()` |
| Answer to the peer or to the token | `got_local_contents()` |

## Mechanism and lifecycle

An empty `INCR` property now gives a size of 0. The transfer is registered,
the property is deleted, and the chunks are collected until the empty one which
ends the transfer, exactly as for an owner which sets the size. Timeouts,
cancellation and the limits of the transfer are upstream's and unchanged.

## Case-commit and integration ownership

The commit changes one expression and adds one test to the upstream module
`unit.x11.clipboard_incr_test`. No dependency, and no other case touches the
clipboard.

## Commit scope and non-goals

The case does not change the limits of clipboard transfers, nor how a paste
which follows a copy within the token back-off (about 150 ms) is served: that
delay is deliberate upstream.

## Regression design and clean control

`X11ClipboardIncrTest.test_an_owner_which_does_not_set_the_size` runs the
upstream check of the module, in its own `Xvfb`, with an owner which writes the
`INCR` property empty. The clean source answers the incremental conversion
with no data (`the incremental conversion got [('', 0, b'')]`). Owner,
requestor, X server and event dispatch are real.

## Durable live or package boundary

`program-paste` of [`live-wayland-programs`](../../docs/runbooks/live-tests.md#ordinary-programs-on-native-wayland):
the real `xclip` on the X11 client and Ctrl+V in a GTK3 text editor on the
native Wayland server. The editor records the length and digest of what it
received. No gate copies with `xclip` in a session of the X11 server, or an
image of this size: both use the same method. `live-x11-clipboard` covers the
ordinary clipboard behaviour around it.

## Invariants not to simplify

Register the transfer also when its size is not known: the property must be
deleted for the owner to send the first chunk.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`tests-only` (fails) and `patched` modes, the full legs, and
`live-wayland-programs` and `live-x11-clipboard` within the complete live suite.
