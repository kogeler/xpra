# Copyright (C) 2026 kogeler
"""What a standalone executable must do on a clean system. Each scenario gets its own containers."""

from __future__ import annotations

import base64
import json
import re
import time
from pathlib import Path

import features
import lab as labs
import quic
from lab import (BUILD_VARIABLES, CACHE, CLIENT, CLIENT_DISPLAY, DISPLAY, PROGRAM, RGB, SERVER, SOCKETS, CheckError, Lab, Machine,
                 certificates, client_window, middle_pixel, picture, traceback_in, wait_for)

HERE = Path(__file__).resolve().parent
GTK_WINDOW = "GTK Widget Factory|gtk3-widget-factory"


def static(lab: Lab) -> None:
    """Every module loads, in both roles, and nothing comes from a Python of the system."""
    code = (HERE / "imports.py").read_text(encoding="utf-8")
    for role in ("server", "client"):
        machine = lab.machine(role, role)
        lab.report(f"{role}: runs for an ordinary user, from the home directory, without /opt",
                   machine.sh("id -u; ls -A /opt; xpra --version > /dev/null && echo ok") == "1001\nok")
        # the client has no Wayland server:
        ignore = "" if role == "server" else "! -name 'libwlroots*' ! -path '*/xpra/wayland/server/*'"
        missing = machine.sh(f"find {CACHE} -type f -name '*.so*' {ignore} | while read -r f; do ldd $f 2>/dev/null | grep 'not found' "
                             "| sed \"s|^|${f##*/}|\"; done", check=False)
        lab.report(f"{role}: every library which the build needs is there", not missing, missing)
        out = machine.sh(f"{CACHE}*/xpra.tar.gz/python/bin/python3.14 -c \"$(cat)\" {role} {' '.join(lab.without_modules)} 2>&1",
                         check=False, stdin=code)
        lab.save(f"imports-{role}.txt", out)
        found = re.search(r"^REPORT (.*)$", out, re.M)
        if not lab.report(f"{role}: the import check runs", found, "" if found else out[-600:]):
            continue
        report = json.loads(found[1])
        lab.report(f"{role}: every module loads", not report["failed"], report["failed"] or report["imported"])
        lab.report(f"{role}: what this architecture does not have is left out", not report["present"],
                   report["present"] or lab.without_modules)
        lab.report(f"{role}: no Python file of the system is used",
                   not report["outside"] and not report["system_python"], report["outside"] + report["system_python"])
        lab.report(f"{role}: only the known libraries are bundled",
                   set(report["bundled"]) <= {"libpython3.14.so.1.0", "libwlroots-0.19.so", "libncursesw.so.6"},
                   report["bundled"])
        lab.report(f"{role}: a JPH picture survives encoding", report["jph"] == "lossless", report["jph"])
        lab.report(f"{role}: xpra shows its version", lab.build["version"].split("-")[0] in machine.sh("xpra --version"))
        lab.report(f"{role}: a second start does not unpack again", machine.sh(
            f"stat -c %Y {CACHE}*; ~/bin/xpra --version > /dev/null; ls {CACHE} | wc -l").endswith("\n1"))


def cache(lab: Lab) -> None:
    """The cache keeps what is in use or was started lately, and what belongs to others."""
    machine = lab.machine("server", "server-tools")

    def entries() -> list[str]:
        return sorted(machine.sh(f"ls -A {CACHE}").split())

    def versions() -> list[str]:
        """Xpra keeps the icons of its menus in the same directory."""
        return [name for name in entries() if re.fullmatch(r"[0-9a-f]{64}", name)]

    machine.sh("xpra --version")
    current, = versions()
    lab.report("the first start unpacks one version", re.fullmatch(r"[0-9a-f]{64}", current), current)
    # an older version is a directory with another hash; its files are the same, so that it can run:
    unused, busy, lately, renamed, other = ("1" * 64, "2" * 64, "3" * 64, "4" * 64, "5" * 64)

    def last_started(days: int, *names: str) -> None:
        for name in names:
            machine.sh(f"touch -d '-{days} days' {CACHE}{name} {CACHE}{name}/in-use.lock")

    machine.sh(f"cd {CACHE}; for name in {unused} {busy} {lately} {renamed}; do cp -a {current} $name; done; "
               f"mkdir -p {other}/other.tar.gz; echo mine > notes; mkdir -p -m 700 /tmp/xs /tmp/xsessions")
    old = f"{CACHE}{busy}/xpra.tar.gz"
    machine.background("server.log", f"{old}/python/bin/python3.14 {old}/bin/xpra seamless {DISPLAY} --backend=x11 "
                       f"{' '.join(SERVER)} --start=check-fixture", f"XORG_CONFIG_PREFIX={old}")
    # like the processes of the proxy server, whose title does not show where they come from:
    machine.background("renamed.log", f"{CACHE}{renamed}/xpra.tar.gz/python/bin/python3.14 -c 'import setproctitle, time; "
                       "setproctitle.setproctitle(\"renamed process\"); time.sleep(300)'")
    lab.attempt("a process with another title runs", lambda: machine.pid("^renamed process"))
    lab.attempt("a session of an older version runs", lambda: machine.pid("^check-fixture"))
    last_started(4, unused, busy, renamed, other)
    last_started(2, lately)
    machine.sh("xpra --version")
    lab.report("the unused older version is gone", unused not in versions(), versions())
    lab.report("the version of the running session stays", busy in versions())
    lab.report("the version of the process with another title stays", renamed in versions())
    lab.report("a version which was started two days ago stays", lately in versions())
    lab.report("a directory of another program stays", other in versions())
    lab.report("a file of the user stays", "notes" in entries())
    out = machine.sh(f"timeout 10 xpra control {DISPLAY} {' '.join(SOCKETS)} start check-video 2>&1", check=False)
    lab.report("the session still works", machine.pid("^check-video"), out[-200:])
    machine.sh(f"timeout 20 xpra stop {DISPLAY} {' '.join(SOCKETS)}", check=False)
    lab.attempt("the session ends", lambda: not machine.pid(PROGRAM + "seamless "))
    machine.sh("pkill -f '^renamed process'")
    lab.attempt("the other process ends", lambda: not machine.pid("^renamed process"))
    last_started(4, busy, lately, renamed)
    machine.sh("xpra --version")
    lab.report("then one version is left", versions() == sorted([current, other]), entries())


