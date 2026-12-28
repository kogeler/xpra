# Copyright (C) 2026 kogeler
"""A foreign HTTP/3 client, run by the Python of the build: which answer gets each request of one QUIC connection.

Prints one JSON object: for each sequence the status of every stream, the streams which the server
has ended and the end of the connection, then how many of many connections were not answered.
"""
import asyncio
import json
import ssl
import sys

from aioquic.asyncio.client import connect
from aioquic.asyncio.protocol import QuicConnectionProtocol
from aioquic.h3.connection import H3_ALPN, H3Connection
from aioquic.h3.events import HeadersReceived
from aioquic.quic.configuration import QuicConfiguration
from aioquic.quic.events import ConnectionTerminated

SEQUENCES = {
    "first": ("webtransport", ),
    "after a page": ("page", "webtransport"),
    "after a websocket": ("websocket", "webtransport"),
    "three": ("webtransport", "webtransport", "webtransport"),
    # a number ends that stream; the other session stays, and there is room for a new one:
    "one of two ends": ("webtransport", "websocket", 0, "webtransport"),
}
PROTOCOLS = {"websocket": [(b":protocol", b"websocket"), (b"sec-websocket-version", b"13"), (b"sec-websocket-protocol", b"xpra")],
             "webtransport": [(b":protocol", b"webtransport")], "page": []}
WAIT = 3


class Client(QuicConnectionProtocol):

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.http = H3Connection(self._quic, enable_webtransport=True)
        self.statuses: dict[int, str] = {}
        self.ended: list[int] = []
        self.terminated = ""

    def quic_event_received(self, event) -> None:
        if isinstance(event, ConnectionTerminated):
            self.terminated = f"{event.error_code} {event.reason_phrase}"
        for http_event in self.http.handle_event(event):
            if isinstance(http_event, HeadersReceived):
                self.statuses[http_event.stream_id] = dict(http_event.headers)[b":status"].decode()
            if getattr(http_event, "stream_ended", False):
                self.ended.append(http_event.stream_id)

    async def until(self, test) -> bool:
        for _ in range(WAIT * 50):
            if self.terminated or test():
                break
            await asyncio.sleep(0.02)
        return test()

    async def request(self, kind: str) -> int:
        stream = self._quic.get_next_available_stream_id()
        method = b"GET" if kind == "page" else b"CONNECT"
        self.http.send_headers(stream, [(b":method", method), (b":scheme", b"https"), (b":authority", b"server"), (b":path", b"/"),
                                        *PROTOCOLS[kind]], end_stream=kind == "page")
        self.transmit()
        await self.until(lambda: stream in self.statuses)
        return stream

    async def end(self, stream: int) -> bool:
        self.http.send_data(stream, b"", end_stream=True)
        self.transmit()
        return await self.until(lambda: stream in self.ended)


def connection():
    configuration = QuicConfiguration(is_client=True, alpn_protocols=H3_ALPN, verify_mode=ssl.CERT_NONE, max_datagram_frame_size=65536)
    return connect("server", 14500, configuration=configuration, create_protocol=Client)


async def run(sequence: tuple) -> dict:
    async with connection() as client:
        try:
            for step in sequence:
                await (client.end(step) if isinstance(step, int) else client.request(step))
        except Exception as error:
            client.terminated = client.terminated or repr(error)
        return {"statuses": [client.statuses.get(stream, "") for stream in range(0, 4 * sum(isinstance(x, str) for x in sequence), 4)],
                "ended": sorted(set(client.ended)), "terminated": client.terminated}


async def one_of_many(turn: asyncio.Semaphore) -> bool:
    async with turn, connection() as client:
        await client.request("page")
        stream = await client.request("webtransport")
        return client.statuses.get(stream) == "200" and await client.end(stream)


async def main(count: int) -> None:
    report = {name: await run(sequence) for name, sequence in SEQUENCES.items()}
    turn = asyncio.Semaphore(8)
    answers = await asyncio.gather(*(one_of_many(turn) for _ in range(count)), return_exceptions=True)
    print(json.dumps({"sequences": report, "unanswered": sum(answer is not True for answer in answers)}))


asyncio.run(main(int(sys.argv[1])))
