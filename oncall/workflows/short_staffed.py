"""Workflow B: short-staffed, trim outreach bookings by the Wiggle Room rules."""
from __future__ import annotations

from datetime import datetime, time, timedelta

from .. import rules
from ..models import Booking, NatureOfCall, OnCallLogEntry
from ..ports import SchedulingSystem
from .plan import Action, Plan


def _add_minutes(t: time, minutes: int) -> time:
    return (datetime.combine(datetime.min, t) + timedelta(minutes=minutes)).time()


def plan_short_staffed(bookings: list[Booking], wiggle: list[rules.WiggleRoomRule], minutes_needed: int,
                       called_at: datetime, zc: SchedulingSystem,
                       cancel_reason: str = "Short staffed") -> Plan:
    trim = rules.plan_trim(bookings, wiggle, minutes_needed)
    notes = [f"Need {minutes_needed} min; plan frees {trim.minutes_freed} min."]
    if not trim.enough:
        notes.append("Not enough even after CANCEL 1 and CANCEL 2. DO NOT CANCEL clients were left alone. Escalate.")
    notes.append("Call every client whose booking changes, BEFORE executing (some also need an email).")
    trained = {r.client.lower() for r in wiggle if r.needs_trained_worker}

    actions: list[Action] = []
    for s in trim.steps:
        b = s.booking
        if s.action == "shorten":
            # Keep the start, pull the end in. CHECK the 'adjustments' note: some need the time moved instead.
            new_end = _add_minutes(b.start, s.new_minutes)
            label = (f"ZC: shorten {b.client} {b.session.value} {rules.fmt_range(b.start, b.end)} → "
                     f"{rules.fmt_range(b.start, new_end)} (saves {s.saves} min)"
                     + (f" [note: {s.note}]" if s.note else ""))
            actions.append(Action(label, lambda b=b, e=new_end: zc.edit_times(b, b.start, e),
                                  f"Shortened {b.client} {b.session.value} by {s.saves} min"))
        else:
            label = f"ZC: cancel {b.client} {b.session.value} ({s.note}, saves {s.saves} min)"
            actions.append(Action(label, lambda b=b: zc.cancel_shift(b, cancel_reason),
                                  f"Cancelled {b.client} {b.session.value} ({s.note})"))
        if b.client.lower() in trained:
            notes.append(f"{b.client} needs a trained worker: check OR Trained FLW, 2 Person Clients, Cross Trained Staff.")

    def build_log(done: list[Action]) -> list[OnCallLogEntry]:
        # PDF: log each change as a client booking entry.
        return [OnCallLogEntry(
            title="OR FLW", called_at=called_at, nature=NatureOfCall.CLIENT_BOOKING,
            explanation=f"Short staffed. {a.done_phrase}. Called client, updated ZC.",
        ) for a in done if a.done_phrase]

    return Plan(actions, build_log, notes)
