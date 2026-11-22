#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 kogeler
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
A resized software output must not leave entries for freed buffers in the renderer,
which writes into them at shutdown: glibc's checking allocator makes that fatal.
"""

import os
import subprocess
import sys
import tempfile
import unittest

PROBE = r"""
import gc
from xpra.wayland.server.compositor import WaylandCompositor

compositor = WaylandCompositor()
outputs = []
compositor.connect("new-output", outputs.append)
compositor.add_socket()
compositor.start_backend()
compositor.flush()
assert outputs, "no output"
output = outputs[0]
held = []
for width, height in ((1280, 1024), (1600, 900), (1024, 768), (1920, 1200), (800, 600), (1366, 768)) * 2:
    assert output.resize(width, height) == (width, height)
    compositor.flush()
    held.append([bytearray(300) for _ in range(2000)])
held.append([{"k%i" % i: bytearray(i % 3000 + 1), "t": (i, str(i)), "l": [i] * (i % 50)} for i in range(20000)])
compositor.cleanup()
del held
gc.collect()
print("software allocator teardown complete", flush=True)
"""

ROUNDS = 3


class SoftwareAllocatorTest(unittest.TestCase):

    def test_resized_software_output_teardown(self):
        for attempt in range(ROUNDS):
            with tempfile.TemporaryDirectory(prefix="xpra-wayland-sw-") as runtime:
                env = dict(
                    os.environ,
                    XDG_RUNTIME_DIR=runtime,
                    XPRA_WAYLAND_GPU="no",
                    WLR_RENDERER="pixman",
                    LD_PRELOAD="libc_malloc_debug.so.0",
                    MALLOC_CHECK_="3",
                    PYTHONMALLOC="malloc",
                    PYTHONFAULTHANDLER="1",
                )
                proc = subprocess.run([sys.executable, "-c", PROBE], env=env, capture_output=True,
                                      text=True, timeout=120, check=False)
            output = proc.stdout + proc.stderr
            self.assertNotIn("cannot be preloaded", output)
            self.assertEqual(proc.returncode, 0,
                             f"attempt {attempt + 1}: probe exited with {proc.returncode}:\n{output[-4000:]}")
            self.assertIn("software allocator teardown complete", proc.stdout, output[-4000:])


def main():
    unittest.main()


if __name__ == "__main__":
    main()
