#!/bin/sh
# Copyright (C) 2026 kogeler
# retry.sh COMMAND [ARGUMENT...]: repeat a command which downloads something.
# Servers break off, and now and then send a damaged file: apt, uv and pip refuse it, but do not ask for it again.
# apt and uv keep what is complete, so that the next attempt takes only what is missing.
set -u

# The name of a mirror stands for several servers, and one of them can be very slow. Every minute apt gets a new
# connection, which may reach another one, and goes on where it stopped. Only downloading may be interrupted.
in_parts() {
  part=0
  while part=$((part + 1)); do
    timeout 60 "$@"
    status=$?
    [ "$status" = 124 ] && [ "$part" -lt 30 ] || return "$status"
    printf 'retry.sh: %s minutes of downloading, a new connection: %.100s\n' "$part" "$*" >&2
  done
}

attempt() {
  case "$1 ${2-}" in
    "apt-get update") in_parts "$@" ;;
    "apt-get install") in_parts "$@" --download-only && "$@" ;;
    *) "$@" ;;
  esac
}

for pause in 5 15 40; do
  attempt "$@" && exit 0
  printf 'retry.sh: the next attempt follows in %s seconds: %.100s\n' "$pause" "$*" >&2
  sleep "$pause"
done
attempt "$@"
