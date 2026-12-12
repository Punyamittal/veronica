"""Phone calls through Twilio, dropped into the inbox folder as recordings.

Twilio records the message; we poll its REST API and download it. Nothing on this
machine is exposed to the internet, so no web server or tunnel is needed.

Two ways in, same result:
  call_me()  Twilio rings MY_PHONE and records what is said
  inbound    someone dials the Twilio number, whose TwiML Bin contains RECORD_TWIML
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Iterable, Optional

import httpx

from .directory import normalize_phone

HOST = "https://api.twilio.com"

RECORD_TWIML = (
    "<Response>"
    "<Say>On call line. This message is recorded. After the beep, say your message, then hang up.</Say>"
    '<Record maxLength="180" timeout="10" playBeep="true"/>'
    "<Say>No message was recorded. Goodbye.</Say>"
    "</Response>"
)


class TwilioError(RuntimeError):
    pass


class Twilio:
    def __init__(self, account_sid: str, auth_token: str, client: Optional[httpx.Client] = None):
        if not (account_sid and auth_token):
            raise TwilioError("Set TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN in .env")
        self.base = f"/2010-04-01/Accounts/{account_sid}"
        self.http = client or httpx.Client(timeout=30, follow_redirects=True)
        self.auth = (account_sid, auth_token)

    def _request(self, method: str, path: str, **kw) -> httpx.Response:
        r = self.http.request(method, HOST + path, auth=self.auth, **kw)
        if r.is_error:
            try:
                detail = r.json().get("message", "")
            except ValueError:
                detail = ""
            raise TwilioError(f"Twilio error {r.status_code}: {detail or r.reason_phrase}")
        return r

    def call_me(self, to: str, from_: str) -> str:
        """Ring `to` and record the message. Returns the call SID."""
        for name, number in (("MY_PHONE", to), ("TWILIO_NUMBER", from_)):
            if not number.startswith("+"):
                raise TwilioError(f"Set {name} in .env with its country code, e.g. +14165550101")
        data = {"To": to, "From": from_, "Twiml": RECORD_TWIML}
        return self._request("POST", f"{self.base}/Calls.json", data=data).json()["sid"]

    def _recordings(self, since: date) -> Iterable[dict]:
        page = self._request("GET", f"{self.base}/Recordings.json",
                             params={"DateCreated>": since.isoformat(), "PageSize": 100}).json()
        while True:
            yield from page["recordings"]
            if not page.get("next_page_uri"):
                return
            page = self._request("GET", page["next_page_uri"]).json()

    def pull(self, inbox: Path, allowed: Iterable[str] = (), days: int = 2) -> tuple[list[Path], int]:
        """Download new recordings. Returns (files saved, number ignored by the allow-list).

        `allowed` empty means accept every caller. Caller ID can be faked, so this only
        filters noise; the coordinator's approval is still what protects ZC.
        """
        allow = {normalize_phone(n) for n in allowed if normalize_phone(n)}
        inbox.mkdir(parents=True, exist_ok=True)
        saved, ignored = [], 0
        for rec in self._recordings(date.today() - timedelta(days=days)):
            stem = f"twilio-{rec['sid']}"
            audio = inbox / f"{stem}.mp3"
            if rec["status"] != "completed" or audio.exists() or (inbox / "processed" / audio.name).exists():
                continue
            call = self._request("GET", f"{self.base}/Calls/{rec['call_sid']}.json").json()
            # When Twilio rang us, the person speaking is the "to" number.
            caller = call["from"] if call["direction"] == "inbound" else call["to"]
            if allow and normalize_phone(caller) not in allow:
                ignored += 1
                continue
            media = self._request("GET", f"{self.base}/Recordings/{rec['sid']}.mp3").content
            received = parsedate_to_datetime(rec["date_created"]).astimezone().replace(tzinfo=None)
            audio.with_suffix(".json").write_text(json.dumps({
                "caller_number": caller, "line": "coordinator", "kind": "voicemail",
                "received_at": received.isoformat(),
            }), encoding="utf-8")
            part = inbox / f"{stem}.part"      # rename last, so triage never sees half a file
            part.write_bytes(media)
            part.replace(audio)
            saved.append(audio)
        return saved, ignored
