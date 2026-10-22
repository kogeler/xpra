#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 kogeler
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import ctypes
import os
import shlex
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


def create_decoder_under_filter(library_path: str) -> None:
    from xpra.seccomp import install_filter
    from xpra.seccomp.draw import DECODE_SYSCALLS
    library = ctypes.CDLL(library_path)
    library.libva_decoder_create.argtypes = (
        ctypes.POINTER(ctypes.c_void_p), ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_char_p,
    )
    library.libva_decoder_destroy.argtypes = (ctypes.c_void_p, )
    os.environ["XPRA_LIBVA_DEVICE"] = "/dev/null"
    assert library.libva_decode_startup() == 0
    install_filter(DECODE_SYSCALLS, "errno")
    try:
        os.close(os.open("/dev/null", os.O_RDONLY))
    except PermissionError:
        pass
    else:
        raise AssertionError("the decode filter does not deny `open`")
    context = ctypes.c_void_p()
    status = library.libva_decoder_create(ctypes.byref(context), b"h264", 128, 128, b"YUV420P")
    assert status == 0, f"libva_decoder_create returned {status}"
    library.libva_decoder_destroy(context)


class LibVADisplayTest(unittest.TestCase):

    def test_create_decoder_under_decode_filter(self):
        # `va_decode.c` itself, linked with a VA driver which needs no GPU:
        source = Path(__file__).resolve().parents[4]
        flags = subprocess.check_output(("pkg-config", "--cflags", "--libs", "libva", "libva-drm"), text=True)
        build = source / "build"
        build.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=build) as tmpdir:
            library = os.path.join(tmpdir, "va_decode.so")
            subprocess.run((
                "cc", "-shared", "-fPIC", "-Wl,-Bsymbolic-functions", "-o", library,
                str(source / "xpra/codecs/libva/va_decode.c"), str(Path(__file__).with_suffix(".c")),
                *shlex.split(flags),
            ), check=True)
            # the filter cannot be removed, so it is installed in another process:
            proc = subprocess.run((sys.executable, __file__, library), capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1].endswith(".so"):
        create_decoder_under_filter(sys.argv[1])
    else:
        unittest.main()
