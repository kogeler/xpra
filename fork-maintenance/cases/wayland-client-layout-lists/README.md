# Keep the layouts of every client in the Wayland keymap

Code: the `Fork-Case: wayland-client-layout-lists` commit on `develop`
(`make -C fork-maintenance case-show CASE=wayland-client-layout-lists`).

## Boundary

A native Wayland server has one keymap for all its clients, with room for four
layouts. An X11 client which uses several layouts sends them as one string,
`de,fr`. The server takes that string for the name of one layout and adds the
same layouts again one by one, so the client being configured uses up the room
alone, and the layouts of the other clients are left out.

Smallest sequence: a client with the layout `ru` attaches to a shared session,
then a second one with `de,fr`. These are three layouts, but the first user
cannot type Russian any more: the key press is ignored.

It needs session sharing, which is not the default, and a client with two or
more layouts which is configured last: it attaches, or changes its layouts. The
clients which lose theirs can have a single layout and run on any platform. The
server only warns when its own count exceeds four entries: it logs `only the
first 4 keyboard layouts can be used, dropping 'us', 'ru'` for `us,ru` and
`de,fr`, and nothing for `ru` and `de,fr`.

A client which is alone types correctly, because the string itself comes first
and xkbcommon ignores what exceeds four layouts. It still causes one `XKB-595`
error for each layout too many, and with four layouts the false warning. Clients
on MS Windows and macOS detect one name for `layout` and do not cause the
defect, unless they are started with a list, `--keyboard-layout=us,ru`. An Xpra
client on a Wayland desktop sends the `X11 Layout` of `localectl`, which can be
a list too. These two were only read in the code.

## What breaks without the case

In a shared session, the user who attached first can only type what the layouts
of the client which attached last have too. Every other key press is lost, and
this happens every time. In the scenario `program-layouts` of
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
this case does, and `xpra/keyboard/common.py` names `"us,fr"` as an example of
the value.

In #4511, about an MS Windows client and an X11 server, the maintainer
recommends such a list: to run the client
[with `--keyboard-layout=us,ru`](https://github.com/Xpra-org/xpra/issues/4511#issuecomment-2775009131),
and "[the easiest fix would be to send `us,ru` rather than modifying the key
handling code](https://github.com/Xpra-org/xpra/issues/4511#issuecomment-2828370444)".
So the value is expected, from a client on any platform. No remark about lists
on the Wayland server was found, neither in
[#387](https://github.com/Xpra-org/xpra/issues/387) nor in
[#5084](https://github.com/Xpra-org/xpra/issues/5084), which validates these
values.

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

One name which xkb does not know stops the whole keymap from compiling, and
`install_keymap()` then retries with the first entry of the list. That entry was
the whole string of an X11 client, and is one layout now, so the retry uses
`layout` and `variant` as the client sent them. For every client this is what it
was before. Real clients send such names: `po` for Portuguese on macOS, `en` for
English (Ireland) on MS Windows. Next to a client with `po`, a user with `us,ru`
can type Russian with this retry, and could not with the first layout alone.

Rejected variants:

| Variant | Why not |
| --- | --- |
| Skip only the copies in `layouts`, and keep the string as one entry | The limit and the comparison with other clients would still count it as one layout: next to `us,de,fr`, a client with `us,ru` would lose `ru`, because `us` is there twice, and without a warning. |
| Let the client send one name in `layout` | The X11 server needs the list, the maintainer recommends it (#4511), and older clients would still send it. |
| Split in `parse_layout()` | `layout` is also what the retry and `xpra info` use. |
| Leave the retry with the first entry | It would install only the first layout of an X11 client, see above. |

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
  other clients, and the client which sent it does not get its layout.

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

Not covered by a gate, but typed correctly by two X11 clients outside of it: a
first client with the single layout `ru`, `us,de` with the variants
`,nodeadkeys`, and the retry next to a client with `--keyboard-layout=po`.
Clients on MS Windows and macOS were not run.

## Invariants not to simplify

- Pair the variants by position before anything is skipped.
- The retry must use the client's whole list, not its first layout.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module in
`tests-only` (two of the three tests fail) and `patched` modes, the native
`wayland` gate, the full legs, and `live-wayland-programs` and
`live-wayland-keyboard` within the complete live suite.
