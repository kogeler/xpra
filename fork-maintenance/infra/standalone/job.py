#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""Build Xpra as one executable file, in containers, as owned background jobs.

State below `.artifacts/fork-maintenance/standalone/`:

- `runs/<RUN>/`: one job which was started and not removed yet. The process
  is owned by `tools/background_job.py`; `out/` receives the result.
- `results/<RUN>/`: a collected job: `status.json`, `job.log`, and for a
  successful build `manifest.json` and the executable.
- `local/`: `xpra` and its `build.json`, one build for this computer, which
  `fork-maintenance/bin/xpra` starts.

`collect` publishes the result with one rename and `remove` only deletes the
run of a collected job, so an interrupted step is simply repeated.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import time
import zipfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Any

import tomllib

RUNNER_ROOT = Path(__file__).resolve().parent
CHECKS = RUNNER_ROOT / "checks"
MAINTENANCE_ROOT = RUNNER_ROOT.parent.parent
PROJECT_ROOT = MAINTENANCE_ROOT.parent
TOOLS_ROOT = MAINTENANCE_ROOT / "tools"
RETRY = TOOLS_ROOT / "retry.sh"
sys.path.insert(0, str(TOOLS_ROOT))

import background_job  # noqa: E402 - needs the tools-path bootstrap above
import container_payload  # noqa: E402
import contrib  # noqa: E402
import downloads  # noqa: E402
import package_version  # noqa: E402
import podman_policy  # noqa: E402
import workspace  # noqa: E402

STATE_ROOT = PROJECT_ROOT / ".artifacts" / "fork-maintenance" / "standalone"
RUN_ROOT = STATE_ROOT / "runs"
RESULT_ROOT = STATE_ROOT / "results"
LOCAL_ROOT = STATE_ROOT / "local"
LOCK = STATE_ROOT / ".lifecycle.lock"
OWNER = "xpra-standalone"
IMAGE = "xpra-standalone"
SCHEMA = 1
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
SHA256_RE = re.compile(r"[0-9a-f]{64}")
REVISION_OFFSET = 5014  # upstream numbers its revisions like this, see setup.py
# control paths are not part of the product: changing them must not compile Xpra again
CONTROL_PATHS = ("AGENTS.md", ".gitignore", ".github", "fork-maintenance")
CONTEXT_FILES = ("Containerfile", "fetch.sh", "uv-requirements.txt", "pyproject.toml", "uv.lock", "dependencies.sh",
                 "libraries.sh", "uv_sync.py")
CONTEXT_DIRECTORIES = ("bundle", "pkgconfig")
# compiled code of this build, and the login libraries which need another server or a key in real use:
EXTRA_UNIT_MODULES = (
    "unit.auth.auth_fido2_test", "unit.auth.auth_handlers_test", "unit.auth.auth_keycloak_test", "unit.auth.auth_oauth_test",
    "unit.codecs.argb_test", "unit.codecs.csc_colorspace_test", "unit.codecs.rgb_transform_test",
    "unit.server.window.video_compress_test", "unit.wayland.window_test",
)
EXPECTED_ERRORS = (background_job.BackgroundJobError, container_payload.PayloadError, contrib.ContribError,
                   podman_policy.PodmanPolicyError, workspace.WorkspaceError, OSError, ValueError, KeyError, tarfile.TarError)


class JobError(RuntimeError):
    """A standalone job or its result cannot be trusted."""


