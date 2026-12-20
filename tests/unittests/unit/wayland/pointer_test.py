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
        window.get_surface.return_value = Mock(xdg_surface_ptr=0x1234)
        server = Mock()
        server.subsystems = {"window": window}
        manager = WaylandPointerManager(server)
        manager.pointer_device = Mock()
        manager.pointer_device.enter_surface.return_value = True
        for _ in range(2):
            # the pointer may have moved to another surface of the same window:
            target = manager.get_pointer_target(Mock(), 7, (500, 400), {"window-position": (12, 34)})
            self.assertEqual(tuple(target), (12, 34))
        self.assertEqual(manager.pointer_device.enter_surface.call_count, 2)
        manager.pointer_device.enter_surface.assert_called_with(0x1234, 12, 34)
        self.assertEqual(window.pointer_focus, 7)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
