import json
from urllib.parse import parse_qs

import httpx
import pytest

from oncall.intake.sources import FolderInbox
from oncall.intake.twilio import Twilio, TwilioError

ME = "+15555550101"
CALLS = {
    "CA1": {"from": "+15555550999", "to": ME, "direction": "outbound-api"},
    "CA2": {"from": ME, "to": "+15555550999", "direction": "inbound"},
    "CA3": {"from": "+15555550777", "to": "+15555550999", "direction": "inbound"},
}


def rec(n, status="completed"):
    return {"sid": f"RE{n}", "call_sid": f"CA{n}", "status": status,
            "date_created": "Fri, 11 Dec 2026 12:00:00 +0000"}


def make(requests):
    def handler(req):
        requests.append(req)
        path = req.url.path
        if path.endswith("/Recordings.json"):
            if req.url.params.get("Page") == "1":
                return httpx.Response(200, json={"recordings": [rec(3), rec(4, "processing")], "next_page_uri": None})
            return httpx.Response(200, json={"recordings": [rec(1), rec(2)],
                                             "next_page_uri": "/2010-04-01/Accounts/AC/Recordings.json?Page=1"})
        if path.endswith("/Calls.json"):
            return httpx.Response(201, json={"sid": "CA1"})
        if "/Calls/" in path:
            return httpx.Response(200, json=CALLS[path.split("/")[-1][:-5]])
        return httpx.Response(200, content=b"audio")
    return Twilio("AC", "token", httpx.Client(transport=httpx.MockTransport(handler)))


class FakeTranscriber:
    def transcribe(self, audio):
        return "hello"


def test_pull_filters_callers_and_feeds_inbox(tmp_path):
    saved, ignored = make([]).pull(tmp_path, allowed=[ME])
    assert [f.name for f in saved] == ["twilio-RE1.mp3", "twilio-RE2.mp3"]
    assert ignored == 1
    assert json.loads((tmp_path / "twilio-RE1.json").read_text())["caller_number"] == ME
    calls = list(FolderInbox(tmp_path, FakeTranscriber()).new_calls())
    assert [c.caller_number for c in calls] == [ME, ME]
    assert calls[0].received_at.tzinfo is None


def test_pull_skips_already_downloaded_and_processed(tmp_path):
    tw = make([])
    assert len(tw.pull(tmp_path)[0]) == 3
    inbox = FolderInbox(tmp_path, FakeTranscriber())
    inbox.mark_done(next(inbox.new_calls()))
    assert tw.pull(tmp_path) == ([], 0)


def test_call_me_rings_only_the_given_number():
    sent = []
    assert make(sent).call_me(ME, "+15555550999") == "CA1"
    body = parse_qs(sent[0].content.decode())
    assert body["To"] == [ME] and "<Record" in body["Twiml"][0]


def test_bad_settings_and_api_errors_are_clear():
    with pytest.raises(TwilioError, match="TWILIO_ACCOUNT_SID"):
        Twilio("", "")
    with pytest.raises(TwilioError, match="MY_PHONE"):
        make([]).call_me("5555550101", "+15555550999")
    denied = httpx.MockTransport(lambda r: httpx.Response(401, json={"message": "Authenticate"}))
    with pytest.raises(TwilioError, match="401: Authenticate"):
        Twilio("AC", "bad", httpx.Client(transport=denied)).call_me(ME, "+15555550999")
