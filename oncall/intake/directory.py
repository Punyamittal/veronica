"""Caller recognition: match a phone number or a spoken name to staff / clients.

Reads two CSV files exported from ZC or HR (kept out of git):
  staff.csv    name,phone,program,status
  clients.csv  name,phone,program
"""
from __future__ import annotations

import csv
import difflib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


def normalize_phone(raw: Optional[str]) -> str:
    digits = re.sub(r"\D", "", raw or "")
    return digits[-10:]  # compare on the last 10 digits (North American numbers)


@dataclass(frozen=True)
class Person:
    name: str
    kind: str            # "staff" or "client"
    phone: str = ""
    program: str = ""
    status: str = ""     # staff: FT / PT / Casual


class Directory:
    def __init__(self, people: list[Person]):
        self.people = people

    @classmethod
    def from_csv(cls, staff_csv: Optional[Path], clients_csv: Optional[Path]) -> "Directory":
        people: list[Person] = []
        for path, kind in ((staff_csv, "staff"), (clients_csv, "client")):
            if path and path.exists():
                with open(path, newline="", encoding="utf-8-sig") as f:
                    for r in csv.DictReader(f):
                        if r.get("name"):
                            people.append(Person(r["name"].strip(), kind, normalize_phone(r.get("phone")),
                                                 (r.get("program") or "").strip(), (r.get("status") or "").strip()))
        return cls(people)

    def by_phone(self, phone: Optional[str]) -> list[Person]:
        p = normalize_phone(phone)
        return [x for x in self.people if p and x.phone == p]

    def by_name(self, name: str, kind: Optional[str] = None, limit: int = 3) -> list[Person]:
        """Fuzzy match: transcripts often misspell names."""
        pool = [x for x in self.people if kind is None or x.kind == kind]
        names = {x.name.lower(): x for x in pool}
        hits = difflib.get_close_matches(name.lower(), list(names), n=limit, cutoff=0.6)
        # also accept first-name-only / last-name-only mentions
        part = [x for x in pool if name.lower() in x.name.lower().split()]
        out = [names[h] for h in hits] + [x for x in part if x.name.lower() not in hits]
        return out[:limit]
