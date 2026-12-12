"""ZaqenCare through the API its own website uses.

It is internal and undocumented, so a ZC update may change it. Sign in with
`python -m oncall zc-login`; that session is reused here (it lasts about 8 hours)
and no password is stored.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from typing import Optional

import httpx

from ...config import Settings
from ...models import Booking, LeaveType, Program, Shift

# The values behind the Unavail. tab's Type list.
LEAVE_VALUE = {LeaveType.SICK_PAID: "Sick paid", LeaveType.SICK_UNPAID: "Sick unpaid"}


class ZaqenCareError(RuntimeError):
    pass


class ZaqenCareAPI:
    """Implements ports.SchedulingSystem. So far only marking someone unavailable is built."""

    def __init__(self, settings: Settings, client: Optional[httpx.Client] = None):
        if not settings.zc_api_url:
            raise ZaqenCareError("Set ZC_API_URL in .env")
        if not settings.zc_storage_state.exists():
            raise ZaqenCareError("No saved ZaqenCare login. Run: python -m oncall zc-login")
        state = json.loads(settings.zc_storage_state.read_text(encoding="utf-8"))
        saved = {x["name"]: x["value"] for o in state.get("origins", []) for x in o["localStorage"]}
        if not (saved.get("token") and saved.get("user")):
            raise ZaqenCareError("The saved ZaqenCare login is incomplete. Run: python -m oncall zc-login")
        self.user = json.loads(saved["user"])
        self.base = settings.zc_api_url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {saved['token']}"}
        self.http = client or httpx.Client(timeout=60)

    def __enter__(self) -> "ZaqenCareAPI":
        return self

    def __exit__(self, *exc) -> None:
        self.http.close()

    def _request(self, method: str, path: str, **kw):
        r = self.http.request(method, self.base + path, headers=self.headers, **kw)
        if r.status_code == 401:
            raise ZaqenCareError("The ZaqenCare login has expired. Run: python -m oncall zc-login")
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.is_error or (isinstance(data, dict) and (data.get("error") or data.get("success") is False)):
            detail = (data.get("error") or data.get("detail")) if isinstance(data, dict) else None
            raise ZaqenCareError(f"ZaqenCare refused the request ({r.status_code}): {detail or r.reason_phrase}")
        return data

    def _scheduled(self, start: date, end: date) -> list[dict]:
        rows = self._request("GET", "/admin/schedule", params={"start_date": start.isoformat(),
                                                               "end_date": end.isoformat()})
        return [r for r in rows if r["status"] == "Scheduled" and r.get("employee")]

    def find_shift(self, shift: Shift) -> dict:
        """The one ZC shift that matches exactly. Anything else is an error, never a guess."""
        start, end = _span(shift)
        rows = self._scheduled(shift.day, end.date())
        name = _norm(shift.employee)
        exact = [r for r in rows if _norm(r["employee"]["name"]) == name
                 and _when(r["start_time"]) == start and _when(r["end_time"]) == end]
        what = f"{shift.employee} on {shift.day} {shift.start:%H:%M}-{shift.end:%H:%M}"
        if len(exact) != 1:
            raise ZaqenCareError(f"Found {len(exact)} scheduled ZaqenCare shifts for {what}, expected 1. "
                                 "Nothing was changed; do this one by hand.")
        affected = [r for r in rows if r["employee"]["id"] == exact[0]["employee"]["id"]
                    and _when(r["start_time"]) < end and _when(r["end_time"]) > start]
        if len(affected) != 1:
            raise ZaqenCareError(f"Marking {what} unavailable would affect {len(affected)} shifts, not 1. "
                                 "Nothing was changed; do this one by hand.")
        return exact[0]

    # ---- SchedulingSystem ----

    def mark_unavailable(self, shift: Shift, leave: LeaveType) -> None:
        row = self.find_shift(shift)
        _, end = _span(shift)
        body = {
            "emp_id": row["employee"]["id"],
            "type": LEAVE_VALUE[leave],
            "start_date": shift.day.isoformat(),
            "end_date": end.date().isoformat(),
            "start_time": f"{shift.start:%H:%M}:00",
            "end_time": f"{shift.end:%H:%M}:00",
            "changed_by_id": self.user["emp_id"],
            "changed_by_name": f"{self.user.get('first_name') or ''} {self.user.get('last_name') or ''}".strip() or "Admin",
        }
        try:
            self._request("POST", "/add_unavailability", json=body)     # never retried: it could save twice
        except httpx.TransportError as e:
            raise ZaqenCareError("Lost the connection while saving. It may or may not have been saved, "
                                 "so check ZaqenCare before trying again.") from e
        still = [r for r in self._scheduled(shift.day, end.date())
                 if r["shift_id"] == row["shift_id"] and r["employee"]["id"] == row["employee"]["id"]]
        if still:
            raise ZaqenCareError("ZaqenCare accepted the request, but the shift still shows as scheduled. "
                                 "Check it in ZaqenCare; do not submit it again.")

    def assign_shift(self, shift: Shift, employee: str) -> None:
        raise _not_built("assigning a shift")

    def add_shift(self, worker: str, client: str, day: date, start: time, end: time) -> None:
        raise _not_built("adding a shift")

    def edit_times(self, booking: Booking, start: time, end: time) -> None:
        raise _not_built("changing booking times")

    def cancel_shift(self, booking: Booking, reason: str) -> None:
        raise _not_built("cancelling a shift")

    def list_bookings(self, day: date, program: Program) -> list[Booking]:
        raise _not_built("listing bookings")


def _not_built(what: str) -> ZaqenCareError:
    return ZaqenCareError(f"Not built for ZaqenCare yet: {what}. Do it by hand.")


def _norm(name: str) -> str:
    return " ".join(name.lower().split())


def _when(s: str) -> datetime:
    return datetime.fromisoformat(s)


def _span(s: Shift) -> tuple[datetime, datetime]:
    start = datetime.combine(s.day, s.start)
    return start, start + timedelta(hours=s.hours)
