# Client-driven Wayland keymap synchronization

Code: the `Fork-Case: wayland-client-keymap-sync` commit on `develop`
(`make -C fork-maintenance case-show CASE=wayland-client-keymap-sync`).

## Boundary

The native Wayland server maintains one shared wlroots virtual keyboard whose
installed keymap is selected transactionally from normalized per-client RMLVO
configuration. Each source retains its own ordered layout groups, variants,
modifier meanings, validation state, and press-time translations. The current
owner's complete map is compiled and installed on the shared device; other
eligible clients translate their symbols and group identities against that
installed map without treating foreign raw keycodes as native keycodes.

This contract spans more than native `set_layout()`. Xpra receives keyboard
state through several packet generations, allows multiple input clients to
share one server seat, and tracks key presses, modifiers, repeat, focus, and
readonly policy in different subsystems. Wire negotiation, normalization,
candidate compilation, device replacement, input settlement, ownership
promotion, and release/repeat identity therefore form one atomic behavior.

## Current upstream boundary and retained necessity

At source `a07b426259a2447ce6eb2773d40dac7b9df72257` (refreshed from `d2940c7ddc`: `ede45b63d6`
only adds keyword arguments to `get_pointer_target`, `fdfb4b4c56` touches
configure render sizes, `5957a517a0` validates `readonly` as a bool which the
case sends, and `d085e66295` adds a readonly check only on the button path,
so Wayland `_update_modifiers` still needs the case's guard; before that, refreshed from
`646b712d1b`; the upstream changes to these paths since then are refactors:
packet handler decorators and constants `a07d12eb1b`/`c0ca32d409`, the client
`is_readonly()` decision `1334162f8f`/`2c63ca39f1`, shared `ShortcutTarget`
`d9e306e2c3`, recorder sources without keyboard input `def5d6f643`, and
explicit keymap-property assertions `74b4e397e5`, which the case's
`keyboard_helper_test` now keeps alongside its RMLVO checks), upstream
`ac732233d68` installs client keymaps and `6b79cb2db5a` combines the layouts
of connected clients, limits that union to four groups, and returns
`(keycode, group)` from native lookup. That is a partial replacement, not this
case's contract. A union changes group positions, drops duplicate identities
and later layouts, and selects a symbol's first matching group. It also mutates
the seat during hello parsing and records the proposed configuration before
native installation succeeds.

The retained case commit replaces that policy with exact owner-map installation
and source-local translation. It does not layer a second installer underneath
the new upstream `set_current_config()` path. The upstream public native bool
refusal and tuple lookup interfaces, generic `key_events` accounting, and
canonical `setting-changed` / `client-exited` signals remain intact. No
separate `readonly-changed` signal is needed.

Two later upstream commits meet this case. `d6b8c59eed` routes the server
`keys-changed` watcher through a new `KeyboardConfigBase.keys_changed()` hook
instead of calling `compute_modifier_map()` / `compute_modifier_keynames()` on
every config. The Wayland `KeyboardConfig` therefore no longer carries no-op
overrides of those two X11 methods; it inherits the no-op hook because its
translation tables derive from the client-supplied owner map, not from a
server X11 keymap. `d4aa77773e` records that client cleanup runs on the
protocol reader thread and defers the generic key release to the main loop.
This case's overrides of `client_exited()` and `cleanup_protocol()` bypass
that generic release, so they now queue their own retirement through the
subsystem's `idle_add()` instead of releasing keys and reinstalling the native
`wlr_keyboard` from the reader thread.

The current upstream parser/install test module is retained and adapted,
rather than overwritten by the older downstream new-file hunk. Its useful
hello, flat-packet, normalized update, identical-install, configured-default,
readonly, disabled-keyboard, rejection and no-device boundaries remain.
Union, truncation and deduplication expectations are explicitly replaced by
exact positional identity and stable owner assertions. Downstream-specific
normalizer tests live in the separate `keyboard_rmlvo_test.py` module.

The current refresh removes the pre-7.0 wire routes (`f538ec11ac`). Both
client and server now use `keyboard-config` and `keyboard-event`; the case does
not restore unregistered `layout-changed`, `keymap-changed` or `key-action`
handlers. Their owner, delayed-completion, readonly-promotion and group-safety
regressions run through the current packets instead, in every compatibility
leg. Unversioned dictionaries and their singular/query precedence remain
normalizer inputs, not permission to resurrect removed transport. Upstream
`2df332ef9f` and `830feefe13` add input validation: its invalid-string/layout
tests are retained, requiring the stronger bounded atomic rejection and
last-known-good preservation rather than piecemeal sanitization. Readonly
control notification follows its new owner, `subsystem/control.py`, without
restoring the removed `ServerCore` forwarding method.

## Surrounding code and ownership map

The case crosses client discovery, generic protocol code, the native Wayland
server, and the wlroots Cython boundary. These are the relevant responsibilities
in the current source:

| Layer | Relevant responsibility |
| --- | --- |
| `xpra/client/subsystem/keyboard.py` | Creates the GUI helper, puts keyboard properties in the hello packet, schedules delayed configuration after the handshake, and records the server's exact-RMLVO capability before that callback runs. |
| `xpra/client/gui/keyboard_helper.py` | Combines platform discovery with command-line overrides and builds the versioned exact RMLVO block. Every supported peer receives one flat `keyboard-config`, including absent exact-RMLVO negotiation or an alternate backend. |
| `xpra/client/gtk3/keyboard_helper.py`, `xpra/platform/keyboard_base.py`, and `xpra/platform/posix/keyboard.py` | React to a real X11 keymap change and invalidate the cached modifier meanings before the refreshed packet is built. |
| `xpra/server/source/keyboard.py` | Stores one `keyboard_config` per connection and distinguishes a requested recording client from one which was actually authorized to record, preserving upstream event accounting and recording delivery. |
| `xpra/server/subsystem/keyboard.py` | Owns generic packet decoding, key injection, UI-driver arbitration, keyboard-sync, and repeat interfaces. This case extends its internal key/repeat calls with source and wire-key identity without changing the non-Wayland behavior. |
| `xpra/wayland/server/keyboard_config.py` | Normalizes untrusted structured RMLVO data, records presence and last-known-good state, and pins press-time translations. It deliberately does not own the wlroots device. |
| `xpra/wayland/server/subsystem/keyboard.py` | Owns policy and the shared-seat state machine: per-source configurations, deterministic map ownership, validation versus installation, group translation, modifiers, held keys, repeat timers, promotion, rollback, and keyboard information. |
| `xpra/wayland/server/keyboard.pyx` and `wlroots.pxd` | Compile libxkbcommon candidates, build the group-aware lookup index, prepare and swap the native `wlr_keyboard`, verify symbols under an XKB state, and notify the seat. |
| `xpra/wayland/server/subsystem/pointer.py` and `window.py` | Attribute modifier and focus changes to the source which caused them. The pointer path mirrors readonly and UI-driver arbitration before forwarding modifiers; the window path keeps generic readonly handling and adds recording-source guards, while writable non-owner focus remains supported. |
| `xpra/server/subsystem/settings.py` and `xpra/server/subsystem/control.py` | Publish readonly changes before notification side effects so the Wayland manager can settle input and reconcile ownership for client, control-command, and global transitions. |

