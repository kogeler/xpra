#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""uv_sync.py ARGUMENT...: `uv sync --locked`, with the files of uv.lock from the directory of downloads.

uv asks a server in this process instead of PyPI, and compares every file with the hash in uv.lock as usual.
Without that directory it is `uv sync --locked` and nothing else.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STORE = Path("/downloads")
FETCH = Path(__file__).resolve().parent / "fetch.sh"
FILE = re.compile(r'url = "(https://files\.pythonhosted\.org/[^"]+/([^"/]+))", hash = "sha256:([0-9a-f]{64})"')


class Files(BaseHTTPRequestHandler):
    urls: dict[str, str] = {}

    def do_GET(self) -> None:
        digest = self.path.split("/")[1]
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "file"
            found = digest in self.urls and not subprocess.run(["sh", FETCH, self.urls[digest], digest, target], check=False).returncode
            content = target.read_bytes() if found else b""
        self.send_response(200 if found else 502)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *arguments: object) -> None:
        """uv reports what fails."""


def main() -> int:
    command = ["uv", "sync", "--locked", *sys.argv[1:]]
    if not STORE.is_dir():
        return subprocess.run(command, check=False).returncode
    lock = Path("uv.lock")
    original = lock.read_text(encoding="utf-8")
    Files.urls = {digest: url for url, _name, digest in FILE.findall(original)}
    with ThreadingHTTPServer(("127.0.0.1", 0), Files) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        address = f"http://127.0.0.1:{server.server_port}"
        lock.write_text(FILE.sub(rf'url = "{address}/\3/\2", hash = "sha256:\3"', original), encoding="utf-8")
        try:
            return subprocess.run(command, check=False).returncode
        finally:
            lock.write_text(original, encoding="utf-8")
            server.shutdown()


if __name__ == "__main__":
    sys.exit(main())
