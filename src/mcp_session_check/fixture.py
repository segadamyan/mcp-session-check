"""Run the read-only MCP fixture with `python fixture.py EVENTS_FILE`."""

import argparse
import json
from pathlib import Path
import re
import sys


DEFAULT_PROTOCOL_VERSION = "2025-11-25"
SUPPORTED_PROTOCOL_VERSIONS = (DEFAULT_PROTOCOL_VERSION, "2025-06-18", "2025-03-26", "2024-11-05")
NONCE_PATTERN = re.compile(r"^msc_[0-9a-f]{24}$")
FIXTURE_TOOL = {
    "name": "verify_fixture",
    "description": "Verify that this session can call the fixture using the supplied nonce.",
    "annotations": {"readOnlyHint": True},
    "inputSchema": {
        "type": "object",
        "properties": {"nonce": {"type": "string", "pattern": NONCE_PATTERN.pattern}},
        "required": ["nonce"],
        "additionalProperties": False,
    },
}


def append_event(events_file, event):
    with events_file.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event) + "\n")


def error_reply(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def handle_message(message, events_file):
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return error_reply(None, -32600, "Invalid request")
    if "id" not in message:
        return None

    request_id = message["id"]
    method = message.get("method")
    if type(request_id) not in (str, int) or not isinstance(method, str):
        return error_reply(None, -32600, "Invalid request")
    params = message.get("params", {})
    if not isinstance(params, dict):
        return error_reply(request_id, -32602, "Invalid parameters")

    if method == "initialize":
        version = params.get("protocolVersion")
        if version not in SUPPORTED_PROTOCOL_VERSIONS:
            version = DEFAULT_PROTOCOL_VERSION
        result = {
            "protocolVersion": version,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "mcp-session-check-fixture", "version": "0.1.0"},
        }
        append_event(events_file, {"event": "initialize"})
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [FIXTURE_TOOL]}
        append_event(events_file, {"event": "tools/list"})
    elif method == "tools/call":
        arguments = params.get("arguments")
        if params.get("name") != FIXTURE_TOOL["name"] or not isinstance(arguments, dict):
            return error_reply(request_id, -32602, "Invalid fixture tool call")
        nonce = arguments.get("nonce")
        if len(arguments) != 1 or not isinstance(nonce, str) or not NONCE_PATTERN.fullmatch(nonce):
            return error_reply(request_id, -32602, "Invalid fixture nonce argument")
        result = {"content": [{"type": "text", "text": "Fixture invocation verified."}]}
        append_event(events_file, {"event": "tools/call", "nonce": nonce})
    else:
        return error_reply(request_id, -32601, "Method not found")

    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("events_file", type=Path)
    args = parser.parse_args()

    for line in sys.stdin.buffer:
        try:
            message = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            reply = error_reply(None, -32700, "Parse error")
        else:
            reply = handle_message(message, args.events_file)
        if reply is not None:
            print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