There is one `wlr_seat` and one installed `wlr_keyboard`, not one native device
per Xpra connection. The per-client `KeyboardConfig` objects describe and
translate each source, while `WaylandKeyboardManager.effective_rmlvo` describes
the single map currently installed on the seat. Keeping those two concepts
separate is the central design constraint.

The normal current-client flow is:

```text
real X11 XKB state changes
  -> GTK keys-changed callback
  -> invalidate cached POSIX modifier meanings
  -> query XKB names and build versioned exact RMLVO properties
  -> hello keymap, then a post-handshake packet when delay is enabled
  -> ClientSession parses the source without touching the seat
  -> add_new_client runs after connection sharing/lock policy
       -> eligible vacant owner: compile and install
       -> delayed source: validate and reserve until a usable update arrives
       -> non-owner/readonly/recorder: validate source-local map only
  -> key events resolve source group + symbol against the installed owner map
  -> wlroots receives the resolved server keycode, group, and modifier state
```

Do not move native device mutation back into hello parsing. The generic client
session has not finished connection acceptance and sharing policy at that
point; `add_new_client()` is the first safe mutation boundary.

Reserving ownership for a delayed source does not block that otherwise
eligible source's input. Before its complete packet arrives it may type any
symbol that resolves against the still-active installed startup/default map.
If completion is rejected or the reservation is withdrawn, the relevant
recovery path must settle those startup-map presses and repeat state before
promotion or fallback. Packet rejection uses `_recover_unapplied_owner()`;
readonly, disconnect, and stale-owner transitions reconcile through
`_reconcile_owner()` and `_settle_input()`. Treating “delayed” as “cannot
inject”, or routing policy transitions through the packet helper, would leave
stuck input or conflate two state-machine boundaries.

## Client discovery and wire compatibility

The client helper must preserve two meanings which older properties overload.
On X11, an authoritative `query_struct` contains the actual comma-separated
XKB layout groups. On Win32, macOS, and some generic helpers, plural `layouts`
and `variants` are lists available for selection, not simultaneous XKB groups.
Consequently, version 1 gives plural fields exact positional semantics only
when `rmlvo-version=1` is present. An unversioned packet prefers the singular
current layout and XKB query values over legacy selection lists.

`get_keymap_spec()` first applies command-line overrides to the detected XKB
names and stores that result in `query_struct`. `get_rmlvo_properties()` then
chooses the effective client values as follows:

- the already override-adjusted authoritative XKB query layout is preferred;
- explicit model, layout, variant, and option overrides therefore replace the
  original detected values before exact serialization;
- a detected singular layout is used when there is no authoritative query;
- an uninitialized base helper omits the exact block instead of claiming an
  empty map; and
- an aggregate detected value such as `us,fr,ru` is not prepended again to an
  identical plural group list.

`XkbRF_GetNamesProp` may omit optional empty rules, model, variant, or options
entries. If the same query contains a layout plus rules or model, those
omissions are authoritative empty values, not permission to inherit a
non-empty server default. The helper therefore sends explicit empties in that
case. The command-line spelling `options=none` also means explicitly empty.

The helper keeps command-line option intent separate from detected runtime
state. `options_option` is the immutable override supplied at construction;
`options` is replaced on every platform query with the current effective XKB
value. Only the former is allowed to override later detection. Conflating the
two makes the first detected non-empty option sticky: a subsequent option
change or explicit clear is silently replaced with the old value, can leave
the stable hash unchanged, and can suppress the update entirely. An explicit
`options=none` is normalized to the empty value in the current flat packet,
including an alternate keyboard backend. It cannot restore a previous detected
option merely because the backend or negotiated representation changes.

The helper carries ordinary query/singular fields alongside exact RMLVO and
must not let them overwrite versioned `layouts` or `variants`. The Wayland
server advertises `keyboard.rmlvo-version=1`; only an exact supported integer
records version 1. Boolean, string, absent or unsupported versions record zero,
but no longer select a different packet family: upstream always sends one
flat `keyboard-config`. An uninitialized helper omits the unavailable exact
block while retaining that current packet shape. Hello can still contain a
nested `keymap` dictionary, and the normalizer also accepts that dictionary
inside current config packets. These input shapes share atomic normalization;
none creates a separate partial-layout transport update.

The post-handshake ordering needs an explicit barrier rather than relying on
the nominal keyboard-data delay. GTK may deliver `keys-changed`, and its
500 ms coalescing timer may expire, before the server hello has selected a wire
version. Every writable helper therefore starts with `server_rmlvo_pending`
set and registers one handshake-completion callback. While that flag is set,
`send_config()` records only `config_pending`; it must not serialize or queue a
stale configuration through the client's own `after_handshake()` send wrapper.
Parsing server capabilities records version 0 or 1 but deliberately leaves the
barrier in place until all handshake parsing has completed. The callback then
clears the barrier and sends the newest configuration at most once. With
`DELAY_KEYBOARD_DATA` it pre-marks the initial configuration as pending; with
delay disabled it sends only when an early change actually occurred. Thus
multiple pre-handshake changes coalesce, a delayed client always completes its
reservation, and a no-delay client retains the established no-initial-packet
behavior without racing exact-RMLVO negotiation.

GTK's coalescing timeout is owned by the helper for its whole lifetime. Cleanup
retires that timeout before resetting negotiated state, disconnects the keymap
signal and drops its keymap reference. An already dispatched callback must
observe the closed helper and return before reconnecting, querying the backend
or rebuilding configuration. Otherwise a keymap change immediately before
disconnect can keep a cleaned helper alive and resume its callbacks afterward.

