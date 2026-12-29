import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


FIXTURE = Path(__file__).resolve().parents[1] / "src" / "mcp_session_check" / "fixture.py"
NONCE = "msc_0123456789abcdef01234567"


def request(request_id, method, params=None):
    message = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        message["params"] = params
    return message


class FixtureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.events_file = Path(temp.name) / "fixture-events.jsonl"

    def run_fixture(self, *messages):
        lines = [message if isinstance(message, str) else json.dumps(message) for message in messages]
        result = subprocess.run(
            [sys.executable, str(FIXTURE), str(self.events_file)],
            input="\n".join(lines) + "\n",
            text=True,
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return [json.loads(line) for line in result.stdout.splitlines()]

    def events(self):
        if not self.events_file.exists():
            return []
        return [json.loads(line) for line in self.events_file.read_text().splitlines()]

    def test_negotiates_supported_version_without_recording_client_details(self):
        replies = self.run_fixture(
            request("initial", "initialize", {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "client details stay private", "version": "1.0"},
            }),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
        )
        self.assertEqual(len(replies), 1)
        self.assertEqual(replies[0]["id"], "initial")
        self.assertEqual(replies[0]["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual(replies[0]["result"]["capabilities"], {"tools": {}})
        self.assertEqual(self.events(), [{"event": "initialize"}])

    def test_invalid_version_uses_protocol_fallback(self):
        response, = self.run_fixture(request(1, "initialize", {"protocolVersion": "private text"}))
        self.assertEqual(response["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual(self.events(), [{"event": "initialize"}])

    def test_lists_only_fixture_tool_and_answers_ping_without_logging_ping(self):
        tools_reply, ping_reply = self.run_fixture(request(1, "tools/list"), request(2, "ping"))
        tool, = tools_reply["result"]["tools"]
        self.assertEqual(tool["name"], "verify_fixture")
        self.assertEqual(tool.get("annotations"), {"readOnlyHint": True})
        self.assertEqual(tool["inputSchema"], {
            "type": "object",
            "properties": {"nonce": {"type": "string", "pattern": "^msc_[0-9a-f]{24}$"}},
            "required": ["nonce"],
            "additionalProperties": False,
        })
        self.assertEqual(ping_reply, {"jsonrpc": "2.0", "id": 2, "result": {}})
        self.assertEqual(self.events(), [{"event": "tools/list"}])

    def test_tool_call_appends_only_validated_nonce(self):
        self.run_fixture(request(1, "tools/list"))
        reply, = self.run_fixture(request(2, "tools/call", {
            "name": "verify_fixture",
            "arguments": {"nonce": NONCE},
            "_meta": {"clientDetails": "keep untrusted metadata out of the log"},
        }))
        self.assertEqual(reply["id"], 2)
        content, = reply["result"]["content"]
        self.assertEqual(content["type"], "text")
        self.assertTrue(content["text"])
        self.assertEqual(self.events(), [{"event": "tools/list"}, {"event": "tools/call", "nonce": NONCE}])

    def test_rejects_bad_tool_calls_without_logging_them(self):
        bad_arguments = (
            {},
            {"nonce": 9},
            {"nonce": NONCE.upper()},
            {"nonce": NONCE + "\n"},
            {"nonce": "msc_0123456789abcdef0123456"},
            {"nonce": "msc_0123456789abcdef012345678"},
            {"nonce": NONCE, "prompt": "untrusted input"},
        )
        messages = [
            request(index, "tools/call", {"name": "verify_fixture", "arguments": args})
            for index, args in enumerate(bad_arguments)
        ]
        messages.append(request(20, "tools/call", {"name": "other_tool", "arguments": {"nonce": NONCE}}))
        replies = self.run_fixture(*messages)
        self.assertEqual([reply["id"] for reply in replies], [0, 1, 2, 3, 4, 5, 6, 20])
        self.assertTrue(all(reply["error"]["code"] == -32602 for reply in replies))
        self.assertEqual(self.events(), [])

    def test_invalid_json_and_requests_do_not_interrupt_the_stream(self):
        replies = self.run_fixture(
            "{ malformed JSON",
            {"jsonrpc": "1.0", "id": 2, "method": "tools/list"},
            request(3, "tools/list", ["invalid parameters for MCP"]),
            request(4, "unsupported"),
            {"jsonrpc": "2.0", "method": "tools/call", "params": {
                "name": "verify_fixture", "arguments": {"nonce": NONCE},
            }},
            request(5, "ping"),
        )
        self.assertEqual([reply["error"]["code"] for reply in replies[:-1]], [-32700, -32600, -32602, -32601])
        self.assertEqual(replies[-1], {"jsonrpc": "2.0", "id": 5, "result": {}})
        self.assertEqual(self.events(), [])
