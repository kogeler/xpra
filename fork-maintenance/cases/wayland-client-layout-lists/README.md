# Keep the layouts of every client in the Wayland keymap

Code: the `Fork-Case: wayland-client-layout-lists` commit on `develop`
(`make -C fork-maintenance case-show CASE=wayland-client-layout-lists`).

## Boundary

A native Wayland server has one keymap for all its clients, with room for four
layouts. An X11 client which uses several layouts sends them as one string,
`us,ru`. The server takes that string for the name of one layout, adds the same
layouts again one by one, and has used up the room when it comes to the next
client.

Smallest sequence: a client with `setxkbmap -layout us,ru` attaches to a server
with sharing enabled, then a second one with `de,fr`. These are four layouts,
but the first user cannot type Russian any more: the key press is ignored. The
server logs `only the first 4 keyboard layouts can be used, dropping 'us', 'ru'`.

It needs two X11 clients with two layouts each, or one with more. A single
client types correctly, because the string itself comes first and xkbcommon
ignores what exceeds four layouts. It still logs one false warning (with four
layouts) and one `XKB-595` error for each layout too many. Clients on other
platforms send one name in `layout` and are not affected.

## What breaks without the case

A person who shares a session, or who attaches from a second computer, loses a
layout on the first one, silently. In the scenario `program-layouts` of
`live-wayland-programs` the check `first_client_still_types` fails: the letter
`й` does not arrive once the second client has attached.

`live-wayland-keyboard` showed it first, with a single client: its server log
had the false warning three times and nine `XKB-595` errors, which reject the
suite as unexplained diagnostics.

## Embedded-source context

`6b79cb2db5` ("#387 carry every client's keyboard layout in the wayland
keymap") installs the union of all layouts, with the ones of the client being
configured first, and drops what exceeds four with a warning. Its tests have
clients which send one name in `layout` and the others in `layouts`, like the
clients on MS Windows and macOS. For an X11 client `layout` is the value of the
X11 property, `us,ru`, and `KeyboardHelper.get_layout_spec()` also puts it in
front of `layouts`: `["us,ru", "us", "ru"]`. The X11 server passes the string to
`setxkbmap`, which takes such a list. The tray menu of the client splits it, as
this case does.

## Surrounding code and ownership map

| Step | Owner |
| --- | --- |
| `layout`, `layouts`, `variant`, `variants` of the client | `KeyboardHelper.get_layout_spec()`, `xpra/platform/posix/keyboard.py` |
| The (layout, variant) pairs of one client | `KeyboardConfig.get_layout_groups()` in `xpra/wayland/server/keyboard_config.py` |
| The union of all clients, at most four | `WaylandKeyboardManager.get_layout_groups()` |
| Compiling the keymap, and what to do when that fails | `WaylandKeyboardManager.install_keymap()` |
| Which key of the keymap has a symbol | `WaylandKeyboardManager.get_keycode()`, see `wayland-keysym-level` |

## Mechanism and lifecycle

`KeyboardConfig.get_layout_groups()` splits `layout` and `variant` and pairs
them by position, as xkb does: `us,de` with `,nodeadkeys` is `us` and `de` with
`nodeadkeys`. The copy of the string in `layouts` is skipped, and so are the
names which are already there, as before. The union then compares single layouts,
so equal ones of two clients take one place, and the limit counts what xkb counts.

When a keymap does not compile, `install_keymap()` retries with the first entry
of the list. That entry was the whole string of an X11 client, and is one layout
now, so the retry uses `layout` and `variant` as the client sent them. For every
client this is what it was before.

Rejected variants:

| Variant | Why not |
| --- | --- |
| Skip only the copies in `layouts`, and keep the string as one entry | The limit and the comparison with other clients would still count it as one layout, and the next client would lose its layouts without any warning. |
| Let the client send one name in `layout` | The X11 server needs the list, and older clients would still send it. |
| Split in `parse_layout()` | `layout` is also what the retry and `xpra info` use. |

## Case-commit and integration ownership

The commit changes `keyboard_config.py` and `subsystem/keyboard.py` of the
Wayland server, and adds three tests to the upstream module
`unit.wayland.keyboard_config_test`. No dependency. `wayland-keysym-level`
changes another method of `subsystem/keyboard.py`: it finds the key of a symbol
in the keymap which this case installs.

## Commit scope and non-goals

- More than four different layouts still do not fit, and the warning is right
  then.
- The order of the union is unchanged: the client being configured comes first,
  not the one which types.
- An unknown layout of one client still makes the server retry without the
  other clients.

## Regression design and clean control

`test_layout_groups_of_x11_client` parses the values which a real client sent
and expects one pair for each layout; the clean source returns the string as a
pair of its own and loses the variant of the second one.
`test_union_of_x11_client_layouts` connects two such clients and expects the
four layouts in the installed keymap; the clean source installs
`us,ru,us,ru` for the first one already.
`test_unusable_layout_keeps_every_layout_of_x11_client` passes on the clean
source: it keeps the retry as it was, and fails when only the string is split.

## Durable live or package boundary

`program-layouts` of [`live-wayland-programs`](../../docs/runbooks/live-tests.md#ordinary-programs-on-native-wayland):
two real X11 clients with `us,ru` and `de,fr` type into one GTK3 text editor
with XTEST keys. Each key must give the letter which it has in the layout of its
own client: before the second client attaches, from that client, and again from
the first one. `live-wayland-keyboard` covers four layouts of one client, and its
log must be free of the warning and the errors above.

Not covered by a gate: layouts with variants, a layout which xkbcommon does not
know, and clients which are not X11 clients.

## Invariants not to simplify

- Pair the variants by position before anything is skipped.
- The retry must use the client's whole list, not its first layout.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`tests-only` (two of the three tests fail) and `patched` modes, the native
`wayland` gate, the full legs, and `live-wayland-programs` and
`live-wayland-keyboard` within the complete live suite.
