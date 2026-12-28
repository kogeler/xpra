# Copyright (C) 2026 kogeler
"""Start of the Python inside of the standalone build."""
import fcntl
import os
import re
import shutil
import sys
import time
import warnings

VERSION_DIRECTORY = re.compile(r"[0-9a-f]{64}")
PAYLOAD = "xpra.tar.gz"
IN_USE = "in-use.lock"
# a version which nobody has started for so long is removed; it is long enough for
# a weekend, and for another version which has unpacked itself but does not hold its lock yet:
UNUSED_SECONDS = 3 * 24 * 60 * 60


def hold_version(directory: str) -> None:
    """Every process of this version shares the lock; the kernel releases it when the last one is gone."""
    descriptor = os.open(os.path.join(directory, IN_USE), os.O_RDWR | os.O_CREAT, 0o600)
    # the descriptor stays open for the life of the process, programs which it starts do not get it
    fcntl.flock(descriptor, fcntl.LOCK_SH | fcntl.LOCK_NB)
    os.utime(descriptor)


def last_start(directory: str) -> float:
    """A version which has never been started has no lock: then the time when it was unpacked counts."""
    try:
        return os.lstat(os.path.join(directory, IN_USE)).st_mtime
    except FileNotFoundError:
        return os.lstat(directory).st_mtime


def remove_unused(directory: str) -> None:
    """Delete one unpacked version, unless it was started lately or a process holds it."""
    try:
        if time.time() - last_start(directory) < UNUSED_SECONDS:
            return
        descriptor = os.open(os.path.join(directory, IN_USE), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # nobody can start from it while it is being deleted:
            cache, name = os.path.split(directory)
            doomed = os.path.join(cache, f".old-{name}-{os.getpid()}")
            os.rename(directory, doomed)
        finally:
            os.close(descriptor)
        shutil.rmtree(doomed, ignore_errors=True)
    except OSError:
        return  # in use, or the next start tries again


def clean_cache(directory: str) -> None:
    """Other programs may share the directory: only what has the payload of Xpra inside is a version of it."""
    cache, current = os.path.split(directory)
    for name in os.listdir(cache):
        if VERSION_DIRECTORY.fullmatch(name) and name != current and os.path.isdir(os.path.join(cache, name, PAYLOAD)):
            remove_unused(os.path.join(cache, name))
        elif re.fullmatch(r"\.old-[0-9a-f]{64}-\d+", name):
            shutil.rmtree(os.path.join(cache, name), ignore_errors=True)  # an interrupted removal


# the launcher sets these, only for the process which it starts; the programs of the session must not see them:
started_by_user = "SCIE" in os.environ
for variable in ("SCIE", "SCIE_ARGV0", "SCIE_BOOT"):
    os.environ.pop(variable, None)
# .../<version>/xpra.tar.gz/python/bin/python3.14
version = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(sys.executable)))))
if VERSION_DIRECTORY.fullmatch(os.path.basename(version)):
    try:
        hold_version(version)
        if started_by_user:
            clean_cache(version)
    except OSError:
        pass  # Xpra works without it, ie: if the cache is read-only

# this Python ignores the variables of others (`-I`), so the live tests have one of their own:
for option in filter(None, os.environ.get("XPRA_STANDALONE_WARNINGS", "").split(",")):
    warnings._setoption(option)

# Xpra looks below `sys.prefix` for the menus, keymaps, sessions and ssh configuration of the host.
# It finds its own files from the path of its script, and the modules are already located.
sys.prefix = sys.exec_prefix = "/usr"
