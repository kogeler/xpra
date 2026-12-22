# Wayland keys at the level the client's modifiers select

Code: the `Fork-Case: wayland-keysym-level` commit on `develop`
(`make -C fork-maintenance case-show CASE=wayland-keysym-level`).

## Boundary

A native Wayland server installs one keymap carrying the layouts of its
clients and looks up every key event by keysym. When a client types a symbol
which its own layout has on a base-level key, but which an earlier group of the
installed keymap has only on a `Shift` level, the server presses the earlier
group's key without `Shift`, and the application receives the base-level
symbol of that key instead.

Smallest sequence: an X11 client with `setxkbmap -layout us,fr`, `fr` group
active, presses the French `&` key (AE01). The client sends `ampersand` with no
modifiers. The server picks `ampersand` from group 0 (`us`, `Shift+7`) and the
application receives `7`. Likewise `!` (AB10 in `fr`, `Shift+1` in `us`) gives
`1`, and digits typed with `Shift` in `fr` give the `us` symbols of the same
keys. Symbols at the same level in every layout, and clients with one layout,
are not affected.

## What breaks without the case

Typing punctuation in a second layout produces the wrong character: with
`us,fr`, the French `&` and `!` keys type `7` and `1` in the application.
`live-wayland-keyboard` catches it in both phases: the inputs `&` and `!` in
the `fr` group fail the fixture's exact text sequence (observed on the clean
source: `7` and `1`).

## Embedded-source context

Upstream `6b79cb2db5` gave the Wayland keymap every client's layouts and made
`WaylandKeyboard._build_keysym_map` (`xpra/wayland/server/keyboard.pyx`)
return `(keycode, group)` per keysym, keeping only the entry of the lowest
group. The level was dropped, so `WaylandKeyboardManager.get_keycode`
(`xpra/wayland/server/subsystem/keyboard.py`) cannot know which modifiers the
chosen key needs. Nothing upstream after that changes the lookup.

The X11 server solves the same problem in
`xpra/x11/server/keyboard_config.py:find_matching_keycode`: the bindings
provide `(keycode, level)` entries per group for each keyval, and
`find_keyval_keycode` takes the entry with the lowest `level_cost` against the
client's `shift` and `mode` state. This case applies that rule to the Wayland
table. It replaces a former, much larger keymap synchronization case, which solved
this along with a full keymap ownership model; the maintainer preferred the
simpler union in #5037 item 5, and that union passes the live scenario.

## Surrounding code and ownership map

| Step | Owner |
| --- | --- |
| Client sends `keyboard-event` with keyval, modifiers and its own group | `xpra/client/gui/keyboard_helper.py` |
| Server applies the client's modifiers to the device, then resolves the key | `WaylandKeyboardManager.do_process_keyboard_event` → generic `KeyboardManager.do_process_keyboard_event` |
| Keysym → key entries of the installed keymap | `WaylandKeyboard.get_keycodes_for_keysym`, table built by `_build_keysym_map` on every `set_layout` |
| Entry selection by level cost | `WaylandKeyboardManager.get_keysym_keycode`, called from `get_keycode` |
| Group switch and key press | `set_keyboard_layout_group`, `fake_key` → `WaylandKeyboard.press_key` |

## Mechanism

`_build_keysym_map` now keeps every `(keycode, group, level)` entry of a keysym,
sorted by group with keycode and level order kept inside a group, which is
the order upstream used to pick its single entry. `get_keysym_keycode` takes
`min` by `level_cost(level) = (level & 1 != shift) + 2 * (level & 2 != mode)`
with `shift` and `mode` (`mod5`, Level3) from the event's modifiers. Ties keep
the first entry, so whenever upstream's entry already matches the modifiers
the result is unchanged. The modifiers themselves are not changed: the device
already carries the client's modifiers, so the key whose level they select
produces the symbol.

`get_keycode_for_keyname`, the fallback for events without a keyval, keeps the
first entry as before. `NoKeyboardDevice` exposes the same lookup with no
entries. Everything runs on the main thread inside the event handler.

## Case-commit and integration ownership

The commit changes `keyboard.pyx`, `subsystem/keyboard.py`,
`xpra/keyboard/nokeyboard.py` and adds one test to the upstream module
`tests/unittests/unit/wayland/keyboard_config_test.py`. No dependency, and no
other case touches these files. The case owns the keyboard live scenario
`tests/live-wayland-keyboard.json`, which the runner requires from exactly one
selected case.

## Commit scope and non-goals

Unchanged: keymap installation and the union of client layouts, the protocol,
the X11 server, modifier state. The case only compares `Shift` and Level3; a
symbol which another modifier selects needs no comparison, because that
modifier is already on the device. Checked with a real client and a GTK3
entry, with the layouts `us`, `de`, `fr` and combinations of them: Caps Lock,
the keypad with Num Lock, AltGr, AltGr with `Shift` and text typed by
`xdotool` all give the right characters. A client which sends a keysym without
the modifiers its level needs would still get another symbol; no client was
found which does. The keyname fallback is unchanged. The union's
treatment of an X11 client's comma-joined layout string (extra groups which
xkbcommon drops with `XKB-595` errors) is an upstream behaviour this case does
not change.

## Regression design and clean control

`WaylandKeymapInstallTest.test_keysym_level_matches_modifiers` drives the real
`WaylandKeyboardManager.get_keycode` with a fake device holding the `us,fr`
entries of `ampersand`: without modifiers the `fr` key (10, group 1) is
expected, with `shift` the `us` key (16, group 0). `KeysymDevice`, a subclass of
the upstream fake device, also implements the upstream single-entry lookup, so
on the clean source the manager runs its original path and the test fails with
`(16, 0) != (10, 1)`, a behavioural failure. The real xkbcommon table is not exercised there: no upstream test can
create a wlroots seat; the native `wayland` gate compiles the module and the
live profile exercises the real table.

## Durable live or package boundary

`live-wayland-keyboard` (`APPLICATION=keyboard`): an X11 GTK client with real
`setxkbmap` maps and XTEST key presses, a native-Wayland `Gtk.Entry` fixture as
the application. Two phases, `us,fr,ru,ara` then `ge,am,us,fr` on the same
connection; each types AD01 in every group and `&`, `!` in the `fr` group. The
fixture's exact cumulative text is the acceptance authority. Every live
endpoint carries the complete stack.

## Invariants not to simplify

- Keep the group-then-keycode order of the entries and a stable `min`, or
  unaffected symbols change keys.
- Do not toggle modifiers to reach a level: the event's modifiers are already
  on the device, and other clients' state shares it.
- Do not prefer the client's group: it indexes the client's keymap, not the
  installed union.

## Required validation

Follow [validation](../../docs/runbooks/validation.md): the focused module
`unit.wayland.keyboard_config_test` in `patched` and `tests-only` modes, the
native `wayland` gate, the three full legs before push, and
`live-wayland-keyboard` with `STACK=develop`.