def probe(machine: Machine, text: str) -> tuple[bool, str]:
    """Run the probe of one entry of distros.toml."""
    kind, code = text.split(": ", 1)
    if kind == "python":
        out = machine.sh(f"{CACHE}*/xpra.tar.gz/python/bin/python3.14 - 2>&1; echo exit=$?", check=False, stdin=code)
    else:
        out = machine.sh(f"({code}) 2>&1; echo exit=$?", check=False)
    return out.endswith("exit=0"), out


def packages(lab: Lab) -> None:
    """The required packages are enough for a session, and every optional one is there for a reason."""
    server, client = lab.machine("server", "server-required"), lab.machine("client", "client-required")
    desktop = lab.machine("desktop", "client-tools", install=False)
    desktop.background("xvfb.log", "Xvfb :50 -screen 0 1280x800x24 -listen tcp -ac")
    wait_for("Xvfb", lambda: desktop.sh(f"{CLIENT_DISPLAY} xdpyinfo > /dev/null 2>&1 && echo ok", check=False))
    # an application of the user, which needs nothing but Xlib:
    data = desktop.sh("base64 /usr/local/bin/check-fixture")
    server.sh("mkdir -p -m 700 /tmp/xs /tmp/xsessions; base64 -d > ~/bin/check-fixture; chmod +x ~/bin/check-fixture", stdin=data)
    server.background("server.log", f"xpra seamless :100 --daemon=no {' '.join(SOCKETS)} --sessions-dir=/tmp/xsessions "
                      "--bind-tcp=0.0.0.0:14500 --start='sh -c \"exec /home/lab/bin/check-fixture > /tmp/fixture.txt\"'")
    lab.attempt("required packages: the server is ready", lambda: "xpra is ready" in server.log("server.log"))
    client.background("client.log", "xpra attach tcp://server:14500/", "DISPLAY=desktop:50")
    if lab.attempt("required packages: the window shows its picture", lambda: picture(desktop)):
        pixel = middle_pixel(desktop)
        desktop.sh(f"export {CLIENT_DISPLAY}; xdotool mousemove --window {client_window(desktop, 'check-fixture')} 120 80 click 1 key a")
        lab.attempt("required packages: a key reaches the application", lambda: "key a" in server.sh("cat /tmp/fixture.txt"))
        lab.attempt("required packages: the client shows the update", lambda: middle_pixel(desktop) not in ("", pixel))
    for machine, name in ((server, "server.log"), (client, "client.log")):
        found = traceback_in(machine.log(name))
        lab.report(f"required packages: {name} has no traceback", not found, found)
    for role, without in (("server", server), ("client", client)):
        complete = lab.machine(f"{role}-all", f"{role}-all")
        complete.sh("xpra --version")
        for entry in lab.runtime:
            if role in entry["roles"] and not entry.get("required"):
                name = f"{role}: {entry['purpose']}"
                lab.report(f"{name}: missing without its packages", not probe(without, entry["probe"])[0])
                works, out = probe(complete, entry["probe"])
                lab.report(f"{name}: there with all packages", works, "" if works else out[-400:])


def left_out(lab: Lab) -> None:
    """Asking for a login module whose library is not bundled gives an answer, not a crash."""
    server = lab.machine("server", "server-tools")
    server.sh("mkdir -p -m 700 /tmp/xs /tmp/xsessions; echo secret > /tmp/password")
    for number, module in enumerate(("ldap", "ldap3", "kerberos-password", "gss", "scram", "mysql", "u2f")):
        out = server.sh(f"timeout 8 xpra seamless :{110 + number} {' '.join(SERVER)} "
                        f"--bind-tcp=127.0.0.1:{15000 + number},auth={module}:filename=/tmp/password 2>&1", check=False)
        lab.save(f"{module}.txt", out)
        relevant = [line for line in out.splitlines() if re.search(r"error|warning|not available|cannot|invalid", line, re.I)]
        lab.report(f"{module}: no traceback", "Traceback" not in out, relevant[:4])


def colours(client: Machine, title: str) -> int:
    if not (window := client_window(client, title)):
        return 0
    return int(client.sh(f"{CLIENT_DISPLAY} xwd -silent -id {window} | xwdtopnm 2>/dev/null "
                         "| ppmhist -noheader 2>/dev/null | wc -l", check=False) or 0)


def screenshot(lab: Lab, client: Machine, title: str, name: str) -> None:
    if window := client_window(client, title):
        data = client.sh(f"{CLIENT_DISPLAY} xwd -silent -id {window} | xwdtopnm 2>/dev/null | pnmtopng 2>/dev/null | base64")
        lab.output.mkdir(mode=0o700, parents=True, exist_ok=True)
        (lab.output / f"{name}.png").write_bytes(base64.b64decode(data))