def command(argv: list[str], *, check: bool = True, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    podman_policy.validate_podman_argv(argv)
    result = subprocess.run(argv, check=False, cwd=cwd, text=True, capture_output=True)
    if check and result.returncode:
        raise JobError(f"command failed ({result.returncode}): {argv!r}\n{result.stdout}{result.stderr}")
    return result


def git(*arguments: str) -> str:
    return command(["git", *arguments], cwd=PROJECT_ROOT).stdout.strip()


def load_config(path: Path = RUNNER_ROOT / "distros.toml") -> dict[str, Any]:
    config = tomllib.loads(path.read_text(encoding="utf-8"))
    if config.get("schema") != 1:
        raise JobError("unsupported distros.toml schema")
    pins = [config["wlroots"], config["html5"], *(d["gst_python"] for d in config["distro"].values())]
    for name in ("python", "scie_jump"):
        for architecture in config["architecture"]:
            pin = {"version": config[name]["version"], **config[name][architecture]}
            if pin["version"] not in pin["url"]:
                raise JobError(f"{name} for {architecture} is not version {pin['version']}")
            pins.append(pin)
    for pin in pins:
        if not pin["url"].startswith("https://") or not SHA256_RE.fullmatch(pin["sha256"]) or not pin["version"]:
            raise JobError(f"unpinned download in distros.toml: {pin}")
    for name, distro in config["distro"].items():
        if not re.fullmatch(r"\S+@sha256:[0-9a-f]{64}", distro["image"]):
            raise JobError(f"unpinned base image for {name}")
        if not re.fullmatch(r"\d{8}T\d{6}Z", distro["apt_snapshot"]):
            raise JobError(f"invalid APT snapshot for {name}")
    return config


def distro_config(name: str) -> dict[str, Any]:
    distros = load_config()["distro"]
    if name not in distros:
        raise JobError(f"unsupported distribution {name!r}, use one of: {', '.join(sorted(distros))}")
    return distros[name]


def host_distro(path: Path = Path("/etc/os-release")) -> str:
    """The name in distros.toml of the distribution of this host."""
    values = dict(line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines() if "=" in line)
    values = {key: value.strip("\"'") for key, value in values.items()}
    for name, distro in load_config()["distro"].items():
        if values.get("ID") == distro["id"] and values.get("VERSION_ID") == distro["version"]:
            return name
    raise JobError(f"no standalone build for {values.get('PRETTY_NAME', 'this distribution')}; "
                   f"choose one with DISTRO={'|'.join(sorted(load_config()['distro']))}")


def host_architecture() -> str:
    """The name in distros.toml of the architecture of this host: a build is made and used on its own architecture only."""
    machine, architectures = os.uname().machine, load_config()["architecture"]
    for name, architecture in architectures.items():
        if architecture["machine"] == machine:
            return name
    raise JobError(f"no standalone build for {machine}, only for {', '.join(sorted(architectures))}")


def require_architecture(build: dict[str, Any]) -> None:
    if build["architecture"] != host_architecture():
        raise JobError(f"{build['executable']} does not run on this {host_architecture()} host")


def inputs_sha256() -> str:
    """Identify every file which decides the result besides the source."""
    digest = hashlib.sha256()
    paths = [RUNNER_ROOT / "job.py", RUNNER_ROOT / "distros.toml", TOOLS_ROOT / "package_version.py", RETRY,
             *(RUNNER_ROOT / name for name in CONTEXT_FILES)]
    for directory in CONTEXT_DIRECTORIES:
        paths += sorted(p for p in (RUNNER_ROOT / directory).iterdir() if p.is_file())
    for path in paths:
        digest.update(f"{path.relative_to(MAINTENANCE_ROOT)}\0{background_job.sha256_file(path)}\0".encode())
    return digest.hexdigest()


def source_identity() -> dict[str, Any]:
    """The committed product of HEAD: upstream base plus every case."""
    state = contrib.checkout_source_check(PROJECT_ROOT)
    match = re.search(r'^__version__\s*=\s*"([0-9]+\.[0-9]+)"$', git("show", f"{state.head}:xpra/__init__.py"), re.M)
    if match is None:
        raise JobError("cannot find the version of Xpra")
    revision = int(git("rev-list", "--count", "--first-parent", state.source_commit)) + REVISION_OFFSET
    tree = hashlib.sha256()
    for line in git("ls-tree", "-r", "--full-tree", state.head).splitlines():
        if not product_path(line.split("\t", 1)[1]):
            continue
        tree.update(line.encode() + b"\n")
    return {
        "commit": state.head,
        "base_commit": state.source_commit,
        "product_tree_sha256": tree.hexdigest(),
        "revision": revision,
        "version": package_version.package_version(match.group(1), revision),
        # not the time of HEAD: a control commit must not change the result
        "epoch": int(git("show", "-s", "--format=%ct", state.source_commit)),
    }


def product_path(path: str) -> bool:
    return not any(path == control or path.startswith(control + "/") for control in CONTROL_PATHS)


def source_info(source: dict[str, Any]) -> str:
    """`xpra/src_info.py`, which `setup.py` cannot create without a git checkout."""
    return (f"BRANCH = 'HEAD'\nCOMMIT = 'g{source['commit'][:9]}'\nLOCAL_MODIFICATIONS = 1\n"
            f"REVISION = {source['revision']}\n")


def write_source(source: dict[str, Any], destination: Path) -> None:
    exclude = [f":(exclude){path}" for path in CONTROL_PATHS]
    base = dict(source, commit=source["base_commit"])
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".source.") as scratch:
        info = Path(scratch) / "src_info.py"
        info.write_text(source_info(base), encoding="utf-8")
        # the files keep one fixed time, so the same product always gives the same bytes:
        os.utime(info, (source["epoch"], source["epoch"]))
        command(["git", "-c", "tar.umask=022", "archive", "--format=tar", f"--mtime=@{source['epoch']}",
                 f"--output={destination}", "--prefix=xpra/", f"--add-file={info}", "--prefix=",
                 # the archive of a commit would contain its SHA:
                 source["commit"] + "^{tree}", "--", ".", *exclude], cwd=PROJECT_ROOT)


def executable_name(version: str, distro: str, architecture: str) -> str:
    return f"xpra-{version}-{distro}-{architecture}"


def build_arguments(distro: str, architecture: str, build_id: str) -> dict[str, str]:
    config = load_config()
    selected, hardware = config["distro"][distro], config["architecture"][architecture]
    values = {
        "BASE_IMAGE": selected["image"],
        "APT_SNAPSHOT": selected["apt_snapshot"],
        "BUILD_PACKAGES": " ".join([*config["build"]["packages"], *config["build"]["only"].get(architecture, ())]),
        "ARCHITECTURE_CFLAGS": hardware["cflags"],
        "ARCHITECTURE_BUILD_OPTIONS": hardware.get("build_options", ""),
        "PAGE_SIZE": str(hardware["page_size"]),
        "BUILD_ID": build_id,
    }
    for name, pin in (("PYTHON", config["python"][architecture]), ("WLROOTS", config["wlroots"]),
                      ("GST_PYTHON", selected["gst_python"]), ("HTML5", config["html5"]),
                      ("SCIE_JUMP", config["scie_jump"][architecture])):
        values[f"{name}_URL"] = pin["url"]
        values[f"{name}_SHA256"] = pin["sha256"]
    return values


def runtime_entries(architecture: str = "") -> list[dict[str, Any]]:
    """What the build for one architecture can use from the system, or what those for all of them can use."""
    return [entry for entry in load_config()["runtime"]
            if "architectures" not in entry or architecture in entry["architectures"]]


