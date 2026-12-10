"""Turn one call into drafted plans. Plain code, no API cost.

Flow: caller ID lookup → ONE Claude extraction → name matching → ask the
coordinator only for missing details → build plans with the workflow code.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Callable, Optional

from ..intake.directory import Directory, Person
from ..intake.models import Call, Line
from ..models import Booking, NatureOfCall, OnCallLogEntry, Program, Session, Shift
from ..ports import LiveSchedule, Messaging, SchedulingSystem, SickBank
from ..workflows.booking_ended_early import EndedEarlyCall, plan_ended_early
from ..workflows.plan import Plan
from ..workflows.sick_call import plan_sick_call
from .extract import Extractor, Usage


@dataclass
class Systems:
    zc: SchedulingSystem
    live: LiveSchedule
    teams: Messaging
    sick_bank: SickBank
    directory: Directory
    ask: Callable[[str], str]          # ask the coordinator; "" = no answer
    min_gap_minutes: int = 30
    default_go_to: str = "87NV"


@dataclass
class Proposal:
    kind: str
    summary: str
    plan: Plan


@dataclass
class TriageResult:
    summary: str
    proposals: list[Proposal] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    usage: Optional[Usage] = None


# ---------- parsing coordinator answers ----------

def parse_time(s: Optional[str]) -> Optional[time]:
    """'7', '7:30', '19:30', '7pm', '7:30 am' → time. None if unparseable."""
    if not s:
        return None
    m = re.fullmatch(r"\s*(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)?\s*", s.lower())
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ap and ap.startswith("p") and h < 12:
        h += 12
    if ap and ap.startswith("a") and h == 12:
        h = 0
    return time(h, mi) if h < 24 and mi < 60 else None


def parse_date(s: Optional[str]) -> Optional[date]:
    try:
        return date.fromisoformat(s.strip()) if s else None
    except ValueError:
        return None


class MissingDetail(Exception):
    pass


class Triage:
    def __init__(self, extractor: Extractor, systems: Systems):
        self.ex, self.sys = extractor, systems

    def run(self, call: Call) -> TriageResult:
        if not (call.transcript or "").strip():
            return TriageResult("Empty transcript: nothing to do (no API call made).")

        callers = self.sys.directory.by_phone(call.caller_number)
        hint = ", ".join(f"{p.name} ({p.kind}, {p.program})" for p in callers) or None

        data, usage = self.ex.extract(call, hint)
        result = TriageResult(data["summary"], usage=usage)
        caller = callers[0] if len(callers) == 1 else None

        for req in data["requests"]:
            try:
                result.proposals.append(self._build(req, call, caller, data.get("caller_name")))
            except MissingDetail as e:
                result.skipped.append(f"{req['type']}: {e}. Handle by hand.")
        return result

    # ---------- helpers ----------

    def _need(self, value, question: str, parse=lambda s: s.strip() or None):
        """Use the extracted value, else ask the coordinator once."""
        if value is not None:
            return value
        got = parse(self.sys.ask(question) or "")
        if got is None:
            raise MissingDetail(f"missing: {question}")
        return got

    def _person(self, name: Optional[str], kind: str, fallback: Optional[Person], role: str) -> Person:
        if not name:
            if fallback and fallback.kind == kind:
                return fallback
            name = self._need(None, f"Which {role}?")
        hits = self.sys.directory.by_name(name, kind)
        if len(hits) == 1 or (hits and hits[0].name.lower() == name.lower()):
            return hits[0]
        if hits:
            opts = " / ".join(h.name for h in hits)
            pick = self.sys.ask(f"'{name}': which {role}? {opts}").strip().lower()
            for h in hits:
                if pick and pick in h.name.lower():
                    return h
        return Person(name, kind)  # not in directory: keep as heard, coordinator sees it in the plan

    def _build(self, r: dict, call: Call, caller: Optional[Person], caller_name: Optional[str]) -> Proposal:
        t = r["type"]
        if t == "sick_call":
            emp = self._person(r["employee"] or caller_name, "staff", caller, "employee")
            program = Program(self._need(r["program"] or emp.program or None, "Which program (WP/85NV/87NV/OR)?",
                                         lambda s: s.strip().upper() if s.strip().upper() in {p.value for p in Program} else None))
            shift = Shift(emp.name, program,
                          self._need(parse_date(r["date"]), "Shift date (YYYY-MM-DD)?", parse_date),
                          self._need(parse_time(r["start"]), "Shift start time?", parse_time),
                          self._need(parse_time(r["end"]), "Shift end time?", parse_time))
            plan = plan_sick_call(shift, call.received_at, self.sys.zc, self.sys.live, self.sys.teams, self.sys.sick_bank)
            if r["reason"]:
                plan.notes.append(f"Reason given: {r['reason']}")
            return Proposal("sick call", f"{emp.name} sick, {program.value} {shift.day} "
                            f"{shift.start:%H:%M}-{shift.end:%H:%M}", plan)

        if t in ("booking_ended_early", "client_cancelled"):
            worker = self._person(r["employee"] or caller_name, "staff", caller, "worker")
            client = self._person(r["client"], "client", None, "client")
            day = self._need(parse_date(r["date"]), "Booking date (YYYY-MM-DD)?", parse_date)
            session = Session(self._need(r["session"], "AM or PM booking?",
                                         lambda s: s.strip().upper() if s.strip().upper() in ("AM", "PM") else None))
            b_start = self._need(parse_time(r["booked_start"]), f"{client.name}'s booked start time?", parse_time)
            b_end = self._need(parse_time(r["booked_end"]), f"{client.name}'s booked end time?", parse_time)
            cancelled = (r["reason"] or "Client cancelled") if t == "client_cancelled" else None
            ended = parse_time(r["ended_at"]) or (b_start if cancelled else None)
            ended = self._need(ended, "When did the booking actually end?", parse_time)
            nxt = self._need(parse_time(r["next_start"]), f"When does {worker.name}'s next booking start?", parse_time)
            booking = Booking(client.name, session, day, b_start, b_end, worker.name)
            plan = plan_ended_early(EndedEarlyCall(worker.name, booking, ended, nxt, Program(self.sys.default_go_to),
                                                   cancelled), call.received_at, self.sys.zc, self.sys.min_gap_minutes)
            what = "cancelled" if cancelled else "ended early"
            return Proposal("booking ended early", f"{client.name} {session.value} {what} ({worker.name})", plan)

        # Workflow D: log only
        nature = {"booking_times_question": NatureOfCall.OR_CLIENT_LINE,
                  "shift_exchange": NatureOfCall.SHIFT_EXCHANGE}.get(t, NatureOfCall.OTHER)
        if call.line == Line.CLIENT:
            title, employee = "OR CT Line", None
        else:
            prog = r["program"] or (caller.program if caller else "") or "OR"
            title, employee = f"{prog} FLW", (caller.name if caller else r["employee"] or caller_name)
        follow = bool(r["follow_up"] or t == "care_concern")
        text = r["log_text"]
        if t == "care_concern" and "family" not in text.lower():
            text += " Tell the client's family and message the manager or nurse in Teams."
        entry = OnCallLogEntry(title=title, called_at=call.received_at, nature=nature, explanation=text,
                               employee=employee, follow_up=follow, closed=not follow)
        return Proposal(t.replace("_", " "), f"{title} / {nature.value}", Plan([], lambda done: [entry]))


def preview(plan: Plan) -> str:
    lines = [f"- note: {n}" for n in plan.notes]
    lines += [f"- step: {a.label}" for a in plan.actions]
    lines += [f"- On Call Log: {e.title} / {e.nature.value}: {e.explanation}"
              + (" [follow up]" if e.follow_up else "") for e in plan.build_log(plan.actions)]
    return "\n".join(lines)