def ssh_login(server: Machine, client: Machine) -> None:
    key = client.sh("mkdir -m 700 -p ~/.ssh && ssh-keygen -q -t ed25519 -N '' -f ~/.ssh/id && cat ~/.ssh/id.pub")
    host = server.sh("mkdir -m 700 -p ~/.ssh && cat > ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys && "
                     "ssh-keygen -q -t ed25519 -N '' -f ~/.ssh/host && printf 'Port 22222\\nHostKey /home/lab/.ssh/host\\n"
                     "PidFile none\\nUsePAM no\\nPasswordAuthentication no\\n"
                     "AuthorizedKeysFile /home/lab/.ssh/authorized_keys\\n' > ~/.ssh/sshd && cat ~/.ssh/host.pub",
                     stdin=key + "\n")
    server.background("sshd.log", "/usr/sbin/sshd -D -e -f /home/lab/.ssh/sshd")
    client.sh(f"echo '[server]:22222 {' '.join(host.split()[:2])}' > ~/.ssh/known_hosts; printf 'Host server\\n"
              "  Port 22222\\n  User lab\\n  IdentityFile ~/.ssh/id\\n  StrictHostKeyChecking yes\\n  BatchMode yes\\n' "
              "> ~/.ssh/config")


def session(lab: Lab, transport: str, opengl: bool = False) -> None:
    """One server and one client on two clean systems: window, input, detach, attach again, stop."""
    server, client = lab.machine("server", "server-tools"), lab.machine("client", "client-tools")
    server.sh("mkdir -p -m 700 /tmp/xs /tmp/xsessions")
    if transport == "ssh":
        ssh_login(server, client)
        # sshd does not have ~/bin in the PATH of a command
        uri, options, listen = f"ssh://lab@server:22222/{DISPLAY[1:]}", ["--ssh=ssh", "--remote-xpra='~/bin/xpra'", *SOCKETS], []
    else:
        tls = certificates(server, client)
        uri = "quic://server:14500/"
        options = ["--ssl-ca-certs=/home/lab/ca.pem", "--ssl-server-verify-mode=required"]
        listen = ["--bind-quic=0.0.0.0:14500", *tls]
    client.background("xvfb.log", "Xvfb :50 -screen 0 1280x800x24 -nolisten tcp +extension GLX")
    wait_for("Xvfb", lambda: client.sh(f"{CLIENT_DISPLAY} xdpyinfo > /dev/null 2>&1 && echo ok", check=False))
    client.background("wm.log", "icewm", CLIENT_DISPLAY)
    time.sleep(0.5)
    before = {machine.name: machine.processes() for machine in (server, client)}

    server.background("server.log", f"xpra seamless {DISPLAY} --backend=x11 {' '.join(SERVER + listen)} "
                      "--video-encoders=none --encodings=rgb --exit-with-children=yes --terminate-children=yes "
                      "--start-child='sh -c \"exec check-fixture > /tmp/fixture.txt\"'")

    def fixture() -> str:
        return server.sh("cat /tmp/fixture.txt", check=False)

    if not lab.attempt("the server starts the application", lambda: "started" in fixture()):
        return
    if transport == "quic":
        out = client.sh(f"{CLIENT_DISPLAY} timeout 15 xpra info {uri} --ssl-ca-certs=/home/lab/other.pem "
                        "--ssl-server-verify-mode=required 2>&1; echo exit=$?", check=False)
        lab.report("a certificate from another CA is refused", not re.search(r"exit=(0|124)$", out), out[-300:])

    def attach(log: str) -> bool:
        paint = "--opengl=force:native" if opengl else "--opengl=no"
        client.background(log, f"xpra attach {uri} {' '.join(CLIENT + RGB + options)} {paint}", CLIENT_DISPLAY)
        return bool(lab.attempt(f"{log}: the window shows its picture", lambda: picture(client)))

    def exercise(key: str, label: str) -> None:
        window, pixel, clicks = client_window(client, "check-fixture"), middle_pixel(client), fixture().count("button 1")
        client.sh(f"export {CLIENT_DISPLAY}; xdotool windowactivate --sync {window} || true; "
                  f"xdotool mousemove --window {window} 120 80; sleep 0.3; xdotool click 1; sleep 0.3; xdotool key {key}",
                  check=False)
        lab.attempt(f"{label}: a key and a click reach the application",
                    lambda: f"key {key}\n" in fixture() + "\n" and fixture().count("button 1") > clicks)
        lab.attempt(f"{label}: the client shows the update", lambda: middle_pixel(client) not in ("", pixel))

    if attach("client1.log"):
        exercise("a", "first connection")
        if opengl:
            lab.attempt("the client paints with OpenGL",
                        lambda: re.search(r"OpenGL.*enabled", client.log("client1.log")) and "enabled")
        inspect_processes(lab, server, client)
        system_program(lab, server, client)
        out = client.sh(f"{CLIENT_DISPLAY} timeout 20 xpra detach {uri} --compressors=none {' '.join(options)} 2>&1; "
                        "echo exit=$?", check=False)
        lab.report("detach", out.endswith("exit=0"), out[-200:])
        lab.attempt("the client exits", lambda: not client.pid("xpra attach"), 30)
        lab.report("the application survives the detach", server.pid("^check-fixture"))
        if attach("client2.log"):
            exercise("b", "second connection")
    if opengl:
        server.sh("pkill -x check-fixture")
        lab.attempt("the server ends with its last application", lambda: not server.pid(PROGRAM + "seamless "))
    else:
        out = server.sh(f"timeout 20 xpra stop {DISPLAY} {' '.join(SOCKETS)} 2>&1; echo exit=$?", check=False)
        lab.report("stop", out.endswith("exit=0"), out[-200:])

    def leftovers() -> list[str]:
        return [args for machine in (server, client) for pid, args in machine.processes().items()
                if pid not in before[machine.name]]

    lab.attempt("no process is left", lambda: not leftovers(), 30) or lab.report("left processes", False, leftovers())
    last_words = client.log("client2.log")
    lab.report("the client is told why the server ended", "server shutdown" in last_words, last_words[-300:])
    sockets = "find /tmp /run/user/1001 ~/.xpra -type s 2>/dev/null | grep -v X50; ss -Hlnp | grep -E 'xpra|14500|X100'"
    left = server.sh(sockets, check=False) + client.sh(sockets, check=False)
    lab.report("no socket is left", not left, left)
    for machine, name in ((server, "server.log"), (client, "client1.log"), (client, "client2.log")):
        found = traceback_in(machine.log(name))
        lab.report(f"{name}: no traceback", not found, found)