def runtime_packages(distro: str, role: str, architecture: str = "", *, optional: bool = True, clean: bool = False) -> list[str]:
    """The documented APT packages of one role; `clean` leaves out those which bring the Python of the system."""
    selected = {
        package for entry in runtime_entries(architecture)
        if role in entry["roles"] and (optional or entry.get("required", False))
        and not (clean and entry.get("brings_python", False))
        for package in (*entry["packages"], *entry.get("only", {}).get(distro, ()))
    }
    return sorted(selected)


DOCUMENT = MAINTENANCE_ROOT / "docs" / "standalone.md"
DOCUMENT_BEGIN = "<!-- generated by `make standalone-document` from infra/standalone/distros.toml -->\n"
DOCUMENT_END = "<!-- end of the generated part -->\n"


def package_document() -> str:
    """The commands for a user, and what each optional package is for."""
    config = load_config()
    titles = {name: f"{distro['id'].capitalize()} {distro['version']}" for name, distro in config["distro"].items()}
    lines = []
    for role, title in (("server", "Server"), ("client", "Client")):
        lines += [f"### {title}", ""]
        for distro, name in sorted(titles.items(), reverse=True):
            required = runtime_packages(distro, role, optional=False)
            everything = runtime_packages(distro, role)
            for label, packages in (("everything", everything), ("only what is required", required)):
                text = "sudo apt-get install --no-install-recommends " + " ".join(packages)
                lines += [f"{name}, {label}:", "", "```bash",
                          textwrap.fill(text, 96, subsequent_indent="  ", break_long_words=False, break_on_hyphens=False)
                          .replace("\n", " \\\n"), "```", ""]
        for entry in config["runtime"]:
            if role in entry["roles"] and "architectures" in entry:
                lines += [f"{entry['purpose']}, in addition on {' and '.join(entry['architectures'])}:", "", "```bash",
                          "sudo apt-get install --no-install-recommends " + " ".join(entry["packages"]), "```", ""]
        lines += ["| Optional packages | Without them |", "|---|---|"]
        for entry in config["runtime"]:
            if role in entry["roles"] and not entry.get("required"):
                names = [f"`{package}`" for package in entry["packages"]]
                names += [f"`{package}` ({titles[distro]})" for distro, packages in sorted(entry.get("only", {}).items(), reverse=True)
                          for package in packages]
                only = f" (only {' and '.join(entry['architectures'])})" if "architectures" in entry else ""
                lines.append(f"| {entry['purpose']}{only}: {', '.join(names)} | {entry['without']} |")
        lines.append("")
    return "\n".join(lines)


def document(_args: argparse.Namespace) -> int:
    head, rest = DOCUMENT.read_text(encoding="utf-8").split(DOCUMENT_BEGIN)
    tail = rest.split(DOCUMENT_END)[1]
    DOCUMENT.write_text(f"{head}{DOCUMENT_BEGIN}\n{package_document()}\n{DOCUMENT_END}{tail}", encoding="utf-8")
    return 0


def build_image(stage: str, context: Path, arguments: dict[str, str], tag: str, *, scratch: bool = False) -> str:
    """Build one stage of the Containerfile; podman reuses the unchanged earlier ones, unless it starts from scratch.

    The ID comes from the build itself: another build can take over the tag at any time.
    """
    with tempfile.TemporaryDirectory(prefix="image.", dir=context.parent) as scratch_directory:
        iidfile = Path(scratch_directory) / "id"
        argv = [*workspace.create("build", workspace.labels(OWNER)), "--iidfile", str(iidfile),
                *(("--target", stage) if stage else ()), *(("--no-cache",) if scratch else ()), "--tag", tag,
                "--file", "Containerfile", *downloads.build_options()]
        for name, value in arguments.items():
            argv += ["--build-arg", f"{name}={downloads.base_image(value) if name == 'BASE_IMAGE' else value}"]
        entries = [container_payload.PayloadEntry(path, PurePosixPath(path.name)) for path in sorted(context.iterdir())]
        container_payload.stream_to_process([*argv, "-"], entries)
        return iidfile.read_text(encoding="ascii").strip().removeprefix("sha256:")


def write_context(context: Path, source: dict[str, Any], build: dict[str, Any]) -> None:
    context.mkdir(mode=0o700)
    shutil.copy(RETRY, context)
    for name in CONTEXT_FILES:
        shutil.copy(RUNNER_ROOT / name, context / name)
    for name in CONTEXT_DIRECTORIES:
        shutil.copytree(RUNNER_ROOT / name, context / name, ignore=shutil.ignore_patterns("__pycache__"))
    write_source(source, context / "source.tar")
    (context / "src_info.py").write_text(source_info(source), encoding="utf-8")
    (context / "build.json").write_text(json.dumps(build, sort_keys=True), encoding="utf-8")


def worker(args: argparse.Namespace) -> int:
    """Runs inside of the background job of one build."""
    directory = RUN_ROOT / args.name
    record = background_job.load_json(directory / "owner.json")
    build, source = record["build"], record["source"]
    context = directory / "context"
    write_context(context, source, build)
    arguments = build_arguments(build["distro"], build["architecture"], build["id"])
    image = build_image("result", context, arguments, workspace.image_name(IMAGE, build["distro"]), scratch=record["scratch"])
    # the image with the interpreter which the build uses, for the unit tests of the cases:
    installed = build_image("installed", context, arguments, workspace.image_name(IMAGE, f"{build['distro']}-installed"))
    background_job.publish_json(directory / "images.json", {"installed": installed, "result": image})
    shutil.rmtree(context)
    container_payload.extract_from_process(
        [*workspace.create("run", workspace.labels(OWNER, args.name)), "--rm", "--network=none",
         "--name", workspace.object_name(OWNER, "result"), image, "tar", "-c", "-C", "/build/out", "manifest.json", build["executable"]],
        directory / "out")
    validate_build(directory / "out", record)
    print(f"built {build['executable']}", flush=True)
    return 0


