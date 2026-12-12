import json
from datetime import date, time
from types import SimpleNamespace as NS

import httpx
import pytest

from oncall.adapters.zaqencare.api import ZaqenCareAPI, ZaqenCareError
from oncall.models import LeaveType, Program, Shift

SHIFT = Shift("Jane  example", Program.WP, date(2026, 12, 8), time(7, 30), time(10))


def row(sid=1, emp=7, name="Jane Example", start="07:30", end="10:00", day="2026-12-08", status="Scheduled"):
    return {"shift_id": sid, "date": day, "start_time": f"{day}T{start}:00", "end_time": f"{day}T{end}:00",
            "status": status, "client": None, "employee": {"id": emp, "name": name}}


def make(tmp_path, before, after=None, post=lambda r: httpx.Response(200, json={"success": True})):
    state = tmp_path / "zc.json"
    state.write_text(json.dumps({"origins": [{"localStorage": [
        {"name": "token", "value": "t"},
        {"name": "user", "value": json.dumps({"emp_id": 9, "first_name": "Sup", "last_name": "Er"})}]}]}))
    posts = []

    def handler(req):
        assert req.headers["authorization"] == "Bearer t"
        if req.method == "POST":
            posts.append((req.url.path, json.loads(req.content)))
            return post(req)
        return httpx.Response(200, json=(after or []) if posts else before)
    zc = ZaqenCareAPI(NS(zc_api_url="https://zc.test/", zc_storage_state=state),
                      httpx.Client(transport=httpx.MockTransport(handler)))
    return zc, posts


def test_sends_the_same_request_as_the_website(tmp_path):
    zc, posts = make(tmp_path, [row(), row(2, 8, "Someone Else")])
    zc.mark_unavailable(SHIFT, LeaveType.SICK_PAID)
    assert posts == [("/add_unavailability", {
        "emp_id": 7, "type": "Sick paid", "start_date": "2026-12-08", "end_date": "2026-12-08",
        "start_time": "07:30:00", "end_time": "10:00:00", "changed_by_id": 9, "changed_by_name": "Sup Er"})]


@pytest.mark.parametrize("rows", [
    [],
    [row(start="08:00")],
    [row(status="Vacant")],
    [row(), row(2, 8)],                              # two people with the same name
    [row(), row(2, start="09:00", end="11:00")],     # would also hit another shift
])
def test_does_nothing_unless_exactly_one_shift_is_affected(tmp_path, rows):
    zc, posts = make(tmp_path, rows)
    with pytest.raises(ZaqenCareError, match="Nothing was changed"):
        zc.mark_unavailable(SHIFT, LeaveType.SICK_UNPAID)
    assert posts == []


def test_overnight_shift_ends_the_next_day(tmp_path):
    r = row(start="23:00")
    r["end_time"] = "2026-12-09T07:00:00"
    zc, posts = make(tmp_path, [r])
    zc.mark_unavailable(Shift("Jane Example", Program.WP, SHIFT.day, time(23), time(7)), LeaveType.SICK_UNPAID)
    assert posts[0][1]["end_date"] == "2026-12-09" and posts[0][1]["type"] == "Sick unpaid"


def test_problems_are_reported_and_never_retried(tmp_path):
    def dropped(req):
        raise httpx.ReadTimeout("slow")
    for post, after, message in [
        (lambda r: httpx.Response(401), [], "login has expired"),
        (lambda r: httpx.Response(400, json={"error": "Overlap"}), [], "Overlap"),
        (dropped, [], "may or may not"),
        (lambda r: httpx.Response(200, json={}), [row()], "still shows as scheduled"),
    ]:
        zc, posts = make(tmp_path, [row()], after, post)
        with pytest.raises(ZaqenCareError, match=message):
            zc.mark_unavailable(SHIFT, LeaveType.SICK_PAID)
        assert len(posts) == 1
