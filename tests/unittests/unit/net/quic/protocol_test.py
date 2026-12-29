#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Jeremy Lainé
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import asyncio
import os
import subprocess
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

try:
    from xpra.net.quic import common
    HAVE_AIOQUIC = bool(common)
except ImportError:
    HAVE_AIOQUIC = False


def terminated(error_code: int, reason_phrase: str = ""):
    from aioquic.quic.events import ConnectionTerminated
    return ConnectionTerminated(error_code=error_code, frame_type=None, reason_phrase=reason_phrase)


@unittest.skipUnless(HAVE_AIOQUIC, "aioquic not available")
class AioquicVersionTest(unittest.TestCase):

    @staticmethod
    def load_common(version: str) -> subprocess.CompletedProcess[str]:
        # import in a fresh process under the module's real name, including for compiled extensions:
        code = (
            "import aioquic, importlib.util, sys\n"
            "aioquic.__version__ = sys.argv[1]\n"
            "import xpra.net.quic\n"
            "spec = importlib.util.spec_from_file_location('xpra.net.quic.common', sys.argv[2])\n"
            "module = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(module)\n"
            "print(module.__file__)\n"
        )
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join(sys.path)
        return subprocess.run((sys.executable, "-c", code, version, common.__file__), capture_output=True, text=True, env=env, check=False)

    def test_too_old(self):
        for version in ("1.2.0", "1.8.0"):
            with self.subTest(version=version):
                result = self.load_common(version)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"ImportError: aioquic {version} is too old", result.stderr)

    def test_supported(self):
        for version in ("1.9.0", "1.10.1", "2.0.0"):
            with self.subTest(version=version):
                result = self.load_common(version)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(os.path.realpath(result.stdout.strip()), os.path.realpath(common.__file__))


@unittest.skipUnless(HAVE_AIOQUIC, "aioquic not available")
class ConnectionTerminatedTest(unittest.TestCase):

    def test_recorded(self):
        from aioquic.h3.connection import H3_ALPN
        from aioquic.quic.configuration import QuicConfiguration
        from aioquic.quic.connection import QuicConnection
        from aioquic.quic.events import ProtocolNegotiated
        from aioquic.quic.packet import QuicErrorCode
        from xpra.net.quic.client import WebSocketClient, WebTransportClient
        from xpra.net.quic.common import MAX_DATAGRAM_FRAME_SIZE
        from xpra.net.quic.listener import HttpServerProtocol

        async def check() -> None:
            # the subclasses must call `XpraQuicConnectionProtocol.quic_event_received`:
            for protocol_class, kwargs in (
                    (WebSocketClient, {}), (WebTransportClient, {}), (HttpServerProtocol, {"socket_options": {}}),
            ):
                with self.subTest(protocol=protocol_class.__name__):
                    configuration = QuicConfiguration(alpn_protocols=H3_ALPN, max_datagram_frame_size=MAX_DATAGRAM_FRAME_SIZE)
                    protocol = protocol_class(QuicConnection(configuration=configuration), **kwargs)
                    assert protocol.connection_terminated is None
                    protocol.quic_event_received(ProtocolNegotiated(alpn_protocol=H3_ALPN[0]))
                    assert protocol.connection_terminated is None
                    event = terminated(QuicErrorCode.PROTOCOL_VIOLATION, "test")
                    protocol.quic_event_received(event)
                    assert protocol.connection_terminated is event

        asyncio.run(check())


# the reason of the server, every xpra packet starts with "P":
PACKET = b"P\0\0\0\0\0\0\4done"