def embedded_files(path: Path) -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    """Hash what the executable unpacks: scie-jump puts its own program first, then a zip, and its JSON manifest last."""
    with path.open("rb") as stream:
        stream.seek(-min(65536, path.stat().st_size), os.SEEK_END)
        tail = stream.read()
        lift = json.loads(tail[tail.rfind(b'{"scie":'):])["scie"]
        stream.seek(lift["jump"]["size"])
        tree, container = lift["lift"]["files"]
        packed = stream.read(container["size"])
    with zipfile.ZipFile(io.BytesIO(packed)) as archive:
        payload = archive.read(tree["name"])
    if hashlib.sha256(packed).hexdigest() != container["hash"] or hashlib.sha256(payload).hexdigest() != tree["hash"]:
        raise JobError("the executable has a damaged payload")
    files, links = {}, {}
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
        for member in archive:
            name = PurePosixPath(member.name)
            if name.is_absolute() or ".." in name.parts:
                raise JobError(f"unsafe member of the payload: {member.name}")
            if member.issym():
                links[str(name)] = member.linkname
            elif member.isreg():
                source = archive.extractfile(member)
                assert source is not None
                files[str(name)] = {"sha256": hashlib.file_digest(source, "sha256").hexdigest(),
                                    "mode": f"{member.mode:04o}"}
            elif not member.isdir():
                raise JobError(f"unsupported member of the payload: {member.name}")
    return files, links


def validate_build(directory: Path, record: dict[str, Any]) -> dict[str, Any]:
    """The executable holds exactly what its manifest lists, and belongs to this job."""
    executable = record["build"]["executable"]
    if {path.name for path in directory.iterdir()} != {"manifest.json", executable}:
        raise JobError("the build returned an unexpected set of files")
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if any(manifest.get(key) != value for key, value in record["build"].items()):
        raise JobError("the manifest does not belong to this build")
    files, links = embedded_files(directory / executable)
    # bytecode is made after the manifest, from the files which it lists:
    files = {name: value for name, value in files.items() if "__pycache__" not in PurePosixPath(name).parts}
    if files != manifest["files"] or links != manifest["links"]:
        changed = sorted(n for n in files.keys() | manifest["files"].keys() if files.get(n) != manifest["files"].get(n))
        raise JobError(f"the executable differs from its manifest: {changed[:5]}")
    return manifest


def validate_name(value: str) -> str:
    if not NAME_RE.fullmatch(value):
        raise JobError(f"invalid RUN: {value!r}")
    return value


@contextmanager
def lifecycle_lock() -> Iterator[None]:
    for path in (STATE_ROOT.parent.parent, STATE_ROOT.parent, STATE_ROOT, RUN_ROOT, RESULT_ROOT):
        path.mkdir(mode=0o700, exist_ok=True)
        background_job.ensure_private_directory(path)
    descriptor = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def load_run(name: str) -> dict[str, Any]:
    record = background_job.load_json(RUN_ROOT / validate_name(name) / "owner.json")
    if record.get("owner") != OWNER or record.get("schema") != SCHEMA or record.get("name") != name:
        raise JobError(f"not a standalone job: {name}")
    return record


def launch(name: str, record: dict[str, Any], argv: list[str]) -> None:
    directory = RUN_ROOT / validate_name(name)
    with lifecycle_lock():
        if directory.exists() or (RESULT_ROOT / name).exists():
            raise JobError(f"RUN {name} is already used")
        directory.mkdir(mode=0o700)
        try:
            background_job.launch(
                owner_path=directory / "owner.json", runtime_log=directory / "job.log",
                completion_file=directory / "completion.json",
                record={"schema": SCHEMA, "owner": OWNER, "name": name, **record},
                argv=argv, cwd=PROJECT_ROOT)
        except background_job.LaunchStateRetained:
            raise
        except BaseException:
            shutil.rmtree(directory)
            raise
    print(f"started {name}")


def build_record(distro: str, *, scratch: bool = False) -> dict[str, Any]:
    architecture = host_architecture()
    distro_config(distro)
    source = source_identity()
    build = {
        "schema": SCHEMA,
        "distro": distro,
        "architecture": architecture,
        "version": source["version"],
        "commit": source["commit"],
        "base_commit": source["base_commit"],
        "product_tree_sha256": source["product_tree_sha256"],
        "inputs_sha256": inputs_sha256(),
        "executable": executable_name(source["version"], distro, architecture),
    }
    # equal inputs have an equal identity, so that they give equal bytes:
    build["id"] = hashlib.sha256(json.dumps(build, sort_keys=True).encode()).hexdigest()
    return {"kind": "build", "build": build, "source": source, "scratch": scratch}


def launch_build(name: str, record: dict[str, Any]) -> None:
    launch(name, record, [sys.executable, str(RUNNER_ROOT / "job.py"), "worker", name])


def start(args: argparse.Namespace) -> int:
    launch_build(args.name, build_record(args.distro, scratch=args.scratch))
    return 0


