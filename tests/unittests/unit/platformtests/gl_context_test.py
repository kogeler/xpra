#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest
from unittest.mock import patch

from xpra.os_util import POSIX, OSX, gi_import
from xpra.platform.gl_context import NOGLContext
from unit.process_test_util import DisplayContext


class NOGLContextTest(unittest.TestCase):

    def test_import_error(self):
        # the reason must not be lost, `xpra opengl` shows it to the user:
        with patch("xpra.platform.import_module", side_effect=ImportError("cannot import name 'test'")):
            with self.assertRaisesRegex(ImportError, "cannot import name 'test'"):
                NOGLContext()

    def test_no_import_error(self):
        with patch("xpra.platform.import_module"):
            with self.assertRaisesRegex(NotImplementedError, "no OpenGL context"):
                NOGLContext()


@unittest.skipUnless(POSIX and not OSX, "GLX only")
class GLXContextTest(unittest.TestCase):

    def test_alpha_visual(self):
        # X11 only shows a window as transparent if its visual has 32 bits:
        with DisplayContext():
            # restored by the `DisplayContext`:
            os.environ["LIBGL_ALWAYS_SOFTWARE"] = "1"
            Gdk = gi_import("Gdk")
            GdkX11 = gi_import("GdkX11")
            from xpra.platform.posix.gl_context import GLXContext
            context = GLXContext(True)
            try:
                visual = GdkX11.X11Screen.lookup_visual(Gdk.Screen.get_default(), context.visual_id)
                self.assertEqual(visual.get_depth(), 32)
            finally:
                context.destroy()


def main():
    unittest.main()


if __name__ == '__main__':
    main()
