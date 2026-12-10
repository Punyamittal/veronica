"""Plan → approve → execute.

A workflow returns a Plan: a list of Actions plus a function that builds the
On Call Log entries from the actions that actually ran. The Runner decides
how much happens: dry-run (show only), confirm (ask per action), or auto.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from ..models import OnCallLogEntry
from ..ports import CallLog


@dataclass
class Action:
    label: str                              # shown to the coordinator
    run: Callable[[], object]
    done_phrase: Optional[str] = None       # goes into the log Explanation, e.g. "updated ZC"
    result: object = None
    done: bool = False


@dataclass
class Plan:
    actions: list[Action]
    build_log: Callable[[list[Action]], list[OnCallLogEntry]]
    notes: list[str] = field(default_factory=list)   # warnings / things to do by hand


class Runner:
    def __init__(self, call_log: CallLog, mode: str = "dry-run",
                 ask: Callable[[str], str] = input, out: Callable[[str], None] = print):
        if mode not in ("dry-run", "confirm", "auto"):
            raise ValueError(mode)
        self.call_log, self.mode, self.ask, self.out = call_log, mode, ask, out

    def run(self, plan: Plan) -> list[str]:
        for n in plan.notes:
            self.out(f"NOTE: {n}")
        for i, a in enumerate(plan.actions, 1):
            if self.mode == "dry-run":
                self.out(f"  [plan {i}] {a.label}")
                continue
            if self.mode == "confirm" and self.ask(f"  [{i}] {a.label}? [y/N] ").strip().lower() != "y":
                self.out("      skipped")
                continue
            a.result = a.run()
            a.done = True
            self.out("      done")

        entries = plan.build_log(plan.actions if self.mode == "dry-run" else [a for a in plan.actions if a.done])
        ids = []
        for e in entries:
            if self.mode == "dry-run":
                self.out(f"  [plan] On Call Log: {e.title} / {e.nature.value}: {e.explanation}")
            else:
                ids.append(self.call_log.create(e))
        return ids


def done_phrases(actions: list[Action]) -> list[str]:
    return [a.done_phrase for a in actions if a.done_phrase]