def local(args: argparse.Namespace) -> int:
    """Build HEAD for this computer; an interrupted call is continued by the next one."""
    record = build_record(args.distro or host_distro())
    build = record["build"]
    if (LOCAL_ROOT / "build.json").exists() and (LOCAL_ROOT / "xpra").exists():
        present = background_job.load_json(LOCAL_ROOT / "build.json")
        if present["build"] == build and present["sha256"] == background_job.sha256_file(LOCAL_ROOT / "xpra"):
            print(f"{LOCAL_ROOT / 'xpra'} is up to date")
            return 0
    name = f"local-{build['id'][:16]}"
    job = argparse.Namespace(name=name, follow=False)
    if not (RESULT_ROOT / name).exists():
        if not (RUN_ROOT / name).exists():
            launch_build(name, record)
        if wait(job):
            print(f"error: the build failed, see {RESULT_ROOT / name / 'job.log'}; remove that directory to try again",
                  file=sys.stderr)
            return 1
    payload, result = load_build(name)
    with lifecycle_lock():
        LOCAL_ROOT.mkdir(mode=0o700, exist_ok=True)
        # the old build has no description while it is being replaced:
        (LOCAL_ROOT / "build.json").unlink(missing_ok=True)
        staging = LOCAL_ROOT / ".xpra.partial"
        shutil.copy(result / build["executable"], staging)
        staging.chmod(0o700)
        staging.rename(LOCAL_ROOT / "xpra")  # a running program keeps the file which it started from
        background_job.publish_json(LOCAL_ROOT / "build.json", {"build": payload["build"], "sha256": payload["sha256"]})
    remove(job)
    shutil.rmtree(result)
    print(f"{LOCAL_ROOT / 'xpra'} is {build['version']} for {build['distro']}, from {build['commit'][:12]}")
    return 0


def status(args: argparse.Namespace) -> int:
    result = RESULT_ROOT / validate_name(args.name) / "status.json"
    if result.exists():
        collected = background_job.load_json(result)
        payload = {"name": args.name, "phase": "collected" if (RUN_ROOT / args.name).exists() else "removed",
                   "ok": collected["ok"]}
    else:
        payload = {"name": args.name, "phase": background_job.process_state(load_run(args.name), require_current=False)}
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


def logs(args: argparse.Namespace) -> int:
    for path in (RESULT_ROOT / validate_name(args.name) / "job.log", RUN_ROOT / args.name / "job.log"):
        if path.exists():
            background_job.ensure_private_regular(path)
            sys.stdout.buffer.write(path.read_bytes())
            return 0
    raise JobError(f"no log for {args.name}")


def collect(args: argparse.Namespace) -> int:
    with lifecycle_lock():
        record = load_run(args.name)
        directory, result = RUN_ROOT / args.name, RESULT_ROOT / args.name
        if result.exists():
            raise JobError(f"{args.name} is already collected")
        state = background_job.process_state(record)
        if state["state"] != "completed":
            raise JobError(f"{args.name} is {state['state']}; wait for it or abort it")
        ok, error, manifest = state["exit_code"] == 0, "", {}
        if ok and record["kind"] == "build":
            try:
                manifest = validate_build(directory / "out", record)
            except (*EXPECTED_ERRORS, JobError) as problem:
                ok, error = False, str(problem)
        staging = RESULT_ROOT / f".{args.name}.partial"
        if staging.exists():
            shutil.rmtree(staging)  # left by an interrupted collect
        staging.mkdir(mode=0o700)
        shutil.copy(directory / "job.log", staging / "job.log")
        if (directory / "out").exists() and (ok or record["kind"] != "build"):
            shutil.copytree(directory / "out", staging, dirs_exist_ok=True)
        payload = {key: record[key] for key in ("schema", "owner", "name", "kind")}
        payload.update({key: record[key] for key in ("build", "source", "scratch", "check") if key in record})
        payload.update({"ok": ok, "error": error, "exit_code": state["exit_code"],
                        "started_at": state["started_at"], "finished_at": state["finished_at"]})
        if manifest:
            payload["images"] = background_job.load_json(directory / "images.json")
            executable = staging / record["build"]["executable"]
            executable.chmod(0o700)
            payload["sha256"] = background_job.sha256_file(executable)
            payload["manifest_sha256"] = background_job.sha256_file(staging / "manifest.json")
        background_job.publish_json(staging / "status.json", payload)
        staging.rename(result)
    print(f"collected {args.name}: ok={int(ok)}" + (f" ({error})" if error else ""))
    return 0 if ok else 1


def follow(record: dict[str, Any]) -> None:
    """Print the log of a job while it runs."""
    with (RUN_ROOT / record["name"] / "job.log").open("rb") as log:
        running = True
        while running:
            running = background_job.process_state(record)["state"] not in ("completed", "lost")
            shutil.copyfileobj(log, sys.stdout.buffer)
            sys.stdout.buffer.flush()
            if running:
                time.sleep(1)


def wait(args: argparse.Namespace) -> int:
    record = load_run(args.name)
    if args.follow:
        follow(record)
    background_job.wait_process(record)
    return collect(args)


def remove_containers(name: str) -> None:
    filters = workspace.filters(OWNER, name)
    if ids := command(["podman", "ps", "--all", "--quiet", *filters]).stdout.split():
        for object_id in ids:
            workspace.remove_container(object_id, command)
    if networks := command(["podman", "network", "ls", "--quiet", *filters]).stdout.split():
        command(["podman", "network", "rm", *networks])


