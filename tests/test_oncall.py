from datetime import date, datetime, time

from openpyxl import Workbook
from openpyxl.styles import Font

from oncall import rules
from oncall.adapters.excel import HRSickReport, ReferenceGuideWorkbook
from oncall.adapters.manual import ManualCallLog, ManualLive, ManualTeams
from oncall.models import (
    Booking, CancelPriority, LeaveType, NatureOfCall, Program, Session, Shift, SickBalance, WiggleRoomRule,
)
from oncall.workflows.booking_ended_early import EndedEarlyCall, plan_ended_early
from oncall.workflows.plan import Runner
from oncall.workflows.short_staffed import plan_short_staffed
from oncall.workflows.sick_call import plan_sick_call

D = date(2026, 11, 24)
NOW = datetime(2026, 11, 23, 22, 15)
SHIFT = Shift("Jane Doe", Program.WP, D, time(7), time(12))


class FakeZC:
    """Records calls; stands in for the Playwright or API adapter."""
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        return lambda *a, **k: self.calls.append((name, a))


class Bank:
    def __init__(self, hours): self.hours = hours
    def balance(self, e): return None if self.hours is None else SickBalance(e, "FT", self.hours)


def _quiet():
    lines = []
    return lines, lines.append


# ---------- rules ----------

def test_subject_matches_pdf_example():
    assert rules.urgent_shift_subject(SHIFT) == "Urgent shift 7-12 WP Nov 24, 2026"


def test_sick_paid_or_unpaid():
    assert rules.choose_sick_type(SickBalance("x", "FT", 5), SHIFT) == LeaveType.SICK_PAID
    assert rules.choose_sick_type(SickBalance("x", "FT", 4.5), SHIFT) == LeaveType.SICK_UNPAID
    assert rules.choose_sick_type(None, SHIFT) == LeaveType.SICK_UNPAID


def test_tile_needs_minimum_gap():
    assert rules.suggest_program_tile(45, Program.NV87) == "87NV Staff Office"
    assert rules.suggest_program_tile(20, Program.NV87) is None


def _b(client, start, end, session=Session.AM):
    return Booking(client, session, D, start, end)


def test_trim_shortens_first_then_cancel1_before_cancel2_never_dnc():
    a = _b("A", time(8), time(9))         # can shorten to 45 → saves 15
    b = _b("B", time(9), time(10))        # CANCEL 2
    c = _b("C", time(10), time(11))       # CANCEL 1
    d = _b("D", time(11), time(12))       # DO NOT CANCEL
    wr = [
        WiggleRoomRule("A", Session.AM, 45),
        WiggleRoomRule("B", Session.AM, None, priority=CancelPriority.CANCEL_2),
        WiggleRoomRule("C", Session.AM, None, priority=CancelPriority.CANCEL_1),
        WiggleRoomRule("D", Session.AM, None, priority=CancelPriority.DO_NOT_CANCEL),
    ]
    plan = rules.plan_trim([a, b, c, d], wr, 80)   # 15 + 60 is not enough → also cancels B
    assert [(s.action, s.booking.client) for s in plan.steps] == [("shorten", "A"), ("cancel", "C"), ("cancel", "B")]
    assert plan.enough

    big = rules.plan_trim([a, b, c, d], wr, 1000)
    assert "D" not in {s.booking.client for s in big.steps}
    assert not big.enough


# ---------- workflows ----------

def test_sick_call_dry_run_touches_nothing():
    zc = FakeZC()
    plan = plan_sick_call(SHIFT, NOW, zc, ManualLive(lambda s: None), ManualTeams(lambda s: None), Bank(10))
    lines, out = _quiet()
    Runner(ManualCallLog(out), "dry-run", out=out).run(plan)
    assert zc.calls == []
    assert any("Called in sick for Nov 24 7-12 WP shift. Posted on Teams, updated Live and ZC." in l for l in lines)


def test_sick_call_executes_and_logs_only_what_ran():
    zc = FakeZC()
    plan = plan_sick_call(SHIFT, NOW, zc, ManualLive(lambda s: None), ManualTeams(lambda s: None), Bank(10))
    answers = iter(["y", "n", "y"])  # skip the Live step
    lines, out = _quiet()
    Runner(ManualCallLog(out), "confirm", ask=lambda _: next(answers), out=out).run(plan)
    assert zc.calls == [("mark_unavailable", (SHIFT, LeaveType.SICK_PAID))]
    log = "\n".join(lines)
    assert "Posted on Teams and updated ZC." in log
    assert "Follow up: Yes" in log


def test_ended_early_adds_tile_and_logs_booking_fields():
    zc = FakeZC()
    booking = _b("Mr Smith", time(10), time(11))
    call = EndedEarlyCall("Sam", booking, ended_at=time(10, 50), next_start=time(11, 45), go_to=Program.NV87)
    plan = plan_ended_early(call, NOW, zc)
    entries = plan.build_log(plan.actions)
    Runner(ManualCallLog(lambda s: None), "auto", out=lambda s: None).run(plan)
    assert zc.calls[0][0] == "add_shift"
    assert zc.calls[0][1][1] == "87NV Staff Office"
    e = entries[0]
    assert e.explanation == "Booking done 10 minutes early. Added 87NV Staff Office."
    assert e.nature == NatureOfCall.CLIENT_BOOKING and e.time_leftover_minutes == 10


def test_short_staffed_one_log_entry_per_change():
    zc = FakeZC()
    bks = [_b("A", time(8), time(9)), _b("C", time(10), time(11))]
    wr = [WiggleRoomRule("A", Session.AM, 45), WiggleRoomRule("C", Session.AM, None, priority=CancelPriority.CANCEL_1)]
    plan = plan_short_staffed(bks, wr, 60, NOW, zc)
    Runner(ManualCallLog(lambda s: None), "auto", out=lambda s: None).run(plan)
    assert [c[0] for c in zc.calls] == ["edit_times", "cancel_shift"]
    assert zc.calls[0][1][2] == time(8, 45)
    assert len(plan.build_log(plan.actions)) == 2


# ---------- Excel readers (assumed layouts) ----------

def test_hr_report_reader(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Sick Entitlement"
    ws.append(["Sick, Seniority and Float"])
    ws.append(["Employee Name", "Status", "2026 Sick Remaining (hours)"])
    ws.append(["Jane Doe", "FT", 12.5])
    p = tmp_path / "hr.xlsx"
    wb.save(p)
    assert HRSickReport(p).balance("jane doe") == SickBalance("Jane Doe", "FT", 12.5)


def test_reference_guide_reader(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.title = "OR Wiggle Room"
    ws.append(["Client", "AM Can shorten to (minutes)", "AM Adjustments you can make",
               "PM Can shorten to (minutes)", "PM Adjustments you can make"])
    ws.append(["Mr Smith", 45, "not before 8:15 am", "DO NOT CANCEL", ""])
    ws["A2"].font = Font(color="FFFF0000")
    p = tmp_path / "guide.xlsx"
    wb.save(p)
    am, pm = ReferenceGuideWorkbook(p).wiggle_room()
    assert am.can_shorten_to == 45 and am.adjustments == "not before 8:15 am" and am.needs_trained_worker
    assert pm.priority == CancelPriority.DO_NOT_CANCEL and pm.can_shorten_to is None
