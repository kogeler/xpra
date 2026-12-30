# Copyright (C) 2026 kogeler
"""Containers for the checks of one standalone executable."""

from __future__ import annotations

import re
import subprocess
import time
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import podman_policy
import workspace

OWNER = "xpra-standalone"
REPOSITORY = Path(__file__).resolve().parents[4]
SOCKETS = ["--socket-dir=/tmp/xs", "--socket-dirs=/tmp/xs"]
EXTENSION = re.compile(r"\.(cpython-314-(x86_64|aarch64)-linux-gnu|abi3)\.so$")
# what the build must not leave in the environment of the programs which it starts:
# (XORG_CONFIG_PREFIX is read by xpra only, which adds it to the path of its own xorg.conf)
# (`_` is the last command of the shell which sourced /etc/profile;
#  xpra itself puts the directory of its xdg-open in front of PATH, to open links on the client,
#  and tells this xdg-open in XPRA_SERVER_COMMAND how to start the same xpra)
BUILD_VARIABLES = re.compile(r"^(?!XORG_CONFIG_PREFIX=|_=|XPRA_SERVER_COMMAND=|PATH=/home/lab/\.cache/xpra/[^:]*/libexec/xpra:(?!.*\.cache/xpra))"
                             r".*\.cache/xpra|^SCIE|^LD_LIBRARY_PATH=|^PYTHON")
CACHE = "/home/lab/.cache/xpra/"
# xpra sets its own title, which starts with the path of its script:
PROGRAM = r"^([^ ]*python3[^ ]* )?/[^ ]*/bin/xpra "
DISPLAY = ":100"
SERVER = ["--minimal", "--daemon=no", *SOCKETS, "--sessions-dir=/tmp/xsessions", "--use-display=no",
          "--exit-with-client=no", "--html=off", "--csc-modules=none", "--start-new-commands=yes"]
CLIENT = ["--minimal", "--seccomp=default", "--modal-windows=yes", "--mousewheel=on", "--compressors=none",
          "--reconnect=no", "--bandwidth-detection=no", "--csc-modules=none"]
RGB = ["--video-decoders=none", "--encodings=rgb"]
CLIENT_DISPLAY = "DISPLAY=:50"


class CheckError(RuntimeError):
    """A step of a check did not reach its state."""


def podman(*arguments: str, check: bool = True, stdin: str | None = None, timeout: float = 60) -> str:
    return execute(["podman", *arguments], check=check, stdin=stdin, timeout=timeout)


# Only ends a scenario which hangs, so it is far above what a slow computer needs. A scenario gives a limit of its own
# only where the time itself is checked: the end of a connection must not be taken for a proper exit.
DEADLINE = 60


def execute(argv: list[str], *, check: bool = True, stdin: str | None = None, timeout: float = 60) -> str:
    podman_policy.validate_podman_argv(argv)
    result = subprocess.run(argv, input=stdin, capture_output=True, text=True, errors="replace", timeout=timeout,
                            check=False)
    if check and result.returncode:
        raise CheckError(f"{' '.join(argv)[:300]}: {result.returncode}\n{result.stdout[-2000:]}{result.stderr[-2000:]}")
    return result.stdout


def wait_for(what: str, test: Callable[[], Any], timeout: float = DEADLINE) -> Any:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if value := test():
            return value
        time.sleep(0.2)
    raise CheckError(f"timeout while waiting for {what}")


# a container has no system bus, every ordinary computer does:
NO_SYSTEM_BUS = re.compile(r"failed to initialize dbus cups event listener\nTraceback.*?FileNotFound: Failed to connect to socket "
                           r"/run/dbus/system_bus_socket", re.S)


def traceback_in(text: str) -> str:
    text = NO_SYSTEM_BUS.sub("", text)
    return text[text.find("Traceback"):][:900] if "Traceback" in text else ""