def remove(args: argparse.Namespace) -> int:
    with lifecycle_lock():
        if not (RESULT_ROOT / validate_name(args.name) / "status.json").exists():
            raise JobError(f"{args.name} is not collected; collect it or abort it")
        remove_containers(args.name)
        if (RUN_ROOT / args.name).exists():
            load_run(args.name)
            shutil.rmtree(RUN_ROOT / args.name)
    print(f"removed the runtime of {args.name}; its result stays in {RESULT_ROOT / args.name}")
    return 0


def abort(args: argparse.Namespace) -> int:
    with lifecycle_lock():
        if (RESULT_ROOT / validate_name(args.name)).exists():
            raise JobError(f"{args.name} is collected; remove it instead")
        record = load_run(args.name)
        if background_job.process_state(record, require_current=False)["state"] == "running":
            background_job.terminate(record, require_current=False)
        remove_containers(args.name)
        shutil.rmtree(RUN_ROOT / args.name)
    print(f"aborted {args.name}")
    return 0


def load_build(name: str) -> tuple[dict[str, Any], Path]:
    """A successful collected build whose files did not change since."""
    directory = RESULT_ROOT / validate_name(name)
    payload = background_job.load_json(directory / "status.json")
    if payload.get("kind") != "build" or not payload.get("ok"):
        raise JobError(f"{name} is not a successful build")
    for path, key in ((directory / payload["build"]["executable"], "sha256"),
                      (directory / "manifest.json", "manifest_sha256")):
        if background_job.sha256_file(path) != payload[key]:
            raise JobError(f"{path} changed after it was collected")
    return payload, directory


def live_input(args: argparse.Namespace) -> int:
    """Hand one accepted executable to the live suite, if it is the product which the suite is about to test."""
    payload, directory = load_build(args.name)
    build, current = payload["build"], source_identity()
    require_architecture(build)
    if build["base_commit"] != args.source or build["product_tree_sha256"] != current["product_tree_sha256"]:
        raise JobError(f"{args.name} was not built from the current product; build HEAD again")
    args.destination.mkdir(mode=0o700)
    for name in (build["executable"], "manifest.json"):
        shutil.copy(directory / name, args.destination / name)
    (args.destination / "apt-packages.txt").write_text("\n".join(runtime_packages(build["distro"], args.role, build["architecture"])) + "\n", encoding="utf-8")
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    print(json.dumps({
        "schema": 2, "run": args.name, "source_commit": args.source, "selection_sha256": args.selection_sha256,
        **{key: build[key] for key in ("distro", "architecture", "version", "commit", "base_commit", "product_tree_sha256", "executable")},
        "archive_sha256": payload["sha256"], "manifest_sha256": payload["manifest_sha256"], "files": len(manifest["files"]),
        # every compiled module, so that a loaded one can be compared:
        "modules": {name: entry["sha256"] for name, entry in manifest["files"].items() if "/xpra/" in name
                    and name.startswith("python/") and name.endswith((".so", ".py"))},
    }, sort_keys=True))
    return 0


def unit_modules(architecture: str) -> list[str]:
    """The unit tests which production cases name, those of QUIC, and of what only this build brings along.

    Without the tests of what the build for this architecture does not have.
    """
    modules = set(EXTRA_UNIT_MODULES)
    for path in sorted((MAINTENANCE_ROOT / "cases").glob("*/case.toml")):
        manifest = tomllib.loads(path.read_text(encoding="utf-8"))
        if manifest["kind"] == "production":
            modules.update(name for name in manifest["tests"]["list"] if name.startswith("unit."))
    for path in git("ls-files", "tests/unittests/unit/net/quic/*_test.py").splitlines():
        modules.add(path.removeprefix("tests/unittests/").removesuffix(".py").replace("/", "."))
    without = set(load_config()["architecture"][architecture].get("without_tests", ()))
    if unknown := without - modules:
        raise JobError(f"distros.toml leaves out tests which are not selected: {sorted(unknown)}")
    return sorted(modules - without)


def case_source(slug: str, mode: str) -> tuple[dict[str, str], list[str]]:
    """The upstream source with one case and its dependencies, or only with their tests; and the unit tests of the case.

    The container of the upstream tests has an aioquic which Xpra refuses, and skips the tests of QUIC.
    """
    if mode not in ("tests-only", "patched"):
        raise JobError("PATCH_MODE must be tests-only or patched")
    selection = contrib.selection_module()
    source = selection.open_source(MAINTENANCE_ROOT)
    chosen = selection.load_selection(source, f"cases/{slug}")
    base = tree = source.develop.base
    for case in chosen.cases:
        tree = selection.case_tree_alone(PROJECT_ROOT, tree, case.commit, case.slug)
    changed = git("diff", "--name-only", base, tree).splitlines()
    if compiled := [path for path in changed if path.startswith("xpra/") and not path.endswith(".py")]:
        raise JobError(f"a build has the compiled modules of its own source, {slug} changes {compiled}")
    return ({"case": slug, "mode": mode, "product": tree if mode == "patched" else base, "tests": tree},
            [name for name in chosen.tests if name.startswith("unit.")])


