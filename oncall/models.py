"""Domain types for the on-call workflows (see the On-Call Workflow PDF)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time
from enum import Enum
from typing import Optional


class Program(str, Enum):
    WP = "WP"        # Willow Place
    NV85 = "85NV"    # 85 Neeve
    NV87 = "87NV"    # 87 Neeve
    OR = "OR"        # Outreach


class LeaveType(str, Enum):
    SICK_PAID = "Sick Paid"
    SICK_UNPAID = "Sick Unpaid"


class NatureOfCall(str, Enum):
    SICK = "Sick"
    OTHER = "Other"
    CLIENT_BOOKING = "client booking"
    CLIENT_CANCELLED = "Client cancelled"
    OR_CLIENT_LINE = "OR Client Line"
    SHIFT_EXCHANGE = "Shift Exchange"


class Session(str, Enum):
    AM = "AM"
    PM = "PM"


class CancelPriority(str, Enum):
    """Order from the Reference Guide's OR Wiggle Room tab."""
    CANCEL_1 = "CANCEL 1"
    CANCEL_2 = "CANCEL 2"
    DO_NOT_CANCEL = "DO NOT CANCEL"


def _minutes(start: time, end: time) -> int:
    return (end.hour * 60 + end.minute) - (start.hour * 60 + start.minute)


@dataclass(frozen=True)
class Shift:
    employee: str
    program: Program
    day: date
    start: time
    end: time

    @property
    def hours(self) -> float:
        return _minutes(self.start, self.end) % (24 * 60) / 60   # overnight shifts end the next day


@dataclass(frozen=True)
class Booking:
    """An outreach client booking as shown in ZaqenCare's Daily Schedule."""
    client: str
    session: Session
    day: date
    start: time
    end: time
    worker: Optional[str] = None
    booking_id: Optional[str] = None  # whatever ZC exposes to find it again

    @property
    def minutes(self) -> int:
        return _minutes(self.start, self.end)


@dataclass(frozen=True)
class SickBalance:
    employee: str
    status: str               # FT, PT or Casual
    hours_remaining: float


@dataclass(frozen=True)
class WiggleRoomRule:
    """One client/session row from the OR Wiggle Room tab."""
    client: str
    session: Session
    can_shorten_to: Optional[int]          # minutes; None = cannot shorten
    adjustments: str = ""                  # e.g. "not before 8:15 am"
    priority: Optional[CancelPriority] = None
    needs_trained_worker: bool = False     # client name shown in red


@dataclass
class OnCallLogEntry:
    """Fields from the On Call Log field guide (SharePoint list)."""
    title: str                              # e.g. "WP FLW", "OR CT Line"
    called_at: datetime
    nature: NatureOfCall
    explanation: str
    employee: Optional[str] = None          # blank for client calls
    follow_up: bool = False
    closed: bool = True
    time_spent_minutes: Optional[int] = None
    client_name: Optional[str] = None       # client booking calls only
    booking_session: Optional[Session] = None
    booking_length_hours: Optional[float] = None
    time_leftover_minutes: Optional[int] = None
    updates: list[str] = field(default_factory=list)
