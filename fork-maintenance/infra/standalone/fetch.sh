#!/bin/sh
# Copyright (C) 2026 kogeler
# fetch.sh URL SHA256 FILE: download one pinned archive; use it with retry.sh.
set -eu
curl -sSfL --speed-limit 100000 --speed-time 30 -o "$3" "$1"
echo "$2  $3" | sha256sum -c - > /dev/null
