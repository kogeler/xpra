#!/bin/sh
# Copyright (C) 2026 kogeler
# retry.sh COMMAND [ARGUMENT...]: repeat a command which downloads something.
# Servers break off, and now and then send a damaged file: apt, uv and pip refuse it, but do not ask for it again.
# apt and uv keep what is complete, so that the next attempt takes only what is missing.
set -u
for pause in 5 15 40; do
  "$@" && exit 0
  printf 'retry.sh: the next attempt follows in %s seconds: %.100s\n' "$pause" "$*" >&2
  sleep "$pause"
done
exec "$@"
