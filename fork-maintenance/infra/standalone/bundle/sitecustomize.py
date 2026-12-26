# Copyright (C) 2026 kogeler
"""Start of the Python inside of the standalone build."""
import fcntl
import os
import re
import shutil
import sys
import time

VERSION_DIRECTORY = re.compile(r"[0-9a-f]{64}")
IN_USE = "in-use.lock"
# another version may have unpacked itself just now, before its first process holds the lock:
UNPACK_SECONDS = 60


def hold_version(directory: str) -> None:
    """Every process of this version shares the lock; the kernel releases it when the last one is gone."""
    descriptor = os.open(os.path.join(directory, IN_USE), os.O_RDWR | os.O_CREAT, 0o600)
    # the descriptor stays open for the life of the process, programs which it starts do not get it
    fcntl.flock(descriptor, fcntl.LOCK_SH | fcntl.LOCK_NB)


def remove_unused(directory: str) -> None:
    """Delete one unpacked version, unless a process holds it."""
    if time.time() - os.lstat(directory).st_mtime < UNPACK_SECONDS:
        return
    try:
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


def keep_one_version(directory: str) -> None:
    cache, current = os.path.split(directory)
    for name in os.listdir(cache):
        if VERSION_DIRECTORY.fullmatch(name) and name != current:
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
            keep_one_version(version)
    except OSError:
        pass  # Xpra works without it, ie: if the cache is read-only

# Xpra looks below `sys.prefix` for the menus, keymaps, sessions and ssh configuration of the host.
# It finds its own files from the path of its script, and the modules are already located.
sys.prefix = sys.exec_prefix = "/usr"
