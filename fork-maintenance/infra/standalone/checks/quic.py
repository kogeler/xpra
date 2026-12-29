# Copyright (C) 2026 kogeler
"""Scenarios of QUIC which need more than one ordinary session."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from lab import (CACHE, CLIENT, CLIENT_DISPLAY, DISPLAY, PROGRAM, RGB, SERVER, SOCKETS, Lab, Machine, certificates, client_window,
                 middle_pixel, traceback_in, wait_for)

FIXTURE = "sh -c \"exec check-fixture > /tmp/fixture.txt\""
RGB_SERVER = [*SERVER, "--video-encoders=none", "--encodings=rgb"]
RGB_CLIENT = [*CLIENT, *RGB]
QUEUE = "client.0.connection.quic.congestion.pending-bytes"
# the network and the encodings keep their defaults, a container does not have these services of a desktop:
NO_DESKTOP = ["--mdns=no", "--dbus=no", "--notifications=no", "--audio=no", "--webcam=no", "--system-tray=no", "--clipboard=no",
              "--splash=no"]
DEFAULT_SERVER = ["--daemon=no", *SOCKETS, "--sessions-dir=/tmp/xsessions", "--use-display=no", "--exit-with-client=no", "--html=off",
                  "--pulseaudio=no", "--printing=no", "--file-transfer=no", *NO_DESKTOP]
DEFAULT_CLIENT = ["--reconnect=no", "--headerbar=no", *NO_DESKTOP]


def start_server(lab: Lab, server: Machine, client: Machine, options: list[str], application: str) -> None:
    tls = certificates(server, client)
    server.sh("mkdir -p -m 700 /tmp/xs /tmp/xsessions")
    server.background("server.log", f"xpra seamless {DISPLAY} --backend=x11 {' '.join(options)} --bind-quic=0.0.0.0:14500 "
                      f"--bind-tcp=0.0.0.0:14501 {' '.join(tls)} --start-child='{application}'")
    lab.attempt(f"{server.name.rsplit('-', 1)[-1]}: the server is ready", lambda: "xpra is ready" in server.log("server.log"), 30)


def attach(lab: Lab, client: Machine, uri: str, options: list[str], environment: str = "") -> bool:
    client.background("xvfb.log", "Xvfb :50 -screen 0 1280x800x24 -nolisten tcp")
    wait_for("Xvfb", lambda: client.sh(f"{CLIENT_DISPLAY} xdpyinfo > /dev/null 2>&1 && echo ok", check=False))
    client.background("client1.log", f"sh -c 'xpra attach {uri} {' '.join(options)} --opengl=no --ssl-ca-certs=/home/lab/ca.pem; "
                      "echo $? > /tmp/exit.txt'", f"{CLIENT_DISPLAY} {environment}")
    return bool(lab.attempt(f"{client.name.rsplit('-', 1)[-1]}: the window appears", lambda: client_window(client, "check-fixture"), 30))


def press(client: Machine, key: str) -> None:
    client.sh(f"export {CLIENT_DISPLAY}; xdotool mousemove --window {client_window(client, 'check-fixture')} 120 80 click 1 key {key}",
              check=False)


def pressed(server: Machine, key: str) -> bool:
    return f"key {key}\n" in server.sh("cat /tmp/fixture.txt", check=False) + "\n"


def info(server: Machine, *names: str) -> list[str]:
    """What the server says about these names, nothing for those which it does not have."""
    lines = server.sh(f"timeout 5 xpra info {DISPLAY} {' '.join(SOCKETS)} 2>/dev/null", check=False).splitlines()
    values = dict(line.split("=", 1) for line in lines if "=" in line)
    return [values.get(name, "") for name in names]


def clients(server: Machine) -> str:
    """How many clients the server knows."""
    return info(server, "clients")[0]


def shows(client: Machine, colour: tuple[int, int, int]) -> bool:
    """Near the colour, because the picture may have been compressed."""
    pixel = [int(value) for value in middle_pixel(client).split()]
    return len(pixel) == 3 and all(abs(a - b) <= 8 for a, b in zip(pixel, colour, strict=True))


def slow(server: Machine, rate: str) -> None:
    server.sh(f"tc qdisc add dev eth0 root tbf rate {rate} burst 64k latency 200ms", root=True)


def webtransport(lab: Lab) -> None:
    """Every request gets its answer on its own stream, and one session ends without the others."""
    server, client, other = lab.machine("server", "server-tools"), lab.machine("client", "client-tools"), lab.machine("other", "client-tools")
    start_server(lab, server, client, [*RGB_SERVER, "--sharing=yes"], FIXTURE)
    other.sh("cat > ~/ca.pem", stdin=server.sh("cat ~/tls/ca.pem") + "\n")
    options = [*RGB_CLIENT, "--sharing=yes"]
    if not attach(lab, client, "quic://server:14500/", options):
        return
    # the server takes two clients of the same user for one which connects again:
    if attach(lab, other, "wt://server:14500/", options, "XPRA_USER_UUID=other"):
        press(other, "w")
        lab.attempt("a key of the WebTransport client reaches the application", lambda: pressed(server, "w"), 8)
        lab.report("both clients are connected", clients(server) == "2")
        other.sh("pkill -INT -f 'xpra attach'")
        lab.attempt("the WebTransport client leaves alone", lambda: clients(server) == "1", 10)
    probe = Path(__file__).with_name("webtransport.py").read_text(encoding="utf-8")
    out = other.sh(f"{CACHE}*/xpra.tar.gz/python/bin/python3.14 -I - 200 2>&1", check=False, stdin=probe, timeout=600)
    lab.save("webtransport.txt", out)
    report = json.loads(out.splitlines()[-1]) if out.endswith("}") else {"sequences": {}, "unanswered": out[-600:]}
    for name, statuses, ended in (("first", ["200"], []), ("after a page", ["404", "200"], [0]), ("after a websocket", ["200", "200"], []),
                                  ("three", ["200", "200", "503"], [8]), ("one of two ends", ["200", "200", "200"], [0])):
        answer = report["sequences"].get(name)
        lab.report(f"requests, {name}", answer == {"statuses": statuses, "ended": ended, "terminated": ""}, answer)
    lab.report("200 connections get every answer", report["unanswered"] == 0, report["unanswered"])
    press(client, "z")
    lab.attempt("the first client still works", lambda: pressed(server, "z"), 8)
    log = server.log("server.log")
    lab.report("server.log: no traceback", not traceback_in(log), f"{log.count('Traceback')}: {traceback_in(log)}" if traceback_in(log) else "")


def early_handshake(lab: Lab) -> None:
    """A client whose event loop is late does not take a completed handshake for a missing one."""
    server, client = lab.machine("server", "server-tools"), lab.machine("client", "client-tools")
    start_server(lab, server, client, RGB_SERVER, FIXTURE)
    client.sh("xpra --version")
    probe = Path(__file__).with_name("handshake.py").read_text(encoding="utf-8")
    out = client.sh(f"{CACHE}*/xpra.tar.gz/python/bin/python3.14 -I - 2>&1", check=False, stdin=probe)
    lab.save("handshake.txt", out)
    report = json.loads(out.splitlines()[-1]) if out.endswith("}") else {"completed": 0, "ended": out[-600:]}
    lab.report("20 handshakes are completed", report["completed"] == 20, report["completed"])
    lab.report("the sessions outlive the timeout of the handshake", not report["ended"], report["ended"])


def connection_end(lab: Lab) -> None:
    """Without the pings of Xpra, only QUIC can tell one side that the other one is gone."""
    pairs = {name: (lab.machine(name, "server-tools", "--cap-add=NET_ADMIN"), lab.machine(f"client{name}", "client-tools"))
             for name in ("killed", "busy", "alone")}

    def ended(client: Machine, codes: tuple[str, ...], limit: float) -> None:
        begun = time.monotonic()
        code = lab.attempt(f"{client.name.rsplit('-', 1)[-1]}: the client ends",
                           lambda: client.sh("cat /tmp/exit.txt 2>/dev/null", check=False), limit)
        if code:
            lab.report(f"{client.name.rsplit('-', 1)[-1]}: it tells that the connection has ended", code in codes,
                       f"exit code {code} after {time.monotonic() - begun:.0f} s")

    def check(name: str) -> None:
        server, client = pairs[name]
        start_server(lab, server, client, [*RGB_SERVER, "--exit-with-children=yes"], "check-flood" if name == "busy" else FIXTURE)
        # the certificate has another name than these computers:
        if not attach(lab, client, f"quic://{name}:14500/", [*RGB_CLIENT, "--ssl-server-verify-mode=none"]):
            return
        time.sleep(3)
        if name == "killed":
            server.sh(f"pkill -9 -f '{PROGRAM}seamless '")
            # QUIC gives up after 60 s without an answer, the last ping before that may be 10 s younger:
            ended(client, ("1", ), 80)
        elif name == "busy":
            slow(server, "8mbit")
            time.sleep(10)
            server.sh("pkill -x check-flood")
            # the reason of the server arrives, or only the end of the connection:
            ended(client, ("0", "1"), 20)
        else:
            lab.report("alone: the server has one client", clients(server) == "1")
            client.sh("pkill -9 -f 'xpra attach'")
            lab.attempt("alone: the server forgets a client which is gone", lambda: clients(server) == "0", 80)
        found = traceback_in(server.log("server.log")) or traceback_in(client.log("client1.log"))
        lab.report(f"{name}: no traceback", not found, found)

    with ThreadPoolExecutor(max_workers=len(pairs)) as pool:
        list(pool.map(check, pairs))


def idle(lab: Lab) -> None:
    """A session in which nothing happens stays usable, over QUIC as over TCP."""
    server, client, other = lab.machine("server", "server-tools"), lab.machine("client", "client-tools"), lab.machine("other", "client-tools")
    start_server(lab, server, client, [*RGB_SERVER, "--sharing=yes"], FIXTURE)
    options = [*RGB_CLIENT, "--sharing=yes"]
    if not attach(lab, client, "quic://server:14500/", options) or not attach(
            lab, other, "tcp://server:14501/", options, "XPRA_USER_UUID=other"):
        return
    time.sleep(66)  # QUIC gives up after 60 s without a packet
    for name, machine, key in (("QUIC", client, "q"), ("TCP", other, "t")):
        press(machine, key)
        lab.attempt(f"{name}: a key reaches the application after a minute of silence", lambda k=key: pressed(server, k), 8)


def slow_link(lab: Lab) -> None:
    """With default options, an application which repaints all the time does not end the session, nor hide its last picture."""
    server = lab.machine("server", "server-tools", "--cap-add=NET_ADMIN")
    client = lab.machine("client", "client-tools")
    start_server(lab, server, client, DEFAULT_SERVER, "check-flood")
    if not attach(lab, client, "quic://server:14500/", DEFAULT_CLIENT):
        return
    slow(server, "2mbit")
    begun, waiting, connected = time.monotonic(), [], True
    # the client may not know yet that the server has dropped it:
    while (elapsed := time.monotonic() - begun) < 100 and connected and client.pid("xpra attach"):
        time.sleep(2)
        count, pending = info(server, "clients", QUEUE)
        connected = count != "0"
        waiting.append(f"{int(pending or 0) / 1e6:.1f}")
    if not lab.report("the session survives 100 s", elapsed >= 100, f"it lasted {elapsed:.0f} s, MB in the queue: {' '.join(waiting)}"):
        return
    server.sh("pkill -USR1 -x check-flood")

    stopped = time.monotonic()
    # one lossless picture of the noise takes this link 9 s; without a limit for the queue it took 35 s and more
    lab.attempt("the client shows the last picture",
                lambda: shows(client, (0x20, 0xa0, 0x40)) and f"after {time.monotonic() - stopped:.0f} s", 25)
    for machine, name in ((server, "server.log"), (client, "client1.log")):
        found = traceback_in(machine.log(name))
        lab.report(f"{name}: no traceback", not found, found)


def memory(lab: Lab) -> None:
    """The memory of the server while an application repaints faster than the link: seconds, not hours, show a leak."""
    server = lab.machine("server", "server-tools", "--cap-add=NET_ADMIN")
    client = lab.machine("client", "client-tools")
    start_server(lab, server, client, RGB_SERVER, "check-flood")
    if not attach(lab, client, "quic://server:14500/", RGB_CLIENT):
        return
    pid = server.pid(PROGRAM + "seamless ")

    def resident() -> int:
        return int(server.sh(f"awk '/^VmRSS/ {{print $2}}' /proc/{pid}/status") or 0) // 1024

    slow(server, "8mbit")
    samples = []
    for _ in range(16):
        time.sleep(8)
        samples.append(resident())
    # The frames which wait for the link come and go: one value may be 100 MiB above the next one.
    # The lowest values rose by up to 55 MiB in good runs. A leak lifts them for good: the logger by more than 320 MiB.
    growth = min(samples[-5:]) - min(samples[:5])
    lab.report("the server does not collect memory", growth < 150, f"{samples} MiB, the lowest rose by {growth} MiB in 88 s")
    lab.report("the client is still connected", client.pid("xpra attach"))