def inspect_processes(lab: Lab, server: Machine, client: Machine) -> None:
    for machine, pattern in ((server, PROGRAM + "seamless "), (client, PROGRAM + "attach ")):
        role = machine.name.rsplit("-", 1)[-1]
        libraries = machine.libraries(machine.pid(pattern))
        lab.save(f"{role}-libraries.txt", "\n".join(libraries))
        ours = [x for x in libraries if x.startswith(CACHE)]
        foreign = [x for x in libraries if "python" in x and x not in ours]
        lab.report(f"{role}: runs from its cache and uses no Python of the system", ours and not foreign, foreign)
    for name, pattern in (("application", "^check-fixture"), ("X server", "Xorg.*:100|Xvfb.*:100")):
        environment = server.environment(server.pid(pattern))
        offending = [line for line in environment if BUILD_VARIABLES.search(line)]
        lab.report(f"{name}: the environment has no trace of the build", environment and not offending, offending)


def system_program(lab: Lab, server: Machine, client: Machine) -> None:
    """A GTK program of the distribution must load its own libraries."""
    server.sh(f"xpra control {DISPLAY} {' '.join(SOCKETS)} start gtk3-widget-factory 2>&1", check=False)
    lab.attempt("a GTK program of the system shows its window", lambda: client_window(client, GTK_WINDOW))
    lab.attempt("the client shows its contents", lambda: colours(client, GTK_WINDOW) > 50)
    ours = [x for x in server.libraries(server.pid("^gtk3-widget-factory")) if x.startswith(CACHE)]
    lab.report("it uses nothing of the build", not ours, ours)
    screenshot(lab, client, GTK_WINDOW, "gtk-program")
    server.sh("pkill -f ^gtk3-widget-factory", check=False)


# what a user sees when Xpra looks for a Python interpreter which is not there:
FAILED_START = re.compile(r"Traceback|can't open file|unrecognized arguments"
                          r"|No such file or directory: '[^']*python.*|.*running source script.*|failed to decode '/etc/profile'")


def default_client(lab: Lab, machine: Machine) -> None:
    """A client with the default options starts its splash screen and its OpenGL probe with itself."""
    machine.background("xvfb.log", "Xvfb :50 -screen 0 1280x800x24 -nolisten tcp +extension GLX")
    wait_for("Xvfb", lambda: machine.sh(f"{CLIENT_DISPLAY} xdpyinfo > /dev/null 2>&1 && echo ok", check=False))
    machine.background("client.log", "xpra attach :100 -d exec --open-url=yes --open-command=/home/lab/browser/xdg-open",
                       f"{CLIENT_DISPLAY} OPENED_BY=client")
    lab.attempt("a client with default options shows the window", lambda: client_window(machine, "check-fixture"))
    lab.attempt("the splash screen of the client starts", lambda: machine.pid(PROGRAM + "splash")
                or "splash" in machine.log("client.log") and "'splash' subprocess" not in machine.log("client.log"))
    text = machine.log("client.log")
    bad = FAILED_START.search(text)
    lab.report("client log: nothing failed to start", not bad, bad[0] if bad else "")
    lab.report("the OpenGL probe of the client ran", "failed to execute OpenGL probe" not in text)
    machine.sh("touch /tmp/open-link")
    opened = lab.attempt("an application opens a link", lambda: machine.sh("cat /tmp/opened.txt", check=False))
    lab.report("an application opens a link through Xpra", opened == "client https://example.invalid/", opened)
    machine.sh(f"{CLIENT_DISPLAY} timeout 20 xpra detach :100", check=False)


