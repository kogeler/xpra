#!/bin/sh
# Copyright (C) 2026 kogeler
# fetch.sh URL SHA256 FILE: download one pinned archive.
set -eu
curl -sSfL --retry 3 -o "$3" "$1"
echo "$2  $3" | sha256sum -c - > /dev/null
