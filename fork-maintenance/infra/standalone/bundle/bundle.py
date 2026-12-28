#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""Make one executable of the Python, its packages and Xpra.

Runs as the last step of the image build. The result is a plain directory
tree without any absolute path, which scie-jump packs into one file: the first
start unpacks it into the cache of the user, later ones run from there.
Writes /build/out/{manifest.json,<executable>}.
"""
import collections
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
from importlib import metadata
from pathlib import Path

PREFIX = Path(os.environ["PREFIX"])
EPOCH = os.environ["SOURCE_DATE_EPOCH"]
BUILD = Path("/build")
OUTPUT = BUILD / "out"
PYTHON = PREFIX / "python"
SITE = PYTHON / "lib/python3.14/site-packages"
INTERPRETER = PYTHON / "bin/python3.14"
WLROOTS = "libwlroots-0.19.so"
SCIE_JUMP = Path("/opt/scie-jump")
PT_LOAD = 1
# the only shared objects which are not extension modules; the last two belong to Python:
BUNDLED_LIBRARIES = (WLROOTS, "libpython3.14.so.1.0", "libncursesw.so.6")
EXTENSION = re.compile(r"\.(cpython-314-(x86_64|aarch64)-linux-gnu|abi3)\.so$")
SHEBANG = re.compile(rb"#!\s*(/usr/bin/(env\s+)?|/opt/python/bin/)python3[^\n]*\n")
# the packages of the `build` group of pyproject.toml and what only they need:
BUILD_ONLY = {"cython", "meson", "meson-python", "ninja", "patchelf", "pip", "pybind11", "pyproject-metadata",
              "setuptools", "wheel"}
# parts of Python which Xpra does not use:
UNUSED = ("include", "share", "lib/pkgconfig", "lib/libpython3.so", "lib/python3.14/test", "lib/python3.14/idlelib",
          "lib/python3.14/tkinter", "lib/python3.14/turtledemo", "lib/python3.14/ensurepip", "lib/python3.14/config-*",
          # tcl and tk are of no use without tkinter:
          "lib/*tcl*", "lib/*tk*", "lib/thread*", "lib/python3.14/lib-dynload/_tkinter*")
# packages which do not ship the text of their licence:
LICENSE_TEXTS = {
    "pycairo": "/usr/share/common-licenses/LGPL-2.1",
    "pyopengl": "/build/bundle/LICENSE.pyopengl",
    "pyopengl-accelerate": "/build/bundle/LICENSE.pyopengl",
}


def out(*argv: str) -> str:
    return subprocess.run(argv, check=True, capture_output=True, text=True).stdout


def distributions() -> dict[str, metadata.Distribution]:
    found = {d.metadata["Name"].lower().replace("_", "-"): d for d in metadata.distributions(path=[str(SITE)])}
    return {name: d for name, d in sorted(found.items()) if not name.startswith("xpra")}


def copy_python() -> None:
    shutil.copytree(sys.base_prefix, PYTHON, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
    installed = next(PREFIX.glob("lib*/python*/site-packages/xpra"))
    shutil.copytree(installed, SITE / "xpra", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.rmtree(installed.parents[1])
    for name, distribution in distributions().items():
        if name in BUILD_ONLY:
            for file in distribution.files or ():
                path = Path(distribution.locate_file(file)).resolve()
                if path.is_relative_to(PYTHON):
                    path.unlink(missing_ok=True)
    for path in {path for pattern in UNUSED for path in PYTHON.glob(pattern)}:
        shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink()
    for path in (PYTHON / "bin").iterdir():
        if path != INTERPRETER:
            path.unlink()
    # the headers of extension modules, needed to compile them:
    for path in [*SITE.rglob("include")]:
        shutil.rmtree(path)
    for path in sorted((p for p in SITE.rglob("*") if p.is_dir()), reverse=True):
        if not any(path.iterdir()):
            path.rmdir()
    shutil.copy(BUILD / "bundle/sitecustomize.py", SITE / "sitecustomize.py")


def relative_scripts() -> None:
    """Scripts start the interpreter of this build, wherever it is: pip and uv write such headers too.

    It is isolated (`-I`): the variables and packages which a user has for another Python would break it.
    """
    scripts = [path for path in regular_files() if PYTHON not in path.parents and SHEBANG.match(path.read_bytes())]
    for path in scripts:
        way = os.path.relpath(INTERPRETER, path.parent)
        header = ("#!/bin/sh\n"
                  f"'''exec' \"$(dirname -- \"$(realpath -- \"$0\")\")/{way}\" -I \"$0\" \"$@\"\n"
                  "' '''\n").encode()
        path.write_bytes(SHEBANG.sub(lambda _match, h=header: h, path.read_bytes(), count=1))
    if PREFIX / "bin/xpra" not in scripts:
        sys.exit("bin/xpra is not a Python script any more")


def relative_configuration() -> None:
    """Xpra puts $XORG_CONFIG_PREFIX in front of this path itself."""
    path = PREFIX / "etc/xpra/conf.d/55_server_x11.conf"
    text = path.read_text()
    fixed = text.replace("${XORG_CONFIG_PREFIX}" + str(PREFIX), "${XORG_CONFIG_PREFIX}")
    if fixed == text:
        sys.exit("the path of xorg.conf is not where it was expected")
    path.write_text(fixed)


def bundle_wlroots() -> None:
    """Only the modules which use the library find it, through their own RUNPATH."""
    library = PYTHON / "lib" / WLROOTS
    shutil.copy(f"/opt/wlroots/lib/{WLROOTS}", library)
    library.chmod(0o755)
    users = 0
    for module in sorted((SITE / "xpra/wayland").rglob("*.so")):
        if WLROOTS in needed(module):
            path = os.path.relpath(library.parent, module.parent)
            subprocess.run(["patchelf", "--set-rpath", f"$ORIGIN/{path}", str(module)], check=True)
            users += 1
    if not users:
        sys.exit("no module uses the bundled wlroots")


def add_html5() -> None:
    shutil.copytree("/src/html5/html5", PREFIX / "share/xpra/www", dirs_exist_ok=True)


def add_licenses() -> None:
    root = PREFIX / "share/doc/xpra/licenses"
    named = {
        "cpython": "/opt/python/lib/python3.14/LICENSE.txt",
        "gst-python": "/src/gst-python/COPYING",
        "scie-jump": "/usr/share/common-licenses/Apache-2.0",
        "wlroots": "/src/wlroots/LICENSE",
        "xpra": "/src/xpra/COPYING",
        "xpra-html5": "/src/html5/LICENSE",
    }
    for name, source in named.items():
        (root / name).mkdir(parents=True)
        shutil.copy(source, root / name / Path(source).name)
    # the licences of the packages stay in their own metadata directories:
    for name, distribution in distributions().items():
        texts = [f for f in distribution.files or () if ".dist-info" in str(f)
                 and re.match(r"(?i)(licen[cs]e|copying|notice)", f.name)]
        if not texts:
            if name not in LICENSE_TEXTS:
                sys.exit(f"{name} ships no licence text")
            (root / name).mkdir()
            shutil.copy(LICENSE_TEXTS[name], root / name / Path(LICENSE_TEXTS[name]).name)


def compile_python() -> None:
    """The cached bytecode is checked by content: the files of the cache get new times when they are unpacked."""
    result = subprocess.run([sys.executable, "-m", "compileall", "-q", "-f", "-j0", "--invalidation-mode=unchecked-hash",
                             "-s", str(PREFIX), str(PYTHON / "lib/python3.14")], check=False)
    if result.returncode:
        sys.exit("some Python files cannot be compiled")


def regular_files() -> list[Path]:
    return sorted(p for p in PREFIX.rglob("*") if p.is_file() and not p.is_symlink())


def normalize_modes() -> None:
    """The inputs of the build come with private modes."""
    for path in [PREFIX, *PREFIX.rglob("*")]:
        if not path.is_symlink():
            path.chmod(0o755 if path.is_dir() or path.stat().st_mode & 0o100 else 0o644)


def is_elf(path: Path) -> bool:
    with path.open("rb") as stream:
        return stream.read(4) == b"\x7fELF"


def alignments(path: Path) -> set[int]:
    """The alignment of the segments which the kernel maps, from the program headers of a 64-bit file."""
    data = path.read_bytes()
    offset, = struct.unpack_from("<Q", data, 32)
    size, count = struct.unpack_from("<HH", data, 54)
    headers = [struct.unpack_from("<IIQQQQQQ", data, offset + size * index) for index in range(count)]
    return {header[-1] for header in headers if header[0] == PT_LOAD}


def check_page_size(page: int) -> None:
    """A kernel with larger pages than those which a library was linked for cannot load it."""
    programs = [*(path for path in regular_files() if is_elf(path)), SCIE_JUMP]
    bad = [str(path) for path in programs if any(alignment % page for alignment in alignments(path))]
    if bad:
        sys.exit(f"not made for pages of {page} bytes: {bad}")


def needed(path: Path) -> list[str]:
    return re.findall(r"\(NEEDED\).*\[(.+)\]", out("readelf", "-d", str(path)))


def system_libraries() -> dict[str, dict]:
    """The APT packages which own the libraries directly needed by the build."""
    cache = dict(re.findall(r"^\s+(\S+) \(libc6,(?:x86-64|AArch64)[^)]*\) => (\S+)$", out("/sbin/ldconfig", "-p"), re.M))
    elf = [path for path in regular_files() if is_elf(path)]
    inside = {path.name for path in elf}
    foreign = sorted(str(p.relative_to(PREFIX)) for p in elf
                     if ".so" in p.name and not EXTENSION.search(p.name) and p.name not in BUNDLED_LIBRARIES)
    if foreign:
        sys.exit(f"unexpected shared libraries in the build: {foreign}")
    users = collections.defaultdict(set)
    for path in elf:
        for library in needed(path):
            library = library.removeprefix("$ORIGIN/../lib/")
            if library not in inside:
                users[library].add(str(path.relative_to(PREFIX)))
    packages: dict[str, dict] = {}
    for library in sorted(users):
        if library not in cache:
            sys.exit(f"{library} not found, needed by {sorted(users[library])}")
        owner = out("dpkg", "-S", os.path.realpath(cache[library])).split(":", 1)[0]
        entry = packages.setdefault(owner, {"libraries": [], "users": set()})
        entry["libraries"].append(library)
        entry["users"] |= users[library]
    return {name: {"libraries": e["libraries"], "users": sorted(e["users"])} for name, e in sorted(packages.items())}


def check_paths() -> None:
    """The result runs from any directory, so no file may name the one in which it was made."""
    bad = [str(path.relative_to(PREFIX)) for path in regular_files() if str(PREFIX).encode() in path.read_bytes()]
    if bad:
        sys.exit(f"the path of the build in {bad}")


def describe() -> dict:
    build = json.loads((BUILD / "build.json").read_text())
    (PREFIX / "share/xpra/standalone.json").write_text(json.dumps(build, indent=2, sort_keys=True) + "\n")
    build["python_packages"] = {name: d.version for name, d in distributions().items()}
    build["openssl"] = {
        "python": out(str(INTERPRETER), "-c", "import ssl; print(ssl.OPENSSL_VERSION)").strip(),
        "cryptography": out(str(INTERPRETER), "-c", "from cryptography.hazmat.backends.openssl.backend import backend;"
                            "print(backend.openssl_version_text())").strip(),
    }
    build["system_libraries"] = system_libraries()
    build["apt_packages"] = dict(sorted(line.split("\t") for line in out(
        "dpkg-query", "-W", "-f", "${Package}\t${Version}\n").splitlines()))
    build["files"] = {
        str(path.relative_to(PREFIX)): {
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "mode": f"{stat.S_IMODE(path.stat().st_mode):04o}",
        } for path in regular_files()
    }
    build["links"] = {str(p.relative_to(PREFIX)): os.readlink(p) for p in sorted(PREFIX.rglob("*")) if p.is_symlink()}
    return build


def pack(executable: str) -> None:
    work = BUILD / "scie"
    work.mkdir()
    with (work / "xpra.tar.gz").open("wb") as stream:
        tar = subprocess.Popen(["tar", "-c", "--sort=name", "--owner=0", "--group=0", "--numeric-owner",
                                f"--mtime=@{EPOCH}", "-C", str(PREFIX), "."], stdout=subprocess.PIPE)
        subprocess.run(["gzip", "-n", "-9"], stdin=tar.stdout, stdout=stream, check=True)
        if tar.wait():
            sys.exit("tar failed")
    lift = {"scie": {"lift": {
        "name": executable,
        "base": "~/.cache/xpra",
        "files": [{"name": "xpra.tar.gz", "key": "xpra"}],
        # "=" overwrites the value of another version, if this one is started inside of its session
        "boot": {"commands": {"": {
            "exe": "{xpra}/python/bin/python3.14",
            "args": ["-I", "{xpra}/bin/xpra"],
            "env": {"=XORG_CONFIG_PREFIX": "{xpra}"},
        }, "cups-backend": {
            "description": "The CUPS backend which sends a print job to the client",
            "exe": "{xpra}/python/bin/python3.14",
            "args": ["-I", "{xpra}/lib/cups/backend/xpraforwarder"],
            "env": {"=PATH": "{xpra}/bin:/usr/bin:/bin"},
        }}},
    }}}
    (work / "lift.json").write_text(json.dumps(lift))
    subprocess.run([str(SCIE_JUMP), "lift.json"], cwd=work, check=True, stdout=subprocess.DEVNULL)
    shutil.move(work / executable, OUTPUT / executable)


def main() -> None:
    OUTPUT.mkdir()
    copy_python()
    relative_scripts()
    relative_configuration()
    bundle_wlroots()
    add_html5()
    add_licenses()
    normalize_modes()
    check_page_size(int(os.environ["PAGE_SIZE"]))
    manifest = describe()
    compile_python()
    check_paths()
    pack(manifest["executable"])
    (OUTPUT / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