The normalizer also recognizes the established `xkbmap_*` aliases. Packet
envelopes remain strict: nested and flat payloads must be dictionaries, their
`force` value must be a real boolean, and hello and structured-keymap modifier
lists are read as raw exact builtin sequences and bounded before normalization
or proportional copies. Key-event modifier decoding still belongs to the
generic packet path and must not be mistaken for this structured-map bound.
Current event groups which are boolean, non-integer, negative, or
outside the usable map fall back to zero. Signed integer packet values are
decoded first and bounded by the manager before any wlroots call; flat event
attributes are read without coercing strings, floats, or booleans into an
integer. An absent keyboard-event group uses the protocol's group-zero
default, while the separate internal modifier-only sentinel preserves the
current valid group. The `keyboard` and nested `delay` capability booleans retain
`typedict.boolget()` compatibility, including the scalar wrapper
`{"": value}`; they must be unwrapped through fixed dictionary lookups rather
than by copying the enclosing mapping. Only an internal `None` passed to
`get_keyboard_config()` denotes server defaults. Any other non-dictionary
object is a malformed configuration and must retain its bounded rejection
rather than silently becoming bootstrap state.

With `DELAY_KEYBOARD_DATA`, hello still advertises the bounded structured
configuration and `delay=true`, but omits the large raw keycode maps. The
server may validate that map and reserve a vacant owner slot while the installed
startup/default device remains active. A negotiated patched client ends this
interval with one forced flat `keyboard-config`, so a rules/model plus
layout/variant/options change is one complete transaction. It must not also
send any partial prefix: rules, model, layout, variant and options arrive as
one forced current packet, without a transient hybrid map.

An unnegotiated peer or alternate backend uses the same upstream flat packet.
The helper's actual XKB query and command-line overrides remain authoritative;
backend/name fields do not select an old sender. An unversioned map retains
singular/query precedence in the normalizer, may finish delayed ownership and
is validated exactly like a versioned candidate. A complete packet is
authoritative for modifier meanings; absent sync retains the current policy.
There is no invented end-marker, extra idle, or split installer. Focused tests
cover current delivery without negotiation, alternate backend and explicit
empty options. The live gate additionally requires versioned exact groups and
the complete distinct model to be installed through that same current route.

## Presence-aware RMLVO normalization

`RMLVOConfig` is an immutable effective configuration containing rules, model,
ordered layouts, aligned variants, options, the client's `layout_groups`
capability, and a set recording which effective fields came from the wire or
query rather than defaults. Normalization uses this precedence independently
for each field:

```text
explicit current/versioned field -> query_struct field -> configured default
```

Configured server defaults are themselves normalized field by field against
the hard `BOOTSTRAP_RMLVO` (`evdev/pc105/us` plus empty variant/options), so an
operator may specify only the fields being overridden. Parser-generated empty
command-line values are removed first and therefore remain absent rather than
overriding those fallback fields. If configured-default normalization fails,
or if the resulting structured map cannot compile during setup, the complete
hard bootstrap is installed instead. This fallback layering belongs only to
server startup. An invalid client map is rejected and rolled back to its own
last-known-good state; it is never repaired field by field with bootstrap
values.

Explicit empty rules, model, variant slots, and options therefore differ from
missing values. Variants are padded with empty strings to the layout count, but
they may not outnumber layouts. Neither parser nor hash reorders or
deduplicates groups. Group identity is the `(layout, variant)` pair plus its
duplicate occurrence, so a reorder of repeated layouts remains deterministic.
If a later map contains fewer duplicate occurrences, the old occurrence is
clamped to the last surviving match rather than selecting an unrelated group.

The stable SHA-256 covers every effective RMLVO field and `layout_groups`; it
does not change merely because the same effective value came from a different
wire-presence path. This lets nested and flat equivalents suppress an
unnecessary native replacement without erasing presence semantics during
normalization and diagnostics.

Structured input is untrusted. The parser bounds individual names, aggregate
strings, options, group count, modifier sequences, and modifier-meaning maps
before allocating proportional copies. A full hello may legitimately contain
many unrelated capabilities, so its outer dictionary is not copied or rejected
by total cardinality: the parser probes only a fixed owned-key projection.
Nested `keymap` and `query_struct` dictionaries are independently capped at 64
and 16 top-level entries before that projection. The current full legacy
`keymap` payload uses 19 entries; the base XKB names query uses five before the
helper may add a backend or plural override fields. Layouts are limited to
XKB's four simultaneous groups. Names and options accept the bounded XKB
identifier forms used by installed rules, while slash, filesystem path,
include syntax, control characters and malformed selected mappings are
rejected. Unknown legacy raw keymap fields are never consumed or applied;
rejecting every unknown envelope field would break compatible clients. The
server does not try to prove availability with a language, country, layout,
variant, option, or model allowlist: after syntax and size checks,
libxkbcommon and the installed XKB rules/data are authoritative.

For sequence-valued groups, each element's exact builtin string type and
length are checked before scanning its contents or encoding it. The bounded
name grammar also rejects embedded commas. Checking for a comma first would
still traverse an arbitrarily large builtin string; tests using only hostile
string subclasses cannot expose that distinct ordering error.

Generic command-line parsing materializes absent keyboard options as empty
strings and lists. Wayland setup removes those empty legacy defaults before
normalization, retains `sync` as runtime policy, and now carries the configured
model alongside layout/variant/options. Do not reinterpret parser-generated
empties as explicit versioned wire values; that would reject an ordinary
default startup or override the hard bootstrap incorrectly.

Parsing the RMLVO, sync flag, and modifier meanings is all-or-nothing. A full
structured parse preserves an absent sync value but deliberately clears absent
modifier meanings; the full packet is authoritative for that metadata. The
internal `KeyboardConfig.set_layout()` normalizer helper preserves both when
editing a narrow local configuration, but no removed wire handler calls it.
A bad field records a bounded reason plus a hash of a bounded structural
prefix, then
restores the last usable snapshot. That fingerprint has independent byte,
depth, node, container-item, and scalar limits; it is cycle-safe, keeps unknown
objects opaque, and must not invoke untrusted `repr`, type metadata, or general
container hooks. The code maintains distinct validated and applied snapshots
because a non-owner may successfully compile a newer map without ever
installing it. If its later promotion fails at the native install step,
rollback must return to the last actually applied metadata rather than
presenting the merely validated map as active.

That hook-free boundary also applies before fingerprinting. Real dictionary
subclasses are recognized by identity against the builtin `dict` in their type
MRO, never by equality or an instance-provided `__class__`; owned keys are then
read with builtin `dict` operations. Sequence and scalar types are accepted by
exact type identity, because even apparently harmless tuple membership can
invoke a hostile metaclass `__eq__`. Debug logging must expose only normalized
state and the bounded rejection hash, never format the original wire object.
Ordinary packet decoding normally yields builtins, but direct embedding calls
and regressions exercise these fallbacks, and a malformed object must not gain
a side-effect hook merely because debug logging is enabled.

