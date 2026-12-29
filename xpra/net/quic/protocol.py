# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from collections.abc import Iterable

from aioquic.asyncio.protocol import QuicConnectionProtocol
from aioquic.quic.events import ConnectionTerminated, HandshakeCompleted, QuicEvent

from xpra.net.quic.congestion import get_congestion_control
from xpra.net.quic.connection import XpraQuicConnection


class XpraQuicConnectionProtocol(QuicConnectionProtocol):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # why the connection ended, once it has:
        self.connection_terminated: ConnectionTerminated | None = None
        self.handshake_completed = False

    def get_sessions(self) -> Iterable[XpraQuicConnection]:
        """ the xpra sessions which use this QUIC connection """
        raise NotImplementedError()

    def quic_event_received(self, event: QuicEvent) -> None:
        # subclasses handle the events, and must call this method first
        super().quic_event_received(event)
        if isinstance(event, HandshakeCompleted):
            self.handshake_completed = True
        elif isinstance(event, ConnectionTerminated):
            self.connection_terminated = event
            # when the handshake fails, `_watch_handshake` ends the session with the right exit code
            if self.handshake_completed:
                for session in self.get_sessions():
                    session.close()

    def transmit(self) -> None:
        super().transmit()
        quic = self.quic_connection
        if control := get_congestion_control(quic):
            # Incoming datagrams and recovery timers also finish with transmit(),
            # so queued bytes update even when the application writes no new data.
            control.update_pending_streams(quic)

    async def wait_connected(self) -> None:
        # aioquic only tells those who are already waiting when the handshake ends
        if self.handshake_completed:
            return
        if self.connection_terminated:
            raise ConnectionError("connection terminated")
        await super().wait_connected()
