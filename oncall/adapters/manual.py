"""Stand-in adapters for Teams, Live and the On Call Log.

Until Microsoft Graph access is set up, these print exactly what the
coordinator should do or paste, so the workflows are useful from day one.
Swap them for Graph-backed classes later; the workflows won't change.
"""
from __future__ import annotations

import itertools
from typing import Callable

from ..models import LeaveType, OnCallLogEntry, Shift
from ..rules import fmt_day, fmt_range

Out = Callable[[str], None]


class ManualZC:
    """For sick calls, until ZC can be driven reliably."""

    def __init__(self, out: Out = print):
        self.out = out

    def mark_unavailable(self, shift: Shift, leave: LeaveType) -> None:
        self.out(f"[ZC] Mark {shift.employee} unavailable ({leave.value}) for {fmt_day(shift.day)} "
                 f"{fmt_range(shift.start, shift.end)} {shift.program.value}")


class ManualTeams:
    def __init__(self, out: Out = print):
        self.out = out
        self._ids = itertools.count(1)

    def post_urgent(self, channel: str, subject: str, body: str, tags: list[str]) -> str:
        self.out(f"[Teams] New post in '{channel}' (flag Important)\n"
                 f"        Subject: {subject}\n"
                 f"        Tag: {', '.join(tags)}\n"
                 f"        Body: {body}")
        return f"manual-thread-{next(self._ids)}"

    def reply(self, thread_id: str, text: str) -> None:
        self.out(f"[Teams] Reply in the thread: {text}")


class ManualLive:
    def __init__(self, out: Out = print):
        self.out = out

    def move_to_open(self, shift: Shift) -> None:
        self.out(f"[Live] {shift.program.value} tab: mark {shift.employee}'s cell for "
                 f"{fmt_day(shift.day)} {fmt_range(shift.start, shift.end)}; put the shift in the yellow OPEN row")

    def fill_open(self, shift: Shift, employee: str) -> None:
        self.out(f"[Live] {shift.program.value} tab: move {fmt_range(shift.start, shift.end)} "
                 f"{fmt_day(shift.day)} from OPEN onto {employee}'s row")


class ManualCallLog:
    def __init__(self, out: Out = print):
        self.out = out
        self._ids = itertools.count(1)

    def create(self, entry: OnCallLogEntry) -> str:
        lines = [
            "[On Call Log] New entry (Scheduling site → On Call Log → New):",
            f"        Title: {entry.title}",
            f"        Date / Time of Call: {entry.called_at:%b %d, %Y %H:%M}",
            f"        Employee Calling In: {entry.employee or ''}",
            f"        Nature of Call: {entry.nature.value}",
            f"        Explanation: {entry.explanation}",
            f"        Follow up: {'Yes' if entry.follow_up else 'No'}",
            f"        Status: {'Closed' if entry.closed else 'Open'}",
            f"        Time Spent: {entry.time_spent_minutes or ''}",
        ]
        if entry.client_name:
            lines += [
                f"        Client Name: {entry.client_name}",
                f"        Booking Information: {entry.booking_session.value if entry.booking_session else ''}",
                f"        Length of Booking: {entry.booking_length_hours or ''}",
                f"        Time Leftover: {entry.time_leftover_minutes or ''}",
            ]
        self.out("\n".join(lines))
        return f"manual-log-{next(self._ids)}"

    def append_update(self, entry_id: str, text: str) -> None:
        self.out(f"[On Call Log] Add to the same entry: {text}")