def check_images(build: dict[str, Any], installed: str, context: Path, scenarios: list[str]) -> dict[str, str]:
    """Clean systems with the documented packages, for both roles, and the one for the unit tests."""
    config, distro, architecture = load_config(), build["distro"], build["architecture"]
    selected = config["distro"][distro]
    clean = context / "clean"
    shutil.copytree(CHECKS, clean, ignore=shutil.ignore_patterns("__pycache__", "*.py"))
    shutil.copy(RETRY, clean)
    unit_context = context / "unit"
    unit_context.mkdir()
    (unit_context / "Containerfile").write_text(
        f"FROM {installed}\nRUN sh /build/retry.sh apt-get install -qy --no-install-recommends --snapshot {selected['apt_snapshot']} "
        f"{' '.join(config['check']['unit_tools'])} && useradd --create-home --uid 1001 --shell /bin/bash lab "
        "&& install -d -o lab -g lab -m 0700 /run/user/1001 && chown -R lab /src/xpra/tests /src/xpra/build\n"
        "RUN cd /build && sh retry.sh python3 uv_sync.py --quiet --inexact --only-group check\n"
        "ENV XDG_RUNTIME_DIR=/run/user/1001 NO_AT_BRIDGE=1\nUSER lab\nCMD [\"sleep\", \"infinity\"]\n", encoding="utf-8")

    def role_image(role: str, stage: str, packages: list[str], tag: str, brings_python: str = "no") -> dict[str, str]:
        return {tag: build_image(stage, clean, {
            "BASE_IMAGE": selected["image"], "APT_SNAPSHOT": selected["apt_snapshot"], "PACKAGES": " ".join(packages),
            "TOOLS": " ".join(config["check"]["tools"]), "BRINGS_PYTHON": brings_python,
        }, workspace.image_name(f"{IMAGE}-check", f"{distro}-{tag}"))}

    def role_images(role: str) -> dict[str, str]:
        packages = runtime_packages(distro, role, architecture, clean=True)
        return role_image(role, "clean", packages, role) | role_image(role, "tools", packages, f"{role}-tools")

    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [pool.submit(role_images, role) for role in ("server", "client")] if set(scenarios) != {"unit"} else []
        if "packages" in scenarios:
            for role in ("server", "client"):
                jobs.append(pool.submit(role_image, role, "clean", runtime_packages(distro, role, architecture, optional=False),
                                        f"{role}-required"))
                jobs.append(pool.submit(role_image, role, "clean", runtime_packages(distro, role, architecture), f"{role}-all", "yes"))
        if "html5" in scenarios:
            debian = config["distro"]["debian-13"]
            jobs.append(pool.submit(lambda: {"browser": build_image("clean", clean, {
                "BASE_IMAGE": debian["image"], "APT_SNAPSHOT": debian["apt_snapshot"],
                "PACKAGES": " ".join(config["check"]["browser_tools"])}, workspace.image_name(f"{IMAGE}-check", "browser"))}))
        if "unit" in scenarios:
            jobs.append(pool.submit(lambda: {"unit": build_image("", unit_context, {}, workspace.image_name(f"{IMAGE}-check", f"{distro}-unit"))}))
        return {name: image for job in jobs for name, image in job.result().items()}


def check_worker(args: argparse.Namespace) -> int:
    """Runs inside of the background job of one check."""
    sys.path.insert(0, str(CHECKS))
    import lab as labs
    import scenarios

    directory = RUN_ROOT / args.name
    record = background_job.load_json(directory / "owner.json")
    payload, build_directory = load_build(record["check"]["build"])
    output = directory / "out"
    output.mkdir(mode=0o700)
    images = check_images(payload["build"], payload["images"]["installed"], directory / "context",
                          record["check"]["scenarios"])
    shutil.rmtree(directory / "context")
    modules = tuple(record["check"]["unit_modules"])
    architecture = payload["build"]["architecture"]
    without = tuple(load_config()["architecture"][architecture].get("without_modules", ()))

    def run(name: str) -> tuple[str, dict[str, Any]]:
        if name.startswith("hardware") and not Path("/dev/dri/renderD128").exists():
            return name, {"state": "skipped", "reason": "this host has no render node", "checks": []}
        lab = labs.Lab(args.name, name, payload["build"], build_directory / payload["build"]["executable"], output / name, images,
                       modules, runtime_entries(architecture), without, record["check"]["source"], record["check"]["throttle"])
        begun = time.monotonic()
        try:
            scenarios.SCENARIOS[name](lab)
        except (labs.CheckError, subprocess.TimeoutExpired, *EXPECTED_ERRORS) as error:
            lab.report("the scenario completes", False, error)
        finally:
            lab.save_logs()
            lab.close()
        passed = bool(lab.results) and all(result["ok"] for result in lab.results)
        return name, {"state": "passed" if passed else "failed", "checks": lab.results,
                      "seconds": round(time.monotonic() - begun, 1)}

    selected = record["check"]["scenarios"]
    results: dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        results.update(pool.map(run, [name for name in selected if name not in scenarios.ALONE]))
    results.update(map(run, [name for name in selected if name in scenarios.ALONE]))
    background_job.publish_json(output / "report.json", {
        "build": payload["build"], "sha256": payload["sha256"], "scenarios": results})
    for name in selected:
        result = results[name]
        print(f"{result['state']:8} {name} ({sum(c['ok'] for c in result['checks'])}/{len(result['checks'])})", flush=True)
    return 0 if all(result["state"] == "passed" for result in results.values()) else 1


def processors(text: str) -> float:
    value = float(text)
    if not 0.1 <= value <= 4:
        raise argparse.ArgumentTypeError("THROTTLE must be between 0.1 and 4")
    return value


def check(args: argparse.Namespace) -> int:
    sys.path.insert(0, str(CHECKS))
    import scenarios

    payload, _directory = load_build(args.build)
    require_architecture(payload["build"])
    source, modules, only = {}, unit_modules(payload["build"]["architecture"]), args.only
    if args.case:
        source, modules = case_source(args.case, args.mode)
        only = "unit"
    names = only.split(",") if only else list(scenarios.SCENARIOS)
    if unknown := set(names) - set(scenarios.SCENARIOS):
        raise JobError(f"unknown scenarios {sorted(unknown)}; there are {', '.join(scenarios.SCENARIOS)}")
    launch(args.name, {
        "kind": "check",
        "check": {"build": args.build, "distro": payload["build"]["distro"], "scenarios": names,
                  "complete": set(names) == set(scenarios.SCENARIOS), "unit_modules": modules, "source": source,
                  "throttle": args.throttle},
    }, [sys.executable, str(RUNNER_ROOT / "job.py"), "check-worker", args.name])
    return 0


