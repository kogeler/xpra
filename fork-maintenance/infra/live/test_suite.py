# Copyright (C) 2026 kogeler
"""Full-suite coverage cannot be satisfied by a single passing scenario."""

import tempfile
import unittest
import hashlib
import json
from argparse import Namespace
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from threading import Lock
from time import sleep
from unittest.mock import Mock, patch

import suite


class LiveSuiteTest(unittest.TestCase):
    def records(self):
        records = {}
        for run, profile in suite.members("suite-control"):
            values = dict(zip((
                "application", "lifecycle", "encoding", "h264_client_policy", "alpha_scenarios",
            ), profile, strict=True))
            values.update({
                "runtime_images": ("sha256:" + "7" * 64, "sha256:" + "8" * 64),
                "render_node": "/dev/dri/renderD128",
                "network_profile": suite.DEFAULT_NETWORK_PROFILE,
                "input_provenance": {
                    "source_commit": "a" * 40, "server_selection_sha256": "b" * 64,
                    "harness_sha256": "c" * 64, "source_archive_sha256": "d" * 64,
                    "source_workflow_sha256": "e" * 64, "server_context_sha256": "f" * 64,
                    "server_context_archive_sha256": "1" * 64,
                    "server_selection_resolution_sha256": "2" * 64,
                    "zed_archive_sha256": "3" * 64, "zed_binary_sha256": "4" * 64,
                    "packages": {
                        "server": {"distro": "ubuntu-26.04", "archive_sha256": "5" * 64},
                        "client": {"distro": "debian-13", "archive_sha256": "6" * 64},
                    },
                },
            })
            if suite.exchanged(run):
                provenance = values["input_provenance"]
                packages = provenance["packages"]
                packages["server"], packages["client"] = packages["client"], packages["server"]
                provenance.update(server_context_sha256="8" * 64, server_context_archive_sha256="9" * 64)
                values["runtime_images"] = ("sha256:" + "1" * 64, "sha256:" + "2" * 64)
            records[run] = values
        return records

    def check(self, records, *, status="success", validation=None, diagnostics=()):
        def record(run):
            if run not in records:
                raise suite.job.JobError("missing suite member")
            return records[run]
        with (
            patch.object(suite, "current_inputs", return_value=("a" * 40, "b" * 64, "c" * 64)),
            patch.object(suite, "retained_record", side_effect=record),
            patch.object(suite.job, "verify_collected"),
            patch.object(suite, "check_peer_logs") as peer_logs,
            patch.object(suite, "unexplained_diagnostics", side_effect=lambda run, _digest: [
                f"{run}/{text}" for text in diagnostics]),
            patch.object(suite, "runtime_images", side_effect=lambda run, _digest: records[run]["runtime_images"]),
            patch.object(suite.job, "load_private_json", return_value={"result": status}),
            patch.object(suite.job, "report_validation", return_value=(
                validation if validation is not None else ("passed", "5" * 64, {"evidence": True})
            )),
        ):
            result = suite.check("suite-control")
            self.assertEqual(peer_logs.call_count, 22)
            return result

    def test_every_profile_has_exactly_two_directions(self):
        members = suite.members("suite-control")
        self.assertEqual(len(members), 22)
        self.assertEqual(len({run for run, _profile in members}), 22)
        self.assertEqual([members[index][1][0] for index in (0, 2)], ["clipboard", "subsurface"])
        # the pairs stay together, the ordinary direction first:
        gates = [suite.gate(run, profile) for run, profile in members]
        for (ordinary, profile), (other, same), first, second in zip(
                members[::2], members[1::2], gates[::2], gates[1::2], strict=True):
            self.assertEqual(profile, same)
            self.assertEqual((suite.exchanged(ordinary), suite.exchanged(other)), (False, True))
            self.assertEqual(second, "live-debian-server-" + first.removeprefix("live-"))
        self.assertEqual({profile for _run, profile in members}, set(suite.LIVE_PROFILE_REQUIRED_GATES))
        self.assertEqual([run.removeprefix("suite-control-") for run, _profile in members], gates)
        report = self.check(self.records())
        self.assertEqual(report["result"], "passed")
        self.assertEqual(set(report["reports"]), {run for run, _ in members})
        self.assertRegex(report["log_audit_sha256"], r"^[0-9a-f]{64}$")

    def test_the_exchanged_members_need_the_same_two_executables(self):
        for name in (f"suite-control-{gate}" for gate in ("live-debian-server-rgb", "live-rgb")):
            with self.subTest(name=name):
                self.wrong_executables(name)
        records = self.records()
        for run, record in records.items():
            if suite.exchanged(run):  # all of them agree, but on another executable
                record["input_provenance"]["packages"]["server"].update(archive_sha256="0" * 64)
        with self.assertRaisesRegex(suite.job.JobError, "did not exchange"):
            self.check(records)

    def test_each_direction_has_one_context_and_one_pair_of_images(self):
        for gate in ("live-rgb", "live-debian-server-rgb"):
            for change in (
                lambda record: record.update(runtime_images=("sha256:" + "0" * 64, record["runtime_images"][1])),
                lambda record: record["input_provenance"].update(server_context_sha256="0" * 64),
            ):
                records = self.records()
                change(records[f"suite-control-{gate}"])
                with self.subTest(gate=gate), self.assertRaisesRegex(suite.job.JobError, "of one direction"):
                    self.check(records)

    def test_every_member_with_zed_has_the_same_one(self):
        names = [run for run, profile in suite.members("suite-control") if profile[0] == "zed"]
        self.assertEqual(len(names), 4)
        for name in names:
            records = self.records()
            records[name]["input_provenance"]["zed_binary_sha256"] = "0" * 64
            with self.subTest(name=name), self.assertRaisesRegex(suite.job.JobError, "Zed payload changed"):
                self.check(records)

    def wrong_executables(self, name):
        for change in (
            lambda packages: packages["server"].update(archive_sha256="0" * 64),
            lambda packages: packages["server"].update(distro=packages["client"]["distro"]),
            lambda packages: packages.update(server=packages["client"], client=packages["server"]),
        ):
            records = self.records()
            change(records[name]["input_provenance"]["packages"])
            with self.assertRaisesRegex(suite.job.JobError, "executables"):
                self.check(records)
        records = self.records()
        records[name]["input_provenance"]["source_archive_sha256"] = "changed"
        with self.assertRaisesRegex(suite.job.JobError, "different frozen inputs"):
            self.check(records)

    def test_every_missing_profile_fails(self):
        for run in self.records():
            records = self.records()
            del records[run]
            with self.subTest(run=run), self.assertRaises(suite.job.JobError):
                self.check(records)

    def test_failed_status_or_failed_reparsed_evidence_cannot_accept_suite(self):
        for status in ("failed", "running", None):
            with self.subTest(status=status), self.assertRaisesRegex(suite.job.JobError, "did not pass"):
                self.check(self.records(), status=status)
        for validation in (("failed", "5" * 64, {"evidence": True}),
                           ("passed", "5" * 64, {"evidence": False}),
                           ("passed", "5" * 64, {})):
            with self.subTest(validation=validation), self.assertRaisesRegex(suite.job.JobError, "no longer validates"):
                self.check(self.records(), validation=validation)

    def test_unexplained_diagnostics_of_any_member_cannot_accept_suite(self):
        with self.assertRaisesRegex(suite.job.JobError, "unexplained diagnostics") as caught:
            self.check(self.records(), diagnostics=("default/server.stderr:7: Error: lost",))
        self.assertEqual(str(caught.exception).count("default/server.stderr:7: Error: lost"), 22)

    def test_mixed_candidate_context_hardware_and_application_payload_fail(self):
        for field in (
            "source_commit", "server_selection_sha256", "harness_sha256",
            "server_context_sha256", "server_context_archive_sha256",
            "server_selection_resolution_sha256", "source_archive_sha256",
            "source_workflow_sha256", "zed_archive_sha256", "zed_binary_sha256",
        ):
            records = self.records()
            last = next(reversed(records))
            records[last]["input_provenance"][field] = "changed"
            with self.subTest(field=field), self.assertRaises(suite.job.JobError):
                self.check(records)
        for field in ("render_node", "network_profile", "application", "runtime_images"):
            records = self.records()
            records[next(reversed(records))][field] = "changed"
            with self.subTest(field=field), self.assertRaises(suite.job.JobError):
                self.check(records)

    def test_dispatch_uses_named_start_wait_remove_for_every_profile(self):
        with tempfile.TemporaryDirectory() as raw:
            commands = []
            with (
                patch.object(suite, "current_inputs", return_value=("source", "queue", "harness")),
                patch.object(suite, "check", return_value={"result": "passed"}),
                patch.object(suite, "retained_record", return_value={}),
                patch.object(suite, "validate_member") as validate,
                patch.object(suite, "unexplained_diagnostics", return_value=[]) as audit,
                patch.object(suite.job, "JOB_ROOT", Path(raw) / "jobs"),
                patch.object(suite.job, "RESULT_ROOT", Path(raw) / "results"),
                patch.object(suite.subprocess, "run", side_effect=lambda argv, **kw: commands.append(argv) or Mock(stdout="", returncode=0)),
            ):
                args = Namespace(run="fresh-suite", network_profile=suite.DEFAULT_NETWORK_PROFILE, render_node=None, zed_directory=None, reserved=(), jobs=1, from_gate=None)
                self.assertEqual(suite.run_all(args), 0)
                self.assertEqual(validate.call_count, 22)
                self.assertEqual(audit.call_count, 22)
            self.assertEqual(len(commands), 66)
            for start, wait, remove in zip(commands[::3], commands[1::3], commands[2::3], strict=True):
                self.assertIn("STACK=develop", start)
                self.assertIn("CASE=", start)
                self.assertIn("PATCH_MODE=patched", start)
                self.assertEqual(wait[-2], "wait")
                self.assertEqual(remove[-2:], ["remove", wait[-1]])

    def test_dispatch_stops_at_first_failure_without_claiming_suite_success(self):
        with (
            tempfile.TemporaryDirectory() as raw,
            patch.object(suite, "current_inputs", return_value=("source", "queue", "harness")),
            patch.object(suite, "check") as check,
            patch.object(suite.job, "JOB_ROOT", Path(raw) / "jobs"),
            patch.object(suite.job, "RESULT_ROOT", Path(raw) / "results"),
            patch.object(suite.subprocess, "run", return_value=Mock(stdout="", returncode=23)) as run,
        ):
            args = Namespace(run="failed-suite", network_profile=suite.DEFAULT_NETWORK_PROFILE, render_node=None, zed_directory=None, reserved=(), jobs=1, from_gate=None)
            self.assertEqual(suite.run_all(args), 23)
            self.assertEqual(run.call_count, 1)
            check.assert_not_called()

    def run_in_parallel(self, *, jobs, fail="", seconds=0.02):
        """Run a whole suite whose steps only take time: what every step was, how many ran together, and the result."""
        steps, busy, together = [], set(), []
        lock = Lock()

        def command(argv, **_kwargs):
            step = argv[-2] if argv[-2] in ("wait", "remove") else "start"
            run = argv[-1] if step != "start" else next(v for v in argv if v.startswith("RUN=")).removeprefix("RUN=")
            gate = run.removeprefix("parallel-")
            with lock:
                steps.append((gate, step))
                if step == "start":
                    busy.add(gate)
                    together.append(set(busy))
            sleep(seconds)
            with lock:
                if step == "remove" or (gate, step) == (fail, "wait"):
                    busy.discard(gate)
            return Mock(stdout=f"{gate} {step}\n", returncode=23 if (gate, step) == (fail, "wait") else 0)

        args = Namespace(run="parallel", network_profile=suite.DEFAULT_NETWORK_PROFILE, render_node=None, zed_directory=None,
                         reserved=(), jobs=jobs, from_gate=None)
        with (
            tempfile.TemporaryDirectory() as raw,
            patch.object(suite, "current_inputs", return_value=("source", "queue", "harness")),
            patch.object(suite, "check", return_value={"result": "passed"}) as check,
            patch.object(suite, "retained_record", return_value={}),
            patch.object(suite, "validate_member"),
            patch.object(suite, "unexplained_diagnostics", return_value=[]),
            patch.object(suite.job, "JOB_ROOT", Path(raw) / "jobs"),
            patch.object(suite.job, "RESULT_ROOT", Path(raw) / "results"),
            patch.object(suite.subprocess, "run", side_effect=command),
            redirect_stdout(StringIO()), redirect_stderr(StringIO()) as errors,
        ):
            code = suite.run_all(args)
        self.assertEqual(check.called, not code)
        return steps, together, code, errors.getvalue()

    def test_several_members_run_at_the_same_time(self):
        gates = [suite.gate(run, profile) for run, profile in suite.members("parallel")]
        for jobs in (1, 2, 4):
            with self.subTest(jobs=jobs):
                steps, together, code, _errors = self.run_in_parallel(jobs=jobs)
                self.assertEqual(code, 0)
                self.assertEqual(max(map(len, together)), jobs)
                for gate in gates:
                    self.assertEqual([step for name, step in steps if name == gate], ["start", "wait", "remove"])
                # these two build the images, which the other members have to share:
                self.assertEqual({name for name, _step in steps[:6]}, set(gates[:2]))
                started = [name for name, step in steps if step == "start"]
                if jobs == 1:
                    self.assertEqual(started, gates)
                else:
                    self.assertEqual(sorted(started), sorted(gates))

    def test_a_failure_lets_the_running_members_end(self):
        gates = [suite.gate(run, profile) for run, profile in suite.members("parallel")]
        for jobs, fail in ((1, gates[5]), (4, gates[5]), (4, gates[0])):
            with self.subTest(jobs=jobs, fail=fail):
                steps, _together, code, errors = self.run_in_parallel(jobs=jobs, fail=fail)
                self.assertEqual(code, 23)
                started = {name for name, step in steps if step == "start"}
                # the failed one is kept for the diagnosis, the others are collected and removed:
                self.assertEqual({name for name, step in steps if step == "remove"}, started - {fail})
                self.assertLess(len(started), len(gates))
                self.assertIn(f"failed: parallel-{fail}\n", errors)
                not_run = next(line for line in errors.splitlines() if ": not run: " in line).split(": ")[-1].split()
                self.assertEqual({name.removeprefix("parallel-") for name in not_run}, set(gates) - started)

    def test_a_suite_continues_from_any_gate(self):
        members = suite.members("any")
        for index, (run, profile) in enumerate(members):
            self.assertEqual(suite.continuation("any", suite.gate(run, profile)), members[index:])

    def test_continuation_runs_from_the_failed_gate_and_is_never_acceptance(self):
        members = suite.members("continued-suite")
        gate = suite.gate(*members[15])
        self.assertTrue(gate.startswith("live-debian-server-"))
        with (
            tempfile.TemporaryDirectory() as raw,
            patch.object(suite, "current_inputs", return_value=("source", "queue", "harness")),
            patch.object(suite, "check") as check,
            patch.object(suite, "retained_record", return_value={}),
            patch.object(suite, "validate_member") as validate,
            patch.object(suite, "unexplained_diagnostics", return_value=[]) as audit,
            patch.object(suite.job, "JOB_ROOT", Path(raw) / "jobs"),
            patch.object(suite.job, "RESULT_ROOT", Path(raw) / "results"),
            patch.object(suite.subprocess, "run", return_value=Mock(stdout="", returncode=0)) as run,
        ):
            args = Namespace(run="continued-suite", network_profile=suite.DEFAULT_NETWORK_PROFILE,
                             render_node=None, zed_directory=None, reserved=(), jobs=1, from_gate=gate)
            self.assertEqual(suite.run_all(args), 0)
            started = [call.args[0] for call in run.call_args_list[::3]]
            self.assertEqual([f"RUN={name}" for name, _profile in members[15:]],
                             [next(value for value in argv if value.startswith("RUN=")) for argv in started])
            self.assertEqual(validate.call_count, 7)
            check.assert_not_called()
            # it still visits every remaining profile, and then it does not succeed:
            validate.reset_mock()
            audit.return_value = ["default/client.stdout:1: Error: lost"]
            self.assertEqual(suite.run_all(args), 1)
            self.assertEqual(validate.call_count, 7)
            args.from_gate = "live-unknown"
            with self.assertRaisesRegex(suite.job.JobError, "unknown live suite gate"):
                suite.run_all(args)

    def test_every_target_of_make_has_the_other_direction(self):
        def targets(prefix, *names):
            output = suite.subprocess.run(
                ["make", "--no-print-directory", "-n", "-C", str(suite.job.MAINTENANCE_ROOT), "CASE=", "STACK=develop", "RUN=dry",
                 "STANDALONE_SERVER_RUN=ubuntu", "STANDALONE_CLIENT_RUN=debian", *(prefix + name for name in names)],
                check=True, capture_output=True, text=True).stdout.replace("\\\n", " ")
            starts = [dict(word.split("=", 1) for word in line.split() if "=" in word)
                      for line in output.splitlines() if " live-start " in line]
            return output, {tuple(start[key] for key in ("APPLICATION", "LIFECYCLE", "ENCODING", "H264_CLIENT_POLICY", "ALPHA_SCENARIOS"))
                            for start in starts}

        names = ("rgb", "h264", "xpra-detach", "xpra-transport-loss", "xpra-hardware", "xpra-opengl-hardware",
                 "wayland-keyboard", "x11-clipboard", "wayland-subsurface", "wayland-programs",
                 "wayland-programs-opengl")
        ordinary, profiles = targets("live-", *names)
        self.assertNotIn("STANDALONE_SERVER_RUN", ordinary)
        self.assertEqual(profiles, set(suite.LIVE_PROFILE_REQUIRED_GATES))
        output, exchanged = targets("live-debian-server-", *names)
        self.assertEqual(exchanged, profiles)
        self.assertEqual(output.count('STANDALONE_SERVER_RUN="debian" STANDALONE_CLIENT_RUN="ubuntu"'), len(names))

    def test_the_gates_without_a_gpu(self):
        gates = set(suite.WITHOUT_GPU_GATES)
        # everything but H.264, which is encoded and decoded on the GPU, and the client which paints there:
        self.assertEqual(gates, {
            "live-rgb", "live-xpra-detach", "live-xpra-transport-loss", "live-wayland-keyboard", "live-x11-clipboard",
            "live-wayland-subsurface", "live-wayland-programs",
            "live-debian-server-rgb", "live-debian-server-xpra-detach", "live-debian-server-xpra-transport-loss",
            "live-debian-server-wayland-keyboard", "live-debian-server-x11-clipboard",
            "live-debian-server-wayland-subsurface", "live-debian-server-wayland-programs"})
        self.assertEqual({profile[2:4] for gate, profile in (
            *((gate, profile) for profile, gate in suite.LIVE_PROFILE_REQUIRED_GATES.items()), *suite.EXCHANGED_GATES.items(),
        ) if gate not in gates}, {("h264", "adaptive-alpha"), ("rgb", "strict-opengl")})
        self.assertEqual([run for run, _profile in suite.without_gpu_members("one", "live-rgb")], ["one-live-rgb"])
        self.assertEqual([suite.exchanged(run) for run, _profile in suite.without_gpu_members("all")], [False, True] * 7)
        for gate in ("live-h264", "live-debian-server-h264", "live-wayland-programs-opengl", "live-debian-server", "other"):
            with self.subTest(gate=gate), self.assertRaisesRegex(suite.job.JobError, "does not run without a GPU"):
                suite.without_gpu_members("one", gate)

    def without_gpu(self, *, gate="", diagnostics=(), change=None):
        """Run the gates without a GPU, with records which name what was started."""
        records, commands = {}, []

        def command(argv, **_kwargs):
            commands.append(argv)
            values = dict(value.split("=", 1) for value in argv if "=" in value)
            if "RUN" in values:
                record = self.records()["suite-control-live-xpra-detach"]
                record.update({key.lower(): values[key] for key in (
                    "APPLICATION", "LIFECYCLE", "ENCODING", "H264_CLIENT_POLICY", "ALPHA_SCENARIOS", "RENDER_NODE")})
                if suite.exchanged(values["RUN"]):
                    packages = record["input_provenance"]["packages"]
                    packages["server"], packages["client"] = packages["client"], packages["server"]
                if change:
                    change(record)
                records[values["RUN"]] = record
            return Mock(stdout="", returncode=0)

        args = Namespace(run="no-gpu", gate=gate, network_profile=suite.DEFAULT_NETWORK_PROFILE, render_node=None,
                         zed_directory=None, reserved=(), jobs=1, from_gate=None)
        with (
            tempfile.TemporaryDirectory() as raw,
            patch.object(suite, "current_inputs", return_value=("a" * 40, "b" * 64, "c" * 64)),
            patch.object(suite, "retained_record", side_effect=lambda run: records[run]),
            patch.object(suite, "validate_member", return_value="5" * 64),
            patch.object(suite, "unexplained_diagnostics", return_value=list(diagnostics)),
            patch.object(suite.job, "JOB_ROOT", Path(raw) / "jobs"),
            patch.object(suite.job, "RESULT_ROOT", Path(raw) / "results"),
            patch.object(suite.subprocess, "run", side_effect=command),
            redirect_stdout(StringIO()) as output,
        ):
            return suite.run_without_gpu(args), commands, output.getvalue()

    def test_every_gate_without_a_gpu_is_started_without_one(self):
        code, commands, output = self.without_gpu()
        self.assertEqual(code, 0)
        self.assertEqual(len(commands), 3 * len(suite.WITHOUT_GPU_GATES))
        for start in commands[::3]:
            self.assertIn("RENDER_NODE=none", start)
        report = json.loads(output[output.index("{"):])
        self.assertEqual((report["result"], report["gpu"]), ("passed", False))
        self.assertEqual(set(report["reports"]), {f"no-gpu-{gate}" for gate in suite.WITHOUT_GPU_GATES})
        self.assertEqual(len(self.without_gpu(gate="live-xpra-detach")[1]), 3)

    def test_a_gate_without_a_gpu_is_checked_like_a_member_of_the_suite(self):
        self.assertEqual(self.without_gpu(gate="live-xpra-detach", diagnostics=("server.stderr:1: Error: lost", ))[0], 1)
        for change, message in (
            (lambda record: record.update(render_node="/dev/dri/renderD128"), "had a GPU"),
            (lambda record: record.update(application="other"), "wrong live suite profile"),
            (lambda record: record["input_provenance"].update(source_commit="0" * 40), "current candidate"),
            (lambda record: record["input_provenance"]["packages"]["server"].update(distro="debian-13"), "wrong executables"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(suite.job.JobError, message):
                self.without_gpu(gate="live-xpra-detach", change=change)

    def test_the_complete_suite_needs_a_gpu(self):
        with self.assertRaisesRegex(suite.job.JobError, "needs a GPU"):
            suite.run_all(Namespace(run="all", render_node=suite.NO_RENDER_NODE))
        records = self.records()
        for record in records.values():
            record["render_node"] = suite.NO_RENDER_NODE
        with self.assertRaisesRegex(suite.job.JobError, "needs a GPU"):
            self.check(records)

    def test_peer_warning_stops_before_the_next_profile(self):
        with (
            tempfile.TemporaryDirectory() as raw,
            patch.object(suite, "current_inputs", return_value=("source", "queue", "harness")),
            patch.object(suite, "check") as check,
            patch.object(suite, "retained_record", return_value={}),
            patch.object(suite, "validate_member", side_effect=suite.job.JobError("peer warning")),
            patch.object(suite.job, "JOB_ROOT", Path(raw) / "jobs"),
            patch.object(suite.job, "RESULT_ROOT", Path(raw) / "results"),
            patch.object(suite.subprocess, "run", return_value=Mock(stdout="", returncode=0)) as run,
        ):
            args = Namespace(run="warning-suite", network_profile=suite.DEFAULT_NETWORK_PROFILE,
                             render_node=None, zed_directory=None, reserved=(), jobs=1, from_gate=None)
            with self.assertRaisesRegex(suite.job.JobError, "peer warning"):
                suite.run_all(args)
            self.assertEqual(run.call_count, 3)
            self.assertEqual(run.call_args.args[0][-2], "remove")
            check.assert_not_called()


class PeerLogTest(unittest.TestCase):
    def test_detach_helper_diagnostics_are_not_hidden_by_successful_peers(self):
        self.content["client.detach.stdout"] = b""
        self.content["client.detach.stderr"] = b"ResourceWarning: subprocess 42 is still running\n"
        digest = self.publish()
        with self.assertRaisesRegex(suite.job.JobError, "runtime failure"):
            suite.check_peer_logs("peer-control", digest)

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.report = self.root / "report.json"
        self.scenario = self.root / "default-alpha"
        self.scenario.mkdir(mode=0o700)
        self.content = dict.fromkeys(suite.PEER_LOGS, b"normal peer lifecycle\n")
        self.path_patch = patch.object(suite.job, "result_path", return_value=self.report)
        self.path_patch.start()
        self.addCleanup(self.path_patch.stop)
        self.limit_patch = patch.object(suite.job, "live_runner_module", return_value=Mock(FRAME_LOG_SCAN_BYTES=4096))
        self.limit_patch.start()
        self.addCleanup(self.limit_patch.stop)

    def publish(self):
        digests = {}
        for name, content in self.content.items():
            path = self.scenario / name
            path.write_bytes(content)
            path.chmod(0o600)
            digests[name] = hashlib.sha256(content).hexdigest()
        self.payload = {"invocation": {"render_node": "/dev/dri/renderD128"},
                        "scenarios": [{"name": "default-alpha", "artifact_sha256": digests}]}
        return self.publish_report()

    def publish_report(self):
        self.report.write_text(json.dumps(self.payload), encoding="utf-8")
        self.report.chmod(0o600)
        return hashlib.sha256(self.report.read_bytes()).hexdigest()

    def test_complete_clean_logs_pass(self):
        suite.check_peer_logs("peer-control", self.publish())

    def test_caught_codec_debug_traceback_is_allowed(self):
        self.content["client.stderr"] = (
            b"DEBUG: caught codec capability probe\nTraceback (most recent call last):\n"
            b'  File "xpra/codecs/loader.py", line 123, in load_codec\n'
            b"    raise RuntimeError(\"Error processing 'codec' packet\")\n"
            b"RuntimeError: Error processing 'codec' packet\n"
        )
        suite.check_peer_logs("peer-control", self.publish())

    def test_callback_error_in_a_churn_client_is_not_hidden_by_clean_main_peers(self):
        self.scenario = self.scenario.rename(self.root / "ssh-detach-churn-01")
        names = (
            *suite.PEER_LOGS, "client.detach.stdout", "client.detach.stderr",
            "client.ssh-master.stdout", "client.ssh-master.stderr",
            "server.sshd.stdout", "server.sshd.stderr", "server.churn-fixture.stderr",
            *(f"client.churn-{cycle:02d}.{suffix}"
              for cycle in range(1, suite.DETACH_CHURN_CYCLES + 1)
              for suffix in ("stdout", "stderr", "detach.stdout", "detach.stderr", "pointer.stderr")),
        )
        self.content = dict.fromkeys(names, b"normal peer lifecycle\n")
        filename = f"client.churn-{suite.DETACH_CHURN_CYCLES:02d}.stderr"
        self.content[filename] = (
            b"Traceback (most recent call last):\n2026-11-02 12:00:00,000 unrelated log\n"
            b'  File "xpra/client/subsystem/notification.py", line 294, in _show_notification\n'
            b"AttributeError: PRIVATE-CONTENT\n"
        )
        self.publish()
        self.payload["scenarios"][0]["name"] = self.scenario.name
        with self.assertRaisesRegex(suite.job.JobError, "ui-callback-error") as caught:
            suite.check_peer_logs("peer-control", self.publish_report())
        self.assertIn(filename, str(caught.exception))
        self.assertNotIn("PRIVATE-CONTENT", str(caught.exception))

    def test_runtime_image_comparison_uses_complete_hashed_report(self):
        self.publish()
        images = ("sha256:" + "1" * 64, "sha256:" + "2" * 64)
        self.payload["images"] = {role: {"id": value} for role, value in zip(("server", "client"), images)}
        digest = self.publish_report()
        self.assertEqual(suite.runtime_images("peer-control", digest), images)
        for role in ("server", "client"):
            self.payload["images"][role]["id"] = self.payload["images"][role]["id"].removeprefix("sha256:")
        self.assertEqual(suite.runtime_images("peer-control", self.publish_report()), images)
        self.payload["images"]["client"]["id"] = "mutable-tag"
        with self.assertRaises(suite.job.JobError):
            suite.runtime_images("peer-control", self.publish_report())

    def test_unhandled_async_logging_and_native_failures_fail_on_every_peer(self):
        for filename in suite.PEER_LOGS:
            for diagnostic in (
                b"Exception in thread worker:\n", b"Exception ignored in: <function finalizer>\n",
                b"--- Logging error ---\n", b"Fatal Python error: Aborted\n",
                b"ResourceWarning: subprocess 10 is still running\n", b"corrupted double-linked list\n",
            ):
                with self.subTest(file=filename, diagnostic=diagnostic):
                    self.content = dict.fromkeys(suite.PEER_LOGS, b"normal\n")
                    self.content[filename] += diagnostic + b"PRIVATE-CONTENT\n"
                    with self.assertRaisesRegex(suite.job.JobError, "runtime failure") as caught:
                        suite.check_peer_logs("peer-control", self.publish())
                    self.assertNotIn("PRIVATE-CONTENT", str(caught.exception))

    def test_every_warning_in_every_complete_peer_tail_fails_without_leaking_text(self):
        warnings = (
            b'Traceback (most recent call last):\n  File "/usr/lib/python3/dist-packages/xpra/server/window/compress.py", line 3276, in save_screenshot\nAttributeError:',
            b'Traceback (most recent call last):\n  File "xpra/client/subsystem/notification.py", line 294, in _show_notification\nAttributeError:',
            b"Error processing 'notification-close' packet (0 error reports suppressed)",
            b"2026-11-02 10:22:05,774 Error processing 'notification-close' packet (0 error reports suppressed)",
            b"Warning: 'display-name' is not a declared signal of WaylandManager",
            b"Warning: timed out waiting for the decode thread to load the codecs",
            b"Warning: more than 30 clipboard requests per second!",
            b"Warning: remote clipboard request timed out",
            b"Warning: CLIPBOARD selection request for 'text/plain;charset=utf-8' timed out",
            b"Warning: PRIMARY selection request for 'text/plain;charset=UTF-8' timed out",
            b"Warning: SECONDARY selection request for 'UTF8_STRING' timed out",
        )
        for name in suite.PEER_LOGS:
            for warning in warnings:
                with self.subTest(name=name, warning=warning):
                    self.content = dict.fromkeys(suite.PEER_LOGS, b"normal\n")
                    self.content[name] = b"x" * 2048 + b"\n" + warning + b" PRIVATE-CLIPBOARD-TEXT\n"
                    digest = self.publish()
                    with self.assertRaisesRegex(suite.job.JobError, "live suite warning") as caught:
                        suite.check_peer_logs("peer-control", digest)
                    self.assertNotIn("PRIVATE-CLIPBOARD-TEXT", str(caught.exception))

    def test_the_logs_of_the_second_client_are_required(self):
        self.scenario = self.scenario.rename(self.root / "program-layouts")
        second = tuple(f"{suite.programs.SECOND_CLIENT}.{suffix}" for suffix in ("stdout", "stderr"))
        for missing in ((), second[:1], second[1:]):
            self.content = dict.fromkeys((*suite.PEER_LOGS, *second), b"normal\n")
            self.content[second[1]] = b"Error: lost\n"
            for name in missing:
                (self.scenario / name).unlink()
                del self.content[name]
            self.publish()
            self.payload["scenarios"][0]["name"] = self.scenario.name
            digest = self.publish_report()
            with self.subTest(missing=missing):
                if missing:
                    with self.assertRaises((suite.job.JobError, OSError)):
                        suite.unexplained_diagnostics("peer-control", digest)
                else:
                    self.assertEqual(suite.unexplained_diagnostics("peer-control", digest),
                                     ["peer-control/program-layouts/client.second.stderr:1: Error: lost"])

    def test_a_missing_gpu_is_explained_only_when_the_run_has_none_on_purpose(self):
        message = "Warning: no DRM render node found for wayland GPU renderer"
        self.content["server.stderr"] = f"{message}\nError: lost\n".encode()
        found = [f"peer-control/default-alpha/server.stderr:{line}: {text}" for line, text in ((1, message), (2, "Error: lost"))]
        self.assertEqual(suite.unexplained_diagnostics("peer-control", self.publish()), found)
        self.payload["invocation"]["render_node"] = suite.NO_RENDER_NODE
        self.assertEqual(suite.unexplained_diagnostics("peer-control", self.publish_report()), found[1:])

    def test_diagnostic_in_a_retained_log_is_named_with_its_run(self):
        self.content["server.stderr"] = b"normal\n2026-12-23 14:41:15,250 Error: lost\n"
        self.assertEqual(suite.unexplained_diagnostics("peer-control", self.publish()),
                         ["peer-control/default-alpha/server.stderr:2: Error: lost"])

    def test_missing_changed_oversized_or_symlinked_log_fails_closed(self):
        for mutation in ("missing", "changed", "oversized", "symlink"):
            with self.subTest(mutation=mutation):
                digest = self.publish()
                path = self.scenario / "client.stdout"
                if mutation == "missing":
                    path.unlink()
                elif mutation == "changed":
                    path.write_bytes(b"changed")
                elif mutation == "oversized":
                    path.write_bytes(b"x" * 4097)
                else:
                    path.unlink()
                    path.symlink_to(self.scenario / "server.stdout")
                with self.assertRaises((suite.job.JobError, OSError)):
                    suite.check_peer_logs("peer-control", digest)
                if path.is_symlink():
                    path.unlink()

    def test_changed_report_and_invalid_scenario_or_missing_digest_fail(self):
        self.publish()
        with self.assertRaisesRegex(suite.job.JobError, "report changed"):
            suite.check_peer_logs("peer-control", "0" * 64)
        for name in ("../outside", "", "default-alpha"):
            with self.subTest(name=name):
                self.payload = {"scenarios": [{"name": name, "artifact_sha256": {}}]}
                with self.assertRaises(suite.job.JobError):
                    suite.check_peer_logs("peer-control", self.publish_report())


if __name__ == "__main__":
    unittest.main()