@unittest.skipUnless(HAVE_AIOQUIC, "aioquic not available")
class SessionsEndTest(unittest.IsolatedAsyncioTestCase):
    """ the sessions of a QUIC connection cannot receive anything once it has ended """

    def make_sessions(self):
        from aioquic.quic.configuration import QuicConfiguration
        from aioquic.quic.connection import QuicConnection
        from xpra.net.quic.client import (
            ClientWebSocketConnection, ClientWebTransportConnection, WebSocketClient, WebTransportClient,
        )
        from xpra.net.quic.http import HttpRequestHandler
        from xpra.net.quic.listener import HttpServerProtocol
        from xpra.net.quic.webtransport import ServerWebTransportConnection
        from xpra.net.quic.websocket import ServerWebSocketConnection

        def protocol(protocol_class, **kwargs):
            return protocol_class(QuicConnection(configuration=QuicConfiguration(max_datagram_frame_size=65536)), **kwargs)

        client = protocol(WebSocketClient)
        client._websockets[0] = ClientWebSocketConnection(MagicMock(), 0, MagicMock(), "localhost", 1)
        yield client, (client._websockets[0], )
        client = protocol(WebTransportClient)
        client._sessions[0] = ClientWebTransportConnection(MagicMock(), 0, MagicMock(), "localhost", 1)
        yield client, (client._sessions[0], )
        server = protocol(HttpServerProtocol, socket_options={})
        scope = {"client": ("127.0.0.1", 1)}
        sessions = (ServerWebSocketConnection(MagicMock(), scope, 4, MagicMock(), {}),
                    ServerWebTransportConnection(MagicMock(), scope, 8, MagicMock(), {}))
        server._handlers = {0: MagicMock(spec=HttpRequestHandler), 4: sessions[0], 8: sessions[1]}
        yield server, sessions

    async def test_connection_ends(self):
        from aioquic.h3.events import DataReceived
        from aioquic.quic.events import HandshakeCompleted
        for connected in (True, False):
            for protocol, sessions in self.make_sessions():
                with self.subTest(protocol=type(protocol).__name__, connected=connected):
                    if connected:
                        protocol.quic_event_received(MagicMock(spec=HandshakeCompleted))
                    for session in sessions:
                        session.accepted = True
                        session.http_event_received(DataReceived(data=PACKET, stream_id=session.stream_id, stream_ended=False))
                    protocol.quic_event_received(terminated(0))
                    for session in sessions:
                        # what has arrived before the end is still delivered:
                        assert session.read_queue.get_nowait() == PACKET
                        # without a handshake, `_watch_handshake` ends the session once the exit code is known:
                        assert session.read_queue.empty() != connected, f"{session} still waits for data"


@unittest.skipUnless(HAVE_AIOQUIC, "aioquic not available")
class WatchHandshakeTest(unittest.TestCase):

    def watch(self, wait_connected: AsyncMock, connection_terminated=None) -> MagicMock:
        from xpra.net.quic.client import _watch_handshake
        protocol = MagicMock()
        protocol.wait_connected = wait_connected
        protocol.connection_terminated = connection_terminated
        conn = MagicMock()
        asyncio.run(_watch_handshake(protocol, conn, 1))
        return conn

    def test_connected(self):
        conn = self.watch(AsyncMock(return_value=None))
        conn.handshake_failed.assert_not_called()

    def test_certificate_error(self):
        from aioquic.quic.packet import QuicErrorCode
        from xpra.exit_codes import ExitCode
        conn = self.watch(AsyncMock(side_effect=ConnectionError),
                          terminated(QuicErrorCode.CRYPTO_ERROR + 42, "certificate verify failed"))
        conn.handshake_failed.assert_called_once_with(ExitCode.SSL_CERTIFICATE_VERIFY_FAILURE, "certificate verify failed")

    def test_connection_error(self):
        from aioquic.quic.packet import QuicErrorCode
        from xpra.exit_codes import ExitCode
        conn = self.watch(AsyncMock(side_effect=ConnectionError), terminated(QuicErrorCode.PROTOCOL_VIOLATION))
        conn.handshake_failed.assert_called_once_with(ExitCode.CONNECTION_FAILED, "QUIC connection closed with error 0xa")

    def test_timeout(self):
        from xpra.exit_codes import ExitCode
        conn = self.watch(AsyncMock(side_effect=TimeoutError))
        conn.handshake_failed.assert_called_once_with(ExitCode.CONNECTION_FAILED, "QUIC handshake timed out")


@unittest.skipUnless(HAVE_AIOQUIC, "aioquic not available")
class EarlyHandshakeTest(unittest.IsolatedAsyncioTestCase):
    """ the handshake can end before `_watch_handshake` starts to wait for it """

    async def watch(self, *events) -> MagicMock:
        from aioquic.quic.configuration import QuicConfiguration
        from aioquic.quic.connection import QuicConnection
        from xpra.net.quic.client import WebSocketClient, _watch_handshake
        protocol = WebSocketClient(QuicConnection(configuration=QuicConfiguration()))
        with patch.object(protocol.quic_connection, "next_event", side_effect=(*events, None)):
            protocol._process_events()
        conn = MagicMock()
        # nothing is left to wait for, so the timeout of the handshake is not used:
        await asyncio.wait_for(_watch_handshake(protocol, conn, 20), 1)
        return conn

    async def test_connected(self):
        from aioquic.quic.events import HandshakeCompleted
        completed = MagicMock(spec=HandshakeCompleted)
        for events in ((completed, ), (completed, terminated(0))):
            with self.subTest(events=events):
                conn = await self.watch(*events)
                conn.handshake_failed.assert_not_called()

    async def test_failed(self):
        from xpra.exit_codes import ExitCode
        conn = await self.watch(terminated(0, "refused"))
        conn.handshake_failed.assert_called_once_with(ExitCode.CONNECTION_FAILED, "refused")


