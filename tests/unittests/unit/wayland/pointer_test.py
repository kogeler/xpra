#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 kogeler
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import Mock

from xpra.wayland.server.subsystem.pointer import WaylandPointerManager


class WaylandPointerTargetTest(unittest.TestCase):

    def test_the_surface_is_entered_at_the_window_position(self):
        # clients send the absolute position, and the one relative to the window as a property:
        window = Mock(pointer_focus=0)
        window.get_window.return_value = None
        window.get_surface.return_value = Mock(xdg_surface_ptr=0x1234)
        server = Mock(readonly=False)
        server.subsystems = {"window": window}
        server.get_server_source.return_value = Mock(effective_readonly=lambda: False)
        server.get_sources_by_type.return_value = ()
        manager = WaylandPointerManager(server)
        manager.pointer_device = device = Mock()
        device.enter_surface.return_value = True
        for x, y in ((12, 34), (13, 36)):
            position = (500 + x, 400 + y)
            manager.process_mouse_common(Mock(), -1, 7, position, {"window-position": (x, y)})
            self.assertEqual(device.move_pointer.call_args.args[:2], (x, y))
            self.assertEqual(manager.get_pointer_position(), position)
        # the device finds the surface under the pointer when it moves within the window:
        device.enter_surface.assert_called_once_with(0x1234, 12, 34)
        self.assertEqual(window.pointer_focus, 7)
        manager.process_mouse_common(Mock(), -1, 0, (5, 6), {})
        device.leave_surface.assert_called_once_with()
        self.assertEqual(window.pointer_focus, 0)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