def compare(args: argparse.Namespace) -> int:
    """Two builds of the same inputs must have the same bytes."""
    first, second = load_build(args.name)[0], load_build(args.other)[0]
    if first["build"] != second["build"]:
        raise JobError("the builds have different inputs")
    if not max(first, second, key=lambda payload: payload["started_at"])["scratch"]:
        raise JobError("the build which began last was not made from scratch: both may be the same layers")
    if first["sha256"] != second["sha256"]:
        a, b = (json.loads((RESULT_ROOT / n / "manifest.json").read_text())["files"] for n in (args.name, args.other))
        changed = sorted(path for path in a.keys() | b.keys() if a.get(path) != b.get(path))
        raise JobError(f"the build is not reproducible: {changed or 'only the packing differs'}")
    print(f"identical: {first['sha256']}")
    return 0


def lock_versions(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    return {p["name"]: p["version"] for p in tomllib.loads(path.read_text(encoding="utf-8"))["package"]}


def lock(args: argparse.Namespace) -> int:
    """Write uv.lock again: after a change of pyproject.toml, or with the newest versions."""
    target = RUNNER_ROOT / "uv.lock"
    before = lock_versions(target)
    with lifecycle_lock(), tempfile.TemporaryDirectory(dir=STATE_ROOT, prefix=".lock.") as scratch:
        context, returned = Path(scratch) / "context", Path(scratch) / "uv.lock"
        context.mkdir()
        shutil.copy(RETRY, context)
        for name in ("Containerfile", "fetch.sh", "uv-requirements.txt"):
            shutil.copy(RUNNER_ROOT / name, context / name)
        distro = sorted(load_config()["distro"])[0]
        image = build_image("toolchain", context, build_arguments(distro, host_architecture(), "lock"), workspace.image_name(IMAGE, "toolchain"))
        inputs = [container_payload.PayloadEntry(RUNNER_ROOT / name, PurePosixPath(name))
                  for name in ("pyproject.toml", "uv.lock") if (RUNNER_ROOT / name).exists()]
        script = "mkdir /lock && cd /lock && tar -x && uv lock -q " + ("--upgrade " if args.upgrade else "") \
            + "&& cat uv.lock"
        container_payload.exchange_to_file([*workspace.create("run", workspace.labels(OWNER, "lock")), "--rm", "--interactive",
                                    image, "sh", "-euc", script], inputs, returned)
        after = lock_versions(returned)
        target.write_bytes(returned.read_bytes())
        target.chmod(0o644)
    changed = {name: (before.get(name, "-"), after.get(name, "-")) for name in sorted(before.keys() | after.keys())
               if before.get(name) != after.get(name)}
    for name, (old, new) in changed.items():
        print(f"{name}: {old} -> {new}")
    print(f"{len(after)} packages, {len(changed)} changed")
    return 0


def parser() -> argparse.ArgumentParser:
    value = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = value.add_subparsers(dest="command", required=True)
    begin = commands.add_parser("start")
    begin.add_argument("name")
    begin.add_argument("--distro", required=True)
    begin.add_argument("--scratch", action="store_true", help="reuse no layer, to prove that the build is reproducible")
    begin.set_defaults(handler=start)
    here = commands.add_parser("local")
    here.add_argument("--distro", default="", help="default: the distribution of this computer")
    here.set_defaults(handler=local)
    for name, handler in (("worker", worker), ("check-worker", check_worker), ("status", status), ("logs", logs), ("wait", wait),
                          ("collect", collect), ("remove", remove), ("abort", abort)):
        sub = commands.add_parser(name)
        if name == "wait":
            sub.add_argument("--follow", action="store_true", help="print the log while the job runs")
        sub.add_argument("name")
        sub.set_defaults(handler=handler)
    begin_check = commands.add_parser("check")
    begin_check.add_argument("name")
    begin_check.add_argument("--build", required=True)
    begin_check.add_argument("--only", default="", help="comma separated scenarios, for development")
    begin_check.add_argument("--throttle", type=processors, default=0, help="processors for each container, such as 0.5")
    begin_check.add_argument("--case", default="", help="only the unit tests of this case, on the upstream source")
    begin_check.add_argument("--mode", default="patched", help="tests-only leaves out what the case changes in the product")
    begin_check.set_defaults(handler=check)
    commands.add_parser("document").set_defaults(handler=document)
    live = commands.add_parser("live-input")
    live.add_argument("name")
    for name in ("--role", "--source", "--selection-sha256"):
        live.add_argument(name, required=True)
    live.add_argument("--destination", type=Path, required=True)
    live.set_defaults(handler=live_input)
    relock = commands.add_parser("lock")
    relock.add_argument("--upgrade", action="store_true")
    relock.set_defaults(handler=lock)
    same = commands.add_parser("compare")
    same.add_argument("name")
    same.add_argument("other")
    same.set_defaults(handler=compare)
    return value


def main() -> int:
    os.umask(0o077)
    args = parser().parse_args()
    try:
        return int(args.handler(args))
    except (JobError, *EXPECTED_ERRORS) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
