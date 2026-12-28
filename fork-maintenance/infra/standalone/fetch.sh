#!/bin/sh
# Copyright (C) 2026 kogeler
# fetch.sh URL SHA256 FILE: download one pinned archive; use it with retry.sh.
set -eu
matches() {
  [ -e "$1" ] && echo "$2  $1" | sha256sum --status -c - 2> /dev/null
}
store=${XPRA_DOWNLOADS:-/downloads}/sha256  # see downloads.py; it does not have to exist
if [ -d "$store" ] && matches "$store/$2" "$2"; then
  touch "$store/$2"
  cp "$store/$2" "$3"
fi
matches "$3" "$2" || curl -sSfL --speed-limit 100000 --speed-time 30 -o "$3" "$1"
echo "$2  $3" | sha256sum -c - > /dev/null
if [ -d "$store" ] && ! matches "$store/$2" "$2"; then
  new=$(mktemp "$store/.new.XXXXXX")
  cp "$3" "$new"
  chmod 644 "$new"
  mv "$new" "$store/$2"
fi
