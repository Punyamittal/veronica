"""Who can call in, what shifts they have, and the sick calls they report."""
from __future__ import annotations

import csv
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Optional

from ..intake.directory import normalize_phone
from ..models import Program, Shift


@dataclass(frozen=True)
class Employee:
    employee_id: str
    name: str
    phone: str = ""


def load_staff(path: Path) -> dict[str, Employee]:
    """STAFF_CSV, plus an employee_id column (the number typed on the keypad)."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if (r.get("employee_id") or "").strip()]
    if not rows:
        raise ValueError(f"{path} has no rows with an employee_id")
    return {r["employee_id"].strip(): Employee(r["employee_id"].strip(), r["name"].strip(),
                                               normalize_phone(r.get("phone"))) for r in rows}


class CsvShifts:
    """SHIFTS_CSV: employee_id,program,date,start,end. Re-read on every call, so a fresh export is picked up."""

    def __init__(self, path: Path):
        self.path = path

    def upcoming(self, employee: Employee, now: datetime, limit: int) -> list[Shift]:
        out = []
        with open(self.path, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                if r["employee_id"].strip() != employee.employee_id:
                    continue
                s = Shift(employee.name, Program(r["program"].strip()), date.fromisoformat(r["date"].strip()),
                          time.fromisoformat(r["start"].strip()), time.fromisoformat(r["end"].strip()))
                if starts_at(s) + timedelta(hours=s.hours) > now:
                    out.append(s)
        return sorted(out, key=starts_at)[:limit]


def starts_at(s: Shift) -> datetime:
    return datetime.combine(s.day, s.start)


@dataclass(frozen=True)
class Report:
    id: int
    called_at: datetime
    caller_number: str
    number_matches: bool
    shift: Shift
    recording: str            # file name; the file may be missing if the caller hung up
    reason: Optional[str]     # transcript


class Reports:
    """Status is new, handled or dismissed."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._run("""CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY, called_at TEXT, caller_number TEXT, number_matches INTEGER,
            employee_id TEXT, employee TEXT, program TEXT, day TEXT, start TEXT, "end" TEXT,
            recording TEXT, reason TEXT, status TEXT DEFAULT 'new')""")

    def _run(self, sql: str, args: tuple = ()):
        with closing(sqlite3.connect(self.path)) as db, db:
            cur = db.execute(sql, args)
            return cur.fetchall() if cur.description else cur.lastrowid

    def add(self, called_at: datetime, caller: str, matches: bool, employee: Employee, s: Shift, recording: str) -> int:
        return self._run(
            'INSERT INTO reports (called_at, caller_number, number_matches, employee_id, employee, program, day, '
            'start, "end", recording) VALUES (?,?,?,?,?,?,?,?,?,?)',
            (called_at.isoformat(), caller, int(matches), employee.employee_id, s.employee, s.program.value,
             s.day.isoformat(), s.start.isoformat(), s.end.isoformat(), recording))

    def already_reported(self, employee: Employee, s: Shift) -> bool:
        return bool(self._run("SELECT 1 FROM reports WHERE employee_id=? AND program=? AND day=? AND start=? "
                              "AND status<>'dismissed'",
                              (employee.employee_id, s.program.value, s.day.isoformat(), s.start.isoformat())))

    def new(self) -> list[Report]:
        rows = self._run('SELECT id, called_at, caller_number, number_matches, employee, program, day, start, "end", '
                         "recording, reason FROM reports WHERE status='new' ORDER BY day, start")
        return [Report(r[0], datetime.fromisoformat(r[1]), r[2], bool(r[3]),
                       Shift(r[4], Program(r[5]), date.fromisoformat(r[6]), time.fromisoformat(r[7]),
                             time.fromisoformat(r[8])), r[9], r[10]) for r in rows]

    def set_reason(self, report_id: int, text: str) -> None:
        self._run("UPDATE reports SET reason=? WHERE id=?", (text, report_id))

    def set_status(self, report_id: int, status: str) -> None:
        self._run("UPDATE reports SET status=? WHERE id=?", (status, report_id))


def write_demo(folder: Path, now: datetime) -> tuple[Path, Path]:
    """Made-up staff and shifts, dated from today."""
    folder.mkdir(parents=True, exist_ok=True)
    staff, shifts = folder / "staff.csv", folder / "shifts.csv"
    staff.write_text("employee_id,name,phone,program,status\n"
                     "1001,Jane Example,4165550101,WP,FT\n"
                     "1002,Sam Sample,4165550102,87NV,PT\n"
                     "1003,Alex Noshift,4165550103,OR,Casual\n", encoding="utf-8")
    soon = now + timedelta(hours=2)
    rows = [("1001", "WP", now.date() + timedelta(days=1), "07:00", "12:00"),
            ("1001", "WP", now.date() + timedelta(days=2), "07:00", "15:00"),
            ("1001", "85NV", now.date() + timedelta(days=4), "23:00", "07:00"),
            ("1002", "87NV", soon.date(), f"{soon:%H:00}", f"{soon + timedelta(hours=5):%H:00}")]
    shifts.write_text("employee_id,program,date,start,end\n"
                      + "".join(",".join(map(str, r)) + "\n" for r in rows), encoding="utf-8")
    return staff, shifts
