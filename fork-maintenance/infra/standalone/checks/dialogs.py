# Copyright (C) 2026 kogeler
"""An application, run by the Python of the build, with one dialog at a time: Escape or Ctrl+w closes it, and the next one follows."""
import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402


def pressed(window, event) -> None:
    name = Gdk.keyval_name(event.keyval)
    control = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
    print("press", name, "with control" if control else "alone", flush=True)
    if name == "Escape" or (name == "w" and control):
        window.destroy()
        # until then the client has no window which could report the release of the key:
        GLib.timeout_add(250, dialog)


def dialog() -> None:
    window = Gtk.Window(title="check-dialog")
    window.set_default_size(200, 150)
    window.connect("key-press-event", pressed)
    window.show_all()


dialog()
Gtk.main()
