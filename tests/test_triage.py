import json
from datetime import date, datetime, time
from types import SimpleNamespace as NS

from oncall.adapters.manual import ManualLive, ManualTeams
from oncall.agent.extract import SCHEMA, Extractor, Usage, user_message
from oncall.agent.triage import Systems, Triage, parse_time
from oncall.intake.directory import Directory, Person, normalize_phone
from oncall.intake.models import Call, CallKind, Line
from oncall.models import NatureOfCall

CALL = Call("c1", datetime(2026, 11, 23, 22, 15), Line.COORDINATOR, CallKind.LIVE, "+1 (416) 555-0101",
            "Hi it's Jane, I'm sick, I can't do my 7 to 12 at Willow Place tomorrow.")
DIRECTORY = Directory([Person("Jane Doe", "staff", "4165550101", "WP", "FT"),
                       Person("Sam Lee", "staff", "4165550102", "OR", "PT"),
                       Person("Mr Smith", "client", "4165550199", "OR")])


def req(**kw):
    base = {k: None for k in SCHEMA["properties"]["requests"]["items"]["properties"]}
    base.update(log_text="", follow_up=False)
    base.update(kw)
    return base


class FakeExtractor:
    def __init__(self, data):
        self.data, self.calls = data, 0

    def extract(self, call, hint=None):
        self.calls += 1
        self.hint = hint
        return self.data, Usage("claude-opus-5-5", 1500, 300, 0, 0)


class FakeZC:
    def __init__(self): self.calls = []
    def __getattr__(self, n): return lambda *a, **k: self.calls.append(n)


class NoBank:
    def balance(self, e): return None


def systems(ask=lambda q: "", zc=None):
    return Systems(zc or FakeZC(), ManualLive(lambda s: None), ManualTeams(lambda s: None), NoBank(), DIRECTORY, ask)


# ---------- free (code-only) parts ----------

def test_empty_transcript_makes_no_api_call():
    ex = FakeExtractor({})
    r = Triage(ex, systems()).run(Call("c0", CALL.received_at, Line.CLIENT, CallKind.VOICEMAIL, transcript="  "))
    assert ex.calls == 0 and r.proposals == []


def test_sick_call_uses_caller_id_and_directory_program():
    zc = FakeZC()
    ex = FakeExtractor({"caller_name": "Jane", "summary": "Jane sick tomorrow",
                        "requests": [req(type="sick_call", date="2026-11-24", start="07:00", end="12:00")]})
    r = Triage(ex, systems(zc=zc)).run(CALL)
    assert ex.hint == "Jane Doe (staff, WP)"           # caller ID resolved in code, passed as a hint
    assert [p.kind for p in r.proposals] == ["sick call"]
    assert "Jane Doe sick, WP 2026-11-24 07:00-12:00" == r.proposals[0].summary
    assert zc.calls == []                               # drafted, not executed


def test_missing_detail_is_asked_once_then_used():
    asked = []
    ex = FakeExtractor({"caller_name": "Jane", "summary": "",
                        "requests": [req(type="sick_call", date="2026-11-24", start="07:00", end=None)]})
    r = Triage(ex, systems(ask=lambda q: asked.append(q) or "12pm")).run(CALL)
    assert asked == ["Shift end time?"]
    assert r.proposals[0].summary.endswith("07:00-12:00")


def test_unanswered_detail_skips_instead_of_guessing():
    ex = FakeExtractor({"caller_name": None, "summary": "",
                        "requests": [req(type="sick_call", employee="Jane Doe", program="WP")]})
    r = Triage(ex, systems()).run(CALL)
    assert r.proposals == [] and "missing" in r.skipped[0]


def test_care_concern_always_follow_up():
    ex = FakeExtractor({"caller_name": "Sam", "summary": "",
                        "requests": [req(type="care_concern", log_text="Worker reported client fall.")]})
    call = Call("c2", CALL.received_at, Line.COORDINATOR, CallKind.LIVE, "4165550102", "...")
    entry = Triage(ex, systems()).run(call).proposals[0].plan.build_log([])[0]
    assert entry.follow_up and not entry.closed and entry.title == "OR FLW"
    assert "family" in entry.explanation


