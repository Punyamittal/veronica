"""ZaqenCare via browser automation (Playwright). Used until ZC has an API.

Login is done once by hand (`python -m oncall zc-login`), which saves the
session to ZC_STORAGE_STATE. No ZC password is stored by this tool.
"""
from __future__ import annotations

from datetime import date, time
from typing import Optional

from playwright.sync_api import Browser, BrowserContext, Page, Playwright, sync_playwright

from ...config import Settings
from ...models import Booking, LeaveType, Program, Shift
from . import selectors as S


def _t(t: time) -> str:
    return t.strftime("%H:%M")


class ZaqenCareBrowser:
    """Implements ports.SchedulingSystem. Use as a context manager."""

    def __init__(self, settings: Settings):
        if not settings.zc_base_url:
            raise RuntimeError("Set ZC_BASE_URL in .env")
        if not settings.zc_storage_state.exists():
            raise RuntimeError("No saved ZC login. Run: python -m oncall zc-login")
        self.s = settings
        self._pw: Optional[Playwright] = None
        self._browser: Optional[Browser] = None
        self._ctx: Optional[BrowserContext] = None
        self.page: Optional[Page] = None

    def __enter__(self) -> "ZaqenCareBrowser":
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=self.s.headless)
        self._ctx = self._browser.new_context(storage_state=str(self.s.zc_storage_state))
        self.page = self._ctx.new_page()
        self.page.goto(self.s.zc_base_url)
        return self

    def __exit__(self, *exc) -> None:
        if self._ctx:
            self._ctx.storage_state(path=str(self.s.zc_storage_state))  # keep session fresh
            self._ctx.close()
        if self._browser:
            self._browser.close()
        if self._pw:
            self._pw.stop()

    # ---- navigation helpers ----

    def _open_daily_schedule(self, day: date, program: Optional[Program] = None) -> Page:
        p = self.page
        assert p is not None, "use ZaqenCareBrowser as a context manager"
        p.click(S.NAV_SCHEDULE)
        p.click(S.NAV_DAILY_SCHEDULE)
        p.fill(S.DATE_PICKER_INPUT, day.isoformat())
        if program is not None:
            p.select_option(S.PROGRAM_FILTER, label=program.value)
        p.wait_for_load_state("networkidle")
        return p

    # ---- SchedulingSystem ----

    def mark_unavailable(self, shift: Shift, leave: LeaveType) -> None:
        p = self._open_daily_schedule(shift.day, shift.program)
        p.click(S.SHIFT_TILE_FOR_EMPLOYEE.format(name=shift.employee))
        p.click(S.UNAVAIL_TAB)
        p.fill(S.UNAVAIL_START_DATE, shift.day.isoformat())
        p.fill(S.UNAVAIL_END_DATE, shift.day.isoformat())
        p.select_option(S.UNAVAIL_TYPE, label=leave.value)
        p.fill(S.UNAVAIL_FROM, _t(shift.start))
        p.fill(S.UNAVAIL_TO, _t(shift.end))
        # The PDF: check the "shift will be affected" box names the right shift.
        p.wait_for_selector(S.AFFECTED_SHIFT_TEXT)
        p.click(S.CONFIRM_BUTTON)

    def assign_shift(self, shift: Shift, employee: str) -> None:
        p = self._open_daily_schedule(shift.day, shift.program)
        # TODO: how a vacant shift is opened in ZC is not shown in the PDF.
        p.click(S.SHIFT_TILE_FOR_EMPLOYEE.format(name=shift.employee))
        p.fill(S.ASSIGN_EMPLOYEE_INPUT, employee)
        p.click(S.SAVE_BUTTON)

    def add_shift(self, worker: str, client: str, day: date, start: time, end: time) -> None:
        p = self._open_daily_schedule(day, Program.OR)
        p.click(S.SHIFT_TILE_FOR_EMPLOYEE.format(name=worker))
        p.click(S.ADD_SHIFT_BUTTON)
        p.fill(S.ADD_SHIFT_CLIENT, client)
        p.fill(S.ADD_SHIFT_START, _t(start))
        p.fill(S.ADD_SHIFT_END, _t(end))
        # PDF: no break, does not repeat (assumed to be the form defaults)
        p.click(S.SAVE_BUTTON)

    def edit_times(self, booking: Booking, start: time, end: time) -> None:
        p = self._open_daily_schedule(booking.day, Program.OR)
        p.click(S.BOOKING_TILE_FOR_CLIENT.format(name=booking.client))
        p.click(S.EDIT_ALL_TIMES)
        p.fill(S.ADD_SHIFT_START, _t(start))
        p.fill(S.ADD_SHIFT_END, _t(end))
        p.click(S.SAVE_BUTTON)

    def cancel_shift(self, booking: Booking, reason: str) -> None:
        p = self._open_daily_schedule(booking.day, Program.OR)
        p.click(S.BOOKING_TILE_FOR_CLIENT.format(name=booking.client))
        p.click(S.CANCEL_SHIFT)
        p.select_option(S.CANCEL_STATUS, label="Cancelled")
        p.select_option(S.CANCEL_REASON, label=reason)
        p.click(S.CONFIRM_BUTTON)

    def list_bookings(self, day: date, program: Program) -> list[Booking]:
        # TODO: parse the tiles once we have ZC's real markup.
        raise NotImplementedError("Reading bookings from the ZC page is not built yet (selectors unknown).")


def interactive_login(settings: Settings) -> None:
    """Open ZC in a visible browser; the user logs in; the session is saved."""
    settings.zc_storage_state.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False)
        ctx = browser.new_context()
        page = ctx.new_page()
        page.goto(settings.zc_base_url)
        input("Log in to ZaqenCare in the browser window, then press Enter here... ")
        ctx.storage_state(path=str(settings.zc_storage_state))
        browser.close()
    print(f"Saved session to {settings.zc_storage_state}")