## Native XKB candidate and device lifecycle

`WaylandKeyboard.compile_keymap()` builds a detached `KeymapCandidate`. It
creates an XKB context and keymap, enumerates every keycode, global group,
level, and symbol, and stores candidates under `(group, keysym)`. Iterating all
global groups is intentional: libxkbcommon wraps keys with shorter per-key
layout arrays, so Return, Space, navigation, and modifiers must remain
resolvable outside group zero.

Libxkbcommon can return a keymap while logging a hard error for an ignored
component, notably an unknown option. A temporary XKB log callback records
that condition so the server rejects the partial result. The callback's user
data points to a C stack flag; it must be cleared before the keymap retains the
context beyond `compile_keymap()`. Every candidate, keymap, and context is
released on success and failure paths. Do not simplify this to checking only
for a non-NULL keymap.

The manager also requires the compiled global group count to equal the exact
requested layout count. A syntactically valid but unavailable map therefore
cannot become the active translation metadata. Unknown models are not rejected
by a Python allowlist because installed rules such as `evdev` deliberately
contain wildcard model handling; a logged libxkbcommon error remains the
failure authority.

Installation has two transactions:

1. Python parses, compiles, indexes, validates the group count, calculates the
   replacement group by layout/variant identity, and snapshots held state.
2. Cython allocates a detached replacement `wlr_keyboard`, applies the keymap,
   repeat settings, safe group, and retained non-held modifiers, and only then
   releases old held keys and swaps the seat's keyboard pointer.

Until the detached `wlr_keyboard_set_keymap()` succeeds, the old device,
keymap, repeat state, modifiers, group, translations, and logical holder state
remain untouched. After the one-way native swap succeeds, Python retires
repeat timers and old press translations, commits the new effective metadata,
and flushes the compositor. Scheduler cleanup errors are made harmless by
retiring timer ownership before calling the scheduler; they cannot split an
already committed native replacement.

The public `set_layout()` wrapper retains upstream's boolean result: a
rejected compile or preparation returns false, while transactional manager
callers use the separate exception-reporting compile/install methods.
Construction refuses to attach a keyboard whose initial map failed. Native
lookup retains `(keycode, group)` results, searching groups in order when no
explicit group is supplied. A closed device refuses installation and returns
the ordinary no-key pair. Installation also settles the native device's own
held-key set, not only a manager-supplied list; direct public replacement must
not silently discard that ownership.

The Cython device is constructed with a small hard `evdev/pc105/us` map so a
no-client or legacy session always has a keyboard. Startup then normalizes and
tries the configured server default transactionally. The successfully
installed startup/default snapshot is retained as
`WaylandKeyboardManager.bootstrap_config`. This state may be a configured map
such as `de/pc104`, not the hard US map. Owner
departure first promotes the earliest remaining eligible client whose source
configuration was validated; only when no such promotion succeeds does it
restore this installed snapshot. If configured normalization or compilation
fails, both Python metadata and the native device use the complete hard
`BOOTSTRAP_RMLVO`, and that hard snapshot becomes `bootstrap_config`. Neither
form is a production language restriction.

Native cleanup is also ordered. It releases pressed keys, detaches the
keyboard only if it is still the seat's current device, calls
`wlr_keyboard_finish()`, and frees it. The Python keyboard subsystem must drop
that device while the compositor and seat still exist; reverse subsystem
cleanup destroys the Wayland manager later. Core subsystems already exist when
`xpra/scripts/server.py` inserts the Wayland manager, but it does so before
`app.init_subsystems()` registers backend subsystems such as the keyboard;
`xpra/server/core.py` then cleans that order in reverse. Those two source
boundaries are what currently guarantee device-before-seat teardown. Moving
device cleanup after seat destruction creates a dangling native pointer.

## Group-aware symbol translation

Client keycodes are not portable across X11, Wayland, Win32, macOS, terminal,
or RFB clients. On the native server they are press identities, not trusted
wlroots keycodes. Resolution derives ordered symbol candidates from:

1. a `KP_*` key name first, because the printable string alone would lose
   keypad and Num Lock semantics;
2. a single printable Unicode `keystr` converted with
   `xkb_utf32_to_keysym()`;
3. the XKB key name; and
4. a bounded numeric keyval only as a final fallback, because other backends
   may use that field for a scan code, toolkit enum, or Unicode value.

The source's requested group is first bounded. A client without
`layout_groups` support, a boolean, negative value, missing legacy group, or an
out-of-range group safely becomes source group zero and is never passed to
wlroots. For a capable client, the manager maps the source
`(layout, variant, duplicate occurrence)` to the installed owner's group. That
match is a preference, not a restriction: the resolver tries the corresponding
occurrence first and then every other installed group in deterministic order
for the actual symbol. When an identity is absent, as it may be for a
non-owner, the deterministic search simply starts at group zero. It never
injects the foreign raw keycode.

The group-aware index is only a candidate list. A temporary `xkb_state` then
verifies that a selected physical key produces the requested symbol under the
exact effective group and modifier level. The resolver may try a bounded set of
Shift, Mod2, and Mod5 toggles for clients which omit a level selector, and it
returns the verified modifier list to the manager. It never toggles away a
modifier backed by another currently held physical key. The returned pair is
the actual server keycode and actual server group.

Symbol priority surrounds group and modifier search: the resolver exhausts all
ordered group preferences and bounded level trials for the printable Unicode
`keystr` before considering a lower-priority key name or numeric keyval. If the
loops are reversed, an unmodified base name such as `q` can win before the
actual `Q` or `@` string has a chance to infer Shift or Level3. Real compiled
XKB coverage, not only the fake policy device, must bind this ordering.

This distinction is what the `us,fr` regression proves. Physical AD01/X11
keycode 24 is `q` in group zero and `a` in group one, while those symbols also
exist on other physical keys. A flat “symbol exists somewhere” lookup can pass
a weak test and still type the wrong character; the assertion must bind symbol,
physical collision, and returned group.

The native keycode includes XKB's offset. `press_key()` sends `keycode - 8` to
wlroots, updates both the keyboard's held-key array and the seat notification,
and supplies modifier state separately with `update_state=false`. Focus enter
therefore sees the native held-key array while the complete client-derived mask
remains authoritative.

## Held keys, modifiers, locks, and repeat