class Machine:
    """One running container."""

    def __init__(self, lab: Lab, name: str, identifier: str) -> None:
        self.lab = lab
        self.name = name
        self.id = identifier

    def sh(self, script: str, *, check: bool = True, stdin: str | None = None, root: bool = False,
           timeout: float = 60) -> str:
        # the processes of xpra are not dumpable: only a privileged root can read their maps and descriptors
        user = ["--privileged", "--user", "root"] if root else []
        return podman("exec", "-i", *user, self.id, "bash", "-c", script, check=check, stdin=stdin,
                      timeout=timeout).strip()

    def background(self, log: str, command: str, environment: str = "") -> None:
        self.sh(f"{environment} nohup {command} > /tmp/{log} 2>&1 < /dev/null & echo $! > /tmp/{log}.pid")

    def log(self, name: str) -> str:
        return self.sh(f"cat /tmp/{name}", check=False)

    def pid(self, pattern: str) -> str:
        """The oldest process whose command line matches."""
        return self.sh(f"pgrep -u lab -f -o -- '{pattern}'", check=False)

    def environment(self, pid: str) -> list[str]:
        return self.sh(f"tr '\\0' '\\n' < /proc/{pid}/environ", check=False).splitlines() if pid else []

    def libraries(self, pid: str) -> list[str]:
        maps = self.sh(f"cat /proc/{pid}/maps", check=False, root=True) if pid else ""
        return sorted({line.split()[-1] for line in maps.splitlines() if ".so" in line})

    def processes(self) -> dict[str, str]:
        out = self.sh("ps -eo pid,args --no-headers", check=False)
        rows = (line.split(None, 1) for line in out.splitlines())
        return {row[0]: row[1] for row in rows if len(row) == 2
                and not re.match(r"(ps -eo|bash -c|/run/podman-init|/dev/init|catatonit|sleep infinity)", row[1])}

    def install(self, executable: Path) -> None:
        """What a user does: one file in the home directory, and it is executable. No root, nothing in /opt."""
        with executable.open("rb") as source:
            subprocess.run(["podman", "exec", "-i", self.id, "sh", "-c", "mkdir -p ~/bin && cat > ~/bin/xpra && "
                            "chmod 0755 ~/bin/xpra"], stdin=source, check=True, timeout=60)


    def unpack(self, tree: str, paths: str, destination: str) -> None:
        """Files of a tree of Git, with the time of now, so that no cached bytecode is used for them."""
        archive = subprocess.run(["git", "archive", "--format=tar", tree, "--", paths], cwd=REPOSITORY, check=True,
                                 capture_output=True, timeout=60).stdout
        subprocess.run(["podman", "exec", "-i", "--user", "root", self.id, "tar", "-x", "-C", destination], input=archive,
                       check=True, timeout=60)


