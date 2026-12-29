# MCP Session Check

**Did Codex call the tool after resume?** Check whether the installed Codex CLI can call a disposable Model Context Protocol (MCP) fixture before and after resuming a session. The fixture records the call independently of the model's reply.

[Try the browser demo](https://segadamyan.github.io/mcp-session-check/) · [Get v0.1.0](https://github.com/segadamyan/mcp-session-check/releases/tag/v0.1.0) · [Report a result](https://github.com/segadamyan/mcp-session-check/issues/new?template=session-result.yml)

| Recorded scenario | Fresh session | Resumed session | Result |
| --- | --- | --- | --- |
| [Both calls recorded](docs/evidence/verified.json) | Observed | Observed | Passed |
| [Resumed call unobserved](docs/evidence/unobserved.json) | Observed | Unobserved | Incomplete |

These reports came from the native Codex CLI on macOS with a synthetic model on loopback. In the second case, the resumed turn completed and the model claimed it called the tool. The fixture recorded no matching call. [Reproduction test](tests/test_native_codex.py)

## Run the offline demo

```bash
uvx --from git+https://github.com/segadamyan/mcp-session-check@v0.1.0 mcp-session-check demo
```

This prints a scripted sample. It uses no model or API key. The first install downloads the package and its build dependencies. From a checkout, Python 3.11 or later can also install it with `python -m pip install .`.

## Check your Codex CLI

Use macOS or Linux with Codex CLI installed. Set `CODEX_API_KEY` in your environment, or use `OPENAI_API_KEY`.

```bash
uvx --from git+https://github.com/segadamyan/mcp-session-check@v0.1.0 mcp-session-check check
```

Use `--format json` for automation, `--codex PATH` to select an executable, `--model MODEL` to pin the model, or `--timeout SECONDS` to override the 60-second timeout per turn.

The check runs in an empty temporary workspace with an isolated Codex profile. It tests session startup and resume with the bundled `verify_fixture` tool. It uses up to two turns with OpenAI and applies machine-level Codex policy. The report covers this fixture, so any findings are specific to the tested CLI and session conditions.

| Report field | Evidence |
| --- | --- |
| Configuration | Codex recognized the enabled fixture in `mcp list`. |
| Initialization | The fixture received `initialize`. |
| Tool discovery | The fixture received `tools/list`. |
| Tool call | The fixture recorded `tools/call` with the nonce issued for that turn. |
| Execution | The CLI completed, failed, timed out, or the phase was skipped. |

**Unobserved** means the fixture recorded no matching call. Check the other columns to see which stages were observed. Reports contain only the version and stage outcomes, and can be copied into an issue.

`check` exits `0` when both turns complete with observed calls, `1` for an incomplete check, `2` for missing prerequisites or invalid arguments, and `130` on interruption.

## Reproduce the results

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
MCP_SESSION_CHECK_NATIVE=1 PYTHONPATH=src python3 -m unittest discover -s tests -p test_native_codex.py -v
```

The first command runs the offline suite. The second runs the installed Codex CLI against a loopback Responses fixture. The sample reports were recorded with `codex-cli 0.180.0-alpha.5.1`.