A translation is pinned on press and consumed on release. Positive client
keycodes are the usual identity; clients which send zero for every key fall
back to `(client_keycode, keyname-or-keyval)`. Repeats reuse the original
server keycode/group instead of resolving through the current group or a newly
installed map. They also retain the press-time modifier additions/removals
inferred by the native resolver. A lightweight client's repeated `Q` or `@`
event can omit Shift or Level3 on every packet; keeping only its physical
translation would reset the native level on the second press. Only that
inference delta is retained, so the current packet still controls real
Control/Alt/other modifier changes and shared physical holders remain
authoritative. Release, forced settlement and a rejected native-capacity press
retire the inference with its translation; it must not leak into a reused wire
identity. When policy or replacement forcibly settles a press, a bounded
tombstone ignores later repeats and consumes the eventual release so it cannot
release an unrelated key in the new state.

Two additional maps are required because one native seat is shared:

- `_key_holders[server_keycode]` records every source/wire identity holding
  that key. One client's release reaches wlroots only when the final holder is
  gone; and
- `_modifier_holders[source][modifier]` records depressed physical modifiers,
  while lock and Num Lock are persistent locked state rather than held masks.

Client modifier masks describe the state immediately before the event. The
manager computes the post-event state, aggregates depressed holders from all
eligible clients, and toggles locks only on an accepted press. A modifier's
meaning is pinned at press time so a keymap or `mod_meanings` change cannot
reclassify its release. Modifier-only negative-keycode events remain supported
for Win32 AltGr emulation without injecting a physical key.

Repeat timers are scoped by source and wire-key identity and protected by an
opaque generation token. Removing or replacing a timer retires its ownership
first, so an escaped callback becomes a no-op. Unsynchronized non-modifier
presses are released immediately by the generic path and never become shared
holders. Tracking is bounded per source, across all sources, and by wlroots'
fixed distinct-keycode capacity; alias identities for an already held server
keycode remain legal.

Generic input handling records and injects a press before admitting its repeat
timer. The Wayland wrapper reconciles the source holder in `finally`, using
that recorded press intent. Otherwise a scheduler exception after injection
would leave a pressed native key with no holder, and the matching release
would be discarded as unmatched. This repair does not emit a second press or
introduce another repeat scheduler.

Hello repeat values are accepted only as an exact two-integer bounded pair;
either zero disables both values. Because server capabilities are sent before
`add_new_client()` can validate and install the source map, they report the
active device's repeat contract rather than speculative client values. The
owner's validated repeat settings are activated only with its usable map, and
the detached replacement keyboard inherits the active native values across a
runtime map swap.

Source attribution also applies to mask-only focus and pointer updates. If a
non-owner supplies the current group/modifiers, replacing the owner's map must
not relabel that snapshot as owner state. On departure or readonly transition,
the manager removes only that source's holders, restores surviving state where
possible, and prevents a stale depressed mask from reappearing on later
promotion. Global or owner transitions settle physical input before promotion;
when no eligible source remains, the retained installed startup/default
snapshot resets runtime state.

## Shared sessions, readonly policy, and focus

The first accepted writable, keyboard-enabled, non-recording source claims a
vacant keyboard in deterministic connection acceptance order. Ownership uses
the server-source object identity, not its UUID: reconnects may legitimately
reuse a UUID. Remaining configurations are compiled to validate them, then the
detached candidate is released; only normalized RMLVO, validation, group, and
runtime metadata is retained for translation and future promotion. Promotion
recompiles that configuration before a real replacement installation. If its
hash already equals the active native map, promotion instead transfers the
owner/applied snapshot without another compile, install, or held-state change.
Such a non-owner cannot replace the active seat. Owner departure or loss of
eligibility settles input,
promotes the earliest remaining validated source whose complete configuration
is available, or restores the retained installed startup/default snapshot.

The main state transitions are:

| Event | Required outcome |
| --- | --- |
| Server setup | Normalize configured fields against hard bootstrap fields and install the result if it compiles exactly; after normalization or compile failure, record the rejection and align metadata and device on the complete hard bootstrap map. Retain the successfully installed result as the startup/default snapshot. |
| Hello parse | Create source-local normalized state only; do not mutate the seat. |
| First eligible non-delayed source | Claim by source identity, compile, install, and activate its repeat/modifier/group state. |
| Eligible delayed source | Validate and reserve a vacant slot while the installed startup/default snapshot remains active. One flat config completes the reservation, including an unversioned dictionary or alternate backend. Compatible symbols may still be injected through the startup map during the reservation interval, so a failed or withdrawn completion must settle them before ownership recovery. |
| Non-owner, readonly, or recording source | Compile for validation and future policy changes, but never replace the device. |
| Identical effective owner map | Refresh the source's applied snapshot and ownership metadata without compiling or disturbing held state, even if the config packet says `force`. |
| Invalid parse, compile, or native preparation | Record a bounded rejection, retain the active map and any source-local last-known-good snapshot, and leave a first-time invalid source unusable. |
| Successful runtime replacement | Preserve a valid layout/variant group identity and non-held state, settle old presses/repeats exactly once, then publish the new map. |
| Non-owner departure | Remove only its holders, translations, repeat, and attributable depressed state; retain the owner's map. |
| Owner departure or ineligibility | Settle shared input, promote the earliest usable validated source, or restore the retained installed startup/default snapshot. |
| Server cleanup | Settle input and timers, clear policy state, and detach/free the native keyboard before compositor teardown. |

Keyboard ownership controls installation, not the right of every eligible
shared client to type. A writable non-owner still resolves its own symbol and
group against the owner's installed map, may focus a window, and participates
in shared holder accounting. Readonly, disabled, stale, actually recording,
and recording-requesting sources may neither inject nor own. Keeping
`keyboard_record_requested` separate is deliberate: a denied recorder remains
an ambiguous input source and is excluded even though authorization did not
set `keyboard_record`.

Readonly can change globally, from a client setting, or through a control
command. The manager subscribes through the generic keyboard setup to the
canonical `setting-changed` signal and reads the actual global/per-source
effective policy. Global readonly and the control command emit after applying
policy but before fallible peer sends, matching the existing client-setting
path; unrelated settings preserve upstream's after-send ordering and exact
per-source values. A notification failure must not prevent input settlement.
Both readonly directions matter: re-enabling input clears settled identities
which could otherwise suppress the next real press. Mask-only pointer/focus
sources participate even if their `key_events` counter is still zero.

