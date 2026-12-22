# Accept incremental selection transfers without a size

Code: the `Fork-Case: x11-clipboard-incr-size` commit on `develop`
(`make -C fork-maintenance case-show CASE=x11-clipboard-incr-size`).

## Boundary

An X11 program which owns a large selection delivers it in chunks (`INCR`,
ICCCM 2.7.2): it first writes a property of type `INCR`, then one chunk each
time the reader deletes the property. The first property should carry a lower
bound of the size. `xclip`, the tool which terminals, editors and password
managers call, writes it empty. Xpra fails on that empty property, and the
transfer then delivers its first chunk as if it were the whole selection.

Smallest sequence: on an X11 client, `xclip -selection clipboard < file` with
a file of more than 1 MiB, then paste in a remote application. The application
receives the first 1048575 bytes, without any message to the user. Smaller
selections, and large ones from programs which do set the size (GTK), arrive
whole.

## What breaks without the case

A large text or image which was copied with `xclip` is silently truncated when
it is pasted into a remote application. In the scenario `program-paste` of
`live-wayland-programs` the check `large_text_pasted_whole` fails: a text
editor receives 1048575 of 2320000 characters (observed on the embedded
source).

## Embedded-source context

`ClipboardProxy.do_property_notify()` (`xpra/x11/selection/proxy.py`) reads the
size with `struct.unpack("@L", data)`, which raises `struct.error` for an empty
property. The event dispatcher logs the exception and carries on: the transfer
is not registered and the property is not deleted. The conversion then times
out, and the next conversion of the same target finds the first chunk in the
property, with the final type, and takes it for a complete answer.

The size is used only to create the `IncrTransfer` record; nothing in Xpra
depends on it. Upstream has been hardening the same method (`e6cf67171f` keeps
one transfer per property, `f78110d1f8` and `bd5bab8892` handle slow and
abandoned transfers), always for owners which set the size.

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

It replaces a former, much larger case about clipboard synchronization between
an X11 client and the Wayland server. Without that case every check of the
live clipboard gate which a user can see passed, and a comparison with real
`xclip`, `wl-copy` and `wl-paste` gave the same results with and without it.
This defect is the only one that comparison found.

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
received. `live-x11-clipboard` covers the ordinary clipboard behaviour around it.

## Invariants not to simplify

Register the transfer also when its size is not known: the property must be
deleted for the owner to send the first chunk.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`tests-only` (fails) and `patched` modes, the full legs, and
`live-wayland-programs` and `live-x11-clipboard` within the complete live suite.
