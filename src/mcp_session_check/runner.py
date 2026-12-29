"""Run two real Codex CLI turns against a disposable, audited MCP tool."""

import json
import os
import re
import secrets
import signal
import subprocess
import sys
import uuid
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory

from .report import Phase, Report


_VERSION = re.compile(r"codex-cli [0-9][0-9A-Za-z.+-]{0,80}")


def _messages(lines):
    for line in lines.splitlines():
        with suppress(ValueError):
            value = json.loads(line)
            if isinstance(value, dict):
                yield value


def _execute(args, cwd, env, timeout):
    with subprocess.Popen(
        args,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf-8",
        errors="replace",
        start_new_session=True,
    ) as child:
        try:
            output, _ = child.communicate(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
            child.communicate()
            if isinstance(exc, KeyboardInterrupt):
                raise
            return "timed out", ""
        return ("completed" if child.returncode == 0 else "failed"), output


def _audit(log, offset, nonce):
    with suppress(FileNotFoundError):
        with log.open("rb") as stream:
            stream.seek(offset)
            entries = list(_messages(stream.read().decode("utf-8", errors="replace")))
            return (
                any(entry.get("event") == "initialize" for entry in entries),
                any(entry.get("event") == "tools/list" for entry in entries),
                any(entry.get("event") == "tools/call" and entry.get("nonce") == nonce for entry in entries),
                stream.tell(),
            )
    return False, False, False, offset


def _fixture_args(log):
    fixture = Path(__file__).with_name("fixture.py").resolve()
    return ["-I", str(fixture), str(log)]


def _write_config(profile, workspace, log, model, loopback_url):
    def quoted(value):
        return json.dumps(str(value), ensure_ascii=False)

    model_line = f"model = {quoted(model)}\n" if model else ""
    provider_lines = (
        'model_provider = "test_loopback"\n' if loopback_url
        else 'model_provider = "openai"\nopenai_base_url = "https://api.openai.com/v1"\n'
    )
    config = f'''{model_line}{provider_lines}approval_policy = "never"
sandbox_mode = "read-only"
web_search = "disabled"
notify = []

[analytics]
enabled = false

[features]
hooks = false
shell_tool = false
plugins = false

[otel]
exporter = "none"
trace_exporter = "none"
metrics_exporter = "none"

[projects.{quoted(workspace)}]
trust_level = "trusted"

[mcp_servers.session_check]
command = {quoted(sys.executable)}
args = {json.dumps(_fixture_args(log), ensure_ascii=False)}
enabled_tools = ["verify_fixture"]
startup_timeout_sec = 10
tool_timeout_sec = 10
'''
    if loopback_url:
        config += f'''
[model_providers.test_loopback]
name = "Synthetic Responses"
base_url = {quoted(loopback_url)}
wire_api = "responses"
requires_openai_auth = false
supports_websockets = false
request_max_retries = 0
stream_max_retries = 0
'''
    (profile / "config.toml").write_text(config, encoding="utf-8")


def _fixture_configured(codex, workspace, env, log, timeout):
    status, output = _execute([codex, "mcp", "list", "--json"], workspace, env, timeout)
    if status != "completed":
        return False
    try:
        servers = json.loads(output)
    except ValueError:
        return False
    if not isinstance(servers, list) or not all(isinstance(server, dict) for server in servers):
        return False
    enabled = [server for server in servers if server.get("enabled") is True]
    if len(enabled) != 1 or enabled[0].get("name") != "session_check":
        return False
    transport = enabled[0].get("transport")
    return (
        isinstance(transport, dict)
        and transport.get("type") == "stdio"
        and transport.get("command") == sys.executable
        and transport.get("args") == _fixture_args(log)
    )


def _thread_id(events):
    for event in events:
        value = event.get("thread_id") if event.get("type") == "thread.started" else None
        if isinstance(value, str):
            with suppress(ValueError):
                if str(uuid.UUID(value)) == value:
                    return value
    return None


def _run_phase(codex, cwd, env, log, offset, timeout, *, previous_thread=None):
    name = "resumed" if previous_thread else "fresh"
    nonce = "msc_" + secrets.token_hex(12)
    prompt = (
        f"Call the session_check MCP tool verify_fixture once with nonce {nonce}. "
        "Use the MCP tool directly, without running any commands or accessing any files. "
        "After the tool call, reply only with done."
    )
    args = [codex, "exec"]
    if previous_thread:
        args.append("resume")
    args.extend(["--json", "--skip-git-repo-check", "--strict-config"])
    if previous_thread:
        args.append(previous_thread)
    args.append(prompt)
    execution, output = _execute(args, cwd, env, timeout)
    initialized, listed, observed, offset = _audit(log, offset, nonce)
    events = list(_messages(output))
    thread_id = _thread_id(events)
    if execution == "completed" and (
        not thread_id
        or (previous_thread and thread_id != previous_thread)
        or not any(event.get("type") == "turn.completed" for event in events)
    ):
        execution = "failed"
    return Phase(name, True, initialized, listed, observed, execution), thread_id, offset


def run_check(codex, model, timeout, api_key, *, loopback_url=None):
    """Use a fresh profile and resume its saved thread in a second process."""
    if os.name != "posix":
        raise ValueError("The Codex check requires macOS or Linux.")
    if loopback_url and (api_key or not re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}/v1", loopback_url)):
        raise ValueError("The test provider requires an unauthenticated loopback URL.")
    if not loopback_url and not api_key:
        raise ValueError("Set CODEX_API_KEY or OPENAI_API_KEY to run the Codex check.")

    with TemporaryDirectory(prefix="mcp-session-check-") as temporary:
        root = Path(temporary).resolve()
        profile = root / "profile"
        workspace = root / "workspace"
        profile.mkdir()
        workspace.mkdir()
        log = root / "events.jsonl"
        _write_config(profile, workspace, log, model, loopback_url)
        env = {"CODEX_HOME": str(profile), "PATH": os.environ.get("PATH", os.defpath)}
        preflight_timeout = min(timeout, 5)
        status, version = _execute([codex, "--version"], workspace, env, preflight_timeout)
        if status != "completed" or not _VERSION.fullmatch(version.strip()):
            raise ValueError("Could not identify the Codex CLI executable.")
        version = version.strip()
        if not _fixture_configured(codex, workspace, env, log, preflight_timeout):
            phases = tuple(Phase(name, False, False, False, False, "not run") for name in ("fresh", "resumed"))
            return Report("codex", version, phases)
        if api_key:
            env["CODEX_API_KEY"] = api_key

        fresh, thread_id, offset = _run_phase(codex, workspace, env, log, 0, timeout)
        resumed = Phase("resumed", True, False, False, False, "not run")
        if fresh.execution == "completed":
            resumed, _, _ = _run_phase(codex, workspace, env, log, offset, timeout, previous_thread=thread_id)
        return Report("codex", version, (fresh, resumed))
