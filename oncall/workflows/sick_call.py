"""Workflow A: staff sick call."""
from __future__ import annotations

from datetime import datetime

from .. import rules
from ..models import NatureOfCall, OnCallLogEntry, Program, Shift
from ..ports import CallLog, LiveSchedule, Messaging, SchedulingSystem, SickBank
from .plan import Action, Plan, done_phrases


def log_title(program: Program) -> str:
    return f"{program.value} FLW"


def plan_sick_call(shift: Shift, called_at: datetime, zc: SchedulingSystem, live: LiveSchedule,
                   teams: Messaging, sick_bank: SickBank) -> Plan:
    notes: list[str] = []

    # Step 2: check the sick bank
    balance = sick_bank.balance(shift.employee)
    leave = rules.choose_sick_type(balance, shift)
    if balance is None:
        notes.append(f"{shift.employee} not found in the HR sick report; defaulting to {leave.value}. Check by hand.")
    else:
        notes.append(f"{balance.employee} ({balance.status}): {balance.hours_remaining:g} h sick remaining, "
                     f"shift is {shift.hours:g} h → {leave.value} (confirm rule against SOP)")

    subject = rules.urgent_shift_subject(shift)
    channel = rules.TEAMS_CHANNEL[shift.program]
    tags = rules.teams_to_tag(shift.program)

    actions = [
        Action(f"ZC: mark {shift.employee} unavailable ({leave.value}) for {subject.removeprefix('Urgent shift ')}",
               lambda: zc.mark_unavailable(shift, leave), "updated ZC"),
        Action("Live: move shift to the OPEN row", lambda: live.move_to_open(shift), "updated Live"),
        Action(f"Teams: post '{subject}' in {channel}",
               lambda: teams.post_urgent(channel, subject, rules.URGENT_BODY, tags), "Posted on Teams"),
    ]

    def build_log(done: list[Action]) -> list[OnCallLogEntry]:
        # Order the phrases the way the PDF example reads.
        order = ["Posted on Teams", "updated Live", "updated ZC"]
        phrases = sorted(done_phrases(done), key=order.index)
        return [OnCallLogEntry(
            title=log_title(shift.program),
            called_at=called_at,
            nature=NatureOfCall.SICK,
            employee=shift.employee,
            explanation=rules.sick_explanation(shift, phrases),
            follow_up=True,          # open until the shift is filled
            closed=False,
        )]

    return Plan(actions, build_log, notes)


def plan_fill_shift(shift: Shift, new_employee: str, thread_id: str, log_id: str,
                    zc: SchedulingSystem, live: LiveSchedule, teams: Messaging, call_log: CallLog) -> Plan:
    """Step 6: someone picked the shift up."""
    actions = [
        Action(f"ZC: assign shift to {new_employee}", lambda: zc.assign_shift(shift, new_employee)),
        Action(f"Live: move from OPEN onto {new_employee}'s row", lambda: live.fill_open(shift, new_employee)),
        Action("Teams: reply in thread", lambda: teams.reply(thread_id, rules.FILLED_REPLY)),
        Action("On Call Log: add update to the same entry",
               lambda: call_log.append_update(log_id, f"Shift picked up by {new_employee}. Updated ZC and Live.")),
    ]
    return Plan(actions, lambda done: [],
                notes=[f"Check {new_employee} can take it under the Rules and Seniority List (confirm)."])
