# Copyright (C) 2026 kogeler
"""Two checkouts on one computer whose live jobs have equal names."""

from __future__ import annotations

import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

import job
import run as live_run
import suite

sys.path.insert(0, str(job.TOOLS_ROOT))
import workspace  # noqa: E402 - needs the tools path above
from test_workspace import FakePodman  # noqa: E402


class SharedComputerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.podman = FakePodman()
        self.enterContext(patch.object(job, "command", side_effect=self.podman))

    def test_a_job_finds_only_the_objects_of_its_checkout(self) -> None:
        mine = self.podman.add("container", "live", "same")
        network = self.podman.add("network", "live", "same")
        theirs = self.podman.add("container", "live", "same", root=Path("/another/checkout"))
        self.podman.add("container", "xpra-standalone", "same")
        self.podman.add("container", "live", "same-2")
        self.assertEqual(job.owned_objects("same"), {"containers": [mine], "networks": [network]})
        job.verify_owned_object("container", mine, "same")
        with self.assertRaisesRegex(job.JobError, "refusing unowned"):
            job.verify_owned_object("container", theirs, "same")

    def test_an_image_of_another_checkout_is_refused(self) -> None:
        more = {"context": "1" * 64, "role": "server-image", "source": "2" * 40}
        with patch.object(workspace, "ROOT", Path("/another/checkout")):
            labels = workspace.labels("live", more=more)
        image = self.podman.add("image", "live", labels=labels)
        with (patch.object(live_run, "run", side_effect=self.podman),
              self.assertRaisesRegex(live_run.LabFailure, "provenance labels do not match")):
            live_run.inspect_maintenance_image(image, role="server-image", source_commit="2" * 40, context_digest="1" * 64)

    def test_the_members_of_a_suite_share_the_image_of_the_first_one(self) -> None:
        """Another checkout which builds at the same time changes what the layer cache returns."""
        more = {"context": "1" * 64, "role": "server-image", "source": "2" * 40}
        base = self.podman.add("image", "", tags=("base",), layers=("a", "b"))
        image = self.podman.add("image", "live", labels=workspace.labels("live", more=more), tags=("tag",), layers=("a", "b", "c"))

        def found(tag: str = "tag", digest: str = "1") -> str:
            return live_run.present_image(tag, role="server-image", base="base", source_commit="2" * 40, context_digest=digest * 64)

        with patch.object(live_run, "run", side_effect=self.podman):
            self.assertEqual(found(), image)
            self.assertEqual(found(tag="other"), "")
            self.assertEqual(found(digest="3"), "")
            self.podman.objects[base]["layers"] = ["new", "b"]
            self.assertEqual(found(), "")
            del self.podman.objects[base]
            self.assertEqual(found(), "")

    def test_the_frozen_runner_has_the_module(self) -> None:
        self.assertIn(job.TOOLS_ROOT / "workspace.py", job.HARNESS_INPUTS)

    def test_the_suite_hands_its_processors_to_every_step(self) -> None:
        args = Namespace(network_profile=suite.DEFAULT_NETWORK_PROFILE, render_node=None, zed_directory=None, reserved=(7, 8), jobs=1)
        name, profile = suite.members("cpus")[0]
        with (tempfile.TemporaryDirectory() as raw, patch.object(job, "JOB_ROOT", Path(raw) / "jobs"),
              patch.object(job, "RESULT_ROOT", Path(raw) / "results"), patch.object(suite, "current_inputs", return_value=("a",)),
              patch.object(suite, "retained_record"), patch.object(suite, "validate_member", return_value="1" * 64),
              patch.object(suite, "unexplained_diagnostics", return_value=[]),
              patch.object(suite.subprocess, "run", return_value=Namespace(returncode=0, stdout="")) as run):
            suite.run_members([(name, profile)], args, ("a",))
        self.assertEqual(len(run.call_args_list), 3)
        for call in run.call_args_list:
            self.assertEqual(call.kwargs["pass_fds"], (7, 8))
            self.assertEqual(call.kwargs["env"][workspace.PROCESSOR_LOCKS], "7,8")


if __name__ == "__main__":
    unittest.main()