def self_start(lab: Lab) -> None:
    """Every place where Xpra starts itself or one of its own scripts."""
    server = lab.machine("server", "server-tools")
    ready = "export XPRA_SOCKET_DIR=/run/user/1001/xpra; "
    # every ordinary computer has a system bus:
    server.sh("install -d -o lab /run/dbus", root=True)
    server.sh("dbus-daemon --session --address=unix:path=/run/dbus/system_bus_socket --fork")
    # a browser of the system, which tells on which side it was started:
    server.sh("mkdir -p ~/browser && printf '#!/bin/sh\\necho \"${OPENED_BY:-application} $1\" > /tmp/opened.txt\\n' "
              "> ~/browser/xdg-open && chmod +x ~/browser/xdg-open && printf '#!/bin/sh\\nwhile [ ! -e /tmp/open-link ]; do "
              "sleep 0.2; done\\nexec xdg-open https://example.invalid/ > /tmp/xdg-open.log 2>&1\\n' > ~/open-link && chmod +x ~/open-link")
    # the user starts the file by its path, no directory of PATH has it:
    out = server.sh("PATH=/home/lab/browser:/usr/local/bin:/usr/sbin:/usr/bin:/bin LD_LIBRARY_PATH=/user/libs timeout 30 ~/bin/xpra start :100 "
                    "--start=/home/lab/open-link --start='sh -c \"env > /tmp/application.env; "
                    "exec check-fixture > /tmp/fixture.txt\"' 2>&1; echo exit=$?", check=False)
    lab.report("the server starts as a daemon", out.endswith("exit=0"), out[-300:])
    alive = lab.attempt("the daemon answers", lambda: "exit=0" in server.sh(
        ready + "timeout 5 xpra id :100 > /dev/null 2>&1; echo exit=$?", check=False))
    if alive:
        environment = server.sh("cat /tmp/application.env", check=False).splitlines()
        lab.report("the application gets the LD_LIBRARY_PATH of the user", "LD_LIBRARY_PATH=/user/libs" in environment)
        offending = [x for x in environment if BUILD_VARIABLES.search(x) and x != "LD_LIBRARY_PATH=/user/libs"]
        lab.report("the environment has no trace of the build", environment and not offending, offending)
        for command in ("list", "displays", "id :100", "info :100", "control :100 help", "showconfig", "encoding",
                        "video", "opengl-probe", "root-size", "menu-cache", "path-info"):
            out = server.sh(f"DISPLAY=:100 timeout 25 xpra {command} 2>&1; echo exit=$?", check=False)
            lab.save(f"command-{command.replace(' ', '-').replace(':', '')}.txt", out)
            bad = FAILED_START.search(out)
            good = "exit=0" in out[-12:] and not bad
            lab.report(f"xpra {command}", good, "" if good else (bad[0] if bad else out[-400:]))
        default_client(lab, server)
        # the user watches a terminal of 40 lines, then presses control and C;
        # only a terminal knows the screen: the program sends no more than the letters which change
        server.sh("tmux new-session -d -s top -x 150 -y 40 'xpra top :100 2> /tmp/top-errors.log; echo exit=$? >> /tmp/top-errors.log'")

        def screen() -> str:
            return server.sh("tmux capture-pane -p -t top", check=False)

        lab.attempt("xpra top shows the window", lambda: "1 windows:" in (text := screen()) and "400x300 at" in text)
        lab.save("top.txt", screen())
        server.sh("tmux send-keys -t top C-c", check=False)
        lab.attempt("xpra top ends", lambda: "exit=" in server.log("top-errors.log"))
        text = server.log("top-errors.log")
        lab.report("xpra top: no traceback", "Traceback" not in text, text[-300:])
        out = server.sh(ready + "timeout 40 xpra upgrade :100 2>&1; echo exit=$?", check=False)
        lab.report("xpra upgrade", out.endswith("exit=0") and "Traceback" not in out, out[-400:])
        lab.attempt("the upgraded server answers", lambda: "exit=0" in server.sh(
            ready + "timeout 5 xpra id :100 > /dev/null 2>&1; echo exit=$?", check=False))
        lab.report("the application survives the upgrade", server.pid("^check-fixture"))
    helpers = f"{CACHE}*/xpra.tar.gz/libexec/xpra"
    out = server.sh(f"{helpers}/daemonizer /tmp/helper.pid -- sleep 7; sleep 0.7; pgrep -x sleep -a | grep ' 7$'", check=False)
    lab.report("daemonizer", out, out)
    out = server.sh(f"timeout 10 {helpers}/xdg-open --version 2>&1; echo exit=$?", check=False)
    lab.report("the xdg-open wrapper", "Traceback" not in out and "not found" not in out, out[-300:])
    text = server.sh("cat /run/user/1001/xpra/100/server.log* 2>/dev/null", check=False)
    lab.save("server-daemon.log", text)
    lab.report("server log: nothing failed to start", text and not FAILED_START.search(text),
               "\n".join(re.findall(r".*(?:Error|No module named|can't open).*", text)[:6]))
    server.sh(ready + "timeout 20 xpra stop :100", check=False)
    # the next session has an application of the same name:
    lab.attempt("the application ends with its session", lambda: not server.pid("^check-fixture"))
    server.background("landlock.log", "sh -c 'timeout 60 xpra start :101 --daemon=no --minimal --landlock=strict --start=check-fixture; "
                      "touch /tmp/landlock-ended'")
    # either the application runs, or the server has refused to start:
    wait_for("the end of the start under strict landlock",
             lambda: server.sh("pgrep -f ^check-fixture || ls /tmp/landlock-ended 2>/dev/null", check=False))
    out = server.sh("pgrep -f ^check-fixture", check=False)
    text = server.log("landlock.log")
    # the version of Landlock in the kernel of this host, asked without Xpra:
    abi = int(server.sh(f"{CACHE}*/xpra.tar.gz/python/bin/python3.14 -c 'import ctypes; print(ctypes.CDLL(None).syscall(444, None, 0, 1))'"))
    if abi >= 9:
        lab.report("strict landlock: the server starts its application", out and "Traceback" not in text, text[-500:])
    else:
        lab.report(f"strict landlock: the server refuses to start on a kernel with version {abi}, which is too old",
                   not out and "requires Landlock ABI 9" in text and "Traceback" not in text, text[-500:])


# a Python which reads the variables or the packages of the user does not even start:
FOREIGN_PYTHON = re.compile(r".*(?:Fatal Python error|No module named|init_fs_encoding|foreign module|Traceback|failed to decode).*")


