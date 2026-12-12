from datetime import date, datetime, time

import pytest

from oncall.ivr import flow as f
from oncall.ivr.data import CsvShifts, Reports, load_staff, write_demo
from oncall.models import Program, Shift

NOW = datetime(2026, 12, 12, 15, 30)


class HungUp(Exception):
    pass


class FakePhone:
    """Presses the given keys in order. None means the caller hangs up."""

    def __init__(self, *keys):
        self.keys, self.said, self.recorded = list(keys), [], []

    def _key(self):
        key = self.keys.pop(0)
        if key is None:
            raise HungUp
        return key

    def say(self, text):
        self.said.append(text)

    def menu(self, texts):
        self.said += texts
        return self._key()

    def digits(self, text):
        return self.menu([text])

    def record(self, name):
        self.recorded.append(name)
        if self.keys and self.keys[0] is None:
            raise HungUp


@pytest.fixture
def ivr(tmp_path):
    staff, shifts = write_demo(tmp_path, NOW)
    reports = Reports(tmp_path / "r.db")
    return f.SickCallFlow(load_staff(staff), CsvShifts(shifts), reports, lambda: NOW, notify=lambda s: None), reports


def test_sick_call_is_saved(ivr):
    flow, reports = ivr
    phone = FakePhone("1", "1001", "1", "1")
    assert flow.run(phone, "+1 416 555 0101", "c1") == f.HANGUP
    [r] = reports.new()
    assert r.shift == Shift("Jane Example", Program.WP, date(2026, 12, 13), time(7), time(12))
    assert r.number_matches and phone.recorded == ["c1.wav"]
    assert "Press 1 for Sunday, December 13, 7 AM to 12 PM, Willow Place." in phone.said


def test_zero_or_silence_reaches_the_coordinator(ivr):
    flow, reports = ivr
    for keys in (["0"], [""], ["7"], ["1", "0"], ["1", "1001", "0"], ["1", "1001", "1", "0"]):
        assert flow.run(FakePhone(*keys), "", "c") == f.COORDINATOR
    assert reports.new() == []


def test_unknown_id_and_no_shifts_reach_the_coordinator(ivr):
    flow, _ = ivr
    assert flow.run(FakePhone("1", "9", "", "8"), "", "c") == f.COORDINATOR
    assert flow.run(FakePhone("1", "1003"), "", "c") == f.COORDINATOR


def test_wrong_key_and_choose_again(ivr):
    flow, reports = ivr
    flow.run(FakePhone("1", "1001", "9", "1", "2", "2", "1"), "", "c")
    assert reports.new()[0].shift.day == date(2026, 12, 14)


def test_unmatched_or_hidden_number_is_flagged(ivr):
    flow, reports = ivr
    flow.run(FakePhone("1", "1001", "1", "1"), "4165559999", "a")
    flow.run(FakePhone("1", "1001", "2", "1"), "", "b")
    assert [r.number_matches for r in reports.new()] == [False, False]


def test_hanging_up_at_the_reason_keeps_the_report(ivr):
    flow, reports = ivr
    with pytest.raises(HungUp):
        flow.run(FakePhone("1", "1001", "1", "1", None), "", "c")
    assert len(reports.new()) == 1


def test_shift_starting_soon_also_rings_the_coordinator(ivr):
    flow, reports = ivr
    assert flow.run(FakePhone("1", "1002", "1", "1"), "", "c") == f.COORDINATOR
    assert len(reports.new()) == 1


def test_same_shift_is_not_reported_twice_unless_dismissed(ivr):
    flow, reports = ivr
    flow.run(FakePhone("1", "1001", "1", "1"), "", "a")
    assert flow.run(FakePhone("1", "1001", "1", "1", ""), "", "b") == f.HANGUP
    [r] = reports.new()
    reports.set_status(r.id, "dismissed")
    flow.run(FakePhone("1", "1001", "1", "1"), "", "c")
    assert len(reports.new()) == 1


def test_overnight_shift_hours():
    assert Shift("x", Program.WP, NOW.date(), time(23), time(7)).hours == 8


def test_asterisk_conversation(tmp_path):
    """The exact commands sent to Asterisk, with its replies scripted."""
    import io
    from oncall.ivr.server import AgiPhone, CallerHungUp

    class FakePrompts:
        def prepare(self, texts): pass
        def name(self, text): return "p"

    def phone(*replies):
        out = io.BytesIO()
        script = "agi_callerid: 4165550101\n\n" + "".join(r + "\n" for r in replies)
        return AgiPhone(io.BytesIO(script.encode()), out, FakePrompts()), out

    p, _ = phone("200 result=49 endpos=800")
    assert p.env["agi_callerid"] == "4165550101" and p.menu(["a", "b"]) == "1"      # key pressed mid-prompt
    p, _ = phone("200 result=0 endpos=800", "200 result=0")
    assert p.menu(["a"]) == ""
    p, _ = phone("200 result=1001", "200 result= (timeout)")
    assert (p.digits("a"), p.digits("a")) == ("1001", "")
    p, out = phone("200 result=0 endpos=3200", "200 result=35 (dtmf) endpos=8000")
    p.record("c1.wav")
    assert out.getvalue().decode().splitlines() == ['STREAM FILE /oncall/sounds/beep ""',
                                                    'RECORD FILE /oncall/recordings/c1 wav "#" 30000 "s=5"']
    with pytest.raises(RuntimeError):      # missing sound file: go to the coordinator, not silence
        phone("200 result=0 endpos=0")[0].say("a")
    with pytest.raises(CallerHungUp):
        phone("HANGUP", "200 result=-1 endpos=5")[0].say("a")