Recording-only input is rejected at both relevant Wayland window boundaries.
The inner `_focus()` guard protects the wlroots device and modifier state from
direct calls. The packet-level `_process_focus()` guard must run before the
generic window handler: that parent otherwise records a user event and invokes
`sync_focus()` even when the inner focus operation returned early. A synced
peer can raise and present the requested window, then send a new focus packet
as an eligible client. Relying only on the device-level guard therefore leaves
an indirect route back to shared focus as well as observable idle and window
side effects. Writable non-owner clients retain ordinary focus handling; the
guard is specific to actual or requested keyboard-recording sources.

Pointer modifier updates have a similar ordering constraint. The Wayland
override mirrors the generic readonly and UI-driver guards before touching the
keyboard, lets the generic pointer path run, and then applies a source-tagged
modifier update. The keyboard manager performs the final eligibility check,
including recording policy.

The client-session registry removes a source and emits `client-exited` before
closing it and before subsystem `cleanup_protocol()` callbacks run, both on the
protocol reader thread for a lost connection. The Wayland signal handler
queues retirement of that exact registered source to the main loop, ahead of
the queued registry reconciliation, so the seat and native keyboard are only
touched from the main thread and the relative order is unchanged.
Unlike the generic clear-all callback, a non-owner's exit must not release
keys still held by another client. Registry reconciliation remains an
idempotent cleanup fallback: after signal-driven retirement it must not
reinstall bootstrap or reset surviving repeat/modifier state. It still
promotes an already-stale owner if another protocol finishes first. The
regression exercises the real `ClientSessionServer` removal/signal/close
sequence, not just a direct cleanup-method call.

## Information and diagnostics

Per-source keyboard information includes the normalized RMLVO fields,
normalized schema version, wire representation kind, presence set, compiled
group count, sync state, current installation owner metadata, and bounded rejection
status. Only the configuration actually installed on the shared seat carries
an owner value; ownership transfer clears it from former owners and validated
non-owner snapshots. The manager-level `keyboard_owner` may meanwhile name a
delayed source which has only reserved the vacant seat, so it is not by itself
proof that the source's map is installed. Server keyboard information also
exposes that shared owner/reservation, exact effective RMLVO, active compiled
group count, current group, and last rejected client/hash/reason. It
deliberately does not expose raw keymap text. `rmlvo-version` is therefore
always the normalized schema version 1, including for legacy input;
`rmlvo-representation` is the separate provenance field which says `legacy` or
`versioned`.

The manager logs a receipt marker after a structured packet reaches an enabled,
accepted configuration. Malformed outer envelopes and disabled or unregistered
sources do not produce that marker. A later explicit acceptance record is
limited to successful owner installation or identical-map application and
carries the normalized hash, group count, owner, representation, and result;
source-local non-owner validation is not an installation acceptance. These
records diagnose packet ordering and are used by the live gate, but they do not
supersede the actual application text. An invalid update must be visible as a
bounded rejection while the last-known-good native and per-source runtime state
remains usable.

## Case stack and test integration traps

This case has no semantic dependency on another production case and declares
the native `wayland` gate itself. Its commit must apply and test standalone
(`case-check`, `CASE=wayland-client-keymap-sync`). In the `develop` stack it
nevertheless follows the `wayland-subsurface-stream-ownership` and
`wayland-initial-window-state` commits, which touch
`xpra/wayland/server/subsystem/window.py` and the shared Wayland test boundary.
The later `wayland-pointer-surface-target` commit overlaps `wlroots.pxd` and
the pointer subsystem.

`WaylandWindowServerFocusTest` must remain a top-level class alongside the
initial-state and upstream frame-callback test classes after the whole stack is applied.
Its `Packet` import is intentionally local to `focus_packet()`: moving it into
the module import block creates avoidable overlap with the earlier case
commit on the clean base. Conflict-free application and removal (`case-check`,
`stack-check`) cannot prove class ownership or test discovery when neighboring
case commits edit adjacent lines. Inspect the composed class order and run the
focused window test through both the standalone case and `STACK=develop` after
any adjacent edit.

The shared paths have this strict semantic split:

| Case | Authority in the overlapping Wayland boundary |
| --- | --- |
| `wayland-client-keymap-sync` | Keyboard RMLVO/device ABI, shared-seat map ownership, focus-source attribution, readonly/recording arbitration, group-aware key delivery, and source-tagged modifiers. |
| `wayland-initial-window-state` | Current buffer format, frame-alpha publication, popup initial damage ordering, and video-selector inputs; it does not select or mutate the keyboard device. |
| Upstream `FrameCallbackModel` | Ordinary toplevel frame-callback pacing and empty-damage acknowledgement (formerly `wayland-empty-damage-throttle`); it does not own focus or input translation. |
| `wayland-subsurface-stream-ownership` | Composition of subsurfaces into their toplevel's pixels and child frame completion; it does not touch keyboard focus or modifiers. |
| `wayland-pointer-surface-target` | Pointer focus on the surface under the pointer, after this case's modifier hook in the pointer subsystem. |

Conflict resolution must keep both keyboard and pointer Cython declarations,
and keyboard focus must not follow the pointer's surface. Likewise, the keymap
case must not acquire buffer, frame-callback, or subsurface ownership merely
because those behaviors meet in the same server subsystem classes.

That focus test runs under the native gate, but its autospec signature trap
requires `focused-cython` during development and `full-cython` for final
complete-stack coverage: `CYTHONIZE_MORE` compiles the inherited
generic window subsystem. A call arriving through that compiled parent and a
pure-Python call do not expose identical autospec arguments; the compiled call
may omit an explicit positional `self`. Keep the robust assertion as one call
plus exact keyword arguments; restoring a Python-only
`assert_called_once_with(self, ...)` reproduces the full-Cython-only failure.

The same leg makes builtin annotations an executable boundary. The Wayland
event override keeps a `typedict` for convenient source-local reads, but the
compiled generic `KeyboardManager.do_process_keyboard_event(..., kattrs:
dict)` accepts only an exact builtin `dict`, not that subclass. Its `super()`
call must therefore pass an exact copy containing the already sanitized group.
Pure Python and the native-extension-only `wayland` gate both accept the
subclass and cannot detect this regression. The focused compiled mode exposes
the argument boundary early; the complete `full-cython` leg supplies final
integration coverage.

