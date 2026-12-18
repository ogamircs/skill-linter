import json
import os
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from skill_linter.llm import AnalysisError, analyze

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "examples/semantic/SKILL.md").read_text()
ISSUE = {
    "line": 9,
    "related_line": 6,
    "severity": "error",
    "code": "LLM001",
    "message": "A personal email identifies a customer in the public digest.",
    "fix": "Replace names and addresses with anonymous identifiers.",
}


def reply(items, reason="stop"):
    content = json.dumps({"findings": items})
    return json.dumps(
        {"choices": [{"finish_reason": reason, "message": {"content": content}}]}
    ).encode()


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        self.server.received = (
            self.path,
            self.headers.get("Authorization"),
            json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
        )
        self.send_response(self.server.status)
        self.end_headers()
        self.wfile.write(self.server.body)

    def log_message(self, *args):
        pass


class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join()
        cls.server.server_close()

    def cli(self, *args, status=200, items=None, source=SOURCE):
        self.server.received = None
        self.server.status = status
        self.server.body = reply([ISSUE] if items is None else items)
        env = dict(
            os.environ,
            OPENAI_API_KEY="private-test-value",
            SKILL_LINT_API_KEY="",
            SKILL_LINT_BASE_URL=f"http://127.0.0.1:{self.server.server_port}/v1/",
        )
        result = subprocess.run(
            [sys.executable, "-m", "skill_linter", "-", "--json", *args],
            input=source,
            text=True,
            capture_output=True,
            check=False,
            cwd=ROOT,
            env=env,
            timeout=10,
        )
        return result.returncode, json.loads(result.stdout)

    def test_semantic_review(self):
        status, report = self.cli()
        self.assertIsNone(self.server.received)
        self.assertEqual(status, 0)
        status, report = self.cli("--llm", "--model", "test-model")
        self.assertEqual(status, 1)
        self.assertEqual(report["findings"], [ISSUE])
        path, auth, request = self.server.received
        self.assertEqual(path, "/v1/chat/completions")
        self.assertIsNone(auth)
        self.assertEqual(request["model"], "test-model")
        self.assertTrue(request["response_format"]["json_schema"]["strict"])
        data = json.loads(request["messages"][1]["content"])
        self.assertEqual(data["skill"][8], {"line": 9, "text": SOURCE.splitlines()[8]})

    def test_merge(self):
        status, report = self.cli("--llm", source=SOURCE + "\nRetry forever.\n")
        self.assertEqual(status, 1)
        self.assertEqual([f["code"] for f in report["findings"]], ["LLM001", "LOG002"])

    def test_strict(self):
        warning = dict(ISSUE, severity="warning", code="LLM003", related_line=None)
        self.assertEqual(self.cli("--llm", items=[warning])[0], 0)
        self.assertEqual(self.cli("--llm", "--strict", items=[warning])[0], 1)
        self.assertEqual(self.cli("--llm", items=[])[0], 0)

    def test_failure_keeps_offline_results(self):
        status, report = self.cli(
            "--llm", status=429, source=SOURCE + "\nRetry forever."
        )
        self.assertEqual(status, 2)
        self.assertIn("429", report["analysis_error"])
        self.assertEqual(report["warnings"], 1)


class ValidationTests(unittest.TestCase):
    def test_bad_responses(self):
        invalid = [
            dict(ISSUE, line=10),
            dict(ISSUE, line=True),
            dict(ISSUE, related_line=7),
            dict(ISSUE, severity="fatal"),
            dict(ISSUE, fix=""),
            dict(ISSUE, code="META001"),
        ]
        for body in [reply([item]) for item in invalid] + [
            b"bad JSON",
            reply([], "length"),
        ]:
            with (
                self.subTest(body=body),
                patch("skill_linter.llm._request", return_value=body),
                self.assertRaises(AnalysisError),
            ):
                analyze(SOURCE)

    def test_missing_credentials(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            self.assertRaisesRegex(AnalysisError, "OPENAI_API_KEY"),
        ):
            analyze(SOURCE)


class ProviderTests(unittest.TestCase):
    @patch("skill_linter.llm.subprocess.run")
    def test_codex(self, run):
        def respond(command, **kwargs):
            self.assertEqual(command[:2], ["codex", "exec"])
            self.assertEqual(command[-1], "-")
            self.assertNotIn("--model", command)
            self.assertIn("read-only", command)
            self.assertIn("Privacy", kwargs["input"])
            self.assertNotIn("OPENAI_API_KEY", kwargs["env"])
            output = Path(command[command.index("--output-last-message") + 1])
            output.write_text(json.dumps({"findings": [ISSUE]}))
            return subprocess.CompletedProcess(command, 0)

        run.side_effect = respond
        with patch.dict(os.environ, {"OPENAI_API_KEY": "unused"}):
            findings = analyze(SOURCE, provider="codex")
        self.assertEqual(findings[0].line, 9)

    @patch("skill_linter.llm.subprocess.run")
    def test_claude(self, run):
        run.return_value.returncode = 0
        run.return_value.stdout = json.dumps(
            {"is_error": False, "structured_output": {"findings": [ISSUE]}}
        )
        (finding,) = analyze(SOURCE, provider="claude", model="sonnet")
        self.assertEqual(finding.code, "LLM001")
        command = run.call_args.args[0]
        self.assertEqual(command[:2], ["claude", "-p"])
        self.assertEqual(command[-2:], ["--model", "sonnet"])
        self.assertEqual(command[command.index("--tools") + 1], "")
        for response in [
            {"is_error": True},
            {},
            {"structured_output": {"findings": [dict(ISSUE, line=0)]}},
        ]:
            run.return_value.stdout = json.dumps(response)
            with self.assertRaises(AnalysisError):
                analyze(SOURCE, provider="claude")

    @patch("skill_linter.llm.subprocess.run")
    def test_failed_provider(self, run):
        run.return_value.returncode = 1
        with self.assertRaisesRegex(AnalysisError, "status 1"):
            analyze(SOURCE, provider="codex")
        run.side_effect = FileNotFoundError
        with self.assertRaisesRegex(AnalysisError, "Install claude"):
            analyze(SOURCE, provider="claude")
        run.side_effect = subprocess.TimeoutExpired("codex", 180)
        with self.assertRaisesRegex(AnalysisError, "timed out"):
            analyze(SOURCE, provider="codex")
