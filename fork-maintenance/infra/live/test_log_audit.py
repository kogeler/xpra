# Copyright (C) 2026 kogeler
"""An error in the log of a passing live run has to be explained or it is reported."""

import re
import unittest

import job
import log_audit

STAMP = b"2026-12-23 14:41:15,250 "


def audit(content, scenario="default-alpha", filename="client.stdout"):
    return log_audit.unexplained([(scenario, filename, content)])


class LogAuditTest(unittest.TestCase):
    def test_the_audit_is_not_an_input_of_a_run(self):
        # every check applies the current explanations to the retained logs again,
        # so correcting one must not make the logs themselves stale:
        self.assertNotIn(job.INFRA_ROOT / "log_audit.py", job.HARNESS_INPUTS)

    def test_errors_and_warnings_of_every_origin_are_reported(self):
        for message in (
            STAMP + b"Error: failed to paint",
            STAMP + b"Warning: no decoder",
            STAMP + b"error processing something",
            b"Error: before the logger is configured",
            b"(xpra:57): Gtk-WARNING **: 14:41:15.250: no theme",
            b"(process:57): GLib-GObject-CRITICAL **: 14:41:15.250: assertion failed",
            b"00:00:01.234 [ERROR] [render/pixman/renderer.c:12] no buffer",
            b"/usr/lib/python3/dist-packages/xpra/x.py:12: DeprecationWarning: old call",
            b"libva error: driver failed",
            b"libEGL warning: failed to open",
            b"MESA: error: no device",
            b"xkbcommon: ERROR: [XKB-595] Unrecognized RMLVO layout \"us\" was ignored",
        ):
            with self.subTest(message=message):
                found = audit(b"normal\n" + message + b"\r\nnormal\n")
                self.assertEqual([(entry.line, entry.count) for entry in found], [(2, 1)])

    def test_ordinary_lines_and_caught_debug_tracebacks_are_not_diagnostics(self):
        self.assertEqual(audit(
            STAMP + b"XkbQueryExtension version 1.0, error base=137\n"
            + STAMP + b"decode error callback installed\n"
            + STAMP + b" error detail of the message above\n"
            + STAMP + b"errors=0\n"
            + b"00:00:01.234 [INFO] [render/wlr_renderer.c:12] [ERROR] is not the level here\n"
            + b"Traceback (most recent call last):\n  File \"loader.py\", line 1, in load\n"
            + b"ModuleNotFoundError: No module named 'probe'\n"
        ), [])

    def test_the_first_and_the_last_line_are_read(self):
        self.assertEqual([entry.line for entry in audit(b"Error: first\nnormal\nError: last")], [1, 3])

    def test_repeated_message_is_one_entry_with_its_first_line(self):
        found = audit(b"normal\n" + b"".join(STAMP + b"Error: packet %i lost\n" % i for i in range(3)))
        self.assertEqual([str(entry) for entry in found],
                         ["default-alpha/client.stdout:2: Error: packet N lost (3 times in 1 logs)"])

    def test_the_same_message_of_many_scenarios_is_one_entry(self):
        content = STAMP + b"Error: lost\n"
        found = log_audit.unexplained(
            [(f"churn-0{i}", f"client.churn-0{i}.stdout", content * 2) for i in range(1, 4)])
        self.assertEqual([str(entry) for entry in found],
                         ["churn-01/client.churn-01.stdout:1: Error: lost (6 times in 3 logs)"])

    def test_the_same_message_of_both_peers_is_reported_for_each(self):
        content = STAMP + b"Error: lost\n"
        found = log_audit.unexplained([("a", "server.stderr", content), ("a", "client.stdout", content)])
        self.assertEqual([entry.source for entry in found], ["a/server.stderr", "a/client.stdout"])

    def test_quoted_text_is_never_reproduced(self):
        found = audit(STAMP + b"Error: cannot paste 'PRIVATE one' or \"PRIVATE two\", it isn't text\n")
        self.assertEqual(found[0].text, "Error: cannot paste '...' or '...', it isn't text")
        self.assertLessEqual(len(audit(STAMP + b"Error: " + b"x" * 4096)[0].text), log_audit.TEXT_LIMIT)

    def test_an_explanation_covers_only_its_message_and_its_log(self):
        content = STAMP + b"Warning: cannot disable 'mmap' feature\n"
        self.assertEqual(audit(content), [])
        self.assertEqual(len(audit(content, filename="server.stderr")), 1)
        self.assertEqual(len(audit(content.replace(b"mmap", b"audio"))), 1)
        self.assertEqual(len(audit(content.replace(b"Warning", b"Warning: lost, Warning"))), 1)

    def test_every_explanation_is_specific_and_has_a_reason(self):
        for entry in log_audit.EXPLAINED:
            with self.subTest(entry=entry.text):
                self.assertGreaterEqual(len(entry.reason), 20)
                self.assertRegex(entry.text, r"^\S+ \S+ \S+")
                for other in ("Error: ", "Warning: ", "Error: lost", "Warning: lost"):
                    self.assertIsNone(re.match(entry.text, other))
                self.assertIsNone(re.fullmatch(entry.source, "client.stdout"))


if __name__ == "__main__":
    unittest.main()
