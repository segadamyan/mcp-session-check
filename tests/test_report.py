import json
import unittest

from mcp_session_check.report import Phase, Report


class ReportTest(unittest.TestCase):
    def test_requires_observed_and_completed_calls_in_fresh_and_resumed_sessions(self):
        fresh = Phase("fresh", True, True, True, True, "completed")
        resumed = Phase("resumed", True, True, False, True, "completed")
        self.assertTrue(Report("codex", "Codex CLI", (fresh, resumed)).ok)

        for phases in ((), (fresh,), (fresh, fresh), (resumed,), (resumed, resumed)):
            with self.subTest(phases=phases):
                self.assertFalse(Report("codex", "Codex CLI", phases).ok)

    def test_does_not_count_completion_without_evidence_or_evidence_without_completion(self):
        fresh = Phase("fresh", True, True, True, True, "completed")
        cases = (
            (False, "completed"),
            (True, "failed"),
            (True, "timed out"),
            (True, "not run"),
        )
        for observed, execution in cases:
            with self.subTest(observed=observed, execution=execution):
                resumed = Phase("resumed", True, True, True, observed, execution)
                self.assertFalse(Report("codex", "Codex CLI", (fresh, resumed)).ok)

    def test_exports_only_the_report_fields_and_keeps_discovery_separate_from_evidence(self):
        report = Report("demo", "Demo", (
            Phase("fresh", True, True, True, False, "completed"),
            Phase("resumed", True, False, False, False, "not run"),
        ))
        self.assertEqual(json.loads(report.to_json()), {
            "mode": "demo",
            "runtime": "Demo",
            "ok": False,
            "phases": [
                {"name": "fresh", "configured": True, "initialized": True,
                 "listed": True, "observed": False, "execution": "completed"},
                {"name": "resumed", "configured": True, "initialized": False,
                 "listed": False, "observed": False, "execution": "not run"},
            ],
        })

    def test_markdown_distinguishes_an_unobserved_call_from_tool_discovery(self):
        report = Report("demo", "Demo", (
            Phase("fresh", True, True, True, False, "completed"),
            Phase("resumed", True, True, False, False, "timed out"),
        ))
        lines = report.to_markdown().splitlines()
        fresh_row = next(line for line in lines if line.startswith("| Fresh session |"))
        resumed_row = next(line for line in lines if line.startswith("| Resumed session |"))
        self.assertIn("| Listed | Unobserved | Completed |", fresh_row)
        self.assertIn("| Not listed | Unobserved | Timed out |", resumed_row)
        self.assertIn("Demo", report.to_markdown())
