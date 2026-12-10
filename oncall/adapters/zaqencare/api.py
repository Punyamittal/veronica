"""ZaqenCare via its API: placeholder until ZC ships one.

Implement the same methods as ZaqenCareBrowser (ports.SchedulingSystem),
then set ZC_BACKEND=api. No workflow code needs to change.
"""
from __future__ import annotations

from datetime import date, time

from ...config import Settings
from ...models import Booking, LeaveType, Program, Shift

_MSG = "ZaqenCare has no API yet; use ZC_BACKEND=browser."


class ZaqenCareAPI:
    def __init__(self, settings: Settings):
        self.s = settings

    def __enter__(self) -> "ZaqenCareAPI":
        return self

    def __exit__(self, *exc) -> None:
        pass

    def mark_unavailable(self, shift: Shift, leave: LeaveType) -> None:
        raise NotImplementedError(_MSG)

    def assign_shift(self, shift: Shift, employee: str) -> None:
        raise NotImplementedError(_MSG)

    def add_shift(self, worker: str, client: str, day: date, start: time, end: time) -> None:
        raise NotImplementedError(_MSG)

    def edit_times(self, booking: Booking, start: time, end: time) -> None:
        raise NotImplementedError(_MSG)

    def cancel_shift(self, booking: Booking, reason: str) -> None:
        raise NotImplementedError(_MSG)

    def list_bookings(self, day: date, program: Program) -> list[Booking]:
        raise NotImplementedError(_MSG)
