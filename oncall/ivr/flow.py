"""The keypad menu for sick calls. No telephony here, so it can be tested without a phone.

It only writes down what the caller reported. Whenever it is unsure, it hands the
caller to the coordinator.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Callable, Optional, Protocol

from ..intake.directory import normalize_phone
from ..models import Program, Shift
from .data import CsvShifts, Employee, Reports, starts_at

HANGUP, COORDINATOR = "hangup", "coordinator"
TRIES = 3
MAX_SHIFTS = 5

GREETING = ("You have reached the on call line. If someone is hurt or in danger, hang up and call 9 1 1. "
            "If you report a sick call, your details and a short message will be recorded, "
            "so the coordinator can arrange cover.")
MAIN_MENU = "To call in sick, press 1. For anything else, press 0, or stay on the line."
ASK_ID = "Enter your employee number, then press the pound key. To speak to the coordinator, press 0, then pound."
BAD_ID = "Sorry, that employee number was not found."
NO_SHIFTS = "I could not find any upcoming shifts for that employee number."
WHICH_SHIFT = "Which shift are you calling about?"
OTHER_SHIFT = "For a different shift, press 0."
CONFIRM = "To confirm that you are sick for this shift, press 1. To choose again, press 2."
ALREADY = "This shift has already been reported. To speak to the coordinator, press 0. Otherwise, you can hang up."
ASK_REASON = ("After the beep, say a short message for the coordinator, then press pound. "
              "You do not need to give medical details.")
DONE = "Thank you. Your sick call has been saved for the coordinator. Goodbye."
URGENT = "Your sick call has been saved. Because this shift starts soon, I will connect you to the coordinator now."
CONNECTING = "Please hold for the on call coordinator."
UNAVAILABLE = "The coordinator did not answer. Please hang up and call again in a few minutes."

FIXED_PROMPTS = [GREETING, MAIN_MENU, ASK_ID, BAD_ID, NO_SHIFTS, WHICH_SHIFT, OTHER_SHIFT, CONFIRM, ALREADY,
                 ASK_REASON, DONE, URGENT, CONNECTING, UNAVAILABLE]

PLACE = {Program.WP: "Willow Place", Program.NV85: "85 Neeve", Program.NV87: "87 Neeve", Program.OR: "Outreach"}


class Phone(Protocol):
    def say(self, text: str) -> None: ...
    def menu(self, texts: list[str]) -> str: ...        # one key, "" if nothing pressed
    def digits(self, text: str) -> str: ...             # keys before #
    def record(self, name: str) -> None: ...


def _clock(t: time) -> str:
    minutes = f":{t.minute:02d}" if t.minute else ""
    return f"{t.hour % 12 or 12}{minutes} {'AM' if t.hour < 12 else 'PM'}"


def speak_shift(s: Shift) -> str:
    return f"{s.day:%A}, {s.day:%B} {s.day.day}, {_clock(s.start)} to {_clock(s.end)}, {PLACE[s.program]}"


def shift_option(i: int, s: Shift) -> str:
    return f"Press {i} for {speak_shift(s)}."


def shift_chosen(s: Shift) -> str:
    return f"You chose {speak_shift(s)}."


class SickCallFlow:
    def __init__(self, staff: dict[str, Employee], shifts: CsvShifts, reports: Reports,
                 now: Callable[[], datetime] = datetime.now, urgent_hours: float = 4,
                 notify: Callable[[str], None] = print):
        self.staff, self.shifts, self.reports = staff, shifts, reports
        self.now, self.urgent_hours, self.notify = now, urgent_hours, notify

    def run(self, phone: Phone, caller: str, call_id: str) -> str:
        """Returns what the phone system does next: HANGUP or COORDINATOR."""
        result = self._run(phone, caller, call_id)
        if result == COORDINATOR:
            phone.say(CONNECTING)
        return result

    def _run(self, phone: Phone, caller: str, call_id: str) -> str:
        if phone.menu([GREETING, MAIN_MENU]) != "1":
            return COORDINATOR

        employee = self._identify(phone)
        if employee is None:
            return COORDINATOR
        options = self.shifts.upcoming(employee, self.now(), MAX_SHIFTS)
        if not options:
            phone.say(NO_SHIFTS)
            return COORDINATOR

        shift = self._choose(phone, options)
        if shift is None:
            return COORDINATOR
        if self.reports.already_reported(employee, shift):
            return COORDINATOR if phone.menu([ALREADY]) == "0" else HANGUP

        # Save before asking for the reason, so hanging up early does not lose the report.
        number = normalize_phone(caller)
        matches = bool(number) and number == employee.phone
        recording = f"{call_id}.wav"
        rid = self.reports.add(self.now(), caller, matches, employee, shift, recording)
        self.notify(f"NEW SICK CALL #{rid}: {employee.name}, {speak_shift(shift)}"
                    + ("" if matches else "  [caller's number does not match this employee]"))
        phone.say(ASK_REASON)
        phone.record(recording)

        if starts_at(shift) - self.now() < timedelta(hours=self.urgent_hours):
            phone.say(URGENT)
            return COORDINATOR
        phone.say(DONE)
        return HANGUP

    def _identify(self, phone: Phone) -> Optional[Employee]:
        for _ in range(TRIES):
            code = phone.digits(ASK_ID)
            if code == "0":
                return None
            if code in self.staff:
                return self.staff[code]
            phone.say(BAD_ID)
        return None

    def _choose(self, phone: Phone, options: list[Shift]) -> Optional[Shift]:
        texts = [WHICH_SHIFT, *(shift_option(i, s) for i, s in enumerate(options, 1)), OTHER_SHIFT]
        for _ in range(TRIES):
            key = phone.menu(texts)
            if key == "0":
                return None
            if not key or not 1 <= int(key) <= len(options):
                continue
            shift = options[int(key) - 1]
            answer = phone.menu([shift_chosen(shift), CONFIRM])
            if answer == "1":
                return shift
            if answer == "0":
                return None
        return None
