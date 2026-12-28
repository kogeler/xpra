#!/bin/sh
# Copyright (C) 2026 kogeler
# Install exactly uv.lock: build tools first, then pycairo and the others, then
# pygobject, which needs the headers of pycairo.
set -eu
cd /build
sh /build/retry.sh python3 /build/uv_sync.py -q --only-group build
# without this check a missing flag costs a third of the frames and nothing else shows it:
python3 - <<'EOF'
from setuptools._distutils.ccompiler import new_compiler
from setuptools._distutils.sysconfig import customize_compiler
compiler = new_compiler()
customize_compiler(compiler)
assert {"-O2", "-DNDEBUG", "-fno-strict-overflow"} <= set(compiler.compiler_so), compiler.compiler_so
EOF
sh /build/retry.sh python3 /build/uv_sync.py -q --group build --no-install-package pygobject
site=$(python3 -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
PKG_CONFIG_PATH="$PKG_CONFIG_PATH:$site/cairo/include" sh /build/retry.sh python3 /build/uv_sync.py -q --group build
uv sync -q --locked --group build --check
uv pip check -q
rm -rf "$UV_CACHE_DIR"
# the wheels install their headers without the pkg-config files which describe them:
ln -s "../lib/python3.14/site-packages/cairo/include" /opt/python/include/pycairo
test -f /opt/python/include/python3.14/pygobject/pygobject-3.0/pygobject.h
test -f /opt/python/include/pycairo/py3cairo.h
pkg-config --exists pygobject-3.0 py3cairo
