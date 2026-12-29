"""Shareable summaries of sanitized session check results."""

import json
from dataclasses import dataclass


@dataclass(frozen=True)
class Phase:
    name: str
    configured: bool
    initialized: bool
    listed: bool
    observed: bool
    execution: str


@dataclass(frozen=True)
class Report:
    mode: str
    runtime: str
    phases: tuple[Phase, ...]

    @property
    def ok(self) -> bool:
        return (
            len(self.phases) == 2
            and {phase.name for phase in self.phases} == {"fresh", "resumed"}
            and all(phase.observed and phase.execution == "completed" for phase in self.phases)
        )

    def to_json(self) -> str:
        return json.dumps({
            "mode": self.mode,
            "runtime": self.runtime,
            "ok": self.ok,
            "phases": [
                {
                    "name": phase.name,
                    "configured": phase.configured,
                    "initialized": phase.initialized,
                    "listed": phase.listed,
                    "observed": phase.observed,
                    "execution": phase.execution,
                }
                for phase in self.phases
            ],
        }, indent=2)

    def to_markdown(self) -> str:
        outcome = "Passed" if self.ok else "Incomplete"
        lines = [
            "# MCP session check",
            "",
            f"**{self.mode.capitalize()} mode** · Runtime **{self.runtime}** · **{outcome}**",
            "",
            "| Phase | Configuration | Initialization | Tool discovery | Tool call | Execution |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for phase in self.phases:
            columns = (
                f"{phase.name.capitalize()} session",
                "Configured" if phase.configured else "Not configured",
                "Initialized" if phase.initialized else "Not initialized",
                "Listed" if phase.listed else "Not listed",
                "Observed" if phase.observed else "Unobserved",
                phase.execution.capitalize(),
            )
            lines.append("| " + " | ".join(columns) + " |")
        return "\n".join(lines)
