"""Interfaces the workflows depend on. Each external system gets one.

Workflows only see these Protocols, so swapping ZaqenCare's Playwright
adapter for an API adapter (once ZC ships one) changes no workflow code.
"""
from __future__ import annotations

from datetime import date, time
from typing import Optional, Protocol

from .models import Booking, LeaveType, OnCallLogEntry, Program, Shift, SickBalance, WiggleRoomRule


class SchedulingSystem(Protocol):
    """ZaqenCare (ZC)."""

    def mark_unavailable(self, shift: Shift, leave: LeaveType) -> None: ...
    def assign_shift(self, shift: Shift, employee: str) -> None: ...
    def add_shift(self, worker: str, client: str, day: date, start: time, end: time) -> None: ...
    def edit_times(self, booking: Booking, start: time, end: time) -> None: ...
    def cancel_shift(self, booking: Booking, reason: str) -> None: ...
    def list_bookings(self, day: date, program: Program) -> list[Booking]: ...


class LiveSchedule(Protocol):
    """Live schedule workbook on SharePoint."""

    def move_to_open(self, shift: Shift) -> None: ...
    def fill_open(self, shift: Shift, employee: str) -> None: ...


class Messaging(Protocol):
    """Microsoft Teams."""

    def post_urgent(self, channel: str, subject: str, body: str, tags: list[str]) -> str: ...
    def reply(self, thread_id: str, text: str) -> None: ...


class CallLog(Protocol):
    """SharePoint On Call Log list."""

    def create(self, entry: OnCallLogEntry) -> str: ...
    def append_update(self, entry_id: str, text: str) -> None: ...


class SickBank(Protocol):
    """HR's Sick, Seniority and Float report."""

    def balance(self, employee: str) -> Optional[SickBalance]: ...


class ReferenceGuide(Protocol):
    """On-call Schedule Reference Guide workbook."""

    def wiggle_room(self) -> list[WiggleRoomRule]: ...