The large Wayland keyboard tests deliberately combine a fake device/manager
layer with real compiled-XKB checks. Fake lookup tables prove policy and state
transitions but cannot prove installed layout data, xkbcommon level selection,
ABI declarations, or native cleanup. Conversely, compiling a keymap only proves
symbol availability, not shared-client behavior. Preserve both layers.
`WaylandKeyboardWireBoundaryTest` invokes the existing setup, hello parsing,
connection acceptance and input APIs on both clean and patched source. Its
clean controls fail on premature hello-time device mutation, a group-one
symbol collision, and a readonly event mutating native modifiers. The fake
device implements current upstream's bool installation and tuple lookup, and
sources inherit the real `KeyboardConnection` accounting/API, so these
failures must not come from stale fixture attributes. Patch-only constants are loaded only
inside the tests which need them, so their absence cannot prevent these
behavioral controls from running. Missing new parser/native APIs in other
tests remain explicit failures; they are not themselves non-vacuous controls
and must never be converted into successful skips.
`unit.wayland.linkage_test` may skip when native modules were not built; the
declared `wayland` gate must build all Wayland extensions and make its isolated
keyboard import non-skipping.

The case also changes narrow generic interfaces whose other backends inherit:
source/key identity on `_handle_key()` and repeat callbacks, and the timing of
the existing readonly notification before peer sends. After an upstream
refresh, inspect every caller and override rather than mechanically retaining
old signatures or adding duplicate signals. Generic X11 key injection and
event accounting remain unchanged, while the Wayland subclass consumes the
extra identity and exact-source lifecycle callbacks.

The case-owned live scenario is tracked in this case directory, outside the
case commit; case commits must never contain `fork-maintenance/` paths, which
belong to control commits. New case-owned upstream test files must keep their
`kogeler` copyright notice. Resolve any of these overlaps inside this case's
commit, while a rebase replays it or with a fixup and `develop-squash`, never
in a neighboring case's commit.

## Commit scope and non-goals

This case owns a presence-aware, bounded RMLVO representation for every
keyboard client; compatible nested and flat dictionary normalization; stable
hashing; transactional libxkbcommon compilation and wlroots installation; and
group-aware keysym translation. It preserves ordered layouts and positionally
aligned empty variants, distinguishes missing from explicitly empty options,
and accepts any bounded combination available in the installed XKB data.

One writable, non-recording client deterministically owns the shared wlroots
keyboard. Readonly, recording-only, and non-owner clients cannot replace it.
Non-owner events translate by normalized layout/variant identity and actual
keysym rather than foreign raw keycodes. Replacement compiles all state before
settling held input, preserves the last known-good state after rejection,
suppresses identical maps, and safely promotes another eligible client or the
retained installed startup/default map when the owner leaves.

It does not:

- accept raw client keymap text, filesystem paths, include expressions, or
  unbounded arbitrary strings;
- impose a language, country, layout, variant, option, or model allowlist;
- require a generated locale when the installed XKB data is sufficient;
- create one wlroots seat or keyboard per client;
- trust a client raw keycode as a native Wayland physical key;
- turn ownership into an exclusive-input policy for otherwise eligible shared
  clients;
- implement an IME, clipboard, paste, synthetic Unicode, or text-input
  protocol; or
- special-case the live fixture, Elsewindow, a launcher profile, `us,ru`, or
  any application identity.

## Regression design

The focused parser and helper tests bind nested/flat equivalence, negotiated
single-packet exact delivery, unnegotiated and alternate-backend current delivery,
pre-handshake change coalescing with keyboard-data delay enabled and disabled,
pending GTK keymap timeout cleanup including an already dispatched callback,
replaceable detected options versus immutable command-line overrides, legacy
and versioned precedence, explicit empties, every hash field, positional
variants, one through four groups, bounded rejection, modifier-cache
invalidation, and last-good snapshots. Manager tests cover runtime replacement and reorder,
owner promotion, duplicate layout identity, readonly and recording policy,
foreign non-owner translation, shared holders, source-scoped repeat, lock and
depressed modifier state, zero-keycode clients, invalid windows, cleanup, and
native-install rollback.

The adapted upstream `keyboard_config_test.py` retains its original boundary
coverage using the shared transactional device fixture; installation records
belong to each compiled candidate, not the last unrelated non-owner compile.
`keyboard_rmlvo_test.py` owns the detailed downstream parser/snapshot checks.
Canonical-signal tests use actual `SignalEmitter` subscriptions and
`KeyboardConnection` sources, including shared-holder departure,
readonly reversal, failed repeat admission, and signal-before-close ordering.
A queued-scheduler control proves that a reader-thread `client-exited` and
`cleanup_protocol()` change neither the native device nor the holder maps
until the main loop drains them, and then retire only the departed holder.
Settings/control-subsystem controls also inject a failed outbound send after the signal.

Real compiled-XKB tests cover arbitrary installed layouts, variants and
options, all four groups, common keys in every global group, the `us,fr` A/Q
collision, Caps/Num Lock, AltGr, dead keys, keypad symbol priority, Unicode
`keystr` priority, unavailable data, logged option rejection, and rules-driven
model behavior. The native gate then compiles and independently imports the
Cython extension so a Python mock cannot hide a declaration or linkage error.
The repeat regression also connects manager input handling to a real compiled
XKB candidate and verifies the repeated physical key still produces `Q` or `@`
with inferred modifiers, under both synchronized and unsynchronized input.

A fresh-interpreter native probe constructs an actual headless compositor,
seat and compiled keyboard. It checks bool installation/refusal, default and
explicit-group tuple lookups, preservation of held keys and modifiers after a
failed compile or closed-candidate refusal, replacement state, and idempotent
device cleanup before seat destruction. This is a native API/state control,
not proof of application keyboard delivery; the complete-stack live fixture
below owns that real protocol/application boundary.

The dedicated positive live scenario is
`tests/live-wayland-keyboard.json`. Before attachment, the runner seeds the
full-stack client's real X11 display with the scenario's *replacement*
map, `evdev/pc105/ge,am,us,fr`, and waits for its baseline structured
acceptance. That baseline carries no application input and is not a third
scenario phase. It is deliberate: the observed phase loop can then change to
the initial map and later back to the replacement map, proving that both
recorded updates are non-identical runtime installations. Seeding the initial
map would let the first observed phase collapse into a silent identical-map
path and weaken the gate.

The first observed phase applies `evdev/pc104/us,fr,ru,ara` and injects
AD01/X11 keycode 24 through groups zero through three, producing `q`, `a`,
`й`, and `ض`. Without reconnecting, the second phase restores
`evdev/pc105/ge,am,us,fr`; the same physical key produces `ქ`, `ճ`, `q`, and
`a`. These values belong to the versioned live-scenario schema; they are not
runner branches or production constants. The full-stack X11 client
advertises each map through the negotiated flat `keyboard-config` form, which
the server must record as `representation=versioned`. Together the two observed maps
exercise XKB's four-group maximum twice and Latin, Cyrillic, Arabic, Georgian,
and Armenian Unicode data.

