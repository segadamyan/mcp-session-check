"""Opt-in exercise of the installed Codex CLI against a loopback Responses fixture."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import threading
import unittest

from mcp_session_check.runner import run_check


NONCE = re.compile(r"\bmsc_[0-9a-f]{24}\b")
NAMESPACE = "mcp__session_check"
TOOL = "verify_fixture"
MODEL = "gpt-5.4"
CODEX = shutil.which("codex")


class ResponsesHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_POST(self):
        if self.path != "/v1/responses":
            self.send_error(404)
            return

        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        input_items = request["input"]
        nonces = tuple(
            nonce
            for item in input_items
            if item.get("role") == "user"
            for nonce in NONCE.findall(json.dumps(item.get("content")))
        )
        output_ids = frozenset(
            item.get("call_id") for item in input_items
            if item.get("type") == "function_call_output"
        )
        self.server.requests.append((nonces, output_ids))
        if any(header in self.headers for header in ("Authorization", "api-key", "x-api-key")):
            self.server.received_credentials = True
            self.send_error(400, "The loopback fixture does not accept credentials")
            return
        if not nonces:
            self.send_error(400, "The request had no session check nonce")
            return

        nonce = nonces[-1]
        call_id = "call_" + nonce
        if self.server.fresh_nonce is None:
            self.server.fresh_nonce = nonce
        skipping_call = self.server.skip_resumed_tool and nonce != self.server.fresh_nonce
        if call_id in output_ids or skipping_call:
            item = {
                "type": "message",
                "id": "msg_" + nonce,
                "role": "assistant",
                "status": "completed",
                "content": [{
                    "type": "output_text",
                    "text": f"Fixture invocation verified. Nonce: {nonce}",
                    "annotations": [],
                }],
            }
        else:
            tool_name = self.find_tool(request["tools"])
            if tool_name is None:
                self.send_error(400, "Codex did not advertise the MCP fixture tool")
                return
            item = {
                "type": "function_call",
                "id": "fc_" + nonce,
                "call_id": call_id,
                "name": tool_name,
                "arguments": json.dumps({"nonce": nonce}),
            }
            if tool_name == TOOL:
                item["namespace"] = NAMESPACE
            self.server.issued_calls.append(nonce)
        self.send_response_stream(request["model"], item)

    @staticmethod
    def find_tool(tools):
        flat_name = f"{NAMESPACE}__{TOOL}"
        for tool in tools:
            if tool.get("type") == "function" and tool.get("name") == flat_name:
                return flat_name
            if tool.get("type") == "namespace" and tool.get("name") == NAMESPACE:
                if any(function.get("name") == TOOL for function in tool.get("tools", [])):
                    return TOOL
        return None

    def send_response_stream(self, model, item):
        response_id = f"resp_{len(self.server.requests)}"
        events = [
            {"type": "response.created", "response": {"id": response_id}},
            {"type": "response.output_item.added", "output_index": 0, "item": item},
            {"type": "response.output_item.done", "output_index": 0, "item": item},
            {"type": "response.completed", "response": {
                "id": response_id,
                "model": model,
                "status": "completed",
                "output": [item],
                "usage": {
                    "input_tokens": 8,
                    "input_tokens_details": {"cached_tokens": 0},
                    "output_tokens": 5,
                    "output_tokens_details": {"reasoning_tokens": 0},
                    "total_tokens": 13,
                },
            }},
        ]
        payload = "".join(
            f"event: {event['type']}\ndata: {json.dumps(event)}\n\n"
            for event in events
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class ResponsesStub(ThreadingHTTPServer):
    def __init__(self, *, skip_resumed_tool):
        super().__init__(("127.0.0.1", 0), ResponsesHandler)
        self.skip_resumed_tool = skip_resumed_tool
        self.fresh_nonce = None
        self.requests = []
        self.issued_calls = []
        self.received_credentials = False


@unittest.skipUnless(
    os.environ.get("MCP_SESSION_CHECK_NATIVE") == "1" and CODEX,
    "set MCP_SESSION_CHECK_NATIVE=1 and install Codex to run native integration tests",
)
class NativeCodexTests(unittest.TestCase):
    def run_with_fixture(self, *, skip_resumed_tool=False):
        with ResponsesStub(skip_resumed_tool=skip_resumed_tool) as stub:
            worker = threading.Thread(target=stub.serve_forever, daemon=True)
            worker.start()
            try:
                report = run_check(
                    codex=str(Path(CODEX).absolute()),
                    model=MODEL,
                    timeout=30,
                    api_key=None,
                    loopback_url=f"http://127.0.0.1:{stub.server_port}/v1",
                )
            finally:
                stub.shutdown()
                worker.join(timeout=5)
        self.assertFalse(stub.received_credentials, "loopback provider received an auth header")
        return report, stub

    def test_observes_native_mcp_calls_before_and_after_resume(self):
        report, stub = self.run_with_fixture()

        self.assertTrue(report.ok, report.to_json())
        self.assertEqual([phase.name for phase in report.phases], ["fresh", "resumed"])
        self.assertTrue(all(phase.observed for phase in report.phases))
        self.assertEqual([phase.execution for phase in report.phases], ["completed", "completed"])
        self.assertEqual(len(stub.issued_calls), 2)
        fresh_nonce, resumed_nonce = stub.issued_calls
        self.assertNotEqual(fresh_nonce, resumed_nonce)
        self.assertTrue(any(
            nonces[-2:] == (fresh_nonce, resumed_nonce) and f"call_{fresh_nonce}" in output_ids
            for nonces, output_ids in stub.requests
        ), "resumed model request omitted the first prompt or its tool result")

    def test_completed_resume_with_claimed_invocation_does_not_pass(self):
        report, stub = self.run_with_fixture(skip_resumed_tool=True)

        self.assertFalse(report.ok)
        phases = {phase.name: phase for phase in report.phases}
        self.assertTrue(phases["fresh"].observed, report.to_json())
        self.assertFalse(phases["resumed"].observed, report.to_json())
        self.assertEqual(phases["resumed"].execution, "completed", report.to_json())
        self.assertEqual(stub.issued_calls, [stub.fresh_nonce])


if __name__ == "__main__":
    unittest.main()
