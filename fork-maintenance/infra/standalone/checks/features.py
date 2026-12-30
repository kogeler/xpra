# Copyright (C) 2026 kogeler
"""Scenarios of the features which an ordinary connection does not use."""

from __future__ import annotations

import time
from pathlib import Path

from lab import CACHE, SOCKETS, Lab, Machine, traceback_in, wait_for

BLUE, RED = (32, 96, 192), (192, 32, 32)  # check-fixture starts blue and turns red with the first click
DESKTOP = "DISPLAY=:50"
SESSION = f"xpra seamless :100 --daemon=no {' '.join(SOCKETS)} --sessions-dir=/tmp/xsessions --start-new-commands=yes"
FIXTURE = "--start='sh -c \"exec check-fixture > /tmp/fixture.txt\"'"


def start_desktop(machine: Machine, *, manager: bool = True) -> None:
    machine.background("xvfb.log", "Xvfb :50 -screen 0 1280x800x24 -nolisten tcp +extension GLX")
    wait_for("Xvfb", lambda: machine.sh(f"{DESKTOP} xdpyinfo > /dev/null 2>&1 && echo ok", check=False))
    if manager:
        machine.background("wm.log", "icewm", DESKTOP)
        time.sleep(0.5)


def start_server(lab: Lab, server: Machine, options: str, log: str = "server.log", environment: str = "") -> None:
    server.sh("mkdir -p -m 700 /tmp/xs /tmp/xsessions")
    server.background(log, f"{SESSION} {options}", environment)
    lab.attempt("the server is ready", lambda: "xpra is ready" in server.log(log))


def pixels(machine: Machine, colour: tuple[int, int, int]) -> int:
    """How much of the screen has one colour."""
    out = machine.sh(f"{DESKTOP} xwd -silent -root | xwdtopnm 2>/dev/null | pamdepth 255 2>/dev/null | ppmhist -noheader 2>/dev/null", check=False)
    # red, green, blue, luminosity, count
    rows = [tuple(map(int, line.split())) for line in out.splitlines()]
    # the picture may be compressed:
    return sum(row[4] for row in rows if all(abs(a - b) <= 12 for a, b in zip(row, colour)))


def exercise(lab: Lab, server: Machine, desktop: Machine, label: str) -> None:
    """The window of check-fixture is somewhere on the screen: a click must reach it and change its colour everywhere."""
    shown = lab.attempt(f"{label}: the window appears", lambda: pixels(desktop, BLUE) > 50000)
    data = desktop.sh(f"{DESKTOP} xwd -silent -root | xwdtopnm 2>/dev/null | pamdepth 255 2>/dev/null | pnmtopng 2>/dev/null | base64", check=False)
    lab.save("screen.png.base64", data)
    if not shown:
        return
    row = desktop.sh(f"{DESKTOP} xwd -silent -root | xwdtopnm 2>/dev/null | pamdepth 255 2>/dev/null | pnmtoplainpnm | awk '"
                     "NR==1{next} {for(i=1;i<=NF;i++) v[n++]=$i} END {w=v[0]; for(i=3;i<n;i+=3) if (v[i]>20&&v[i]<44&&v[i+1]>84&&v[i+1]<108&&v[i+2]>180&&v[i+2]<204)"
                     "{p=(i-3)/3; x=p%w; y=int(p/w); sx+=x; sy+=y; c++} print int(sx/c), int(sy/c)}'")
    desktop.sh(f"{DESKTOP} xdotool mousemove {row} click 1")
    lab.attempt(f"{label}: a click reaches the application",
                lambda: "button 1" in server.sh("cat /tmp/fixture.txt", check=False))
    lab.attempt(f"{label}: the update is shown", lambda: pixels(desktop, RED) > 50000)


def no_traceback(lab: Lab, machine: Machine, *logs: str) -> None:
    for name in logs:
        found = traceback_in(machine.log(name))
        lab.report(f"{name}: no traceback", not found, found)


def html5(lab: Lab) -> None:
    """The bundled HTML5 client in a real browser."""
    server, browser = lab.machine("server", "server-tools"), lab.machine("browser", "browser", install=False)
    start_server(lab, server, f"--bind-tcp=0.0.0.0:14500 --html=on {FIXTURE}")
    start_desktop(browser, manager=False)
    browser.background("chromium.log", "chromium --no-sandbox --disable-gpu --no-first-run --user-data-dir=/tmp/profile "
                       "--window-size=1280,800 --window-position=0,0 'http://server:14500/index.html?submit=true'", DESKTOP)
    exercise(lab, server, browser, "browser")
    lab.save("page.txt", browser.sh(f"{DESKTOP} xdotool search --name . getwindowname %@ 2>/dev/null", check=False))
    no_traceback(lab, server, "server.log")