For each phase the runner verifies the queried client RMLVO and requires the
patched client's versioned structured update to be received, install the expected
hash, and be explicitly accepted in that order. The distinct valid model
fields prove that the complete negotiated update establishes the requested state.
A legacy-only exchange, identical-only result, silent packet, rejection, or
startup-only configuration cannot prove runtime synchronization.

The driver locks each actual XKB group and sends one complete XTEST
press/release pair for the unchanged physical key. It does not call
`xdotool type`, paste, send Unicode, or construct Xpra packets. Every input is
bound to the Xpra client's exact logged `keyboard-event` press/release pair,
the client XKB group and symbol, the server's resolved group/keycode and device
events, and the forwarded fixture window ID.

The server-side fixture is an ordinary focused native-Wayland `Gtk.Entry`. It
receives no scenario or expected string and publishes only its actual ordered
UTF-8 key events and cumulative buffer. That buffer is acceptance authority.
Missing, extra, duplicate, reordered, stale, malformed, packet-only, wrong-key,
or wrong-group evidence fails even when logs and `xpra info` look plausible.
The exact final cumulative sequence for the current scenario is `qaйضქճqa`.
The report also binds unchanged client/server process identities and the same
established TCP connection, runtime replacement, exact server information,
zero fixture exit, application-exit lifecycle, and owned cleanup. Mutation
tests independently invalidate every acceptance-bearing field, including a
plausible packet-only report with no application observation.

The live runner and its job provenance currently require exactly one selected
case to own this scenario. Therefore the case cannot be retired merely because
upstream absorbs the production diff. The scenario must first move to durable
neutral ownership, or to an equivalent generic manifest-declared mechanism,
with the runner, provenance, inventories, schema checks, mutation tests,
contract, and live runbook updated together. The migrated
`live-wayland-keyboard STACK=develop` result must remain part of the mandatory
complete live suite. During an explicit refresh, perform any such migration
and manual composition review before the runtime phase; retirement is not
accepted until the migrated complete-stack boundary passes.

## Invariants not to simplify

- Do not treat legacy plural layout choices as simultaneous groups without the
  versioned exact representation.
- Do not collapse missing and explicitly empty rules, model, variants, or
  options, and do not reorder or deduplicate layout groups.
- Do not include wire-presence provenance in the stable effective-map hash.
- Do not implement rejection diagnostics with `repr`, JSON serialization, or
  general traversal of untrusted objects; preserve the bounded, cycle-safe,
  hook-free structural fingerprint.
- Do not add a language/model allowlist or accept raw keymap text, paths, or
  include syntax; bounded libxkbcommon compilation is availability authority.
- Do not mutate the seat while parsing hello or while merely validating a
  non-owner, readonly, delayed, or recording source.
- Do not release held input before detached native keymap preparation has
  completely succeeded.
- Do not retain the temporary XKB error callback or its stack user data in a
  candidate context.
- Do not flatten `(group, keysym)` lookup to `keysym`, and do not accept a
  candidate keycode without verifying its effective XKB state.
- Do not inject a foreign raw client keycode when source and owner layouts
  differ.
- Do not pass a negative, boolean, group-less, or out-of-range event group to
  wlroots; use the documented group-zero fallback. Preserve the internal
  absent-group sentinel for modifier-only focus/pointer updates: it means
  "keep the current valid device group", not "select group zero", and must be
  resolved before the wlroots call.
- Do not re-resolve a release or repeat through the current map; keep its
  press-time server keycode and group until release or settlement.
- Do not let one source's release unpress a shared server keycode still held by
  another identity.
- Do not lose source attribution for modifiers, group-only focus/pointer state,
  or repeat timers across owner replacement and departure.
- Do not identify an owner solely by UUID or let an actual/requested recorder
  own, inject, or redirect focus.
- Do not remove the outer recording focus guard merely because `_focus()` also
  rejects the source; generic parent side effects occur outside `_focus()`.
- Do not bypass the canonical `setting-changed` readonly notification or the
  exact-source `client-exited` boundary; do not add a duplicate signal.
- Do not release keys or install a native keymap from `client_exited()` or
  `cleanup_protocol()` directly: they run on the protocol reader thread.
- Do not let repeat-timer admission failure orphan an already injected press.
- Do not destroy the native keyboard after its seat, and do not trust an
  optional linkage-test skip in place of the native `wayland` gate.
- Do not trust a clean `case-check` alone when adjacent case commits touch the
  same window subsystem and test module.

### Packet handler naming

Upstream's `unit.net.packet_handler_test.test_all_decorated` treats every
`_process_*` method as a packet handler that must carry `@packet_handler`.
The structured keymap helper called by the decorated `keyboard-config`
handler is therefore named `_apply_structured_keymap()`, not
`_process_structured_keymap()`.

## Required validation

Follow [development and final acceptance](../../docs/runbooks/validation.md)
and the current [case-commit](../../docs/runbooks/case-commits.md),
upstream-test, and live-test runbooks; runners test the committed `HEAD`, so
uncommitted product edits and ad hoc output are not acceptance. In an explicit
refresh, complete the recorded incremental manual review and whole-stack
composition gate before any runtime tests.
The retained tests-only regression must fail non-vacuously against
the embedded clean source. Run all focused modules declared by `case.toml`
with the standalone case after atomic changes, including affected upstream
modules and the real compiled mixin boundary when relevant, then run the native
`wayland` boundary. Exercise the affected focused and native boundaries through
`STACK=develop` so adjacent Wayland case commits and generic interface changes
are exercised together.

Start all nine positive profiles early through
`live-all STACK=develop RUN=<fresh-prefix>`, after the relevant focused/native
prerequisites and without waiting for full upstream suites. Both endpoints
always carry the entire stack; no isolated or partial live run accepts this
case. Require `live-suite-check`. Its keyboard member's live result
must retain the exact versioned scenario digest, both four-group maps, every
press/release observation, authoritative eight-character application sequence,
runtime replacement, connection/process identities, information snapshot,
fixture exit, lifecycle, and owned cleanup. After candidate freeze, fill only
missing or invalidated final requirements, including current quarantine,
the full matrix, and all nine fixed positive stack profiles so this keyboard
case is also tested with the complete rendering, detach, transport-loss,
empty-damage, Vulkan, and OpenGL stack boundaries.
