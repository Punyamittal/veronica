"""Workflow C: booking ended early or client cancelled."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time
from typing import Optional

from .. import rules
from ..models import Booking, NatureOfCall, OnCallLogEntry, Program
from ..ports import SchedulingSystem
from .plan import Action, Plan


@dataclass(frozen=True)
class EndedEarlyCall:
    worker: str
    booking: Booking             # the scheduled booking (start/end as booked)
    ended_at: time               # when it actually ended
    next_start: time             # worker's next booking
    go_to: Program               # WP or 87NV
    cancelled_reason: Optional[str] = None   # set if the client cancelled / not home


def plan_ended_early(call: EndedEarlyCall, called_at: datetime, zc: SchedulingSystem,
                     min_gap: int = rules.DEFAULT_MIN_GAP_MINUTES) -> Plan:
    b = call.booking
    notes: list[str] = []
    actions: list[Action] = []

    gap = rules.gap_minutes(call.ended_at, call.next_start)
    office = rules.suggest_program_tile(gap, call.go_to, min_gap)
    if office is None:
        notes.append(f"Gap is {gap} min (< {min_gap}); no program tile suggested.")
    else:
        actions.append(Action(
            f"ZC: add shift for {call.worker}: {office} {rules.fmt_range(call.ended_at, call.next_start)}",
            lambda: zc.add_shift(call.worker, office, b.day, call.ended_at, call.next_start),
            f"Added {office}"))

    if call.cancelled_reason:
        actions.append(Action(f"ZC: cancel {b.client} {b.session.value} booking ({call.cancelled_reason})",
                              lambda: zc.cancel_shift(b, call.cancelled_reason), "Cancelled in ZC"))
        notes.append("If the worker could not clock in, Manual Clock In is under Supervisor Attendance Override (confirm when to use it).")

    leftover = rules.gap_minutes(call.ended_at, b.end)

    def build_log(done: list[Action]) -> list[OnCallLogEntry]:
        added = next((a.done_phrase for a in done if a.done_phrase and a.done_phrase.startswith("Added")), None)
        if call.cancelled_reason:
            expl = f"Client cancelled: {call.cancelled_reason}."
            if added:
                expl += f" {added}."
        else:
            expl = rules.ended_early_explanation(leftover, added.removeprefix("Added ") if added else None)
        return [OnCallLogEntry(
            title="OR FLW",
            called_at=called_at,
            nature=NatureOfCall.CLIENT_CANCELLED if call.cancelled_reason else NatureOfCall.CLIENT_BOOKING,
            employee=call.worker,
            explanation=expl,
            client_name=b.client,
            booking_session=b.session,
            booking_length_hours=round(b.minutes / 60, 2),
            time_leftover_minutes=leftover,
        )]

    return Plan(actions, build_log, notes)