def environment(lab: Lab) -> None:
    """What the user has for another Python does not reach Xpra, and the programs of the session still get it."""
    machine = lab.machine("server", "server-tools")
    foreign = "PYTHONHOME=/usr PYTHONPATH=/tmp/foreign PYTHONWARNINGS=error"
    packages = "~/.local/lib/python3.14/site-packages/PIL"
    machine.sh(f"mkdir -p -m 700 /tmp/xs /tmp/xsessions; mkdir -p /tmp/foreign {packages}; "
               f"echo 'raise RuntimeError(\"foreign module\")' | tee /tmp/foreign/xpra.py > {packages}/__init__.py")

    def clean(name: str, text: str) -> None:
        bad = FOREIGN_PYTHON.findall(text)
        lab.report(f"{name}: only its own Python", text and not bad, "\n".join(bad[:5]))

    out = machine.sh(f"{foreign} xpra --version 2>&1", check=False)
    lab.report("xpra shows its version", lab.build["version"].split("-")[0] in out, out[-300:])
    clean("cups backend", machine.sh(f"{foreign} SCIE_BOOT=cups-backend xpra 2>&1; echo exit=$?", check=False))
    machine.background("server.log", f"xpra seamless {DISPLAY} --backend=x11 {' '.join(SERVER)} -d exec --open-url=yes "
                       "--start='sh -c \"env > /tmp/application.env; xdg-open https://example.invalid/ > /tmp/xdg-open.txt 2>&1; "
                       "echo exit=$? >> /tmp/xdg-open.txt; exec check-fixture > /tmp/fixture.txt\"'", foreign)
    if not lab.attempt("the server starts the application", lambda: machine.pid("^check-fixture")):
        return
    variables = {line for line in machine.sh("cat /tmp/application.env").splitlines() if line.startswith("PYTHON")}
    lab.report("the application gets the variables of the user", variables == set(foreign.split()), sorted(variables))
    clean("xdg-open", machine.sh("cat /tmp/xdg-open.txt", check=False))
    clean("daemonizer", machine.sh(f"{foreign} {CACHE}*/xpra.tar.gz/libexec/xpra/daemonizer /tmp/helper.pid -- true 2>&1; echo exit=$?",
                                   check=False))
    out = machine.sh(f"{foreign} timeout 25 xpra displays {' '.join(SOCKETS)} --sessions-dir=/tmp/xsessions 2>&1", check=False)
    lab.save("displays.txt", out)
    lab.report("xpra displays asks the session", re.search(rf"{DISPLAY}\b.*LIVE", out), out[-300:])
    machine.background("xvfb.log", "Xvfb :50 -screen 0 1280x800x24 -nolisten tcp")
    wait_for("Xvfb", lambda: machine.sh(f"{CLIENT_DISPLAY} xdpyinfo > /dev/null 2>&1 && echo ok", check=False))
    machine.background("client.log", f"xpra attach {DISPLAY} {' '.join(SOCKETS)} -d exec", f"{CLIENT_DISPLAY} {foreign}")
    lab.attempt("a client shows the window", lambda: client_window(machine, "check-fixture"))
    lab.report("the OpenGL probe of the client ran", "failed to execute OpenGL probe" not in machine.log("client.log"))
    for name in ("server.log", "client.log"):
        clean(name, machine.log(name))


HARDWARE_SERVER = {
    "x11": ("--backend=x11", DISPLAY, "check-video", "check-video"),
    "wayland": ("--backend=wayland", "wayland-0", "glmark2",
                "glmark2-wayland --run-forever --size 640x480 --swap-mode fifo "
                "--visual-config red=8:green=8:blue=8:alpha=0:buffer=24 --benchmark jellyfish"),
}


RENDER_NODE = "/dev/dri/renderD128"
GPU_OPTIONS = ("--device", RENDER_NODE, "--group-add", "keep-groups")


def hardware(lab: Lab, backend: str) -> None:
    """H.264 on the render node, on both sides; the counters of the kernel driver are the proof."""
    node = RENDER_NODE
    server, client = (lab.machine(role, f"{role}-tools", *GPU_OPTIONS) for role in ("server", "client"))
    tls = certificates(server, client)
    server.sh("mkdir -p -m 700 /tmp/xs /tmp/xsessions")
    argument, display, title, program = HARDWARE_SERVER[backend]
    common = [option for option in SERVER if not option.startswith("--csc-modules=")]  # repeated values add up
    server.background("server.log", f"xpra seamless {display} {argument} {' '.join(common)} --bind-ssl=0.0.0.0:14500 "
                      f"{' '.join(tls)} --csc-modules=libyuv --video=yes --video-scaling=0 --video-encoders=libva "
                      f"--encodings=h264,webp,rgb -d encoder,libva --start='{program}'")
    client.background("sway.log", "sway -d -c /dev/null", "WLR_BACKENDS=headless WLR_RENDERER=gles2 "
                      f"WLR_RENDER_DRM_DEVICE={node} WLR_LIBINPUT_NO_DEVICES=1")
    lab.attempt("the server is ready", lambda: "xpra is ready" in server.log("server.log"))
    screen = wait_for("Xwayland", lambda: client.sh("ls /tmp/.X11-unix 2>/dev/null | head -1 | tr X :", check=False))
    wait_for("the X11 display of the client", lambda: client.sh(
        f"DISPLAY={screen} xdpyinfo > /dev/null 2>&1 && echo ok", check=False))
    client.background("client1.log", f"xpra attach ssl://server:14500/ {' '.join(CLIENT)} --video=yes "
                      "--opengl=force:native --video-decoders=libva --encodings=h264,webp,rgb --encoding=h264 "
                      "--ssl-ca-certs=/home/lab/ca.pem -d libva,decoder", f"DISPLAY={screen} GDK_BACKEND=x11 NO_AT_BRIDGE=1")
    lab.attempt("frames are encoded on the GPU", lambda: server.log("server.log").count("libva encoded") > 30)

    def engine(machine: Machine, pattern: str, name: str) -> int:
        pid = machine.pid(pattern)
        out = machine.sh(f"cat /proc/{pid}/fdinfo/* 2>/dev/null | grep -E '^drm-(client-id|engine-{name})'", check=False,
                         root=True)
        clients = dict(re.findall(rf"drm-client-id:\s*(\d+)\ndrm-engine-{name}:\s*(\d+) ns", out))
        return sum(int(value) for value in clients.values()) // 1_000_000

    def sample() -> dict[str, int]:
        return {
            "encode_ms": engine(server, PROGRAM + "seamless ", "enc"),
            "decode_ms": engine(client, PROGRAM + "attach ", "dec"),
            "encoded": server.log("server.log").count("libva encoded"),
            "decoded": client.log("client1.log").count("libva decoded"),
        }

    first = sample()
    time.sleep(8)
    second = sample()
    change = {key: second[key] - first[key] for key in first}
    lab.report("both engines of the GPU work", change["encode_ms"] > 0 and change["decode_ms"] > 0, change)
    lab.report("the frames arrive", change["decoded"] > 100 and change["decoded"] > change["encoded"] * 0.9, change)
    libraries = server.libraries(server.pid(PROGRAM + "seamless "))
    drivers = [x for x in libraries if re.search(r"lib(va|EGL|gbm|gallium|wayland|wlroots)[-_.]", x)]
    foreign = [x for x in drivers if x.startswith(CACHE) != ("wlroots" in x)]
    lab.report("only wlroots is bundled, the drivers belong to the system", drivers and not foreign, foreign or drivers)
    window = client.sh(f"DISPLAY={screen} xdotool search --name '{title}' | tail -1", check=False)
    data = client.sh(f"DISPLAY={screen} xwd -silent -id {window} | xwdtopnm 2>/dev/null | pnmtopng 2>/dev/null | base64",
                     check=False)
    lab.output.mkdir(mode=0o700, parents=True, exist_ok=True)
    (lab.output / "client.png").write_bytes(base64.b64decode(data))
    count = client.sh(f"DISPLAY={screen} xwd -silent -id {window} | xwdtopnm 2>/dev/null | ppmhist -noheader "
                      "2>/dev/null | wc -l", check=False)
    lab.report("the client shows the picture", int(count or 0) > 5, f"{count} colours")


