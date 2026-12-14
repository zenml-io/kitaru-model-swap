"""Offline check that the report script reproduces the Hubble run."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "kitaru-model-swap" / "scripts" / "build_report.py"
FAKE = ROOT / "tests" / "fake_kitaru.py"
FIXTURES = ROOT / "tests" / "fixtures"

sys.path.insert(0, str(SCRIPT.parent))
import build_report as report  # noqa: E402


class HubbleReportTest(unittest.TestCase):
    def test_report_matches_the_hubble_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["KITARU_FIXTURE_DIR"] = str(FIXTURES)
            completed = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--run-file",
                    str(FIXTURES / "run.json"),
                    "--kitaru-cmd",
                    f"{sys.executable} {FAKE}",
                    "--output-dir",
                    tmp,
                ],
                check=False,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            markdown = (Path(tmp) / "kitaru-model-swap-report.md").read_text(encoding="utf-8")
            html = (Path(tmp) / "kitaru-model-swap-report.html").read_text(encoding="utf-8")

        self.assertIn("| gpt-5.4-mini (current) | 9/15 |", markdown)
        for text in (markdown, html):
            self.assertIn("9/15", text)
            self.assertIn("11/15", text)
            self.assertIn("10/15", text)
            self.assertIn("8/15", text)
            self.assertIn("-2", text)
            self.assertIn("-1", text)
            self.assertIn("+1", text)
            self.assertIn("$0.00409", text)
            self.assertIn("$0.00724 (estimate", text)
            self.assertIn("1.77×", text)
            self.assertIn("$0.0168", text)
            self.assertIn("4.1×", text)
            self.assertIn("$0.000664", text)
            self.assertIn("doesn't hold up", text)
            self.assertIn(
                "Better on quality (net regressions −2), but cost per passed task "
                "is 1.77× the current model, above the 1.5× threshold.",
                text,
            )
            self.assertIn(
                "Better on quality (net regressions −1), but cost per passed task "
                "is 4.1× the current model, above the 1.5× threshold.",
                text,
            )
            self.assertIn("about 6×", text)
            self.assertIn("original recording, not comparable", text)
            self.assertIn(
                "Test the cheap floor model, openai:gpt-6-luna, on more sessions.",
                text,
            )
            self.assertIn("not too easy", text.lower())
            self.assertNotIn("may be too easy", text.lower())
            self.assertIn("This is smaller than the preferred 30 sessions.", text)
            self.assertNotIn("first look", text.lower())
            self.assertIn(
                "answer_correct: answer_keywords ['ultraviolet', 'visible'] "
                "not all matched in final answer text",
                text,
            )
            self.assertIn(
                "citation_grounded: Citations are from search results but none contain "
                "all answer_keywords (['ultraviolet', 'visible']).",
                text,
            )

        session_at = markdown.index("01a23934-8da6-76d6-9d3b-0ac9e886f89a")
        self.assertIn(
            "answer_correct: answer_keywords ['ultraviolet', 'visible']",
            markdown[session_at : session_at + 500],
        )
        self.assertIn("gpt-5.4-mini (current)", markdown)
        self.assertIn("<svg", html)
        self.assertEqual(html.count("<svg"), 2)
        self.assertIn("@media print", html)
        self.assertNotIn("<script", html.lower())
        self.assertNotIn("<link", html.lower())

    def test_missing_run_field_names_itself(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run.json"
            payload = json.loads((FIXTURES / "run.json").read_text(encoding="utf-8"))
            del payload["agent_version"]
            path.write_text(json.dumps(payload), encoding="utf-8")
            completed = subprocess.run(
                [sys.executable, str(SCRIPT), "--run-file", str(path), "--output-dir", tmp],
                check=False,
                capture_output=True,
                text=True,
            )
        self.assertEqual(completed.returncode, 2)
        self.assertIn("agent_version", completed.stderr)

    def test_session_count_limit_wording(self) -> None:
        spec = SimpleNamespace(
            thresholds={"noise_sessions": 2, "clearly_worse_ratio": 1.5},
            tool_policy={"default": {"type": "passthrough"}},
            priorities=["quality", "cost"],
        )

        def lines(count: int) -> str:
            model = SimpleNamespace(session_count=count, rows=[], infra_failures=0)
            return " ".join(report._limit_items(spec, model))

        under = lines(14)
        self.assertIn("first look", under)
        self.assertNotIn("preferred 30", under)
        for count in (15, 29):
            text = lines(count)
            self.assertIn("This is smaller than the preferred 30 sessions.", text)
            self.assertNotIn("first look", text)
        full = lines(30)
        self.assertIn("This run scored 30 sessions.", full)
        self.assertNotIn("first look", full)
        self.assertNotIn("preferred 30", full)

    def test_path_b_shows_agent_versions_and_imported_limits(self) -> None:
        fixtures = FIXTURES / "path-b"
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["KITARU_FIXTURE_DIR"] = str(fixtures)
            completed = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--run-file",
                    str(fixtures / "run.json"),
                    "--kitaru-cmd",
                    f"{sys.executable} {FAKE}",
                    "--output-dir",
                    tmp,
                ],
                check=False,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            markdown = (Path(tmp) / "kitaru-model-swap-report.md").read_text(encoding="utf-8")
            html = (Path(tmp) / "kitaru-model-swap-report.html").read_text(encoding="utf-8")
        for text in (markdown, html):
            self.assertIn("Agent version: expense-agent@3", text)
            self.assertIn("Agent version: expense-agent@4", text)
            self.assertIn(
                "The current model is scored on imported traces from the user's own provider.",
                text,
            )
            self.assertIn("Replays ran every tool live.", text)
            self.assertIn("Replay latency isn't comparable with the imported traces.", text)
            self.assertNotIn("original recorded sessions", text)
            self.assertNotIn("original recordings", text)

    def test_path_b_requires_candidate_agent_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run.json"
            payload = json.loads((FIXTURES / "path-b" / "run.json").read_text(encoding="utf-8"))
            del payload["candidates"][0]["agent_version"]
            path.write_text(json.dumps(payload), encoding="utf-8")
            completed = subprocess.run(
                [sys.executable, str(SCRIPT), "--run-file", str(path), "--output-dir", tmp],
                check=False,
                capture_output=True,
                text=True,
            )
        self.assertEqual(completed.returncode, 2)
        self.assertIn("candidates[0].agent_version", completed.stderr)

    def test_group_by_reads_the_baseline_tag(self) -> None:
        spec = SimpleNamespace(group_by="tag:case-")
        baseline = {"name": "cohort:abc", "tags": [{"name": "case-abc"}]}
        result = {"name": None, "tags": []}
        self.assertEqual(report.group_label(spec, baseline, result, "fallback"), "case-abc")


if __name__ == "__main__":
    unittest.main()
