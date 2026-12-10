"""Readers for the two Excel workbooks (local copies, e.g. synced from SharePoint/Outlook).

Header names are matched loosely because we have only seen these sheets in a
screen recording. Check them against the real files (see tests for the
layout assumed).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from openpyxl import load_workbook

from ..models import CancelPriority, Session, SickBalance, WiggleRoomRule


def _norm(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip().lower()


def _find_header(ws, must_contain: str, max_rows: int = 15) -> tuple[int, dict[str, int]]:
    for r in range(1, max_rows + 1):
        headers = {_norm(c.value): c.column for c in ws[r] if c.value is not None}
        if any(must_contain in h for h in headers):
            return r, headers
    raise ValueError(f"No header row containing {must_contain!r} in sheet {ws.title!r}")


def _col(headers: dict[str, int], *needles: str) -> Optional[int]:
    for h, c in headers.items():
        if all(n in h for n in needles):
            return c
    return None


class HRSickReport:
    """Sick, Seniority and Float report → Sick Entitlement tab. Implements ports.SickBank."""

    SHEET = "Sick Entitlement"

    def __init__(self, path: Path):
        self.path = path
        self._cache: Optional[dict[str, SickBalance]] = None

    def _load(self) -> dict[str, SickBalance]:
        wb = load_workbook(self.path, data_only=True, read_only=False)
        ws = wb[self.SHEET]
        hdr_row, headers = _find_header(ws, "sick remaining")
        name_c = _col(headers, "name") or _col(headers, "employee")
        status_c = _col(headers, "status")
        rem_c = _col(headers, "sick remaining")
        if not (name_c and rem_c):
            raise ValueError("Sick Entitlement tab: could not find name / Sick Remaining columns")
        out: dict[str, SickBalance] = {}
        for row in ws.iter_rows(min_row=hdr_row + 1):
            name = row[name_c - 1].value
            if not name:
                continue
            try:
                hours = float(row[rem_c - 1].value or 0)
            except (TypeError, ValueError):
                continue
            status = str(row[status_c - 1].value or "") if status_c else ""
            out[_norm(name)] = SickBalance(str(name).strip(), status, hours)
        return out

    def balance(self, employee: str) -> Optional[SickBalance]:
        if self._cache is None:
            self._cache = self._load()
        return self._cache.get(_norm(employee))


def _is_red(cell) -> bool:
    color = getattr(getattr(cell, "font", None), "color", None)
    rgb = getattr(color, "rgb", None)
    return isinstance(rgb, str) and rgb.upper().endswith("FF0000")


def _priority(text: str) -> Optional[CancelPriority]:
    t = text.upper()
    if "DO NOT CANCEL" in t:
        return CancelPriority.DO_NOT_CANCEL
    if "CANCEL 2" in t:
        return CancelPriority.CANCEL_2
    if "CANCEL 1" in t:
        return CancelPriority.CANCEL_1
    return None


def _int_or_none(v) -> Optional[int]:
    m = re.search(r"\d+", str(v or ""))
    return int(m.group()) if m else None


class ReferenceGuideWorkbook:
    """On-call Schedule Reference Guide → OR Wiggle Room tab. Implements ports.ReferenceGuide.

    Assumed layout: one row per client, a "Client" column, then for each of AM
    and PM a "... Can shorten to (minutes)" column and an "... Adjustments you
    can make" column. The cancel priority (CANCEL 1 / CANCEL 2 / DO NOT
    CANCEL) is read from whatever text is in that session's cells.
    """

    SHEET = "OR Wiggle Room"

    def __init__(self, path: Path):
        self.path = path

    def wiggle_room(self) -> list[WiggleRoomRule]:
        wb = load_workbook(self.path, data_only=True)
        ws = wb[self.SHEET]
        hdr_row, headers = _find_header(ws, "client")
        client_c = _col(headers, "client")
        rules: list[WiggleRoomRule] = []
        for row in ws.iter_rows(min_row=hdr_row + 1):
            cell = row[client_c - 1]
            if not cell.value:
                continue
            for sess in (Session.AM, Session.PM):
                key = sess.value.lower()
                shorten_c = _col(headers, key, "shorten")
                adjust_c = _col(headers, key, "adjust")
                if not (shorten_c or adjust_c):
                    continue
                shorten_v = row[shorten_c - 1].value if shorten_c else None
                adjust_v = str(row[adjust_c - 1].value or "") if adjust_c else ""
                if shorten_v is None and not adjust_v:
                    continue
                rules.append(WiggleRoomRule(
                    client=str(cell.value).strip(),
                    session=sess,
                    can_shorten_to=_int_or_none(shorten_v),
                    adjustments=adjust_v,
                    priority=_priority(f"{shorten_v or ''} {adjust_v}"),
                    needs_trained_worker=_is_red(cell),
                ))
        return rules