def updates_together(lab: Lab) -> None:
    """The window shows the second of two updates which reach the client at the same time, as from a slow link."""
    server, client = lab.machine("server", "server-tools"), lab.machine("client", "client-tools")
    quic.start_server(lab, server, client, quic.DEFAULT_SERVER, "check-flood once")
    # without losses, or a third update would follow and hide that the second one was not shown:
    lossless = ["--video-decoders=none", "--encodings=webp", "--quality=100"]
    if not quic.attach(lab, client, "tcp://server:14501/", [*quic.DEFAULT_CLIENT, *lossless]):
        return
    # until the client has reported its window, the server has no updates to send:
    if not lab.attempt("the client shows the first picture", lambda: quic.shows(client, (0x20, 0x40, 0xc0))):
        return
    colours = ((0x20, 0xa0, 0x40), (0xc0, 0x20, 0x20))
    lost = []
    for number in range(12):
        client.sh("pkill -STOP -f 'xpra attach'")
        server.sh("pkill -USR1 -x check-flood")
        time.sleep(1)
        client.sh("pkill -CONT -f 'xpra attach'")
        try:
            wait_for("the colour", lambda n=number: quic.shows(client, colours[n % 2]), 12)
        except CheckError:
            lost.append(number)
    lab.report("the window shows the second of two updates, 12 times", not lost, f"not in the rounds {lost}" if lost else "")
    screenshot(lab, client, "check-fixture", "client")
    for machine, name in ((server, "server.log"), (client, "client1.log")):
        found = traceback_in(machine.log(name))
        lab.report(f"{name}: no traceback", not found, found)


CLOSE_DIALOGS = """
export DISPLAY=:50
find() { xdotool search --onlyvisible --name check-dialog 2>/dev/null | tail -1; }
close() {
  for i in $(seq 100); do window=$(find); [ -n "$window" ] && [ "$window" != "$last" ] && break; sleep 0.02; done
  xdotool mousemove --window $window 60 60 click 1; sleep 0.1
  xdotool keydown $1; sleep 0.1; xdotool keyup $1; last=$window
}
for n in 1 2 3 4 5 6; do close Escape; done
# the key repeat timeout of the server is over, whatever has happened:
sleep 2.5; last=
xdotool mousemove --window $(find) 60 60 click 1 keydown Control_L
for n in 1 2 3 4 5 6; do close w; done
xdotool keyup Control_L
"""


def close_dialogs(lab: Lab) -> None:
    """A key which closes a window works in the next one as well, although the client cannot report its release."""
    for backend, display in (("wayland", "wayland-0"), ("x11", DISPLAY)):
        server, client = lab.machine(f"server{backend}", "server-tools"), lab.machine(f"client{backend}", "client-tools")
        server.sh("mkdir -p -m 700 /tmp/xs /tmp/xsessions; xpra --version; cat > /tmp/dialogs.py",
                  stdin=(HERE / "dialogs.py").read_text(encoding="utf-8"))
        python = server.sh(f"ls {CACHE}*/xpra.tar.gz/python/bin/python3.14")
        server.background("server.log", f"xpra seamless {display} --backend={backend} {' '.join(SERVER)} --keyboard-sync=yes "
                          f"--bind-tcp=0.0.0.0:14501 --start='sh -c \"exec {python} /tmp/dialogs.py > /tmp/dialogs.txt\"'")
        if not lab.attempt(f"{backend}: the server is ready", lambda s=server: "xpra is ready" in s.log("server.log")):
            continue
        client.background("xvfb.log", "Xvfb :50 -screen 0 1280x800x24 -nolisten tcp")
        wait_for("Xvfb", lambda c=client: c.sh(f"{CLIENT_DISPLAY} xdpyinfo > /dev/null 2>&1 && echo ok", check=False))
        client.background("client1.log", f"xpra attach tcp://server{backend}:14501/ {' '.join([*CLIENT, *RGB])} --keyboard-sync=yes "
                          "--opengl=no", CLIENT_DISPLAY)
        if not lab.attempt(f"{backend}: the dialog appears", lambda c=client: picture(c, "check-dialog")):
            continue
        time.sleep(1)
        client.sh(CLOSE_DIALOGS, check=False)
        events = server.sh("cat /tmp/dialogs.txt").splitlines()
        for key in ("press Escape alone", "press w with control"):
            lab.report(f"{backend}: 6 dialogs get their '{key}'", events.count(key) == 6, events.count(key))
        for machine, name in ((server, "server.log"), (client, "client1.log")):
            found = traceback_in(machine.log(name))
            lab.report(f"{backend}, {name}: no traceback", not found, found)