class Lab:
    """The containers, the network and the results of one scenario."""

    def __init__(self, run: str, scenario: str, build: dict[str, Any], executable: Path, output: Path,
                 images: dict[str, str], unit_modules: tuple[str, ...] = (),
                 runtime: Sequence[dict[str, Any]] = (), without_modules: tuple[str, ...] = (),
                 source: dict[str, str] | None = None, throttle: float = 0) -> None:
        self.run = run
        self.scenario = scenario
        self.build = build
        self.executable = executable
        self.output = output
        self.images = images
        self.unit_modules = unit_modules
        self.runtime = runtime
        self.without_modules = without_modules
        self.source = source or {}
        # so many processors for each container, to meet the orders of events of a slow computer:
        self.limits = [f"--cpus={throttle}"] if throttle else []
        self.results: list[dict[str, Any]] = []
        self.machines: list[Machine] = []
        self.network = ""
        self.token = uuid.uuid4().hex[:8]

    def report(self, name: str, ok: Any, detail: Any = "") -> bool:
        self.results.append({"check": name, "ok": bool(ok), "detail": str(detail)[:2000]})
        print(f"[{self.scenario}] {'PASS' if ok else 'FAIL'} {name}" + (f": {str(detail)[:400]}" if detail else ""),
              flush=True)
        return bool(ok)

    def attempt(self, name: str, test: Callable[[], Any], timeout: float = DEADLINE) -> Any:
        """Report whether a state is reached."""
        try:
            value = wait_for(name, test, timeout)
        except CheckError as error:
            self.report(name, False, error)
            return None
        self.report(name, True, value if isinstance(value, str) else "")
        return value

    def create(self, verb: str) -> list[str]:
        return workspace.create(verb, workspace.labels(OWNER, self.run))

    def machine(self, role: str, image: str, *options: str, install: bool = True) -> Machine:
        if not self.network:
            self.network = f"{OWNER}-{self.token}"
            execute([*self.create("network create"), self.network])
        name = f"{OWNER}-{self.token}-{role}"
        identifier = execute([*self.create("run"), "-d", "--init", "--name", name, "--network", self.network,
                              "--network-alias", role, "--shm-size=1g", *self.limits, *options, self.images[image]]).strip()
        machine = Machine(self, name, identifier)
        self.machines.append(machine)
        if install:
            machine.install(self.executable)
        return machine

    def save(self, name: str, text: str) -> None:
        self.output.mkdir(mode=0o700, parents=True, exist_ok=True)
        (self.output / name).write_text(text + "\n", encoding="utf-8")

    def save_logs(self) -> None:
        for machine in self.machines:
            role = machine.name.rsplit("-", 1)[-1]
            for name in machine.sh("cd /tmp && ls *.log 2>/dev/null", check=False).split():
                self.save(f"{role}-{name}", machine.log(name))

    def close(self) -> None:
        for machine in self.machines:
            podman("rm", "--force", "--time=1", machine.id, check=False)
        if self.network:
            podman("network", "rm", self.network, check=False)


def client_window(client: Machine, title: str) -> str:
    return client.sh(f"{CLIENT_DISPLAY} xdotool search --onlyvisible --name '{title}' | head -1", check=False)


def middle_pixel(client: Machine, title: str = "check-fixture") -> str:
    if not (window := client_window(client, title)):
        return ""
    return client.sh(f"{CLIENT_DISPLAY} xwd -silent -id {window} | xwdtopnm 2>/dev/null | pamcut -left 100 -top 100 "
                     "-width 1 -height 1 | pnmtoplainpnm | tail -1", check=False)


def picture(client: Machine, title: str = "check-fixture") -> str:
    """What the window shows, nothing while it is black.

    The server hides a window until the client has reported it: input and pictures before that are lost.
    So a test goes on when the first picture is there, not when the window of the client is.
    """
    pixel = middle_pixel(client, title)
    return "" if pixel == "0 0 0" else pixel


def certificates(server: Machine, client: Machine) -> list[str]:
    """A certificate for the name `server`, and its CA for the client."""
    server.sh("mkdir -p ~/tls && cd ~/tls && openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=check-ca "
              "-addext keyUsage=critical,keyCertSign,cRLSign -keyout ca.key -out ca.pem 2>/dev/null && openssl req -newkey rsa:2048 -nodes -subj /CN=server "
              "-keyout key.pem -out req.pem 2>/dev/null && printf 'subjectAltName=DNS:server\\n' > ext && openssl x509 "
              "-req -in req.pem -CA ca.pem -CAkey ca.key -CAcreateserial -days 2 -extfile ext -out cert.pem 2>/dev/null "
              "&& openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=other -keyout /dev/null -out other.pem "
              "2>/dev/null")
    for name in ("ca", "other"):
        client.sh(f"cat > ~/{name}.pem", stdin=server.sh(f"cat ~/tls/{name}.pem") + "\n")
    return ["--ssl-cert=/home/lab/tls/cert.pem", "--ssl-key=/home/lab/tls/key.pem"]
