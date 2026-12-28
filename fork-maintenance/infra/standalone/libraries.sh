#!/bin/sh
# Copyright (C) 2026 kogeler
# Build the bundled libraries which are not Python packages.
set -eu
mkdir -p /src/wlroots /src/gst-python /src/html5
sh /build/retry.sh sh /build/fetch.sh "$WLROOTS_URL" "$WLROOTS_SHA256" /tmp/wlroots.tar
sh /build/retry.sh sh /build/fetch.sh "$GST_PYTHON_URL" "$GST_PYTHON_SHA256" /tmp/gst-python.tar
sh /build/retry.sh sh /build/fetch.sh "$HTML5_URL" "$HTML5_SHA256" /tmp/html5.tar
sh /build/retry.sh sh /build/fetch.sh "$SCIE_JUMP_URL" "$SCIE_JUMP_SHA256" /opt/scie-jump
chmod 0755 /opt/scie-jump
for name in wlroots gst-python html5; do
    tar -C "/src/$name" --strip-components=1 --no-same-owner -xf "/tmp/$name.tar"
    rm "/tmp/$name.tar"
done
# the Wayland server is headless: no DRM, libinput or X11 backend and no session
cd /src/wlroots
meson setup build --prefix=/opt/wlroots --libdir=lib --buildtype=release -Dwerror=false \
    -Dbackends=[] -Drenderers=gles2 -Dallocators=gbm -Dsession=disabled -Dxwayland=disabled \
    -Dcolor-management=disabled -Dlibliftoff=disabled -Dxcb-errors=disabled -Dexamples=false > /build/wlroots.log
ninja -C build install >> /build/wlroots.log || { tail -40 /build/wlroots.log; exit 1; }
echo /opt/wlroots/lib > /etc/ld.so.conf.d/wlroots.conf
ldconfig
# only the overrides of `gi`: the plugin runs python code inside of other GStreamer programs
cd /src/gst-python
meson setup build --prefix=/opt/python --libdir=lib --buildtype=release -Dplugin=disabled -Dtests=disabled \
    > /build/gst-python.log || { tail -40 /build/gst-python.log; exit 1; }
ninja -C build install >> /build/gst-python.log || { tail -40 /build/gst-python.log; exit 1; }
# GstAnalytics would need a library of the "bad" plugins, and Xpra does not use it:
rm "$(python3 -c 'import sysconfig; print(sysconfig.get_path("purelib"))')"/gi/overrides/*[aA]nalytics*
