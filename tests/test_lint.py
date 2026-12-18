import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from skill_linter import lint

HEADER = "---\nname: review\ndescription: Review inputs.\n---\n"
ROOT = Path(__file__).resolve().parents[1]


def issues(body):
    return [(f.code, f.severity) for f in lint(HEADER + body)]


class LogicTests(unittest.TestCase):
    def test_opposites(self):
        (finding,) = lint(
            HEADER + "- **You must** ask for approval.\n- Don't ask for approval."
        )
        self.assertEqual(
            (finding.code, finding.line, finding.related_line, finding.severity),
            ("LOG004", 6, 5, "error"),
        )

    def test_scope(self):
        self.assertEqual(
            issues("If offline, always use cache.\nWhen online, never use cache."), []
        )
        self.assertEqual(
            issues("Always run tests.\nNever run tests if offline."),
            [("LOG004", "warning")],
        )
        self.assertEqual(
            issues("# Preview\nNever publish.\n# Release\nAlways publish."),
            [("LOG004", "warning")],
        )
        self.assertEqual(
            issues("Send the report. Never send a report."), [("LOG004", "warning")]
        )

    def test_numeric(self):
        for condition in [
            "x >= 4 and x < 4",
            "n == -1 and n != -1",
            "x > 2.5 and x <= 2.1",
        ]:
            self.assertEqual(issues(f"If {condition}, fail."), [("LOG001", "error")])
        for condition in ["x >= 4 and x <= 4", "x > 5 or x < 1", "x > 2 and y < 1"]:
            self.assertEqual(issues(f"If {condition}, continue."), [])

    def test_output(self):
        self.assertEqual(
            issues("Always return JSON only. Must output only XML."),
            [("LOG003", "error")],
        )

    def test_retry(self):
        self.assertEqual(issues("Retry until successful."), [("LOG002", "warning")])
        self.assertEqual(issues("Retry up to 3 times.\nDo not retry."), [])

    def test_examples(self):
        self.assertEqual(
            issues(
                "Validate.\n\n> Never validate.\n\n~~~\nRetry forever.\n~~~\n## Examples\nGo to step 9."
            ),
            [],
        )

    def test_steps(self):
        self.assertEqual(
            issues("Step 1: Requires step 2.\nStep 2: Depends on step 1."),
            [("FLOW003", "error")],
        )
        self.assertEqual(
            issues("1. Go to step 2.\n2. Return to step 1."), [("FLOW003", "error")]
        )
        self.assertEqual(issues("Step 1: If needed, go to step 1."), [])
        self.assertEqual(
            issues("## Step 1\nRun.\n## Step 1\nGo to step 5."),
            [("FLOW001", "error"), ("FLOW002", "error")],
        )

    def test_metadata(self):
        self.assertEqual(lint("Run.")[0].code, "META001")
        self.assertEqual(lint("---\nname: [\n---\nRun.")[0].code, "META002")
        self.assertEqual(lint("---\nname: a\nname: b\n---\nRun.")[0].code, "META002")
        self.assertEqual(lint("---\nname: a\n---\nRun.")[0].code, "META003")
        self.assertEqual(issues(""), [("META004", "error")])

    def test_resources(self):
        with tempfile.TemporaryDirectory() as folder:
            source = (
                HEADER + "Run `scripts/check.py`.\nRead [guide](references/guide.md)."
            )
            self.assertEqual(
                [f.code for f in lint(source, folder)], ["REF001", "REF001"]
            )
            Path(folder, "scripts").mkdir()
            Path(folder, "scripts/check.py").touch()
            self.assertEqual([f.line for f in lint(source, folder)], [6])
            self.assertEqual(
                lint(HEADER + "For example, `scripts/demo.py`.", folder), []
            )


class CliTests(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "skill_linter", *args],
            check=False,
            cwd=ROOT,
            text=True,
            input=HEADER + "Retry forever.",
            capture_output=True,
        )

    def test_examples(self):
        self.assertEqual(self.cli("examples/clean").returncode, 0)
        result = self.cli("--json", "examples/broken/SKILL.md")
        self.assertEqual(result.returncode, 1)
        data = json.loads(result.stdout)
        self.assertEqual((data["errors"], data["warnings"]), (4, 1))

    def test_status(self):
        self.assertEqual(self.cli("-").returncode, 0)
        self.assertEqual(self.cli("--strict", "-").returncode, 1)
        self.assertEqual(self.cli("nonexistent").returncode, 2)
