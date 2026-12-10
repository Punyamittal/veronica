"""Pure business rules from the PDF. No I/O here, so it is easy to test.

Rules the PDF marks "(confirm)" are flagged with CONFIRM below; check them
against the ON-CALL SOP before relying on them.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time
from typing import Iterable, Optional

from .models import (
    Booking, CancelPriority, LeaveType, Program, Shift, SickBalance, WiggleRoomRule,
)

TEAMS_CHANNEL = {
    Program.WP: "WP Team",
    Program.NV85: "85 Neeve Team",
    Program.NV87: "87 Neeve Team",
    Program.OR: "OR Team",
}

# The PDF's example tags all three residential teams on a WP post.
RESIDENTIAL_TEAMS = [TEAMS_CHANNEL[Program.WP], TEAMS_CHANNEL[Program.NV87], TEAMS_CHANNEL[Program.NV85]]

# Client name used for the "Go to WP / Go to 87" tile. 87NV is from the PDF;
# the WP one is a guess (CONFIRM the exact ZC client name).
STAFF_OFFICE = {
    Program.NV87: "87NV Staff Office",
    Program.WP: "WP Staff Office",
}

URGENT_BODY = "If anyone can work this shift, please call on call. Thanks."
FILLED_REPLY = "You have been added to ZC, please check."


# ---------- formatting ----------

def fmt_hour(t: time) -> str:
    """07:00 -> '7', 12:30 -> '12:30' (the style used in the log and Teams)."""
    h = t.hour % 12 or 12
    return f"{h}:{t.minute:02d}" if t.minute else str(h)


def fmt_range(start: time, end: time) -> str:
    return f"{fmt_hour(start)}-{fmt_hour(end)}"


def fmt_day(d: date, with_year: bool = True) -> str:
    s = f"{d.strftime('%b')} {d.day}"
    return f"{s}, {d.year}" if with_year else s


# ---------- Workflow A: sick call ----------

def choose_sick_type(balance: Optional[SickBalance], shift: Shift) -> LeaveType:
    """Sick Paid if remaining hours cover the shift, else Sick Unpaid. CONFIRM."""
    if balance is not None and balance.hours_remaining >= shift.hours:
        return LeaveType.SICK_PAID
    return LeaveType.SICK_UNPAID


def urgent_shift_subject(shift: Shift) -> str:
    return f"Urgent shift {fmt_range(shift.start, shift.end)} {shift.program.value} {fmt_day(shift.day)}"


def teams_to_tag(program: Program) -> list[str]:
    if program == Program.OR:
        return [TEAMS_CHANNEL[Program.OR]]
    return list(RESIDENTIAL_TEAMS)


def sick_explanation(shift: Shift, done: Iterable[str]) -> str:
    base = (f"Called in sick for {fmt_day(shift.day, with_year=False)} "
            f"{fmt_range(shift.start, shift.end)} {shift.program.value} shift.")
    done = list(done)
    return f"{base} {_join_done(done)}" if done else base


def _join_done(done: list[str]) -> str:
    # e.g. ["Posted on Teams", "updated Live", "updated ZC"] -> "Posted on Teams, updated Live and ZC."
    if len(done) == 1:
        return done[0] + "."
    last = done[-1]
    if last.startswith("updated ") and done[-2].startswith("updated "):
        last = last.removeprefix("updated ")
    return ", ".join(done[:-1]) + " and " + last + "."


# ---------- Workflow C: booking ended early ----------

DEFAULT_MIN_GAP_MINUTES = 30  # CONFIRM: the PDF leaves the minimum open


def gap_minutes(ended_at: time, next_start: time) -> int:
    return max(0, (next_start.hour * 60 + next_start.minute) - (ended_at.hour * 60 + ended_at.minute))


def suggest_program_tile(gap: int, program: Program, min_gap: int = DEFAULT_MIN_GAP_MINUTES) -> Optional[str]:
    """Return the staff-office client to add as a tile, or None if the gap is too short."""
    if gap < min_gap:
        return None
    return STAFF_OFFICE.get(program)


def ended_early_explanation(minutes_early: int, staff_office: Optional[str]) -> str:
    s = f"Booking done {minutes_early} minutes early."
    if staff_office:
        s += f" Added {staff_office}."
    return s


# ---------- Workflow B: trim outreach bookings ----------

@dataclass(frozen=True)
class TrimStep:
    action: str          # "shorten" or "cancel"
    booking: Booking
    new_minutes: int     # 0 when cancelled
    saves: int
    note: str = ""


@dataclass
class TrimPlan:
    steps: list[TrimStep]
    minutes_needed: int

    @property
    def minutes_freed(self) -> int:
        return sum(s.saves for s in self.steps)

    @property
    def enough(self) -> bool:
        return self.minutes_freed >= self.minutes_needed


def plan_trim(bookings: list[Booking], rules: list[WiggleRoomRule], minutes_needed: int) -> TrimPlan:
    """Shorten first, then cancel all CANCEL 1 before any CANCEL 2. Never cancel DO NOT CANCEL.

    Every step in the plan means a phone call to the client (the Wiggle Room
    headers say to call clients about every booking change).
    """
    by_key = {(r.client.strip().lower(), r.session): r for r in rules}

    def rule_for(b: Booking) -> Optional[WiggleRoomRule]:
        return by_key.get((b.client.strip().lower(), b.session))

    steps: dict[Booking, TrimStep] = {}

    # 1. shorten, biggest saving first
    shortenable = []
    for b in bookings:
        r = rule_for(b)
        if r and r.can_shorten_to is not None and r.can_shorten_to < b.minutes:
            shortenable.append((b.minutes - r.can_shorten_to, b, r))
    for saves, b, r in sorted(shortenable, key=lambda x: -x[0]):
        if sum(s.saves for s in steps.values()) >= minutes_needed:
            break
        steps[b] = TrimStep("shorten", b, r.can_shorten_to, saves, r.adjustments)

    # 2. cancel in order
    for prio in (CancelPriority.CANCEL_1, CancelPriority.CANCEL_2):
        for b in bookings:
            if sum(s.saves for s in steps.values()) >= minutes_needed:
                break
            r = rule_for(b)
            if not r or r.priority != prio:
                continue
            steps[b] = TrimStep("cancel", b, 0, b.minutes, prio.value)

    return TrimPlan(list(steps.values()), minutes_needed)