BUSY_SERVER = """
import sys, time
from threading import Thread
from xpra.scripts.main import main
from xpra.util.background_worker import add_work_item

def busy():
    while True:
        add_work_item(lambda: time.sleep(0.5))
        time.sleep(0.4)

Thread(target=busy, daemon=True).start()
sys.argv = sys.argv[1:]
sys.exit(main(sys.argv[0], sys.argv))
"""


def signal_end(lab: Lab) -> None:
    """A server which is ended by a signal cleans up first, also when its background thread is busy."""
    server = lab.machine("server", "server-tools")
    server.sh("mkdir -p -m 700 /tmp/xs /tmp/xsessions; xpra --version; cat > /tmp/busy.py", stdin=BUSY_SERVER)
    build = server.sh(f"ls -d {CACHE}*/xpra.tar.gz")
    server.background("server.log", f"sh -c '{build}/python/bin/python3.14 /tmp/busy.py {build}/bin/xpra seamless {DISPLAY} --backend=x11 "
                      f"{' '.join(SERVER)} --start=check-fixture; echo $? > /tmp/exit.txt'", f"XORG_CONFIG_PREFIX={build}")
    if not lab.attempt("the server is ready", lambda: "xpra is ready" in server.log("server.log")):
        return
    sessions = server.sh("ls /tmp/xsessions")
    lab.report("the session has a directory", bool(sessions), sessions)
    server.sh("kill -TERM $(cat /tmp/xsessions/*/server.pid)")
    code = lab.attempt("the server ends", lambda: server.sh("cat /tmp/exit.txt 2>/dev/null", check=False))
    lab.report("it exits with the code of the signal", code == "143", code)
    left = server.sh("ls -A /tmp/xsessions")
    lab.report("the directory of the session is removed", not left, left)
    found = traceback_in(server.log("server.log"))
    lab.report("server.log: no traceback", not found, found)


def refused_skips(output: str, gpu: bool) -> list[tuple[str, str]]:
    """The tests which were skipped, without those which need a GPU on a computer which has none."""
    skipped = re.findall(r"^(.*) \.\.\. skipped (.*)$", output, re.M)
    return [(name, reason) for name, reason in skipped if gpu or reason != "'no GPU'"]


def unit(lab: Lab) -> None:
    """The unit tests of the cases and of QUIC, with the Python and the packages of the build."""
    gpu = Path(RENDER_NODE).exists()
    machine = lab.machine("unit", "unit", *(GPU_OPTIONS if gpu else ()), install=False)
    site = machine.sh("find $PREFIX/lib* -path '*/site-packages/xpra/__init__.py' | head -1").removesuffix("/xpra/__init__.py")
    if lab.source:
        machine.unpack(lab.source["product"], ":(glob)xpra/**/*.py", site)
        machine.unpack(lab.source["tests"], "tests/unittests", "/src/xpra")
    for module in lab.unit_modules:
        path = module.replace(".", "/") + ".py"
        out = machine.sh(f"cd /src/xpra/tests/unittests && PYTHONPATH=.:{site} timeout 170 python3 {path} -v 2>&1; "
                         "echo exit=$?", check=False, timeout=180)
        lab.save(f"{module}.txt", out)
        ran = re.search(r"^Ran (\d+) tests?", out, re.M)
        skipped = refused_skips(out, gpu)
        lab.report(module, out.endswith("exit=0") and ran and int(ran[1]) > 0 and not skipped,
                   f"{ran[0] if ran else out[-500:]} {skipped or ''}".strip())


SCENARIOS = {
    "static": static,
    "cache": cache,
    "left-out": left_out,
    "packages": packages,
    "self-start": self_start,
    "environment": environment,
    "ssh": lambda lab: session(lab, "ssh"),
    "quic": lambda lab: session(lab, "quic"),
    "quic-opengl": lambda lab: session(lab, "quic", opengl=True),
    "quic-webtransport": quic.webtransport,
    "quic-handshake": quic.early_handshake,
    "quic-end": quic.connection_end,
    "quic-idle": quic.idle,
    "quic-slow-link": quic.slow_link,
    "quic-memory": quic.memory,
    "updates-together": updates_together,
    "signal-end": signal_end,
    "close-dialogs": close_dialogs,
    "html5": features.html5,
    "sound": features.sound,
    "printing": features.printing,
    "proxy": features.proxy,
    "ssh-start": lambda lab: features.ssh_start(lab, ssh_login),
    "logins": lambda lab: features.logins(lab, certificates),
    "unit": unit,
    "hardware-x11": lambda lab: hardware(lab, "x11"),
    "hardware-wayland": lambda lab: hardware(lab, "wayland"),
}
# these measure something: nothing else may run at the same time
ALONE = ("quic-memory", "hardware-x11", "hardware-wayland")
__all__ = ["ALONE", "SCENARIOS", "CheckError", "labs"]
