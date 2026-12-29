import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from sys import executable
from textwrap import dedent
from unittest.mock import patch

from mcp_session_check.cli import main
from mcp_session_check.runner import run_check


FAKE_CODEX = '''
import json
import os
import re
import subprocess
import sys
import time
import tomllib
from pathlib import Path

scenario = SCENARIO
if sys.argv[1:] == ["--version"]:
    print("codex-cli 0.180.0")
    raise SystemExit(0)

assert "OPENAI_API_KEY" not in os.environ and "ARBITRARY_SECRET" not in os.environ
state = Path(os.environ["CODEX_HOME"])
assert state != Path.home() / ".codex"
assert not list(Path.cwd().iterdir())
config = tomllib.loads((state / "config.toml").read_text())
assert config["model_provider"] == "openai"
assert config["openai_base_url"] == "https://api.openai.com/v1"
assert not config["features"]["hooks"] and config["otel"]["exporter"] == "none"
server = config["mcp_servers"]["session_check"]
if sys.argv[1:] == ["mcp", "list", "--json"]:
    assert "CODEX_API_KEY" not in os.environ
    print(json.dumps([{"name": "session_check", "enabled": scenario != "disabled", "transport": {"type": "stdio", **server}}]))
    raise SystemExit(0)

assert os.environ["CODEX_API_KEY"] == "test-key"
assert config["approval_policy"] == "never" and config["sandbox_mode"] == "read-only"
assert set(config["mcp_servers"]) == {"session_check"}
assert "--json" in sys.argv and "--skip-git-repo-check" in sys.argv
assert "--ephemeral" not in sys.argv
session_id = "018d183f-bc4c-7030-9c75-a62603696abc"
resumed = sys.argv[2] == "resume"
marker = state / "fake-session"
if resumed:
    assert session_id in sys.argv and marker.read_text() == session_id
else:
    marker.write_text(session_id)
print(json.dumps({"type":"thread.started", "thread_id":session_id}), flush=True)
if scenario == "timeout":
    time.sleep(20)
if scenario == "failed":
    print("private stderr", file=sys.stderr)
    raise SystemExit(1)

nonce = re.search(r"msc_[0-9a-f]{24}", sys.argv[-1]).group()
requests = [
    {"id": 1, "jsonrpc": "2.0", "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
    {"id": 2, "jsonrpc": "2.0", "method": "tools/list"},
]
if not (resumed and scenario == "no-call"):
    used_nonce = marker.with_suffix(".nonce").read_text() if resumed and scenario == "old-call" else nonce
    requests.append({"id": 3, "jsonrpc": "2.0", "method": "tools/call", "params": {"name":"verify_fixture", "arguments":{"nonce": used_nonce}}})
if not resumed:
    marker.with_suffix(".nonce").write_text(nonce)
subprocess.run([server["command"], *server["args"]], input="".join(json.dumps(r)+"\\n" for r in requests), text=True, stdout=subprocess.DEVNULL, check=True)
print(json.dumps({"type":"item.completed", "item":{"type":"agent_message", "text":"I called the tool. private stdout"}}))
print(json.dumps({"type":"turn.completed"}))
'''


class RunnerTests(unittest.TestCase):
    def run_scenario(self, scenario, timeout=5, path_launcher=False):
        with tempfile.TemporaryDirectory() as directory:
            fake = Path(directory) / "codex"
            launcher = executable
            search_path = os.defpath
            if path_launcher:
                (Path(directory) / "codex-test-interpreter").symlink_to(executable)
                launcher = "/usr/bin/env codex-test-interpreter"
                search_path = directory + os.pathsep + os.defpath
            fake.write_text(f"#!{launcher}\n" + dedent(FAKE_CODEX).replace("SCENARIO", repr(scenario)))
            fake.chmod(0o700)
            with patch.dict(os.environ, {
                "PATH": search_path, "ARBITRARY_SECRET": "do not inherit", "OPENAI_API_KEY": "do not inherit",
            }):
                return run_check(codex=str(fake), model=None, timeout=timeout, api_key="test-key")

    def test_runs_fresh_then_resumes_same_session_with_observed_calls(self):
        report = self.run_scenario("observed")
        self.assertTrue(report.ok, report.to_markdown())
        self.assertEqual(report.runtime, "codex-cli 0.180.0")
        self.assertTrue(all(phase.initialized and phase.listed for phase in report.phases))
        self.assertNotIn("private stdout", report.to_json())
        self.assertNotIn("test-key", report.to_json())
        self.assertNotIn("018d183f", report.to_json())

    def test_completed_turn_without_real_call_is_unobserved(self):
        report = self.run_scenario("no-call")
        self.assertFalse(report.ok)
        self.assertTrue(report.phases[1].listed)
        self.assertEqual(report.phases[1].execution, "completed")
        self.assertFalse(report.phases[1].observed)

    def test_resumed_turn_cannot_reuse_fresh_challenge(self):
        report = self.run_scenario("old-call")
        self.assertTrue(report.phases[0].observed)
        self.assertFalse(report.phases[1].observed)

    def test_failed_fresh_does_not_run_resume_and_redacts_stderr(self):
        report = self.run_scenario("failed")
        self.assertEqual([p.execution for p in report.phases], ["failed", "not run"])
        self.assertNotIn("private stderr", report.to_json())

    def test_timeout_returns_incomplete_report(self):
        report = self.run_scenario("timeout", timeout=0.6)
        self.assertEqual(report.phases[0].execution, "timed out")
        self.assertEqual(report.phases[1].execution, "not run")

    def test_disabled_reported_tool_stops_before_model_turns(self):
        report = self.run_scenario("disabled")
        self.assertFalse(report.ok)
        self.assertEqual([p.configured for p in report.phases], [False, False])
        self.assertEqual([p.execution for p in report.phases], ["not run", "not run"])

    def test_supports_launchers_which_find_their_interpreter_on_path(self):
        self.assertTrue(self.run_scenario("observed", path_launcher=True).ok)


class CLITests(unittest.TestCase):
    def test_offline_demo_has_labeled_observed_and_unobserved_cases(self):
        with redirect_stdout(StringIO()) as out, patch.dict(os.environ, {}, clear=True):
            status = main(["demo", "--format", "json"])
        data = json.loads(out.getvalue())
        self.assertEqual(status, 0)
        self.assertEqual(data["mode"], "demo")
        self.assertEqual([p["observed"] for p in data["phases"]], [True, False])

    def test_check_without_key_stops_before_running_codex(self):
        with redirect_stderr(StringIO()) as out, patch.dict(os.environ, {}, clear=True):
            status = main(["check"])
        self.assertEqual(status, 2)
        self.assertIn("CODEX_API_KEY", out.getvalue())
