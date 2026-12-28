#!/bin/sh
# Copyright (C) 2026 kogeler
# retry.sh COMMAND [ARGUMENT...]: repeat a command which downloads something.
# Servers break off, and now and then send a damaged file: apt, uv and pip refuse it, but do not ask for it again.
# apt and uv keep what is complete, so that the next attempt takes only what is missing.
set -u
store=/downloads/sha256  # see downloads.py; it does not have to exist
archives=/var/cache/apt/archives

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

matches() {  # FILE SHA256
  [ -e "$1" ] && echo "$2  $1" | sha256sum --status -c - 2> /dev/null
}

# The lines are the names of package files with their SHA-256, as apt has them from its signed lists.
take_packages() {
  while read -r name hash; do
    [ -e "$store/$hash" ] || continue
    if matches "$store/$hash" "$hash"; then
      touch "$store/$hash" && cp "$store/$hash" "$archives/$name"
    else
      rm -f "$store/$hash"
    fi
  done
}

keep_packages() {
  while read -r name hash; do
    [ ! -e "$store/$hash" ] && matches "$archives/$name" "$hash" || continue
    new=$(mktemp "$store/.new.XXXXXX") && cp "$archives/$name" "$new" && chmod 644 "$new" && mv "$new" "$store/$hash"
  done
}

install_packages() {
  wanted=$(mktemp)
  if [ -d "$store" ]; then
    mkdir -p "$archives"  # the smallest images do not have it
    "$@" -o Acquire::ForceHash=SHA256 --print-uris -qq \
      | awk '/^\047/ && split($NF, hash, ":") == 2 && hash[1] == "SHA256" { print $(NF - 2), hash[2] }' > "$wanted"
    take_packages < "$wanted"
  fi
  in_parts "$@" --download-only
  downloaded=$?
  keep_packages < "$wanted"
  rm -f "$wanted"
  [ "$downloaded" = 0 ] && "$@"
}

attempt() {
  case "$1 ${2-}" in
    "apt-get update") in_parts "$@" ;;
    "apt-get install") install_packages "$@" ;;
    *) "$@" ;;
  esac
}

for pause in 5 15 40; do
  attempt "$@" && exit 0
  printf 'retry.sh: the next attempt follows in %s seconds: %.100s\n' "$pause" "$*" >&2
  sleep "$pause"
done
attempt "$@"
