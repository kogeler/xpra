# Copyright (C) 2026 kogeler
"""The QUIC client of Xpra, run by the Python of the build: does it notice a handshake which ends early?

Its event loop is busy for DELAY seconds right after the first packet, so the answer of the server is there
before the client waits for it. Prints one JSON object: how many handshakes were completed, and how
the sessions have ended which are over after the connection timeout.
"""
import json
import os
import sys
import time

COUNT, DELAY, TIMEOUT = 20, 0.05, 2
os.environ["XPRA_CONNECT_TIMEOUT"] = str(TIMEOUT)

from xpra.net.quic.client import WebSocketClient, quic_connect  # noqa: E402


class BusyClient(WebSocketClient):

    def open(self, *args):
        conn = super().open(*args)
        conn.quic_protocol = self
        time.sleep(DELAY)
        return conn


connections = [quic_connect("server", 14500, "/", True, ssl_cert="", ssl_key="", ssl_key_password="", ssl_ca_certs="", ssl_ca_data="",
                            ssl_server_verify_mode="none", ssl_server_name="", client_class=BusyClient) for _ in range(COUNT)]
time.sleep(TIMEOUT + 1.5)
print(json.dumps({"completed": sum(conn.quic_protocol.handshake_completed for conn in connections),
                  "ended": [str(conn.error) for conn in connections if conn.closed]}), flush=True)
sys.stdout.close()
os._exit(0)
