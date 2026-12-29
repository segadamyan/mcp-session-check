# MCP Session Check

Check whether a fresh Codex session and its resumed session can both call the same MCP tool. The CLI reports configuration, initialization, tool discovery, and a fixture invocation whose nonce matches the one issued for that turn.

## Try the offline demo

Run the demo directly from GitHub with `uv`.

```bash
uvx --from git+https://github.com/segadamyan/mcp-session-check mcp-session-check demo
```

The demo shows a scripted fresh-session success and a resumed session with an unobserved call. It runs locally without Codex or an API key. From a checkout, use Python 3.11 or later.

```bash
python -m pip install .
mcp-session-check demo --format json
```

## Check the Codex CLI

On macOS or Linux, install the Codex CLI and set `CODEX_API_KEY` in your environment. The check falls back to `OPENAI_API_KEY` if `CODEX_API_KEY` is unset.

```bash
mcp-session-check check --format json
```

Both commands support Markdown and JSON reports. The live check allows 60 seconds per turn by default, configurable with `--timeout`.

```text
mcp-session-check demo [--format markdown|json]
mcp-session-check check [--codex PATH] [--model MODEL] [--timeout SECONDS] [--format markdown|json]
```

The check confirms Codex loaded the isolated fixture configuration before passing the key to its OpenAI provider. It uses up to two model turns in an empty temporary working directory and resumes the saved session with a new nonce. Machine-level Codex policies still apply. The test scope is the installed Codex CLI and its disposable fixture.

The report records whether the fixture received `initialize`, `tools/list`, and a `tools/call` with that turn’s nonce. **Unobserved** means the fixture recorded no matching call. The report contains the Codex version and phase outcomes and is ready to copy into an issue.

Each phase of a passing run shows an observed tool call and completed execution.

| Phase | Configuration | Initialization | Tool discovery | Tool call | Execution |
| --- | --- | --- | --- | --- | --- |
| Fresh session | Configured | Initialized | Listed | Observed | Completed |
| Resumed session | Configured | Initialized | Listed | Observed | Completed |

| `check` exit code | Meaning |
| --- | --- |
| `0` | Both phases completed and the fixture observed the expected tool call in each. |
| `1` | At least one phase was incomplete or its expected tool call was unobserved. |
| `2` | A prerequisite is missing or the command arguments are invalid. |
| `130` | The check was interrupted. |

## Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Run the optional integration test with the installed Codex CLI and a fake Responses server on loopback. It requires no API key or external model requests.

```bash
MCP_SESSION_CHECK_NATIVE=1 PYTHONPATH=src python3 -m unittest discover -s tests -p test_native_codex.py -v
```
