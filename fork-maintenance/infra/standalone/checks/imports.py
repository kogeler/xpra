# Copyright (C) 2026 kogeler
"""Runs inside of the build with its interpreter: import every module which a feature needs, encode one JPH picture.

Arguments: the role, and the packages which this build must not have.
"""
import importlib.util
import json
import os
import re
import sys

GROUPS = {
    "quic": "aioquic aioquic.h3.connection pylsqpack OpenSSL service_identity xpra.net.quic.common "
            "xpra.net.quic.client xpra.net.quic.listener xpra.net.quic.webtransport",
    "gtk client": "xpra.client.gtk3.client_base xpra.client.gtk3.window.factory xpra.gtk.window",
    "x11": "xpra.x11.bindings.core xpra.x11.bindings.window xpra.x11.bindings.keyboard xpra.x11.bindings.randr "
           "xpra.x11.bindings.test xpra.x11.gtk.bindings",
    "opengl": "OpenGL OpenGL.GL OpenGL.GL.ARB.framebuffer_object OpenGL_accelerate OpenGL.EGL OpenGL.GLX "
              "xpra.opengl.backing xpra.platform.posix.gl_context xpra.client.gtk3.opengl.native_window",
    "codecs": "xpra.codecs.x264.encoder xpra.codecs.openh264.decoder xpra.codecs.openh264.encoder "
              "xpra.codecs.vpx.encoder xpra.codecs.vpx.decoder xpra.codecs.jpeg.encoder xpra.codecs.jpeg.decoder "
              "xpra.codecs.webp.encoder xpra.codecs.webp.decoder xpra.codecs.avif.encoder xpra.codecs.avif.decoder "
              "xpra.codecs.jph.encoder xpra.codecs.jph.decoder xpra.codecs.dav1d.decoder xpra.codecs.aom.decoder "
              "xpra.codecs.de265.decoder xpra.codecs.vpl.encoder xpra.codecs.libva.encoder xpra.codecs.libva.decoder "
              "xpra.codecs.libyuv.converter xpra.codecs.pillow.encoder xpra.codecs.pillow.decoder PIL.Image",
    "network": "xpra.net.lz4.lz4 xpra.net.brotli.compressor xpra.net.zstd.zstd xpra.net.rencodeplus.rencodeplus "
               "xpra.net.qrcode.qrencode asyncssh paramiko zeroconf uvloop netifaces socks",
    "system": "xpra.seccomp._native xpra.platform.pam xpra.platform.posix.proc_libproc "
              "xpra.platform.posix.sd_listen cairo dbus dbus.mainloop.glib yaml xdg watchdog psutil setproctitle lxml.etree",
    "sound": "xpra.gstreamer.common xpra.audio.src xpra.audio.sink",
    "printing": "cups xpra.platform.posix.printing",
    "authentication": "fido2.ctap1 fido2.hid xpra.challenge.fido2 xpra.auth.fido2 oauthlib.oauth2 jwcrypto.jwt "
                      "jwcrypto.jwk keycloak xpra.auth.keycloak xpra.auth.oauth pyotp xpra.auth.otp xpra.auth.pam",
}
role, *without = sys.argv[1:]
if role == "server":
    GROUPS["wayland"] = "xpra.wayland.server.compositor"
report = {"failed": {}, "imported": 0}
for group, names in GROUPS.items():
    for name in names.split():
        if name.startswith(tuple(f"{package}." for package in without)):
            continue
        try:
            importlib.import_module(name)
            report["imported"] += 1
        except Exception as e:
            report["failed"][name] = f"{group}: {type(e).__name__}: {e}"
report["present"] = [name for name in without if importlib.util.find_spec(name)]


def gstreamer_overrides():
    from xpra.gstreamer.common import import_gst
    fraction = import_gst().Fraction(1, 2)  # only the overrides of gst-python accept arguments
    assert (fraction.num, fraction.denom) == (1, 2), str(fraction)


try:
    gstreamer_overrides()
except Exception as e:
    report["failed"]["gi.overrides.Gst"] = f"sound: {type(e).__name__}: {e}"

bundle = os.path.dirname(os.path.dirname(os.path.dirname(sys.executable)))
report["outside"] = sorted({m.__file__ for m in list(sys.modules.values()) if getattr(m, "__file__", None)
                            and os.path.isabs(m.__file__) and not m.__file__.startswith(bundle)})
with open("/proc/self/maps") as f:
    libraries = {line.split()[-1] for line in f if ".so" in line}
report["bundled"] = sorted(os.path.basename(x) for x in libraries if x.startswith(bundle)
                           and not re.search(r"\.(cpython-314-(x86_64|aarch64)-linux-gnu|abi3)\.so$", x))
report["system_python"] = sorted(x for x in libraries if "python" in x and not x.startswith(bundle))


def jph_roundtrip():
    from xpra.codecs.image import ImageWrapper
    from xpra.codecs.jph import decoder, encoder
    from xpra.util.objects import typedict
    size = 32
    pixels = bytes((x * 37 + y * 17 + channel * 71) % 256
                   for y in range(size) for x in range(size) for channel in range(3))
    image = ImageWrapper(0, 0, size, size, (pixels, ), "RGB", 24, size * 3, bytesperpixel=3,
                         planes=ImageWrapper.PACKED)
    encoded = encoder.encode("jph", image, typedict({"quality": 100}))
    decoded = decoder.decompress(bytes(encoded[1].data), typedict())
    stride, raw = decoded.get_rowstride(), bytes(decoded.get_pixels())
    assert decoded.get_pixel_format() == "BGRX", decoded.get_pixel_format()
    return pixels == bytes(raw[y * stride + x * 4 + channel]
                           for y in range(size) for x in range(size) for channel in (2, 1, 0))


try:
    report["jph"] = "lossless" if jph_roundtrip() else "the pixels differ"
except Exception as e:
    report["jph"] = f"{type(e).__name__}: {e}"
print("REPORT " + json.dumps(report))
