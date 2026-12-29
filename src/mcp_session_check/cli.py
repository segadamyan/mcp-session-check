"""Command line for offline examples and the Codex session check."""

import argparse
import math
import os
import shutil
import sys
from pathlib import Path

from .report import Phase, Report
from .runner import run_check


def _positive_seconds(value):
    try:
        seconds = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a positive number of seconds") from None
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("expected a positive number of seconds")
    return seconds


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check MCP tool calls in fresh and resumed Codex sessions.")
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="Print a scripted example without using Codex or a model.")
    check = commands.add_parser("check", help="Run two Codex turns with a synthetic MCP tool.")
    check.add_argument("--codex", default="codex", help="Codex CLI executable or path.")
    check.add_argument("--model", help="Model to use for both turns. Defaults to the Codex CLI default.")
    check.add_argument("--timeout", type=_positive_seconds, default=60, help="Timeout in seconds per turn (default: 60).")
    for command in (demo, check):
        command.add_argument("--format", choices=("markdown", "json"), default="markdown")
    args = parser.parse_args(argv)

    if args.command == "demo":
        report = Report("demo", "Scripted example", (
            Phase("fresh", True, True, True, True, "completed"),
            Phase("resumed", True, True, True, False, "completed"),
        ))
    else:
        api_key = os.environ.get("CODEX_API_KEY") or os.environ.get("OPENAI_API_KEY")
        if not api_key:
            print("Set CODEX_API_KEY or OPENAI_API_KEY to run the Codex check.", file=sys.stderr)
            return 2
        codex = shutil.which(os.path.expanduser(args.codex))
        if not codex:
            print("Codex CLI executable not found. Use --codex to set its path.", file=sys.stderr)
            return 2
        try:
            report = run_check(str(Path(codex).resolve()), args.model, args.timeout, api_key)
        except KeyboardInterrupt:
            print("Codex check interrupted.", file=sys.stderr)
            return 130
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        except OSError:
            print("Could not launch Codex or create the temporary check workspace.", file=sys.stderr)
            return 2

    print(report.to_json() if args.format == "json" else report.to_markdown())
    return 0 if args.command == "demo" or report.ok else 1