@unittest.skipUnless(HAVE_AIOQUIC, "aioquic not available")
class FailedConnectTest(unittest.TestCase):

    def connect(self, connection_terminated) -> None:
        import socket
        from xpra.net.quic import client

        class FailingProtocol(asyncio.DatagramProtocol):
            def connection_made(self, transport) -> None:
                self.transport = transport

            def connect(self, addr, transmit=True) -> None:
                pass

            async def wait_connected(self) -> None:
                # like aioquic, a bare `ConnectionError` once the connection is terminated:
                self.connection_terminated = connection_terminated
                self.transport.close()
                raise ConnectionError

        class ThreadedLoop:
            """ runs everything in the calling thread """
            def sync(self, f, *args):
                async def run():
                    self.loop = asyncio.get_running_loop()
                    return await f(*args)
                return asyncio.run(run())

        async def get_address_options(host: str, port: int) -> tuple:
            return ((socket.AF_INET, socket.SOCK_DGRAM, 0, "", (host, port)), )

        with patch.object(client, "get_threaded_loop", return_value=ThreadedLoop()), \
                patch.object(client, "get_address_options", get_address_options):
            client._quic_connect(FailingProtocol, "127.0.0.1", 9, "/", False)

    def test_certificate_error(self):
        from aioquic.quic.packet import QuicErrorCode
        from xpra.config import InitExit
        with self.assertRaises(InitExit) as cm:
            self.connect(terminated(QuicErrorCode.CRYPTO_ERROR + 42, "certificate verify failed"))
        assert "certificate verify failed" in str(cm.exception)

    def test_connection_error(self):
        from aioquic.quic.packet import QuicErrorCode
        with self.assertRaises(RuntimeError) as cm:
            self.connect(terminated(QuicErrorCode.PROTOCOL_VIOLATION, "protocol violation"))
        assert str(cm.exception) == "protocol violation"


@unittest.skipUnless(HAVE_AIOQUIC, "aioquic not available")
class KeepaliveTest(unittest.TestCase):

    def silence(self, replies: int, keepalive: bool) -> int:
        """ the number of pings of a connection which ends when that many of them had a reply """
        import socket
        from xpra.net.quic import client
        pings = []

        class SilentProtocol(asyncio.DatagramProtocol):
            connection_terminated = None
            connect = open = MagicMock()
            wait_connected = AsyncMock()

            async def ping(self) -> None:
                pings.append(self)
                if len(pings) > replies:
                    self.connection_terminated = terminated(0)
                    raise ConnectionError

        class ThreadedLoop:
            """ runs everything in the calling thread """
            def sync(self, f, *args):
                async def run():
                    self.loop = asyncio.get_running_loop()
                    result = await f(*args)
                    await asyncio.sleep(0.2)
                    assert len(asyncio.all_tasks()) == 1, "something still runs after the end of the connection"
                    return result
                return asyncio.run(run())

        async def get_address_options(host: str, port: int) -> tuple:
            return ((socket.AF_INET, socket.SOCK_DGRAM, 0, "", (host, port)), )

        with patch.object(client, "get_threaded_loop", return_value=ThreadedLoop()), \
                patch.object(client, "get_address_options", get_address_options), \
                patch.object(client, "KEEPALIVE_INTERVAL", 0.01, create=True), \
                patch.object(client, "SOCKET_KEEPALIVE", keepalive, create=True):
            client._quic_connect(SilentProtocol, "127.0.0.1", 9, "/", False)
        return len(pings)

    def test_pings_until_the_connection_ends(self):
        for keepalive, pings in ((True, 4), (False, 0)):
            with self.subTest(keepalive=keepalive):
                assert self.silence(3, keepalive) == pings


@unittest.skipUnless(HAVE_AIOQUIC, "aioquic not available")
class WebTransportWithoutDatagramsTest(unittest.TestCase):

    def test_client_protocol(self):
        from aioquic.h3.connection import H3_ALPN
        from aioquic.quic.configuration import QuicConfiguration
        from aioquic.quic.connection import QuicConnection
        from xpra.net.quic.client import WebTransportClient
        # aioquic refuses to enable webtransport without datagrams:
        configuration = QuicConfiguration(alpn_protocols=H3_ALPN, max_datagram_frame_size=None)

        async def check() -> None:
            WebTransportClient(QuicConnection(configuration=configuration))

        asyncio.run(check())

    def test_connect(self):
        from xpra.config import InitExit
        from xpra.exit_codes import ExitCode
        from xpra.net.quic import client
        with patch.object(client, "MAX_DATAGRAM_FRAME_SIZE", 0):
            with self.assertRaises(InitExit) as cm:
                client.quic_connect("127.0.0.1", 9, "/", False, "", "", "", "", "", "", "",
                                    client_class=client.WebTransportClient)
        assert cm.exception.status == ExitCode.UNSUPPORTED
        assert "XPRA_MAX_DATAGRAM_FRAME_SIZE" in str(cm.exception)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