def test_client_line_booking_question():
    ex = FakeExtractor({"caller_name": None, "summary": "",
                        "requests": [req(type="booking_times_question", log_text="Client asked for booking times.")]})
    call = Call("c3", CALL.received_at, Line.CLIENT, CallKind.VOICEMAIL, None, "...")
    entry = Triage(ex, systems()).run(call).proposals[0].plan.build_log([])[0]
    assert entry.title == "OR CT Line" and entry.nature == NatureOfCall.OR_CLIENT_LINE and entry.employee is None


def test_booking_ended_early():
    ex = FakeExtractor({"caller_name": "Sam", "summary": "", "requests": [req(
        type="booking_ended_early", client="Mr Smith", session="AM", date="2026-11-24",
        booked_start="10:00", booked_end="11:00", ended_at="10:50", next_start="11:45")]})
    call = Call("c4", CALL.received_at, Line.COORDINATOR, CallKind.LIVE, "4165550102", "...")
    p = Triage(ex, systems()).run(call).proposals[0]
    assert p.summary == "Mr Smith AM ended early (Sam Lee)"
    assert "87NV Staff Office" in p.plan.actions[0].label


def test_parse_time():
    assert parse_time("7") == time(7) and parse_time("7pm") == time(19)
    assert parse_time("12 am") == time(0) and parse_time("19:30") == time(19, 30)
    assert parse_time("noonish") is None


def test_directory_matching():
    assert normalize_phone("+1 (416) 555-0101") == "4165550101"
    assert DIRECTORY.by_name("Jane Do")[0].name == "Jane Doe"
    assert DIRECTORY.by_name("Jane")[0].name == "Jane Doe"


# ---------- the one paid call ----------

def test_extractor_makes_exactly_one_structured_call_and_logs_cost(tmp_path):
    sent = []
    payload = {"caller_name": "Jane", "summary": "s", "requests": []}

    def create(**kw):
        sent.append(kw)
        return NS(stop_reason="end_turn", content=[NS(type="text", text=json.dumps(payload))],
                  usage=NS(input_tokens=1200, output_tokens=200, cache_read_input_tokens=800,
                           cache_creation_input_tokens=0))

    log = tmp_path / "usage.csv"
    ex = Extractor(client=NS(beta=NS(messages=NS(create=create))), usage_log=log)
    data, usage = ex.extract(CALL, "Jane Doe (staff, WP)")
    assert data == payload and len(sent) == 1
    kw = sent[0]
    assert kw["output_config"]["effort"] == "low"
    assert kw["output_config"]["format"]["schema"] is SCHEMA
    assert "tools" not in kw
    assert round(usage.cost, 5) == round((1200 * 4 + 200 * 20 + 800 * 0.4) / 1e6, 5)
    assert log.read_text().count("\n") == 2


def test_haiku_skips_fallback_param():
    sent = []
    ex = Extractor(client=NS(beta=NS(messages=NS(create=lambda **kw: sent.append(kw) or NS(
        stop_reason="end_turn", content=[NS(type="text", text='{"caller_name":null,"summary":"","requests":[]}')],
        usage=None)))), model="claude-haiku-5-5")
    ex.extract(CALL)
    assert "fallbacks" not in sent[0]


def test_schema_is_strict_compatible():
    def walk(s):
        if s.get("type") == "object":
            assert s["additionalProperties"] is False and set(s["required"]) == set(s["properties"])
            for v in s["properties"].values():
                walk(v)
        if s.get("type") == "array":
            walk(s["items"])
    walk(SCHEMA)


def test_user_message_has_call_time():
    assert "Monday 2026-11-23 22:15" in user_message(CALL, None)
