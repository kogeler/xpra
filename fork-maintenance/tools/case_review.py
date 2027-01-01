# Copyright (C) 2027 kogeler
"""The results of several case reviews in one list, written by several agents at the same time.

The list is a Markdown file of the operator with one block for every case:

    <!-- stage1:<slug>:begin -->
    <!-- stage1:<slug>:end -->

A writer replaces its own block only. A lock makes the writers wait for each
other, and the file is replaced as a whole, so that a reader never sees a half.
"""

from __future__ import annotations

import argparse
import fcntl
import os
import sys
import tempfile
from pathlib import Path


def put_result(path: Path, slug: str, text: str) -> None:
    text = text.strip()
    if not text or "<!-- stage1:" in text:
        raise ValueError("the result is empty, or contains the marker of a block")
    begin, end = (f"<!-- stage1:{slug}:{edge} -->" for edge in ("begin", "end"))
    # the directory is locked, because the file itself is replaced:
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        content = path.read_text(encoding="utf8")
        if content.count(begin) != 1 or content.count(end) != 1 or content.index(begin) > content.index(end):
            raise ValueError(f"{path} has no single block for {slug!r}")
        head, rest = content.split(begin)
        tail = rest.split(end)[1]
        with tempfile.NamedTemporaryFile("w", encoding="utf8", dir=path.parent, delete=False) as new:
            new.write(f"{head}{begin}\n{text}\n{end}{tail}")
        os.chmod(new.name, path.stat().st_mode & 0o777)
        os.replace(new.name, path)
    finally:
        os.close(directory)


def main() -> int:
    parser = argparse.ArgumentParser(description="Put the result of stage 1 into the block of its case")
    parser.add_argument("list", type=Path)
    parser.add_argument("slug")
    parser.add_argument("text", type=Path)
    args = parser.parse_args()
    try:
        put_result(args.list.resolve(), args.slug, args.text.read_text(encoding="utf8"))
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"result of {args.slug} written to {args.list}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