def sound(lab: Lab) -> None:
    """A tone which an application plays is heard on the client."""
    server, client = lab.machine("server", "server-tools"), lab.machine("client", "server-tools")
    server.sh(f"xpra --version > /dev/null; {CACHE}*/xpra.tar.gz/python/bin/python3.14 -", stdin="""
import math, struct, wave
with wave.open("/tmp/tone.wav", "wb") as f:
    f.setparams((2, 2, 44100, 0, "NONE", ""))
    f.writeframes(b"".join(struct.pack("<hh", *[int(12000 * math.sin(2 * math.pi * 440 * i / 44100))] * 2) for i in range(441000)))
""")
    server.sh("printf '#!/bin/sh\\nwhile :; do paplay /tmp/tone.wav || sleep 0.5; done\\n' > ~/player && chmod +x ~/player")
    start_server(lab, server, "--bind-tcp=0.0.0.0:14500 --speaker=on --start=/home/lab/player")
    start_desktop(client)
    client.sh("pulseaudio --start --exit-idle-time=-1 && pactl load-module module-null-sink sink_name=heard "
              "&& pactl set-default-sink heard")
    client.background("client.log", "xpra attach tcp://server:14500/ --speaker=on --opengl=no --splash=no", DESKTOP)

    def heard() -> str:
        client.sh("timeout 2 parec -d heard.monitor --format=s16le --rate=44100 --channels=1 > /tmp/heard.raw", check=False)
        return client.sh(f"{CACHE}*/xpra.tar.gz/python/bin/python3.14 -", stdin="""
import array
data = array.array("h", open("/tmp/heard.raw", "rb").read()[-88200:])
peak = max(map(abs, data), default=0)
crossings = sum(a < 0 <= b for a, b in zip(data, data[1:]))
print(crossings if peak > 2000 and len(data) == 44100 and 430 < crossings < 450 else "")
""", check=False)  # the first start of the client unpacks this Python

    lab.attempt("the client plays a tone of 440 Hz", heard)
    no_traceback(lab, server, "server.log")
    no_traceback(lab, client, "client.log")


def proxy(lab: Lab) -> None:
    """A client reaches a session through the proxy server of the same user."""
    server, client = lab.machine("server", "server-tools"), lab.machine("client", "client-tools")
    start_server(lab, server, FIXTURE)
    server.sh("echo -n secret > /tmp/password; chmod 600 /tmp/password")
    client.sh("echo -n secret > /tmp/password")
    # the shared socket of a system service needs a directory which only root can create:
    server.background("proxy.log", f"xpra proxy :20 --daemon=no --system-proxy-socket= {' '.join(SOCKETS)} --sessions-dir=/tmp/xsessions "
                      "--bind-tcp=0.0.0.0:14600,auth=file:filename=/tmp/password")
    lab.attempt("the proxy is ready", lambda: "xpra is ready" in server.log("proxy.log"))
    start_desktop(client)
    client.background("client.log", "xpra attach tcp://lab@server:14600/100 --password-file=/tmp/password --opengl=no --splash=no",
                      DESKTOP)
    exercise(lab, server, client, "through the proxy")
    no_traceback(lab, server, "server.log", "proxy.log")
    no_traceback(lab, client, "client.log")


def ssh_start(lab: Lab, login) -> None:
    """One command on the client starts a new session on the server."""
    server, client = lab.machine("server", "server-tools"), lab.machine("client", "client-tools")
    login(server, client)
    start_desktop(client)
    client.background("client.log", "xpra start ssh://lab@server:22222/ --ssh=ssh --remote-xpra='~/bin/xpra' --opengl=no "
                      f"--splash=no {FIXTURE}", DESKTOP)
    exercise(lab, server, client, "new session")
    out = server.sh("xpra list 2>&1", check=False)
    lab.report("the session is listed on the server", "LIVE" in out, out[-200:])
    no_traceback(lab, client, "client.log")


def logins(lab: Lab, certificates) -> None:
    """Every way to log in which needs no other server: the right secret is accepted and a wrong one refused."""
    server, client = lab.machine("server", "server-tools"), lab.machine("client", "client-tools")
    tls = " ".join(certificates(server, client))
    server.sh("echo -n secret > /tmp/password; chmod 600 /tmp/password")
    # AppArmor of the host applies its profile to this program by its path, and it cannot load its libraries then:
    server.sh("cd /usr/sbin && mv unix_chkpwd unix_chkpwd.real && ln -s unix_chkpwd.real unix_chkpwd", root=True)
    server.sh("usermod -p \"$(openssl passwd -6 correct-horse)\" lab", root=True)
    start_desktop(server)
    secret = "JBSWY3DPEHPK3PXP"
    methods = {"file": (15001, "file:filename=/tmp/password"), "pam": (15002, "pam"), "otp": (15003, f"otp:secret={secret}"),
               "dialog": (15004, "exec:display=:50")}
    start_server(lab, server, tls + " " + " ".join(f"--bind-ssl=0.0.0.0:{port},auth={auth}" for port, auth in methods.values()))
    client.sh("xpra --version")
    ca = "--ssl-ca-certs=/home/lab/ca.pem --ssl-server-verify-mode=required"

    def login(method: str, password: str) -> tuple[bool, str]:
        client.sh(f"echo -n '{password}' > /tmp/password")
        out = client.sh(f"timeout 25 xpra info ssl://lab@server:{methods[method][0]}/ {ca} --password-file=/tmp/password 2>&1; echo exit=$?",
                        check=False)
        lab.save(f"login-{method}.txt", out[-3000:])
        return out.endswith("exit=0"), out[-300:]

    def code() -> str:
        # leave enough of its time for the login:
        if (left := 30 - time.time() % 30) < 15:
            time.sleep(left + 0.5)
        return client.sh(f"{CACHE}*/xpra.tar.gz/python/bin/python3.14 -c 'import pyotp; print(pyotp.TOTP(\"{secret}\").now())'")

    # a code is valid for 30 seconds only, so it is made just before its use:
    for method, right in (("file", lambda: "secret"), ("pam", lambda: "correct-horse"), ("otp", code)):
        accepted, out = login(method, right())
        lab.report(f"{method}: the right secret is accepted", accepted, out)
        accepted, out = login(method, "000000")
        lab.report(f"{method}: a wrong secret is refused", not accepted and "authentication failed" in out, out)
    for name, key, expected in (("the user accepts", "Return", True), ("the user refuses", "Escape", False)):
        client.background("dialog.log", f"sh -c 'timeout 25 xpra info ssl://lab@server:15004/ {ca}; echo exit=$?'")
        window = lab.attempt(f"dialog: {name}: it appears", lambda: server.sh(
            f"{DESKTOP} xdotool search --onlyvisible --name 'Session Access Request' | head -1", check=False))
        if window:
            time.sleep(0.5)
            # the button `Accept` is the last one: the focus starts at the first
            keys = "Tab Return" if key == "Return" else "Return"
            server.sh(f"{DESKTOP} xdotool windowactivate --sync {window}; {DESKTOP} xdotool key {keys}", check=False)
            lab.attempt(f"dialog: {name}: the client is told", lambda: ("exit=0" in client.log("dialog.log")) == expected
                        and "exit=" in client.log("dialog.log"))
    no_traceback(lab, server, "server.log")


def printing(lab: Lab) -> None:
    """A document which an application prints on the server comes out of the printer of the client."""
    server, client = lab.machine("server", "server-tools"), lab.machine("client", "server-tools")
    # the commands for the administrator, from the document:
    text = (Path(__file__).resolve().parents[3] / "docs/standalone.md").read_text(encoding="utf-8")
    backend = text.split("<<'END'\n", 1)[1].split("END\n", 1)[0].replace("USER", "lab")
    # AppArmor of the host has a profile for the path of this program too:
    cupsd = "cp /usr/sbin/cupsd /usr/sbin/cups-daemon && /usr/sbin/cups-daemon"
    for number, machine in enumerate((server, client)):
        machine.sh(f"echo {str(number) * 32} > /etc/machine-id; usermod -aG lpadmin lab", root=True)
    server.sh(f"cat > /usr/lib/cups/backend/xpraforwarder; chmod 0700 /usr/lib/cups/backend/xpraforwarder; {cupsd}", root=True, stdin=backend)
    client.sh("printf '#!/bin/sh\\n[ $# = 0 ] && { echo direct capture; exit; }\\ncat ${6:--} > /tmp/printed\\n' "
              "> /usr/lib/cups/backend/capture; chmod 0755 /usr/lib/cups/backend/capture; " + cupsd + "; sleep 1; "
              "lpadmin -p office -E -v capture:/x -m raw", root=True)
    start_server(lab, server, "--bind-tcp=0.0.0.0:14500 --printing=yes", environment="USER=lab")  # every login sets it
    start_desktop(client)
    client.background("client.log", "xpra attach tcp://server:14500/ --printing=yes --opengl=no --splash=no", f"{DESKTOP} USER=lab")
    lab.attempt("the server has the printer of the client", lambda: "office" in server.sh("lpstat -p 2>&1", check=False))
    server.sh(f"{CACHE}*/xpra.tar.gz/python/bin/python3.14 -", stdin="""
import cairo
context = cairo.Context(cairo.PDFSurface("/tmp/document.pdf", 595, 842))
context.move_to(100, 100); context.show_text("printed through Xpra"); context.show_page()
""")
    out = server.sh("lp -d office /tmp/document.pdf 2>&1", check=False)
    # CUPS puts a header for the printer in front of the document:
    lab.attempt("the document comes out on the client", lambda: client.sh(
        "grep -aoE -m1 '%PDF|%!PS' /tmp/printed", check=False, root=True))
    lab.save("cups.txt", "\n".join([out, *(machine.sh(
        "cat /var/log/cups/error_log /var/log/cups/page_log; lpstat -t -W completed", check=False, root=True) for machine in (server, client))]))
    no_traceback(lab, server, "server.log")
    no_traceback(lab, client, "client.log")


__all__ = ["html5", "logins", "printing", "proxy", "sound", "ssh_start"]
