"""The only paid step: ONE Claude call per phone call, returning structured fields.

Everything else (caller ID, name matching, sick hours, missing-detail
questions, building plans) is plain code in triage.py and costs nothing.
"""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from ..intake.models import Call
from ..models import Program

DEFAULT_MODEL = "claude-opus-5-5"

# $ per million tokens (input, output). Cache reads ~0.1x input, writes 1.25x input.
PRICES = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}

REQUEST_TYPES = [
    "sick_call",               # A: staff can't work a shift
    "booking_ended_early",     # C: outreach booking finished early
    "client_cancelled",        # C: client cancelled / not home
    "booking_times_question",  # D: client asks for their booking times
    "own_shift_question",      # D: worker asks about their own shift
    "shift_exchange",          # D: two workers want to swap
    "care_concern",            # D: worker reports client health / care concern
    "other",
]


def _n(t: str = "string", desc: str = "") -> dict[str, Any]:
    d: dict[str, Any] = {"type": [t, "null"]}
    if desc:
        d["description"] = desc
    return d


_REQUEST = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "enum": REQUEST_TYPES},
        "employee": _n(desc="Staff member the request is about, as said"),
        "program": {"type": ["string", "null"], "enum": [p.value for p in Program] + [None]},
        "date": _n(desc="YYYY-MM-DD of the shift / booking"),
        "start": _n(desc="Shift start, 24h HH:MM"),
        "end": _n(desc="Shift end, 24h HH:MM"),
        "client": _n(desc="Client name, as said"),
        "session": {"type": ["string", "null"], "enum": ["AM", "PM", None]},
        "booked_start": _n(desc="Booking's scheduled start, 24h HH:MM"),
        "booked_end": _n(desc="Booking's scheduled end, 24h HH:MM"),
        "ended_at": _n(desc="When the booking actually ended, 24h HH:MM"),
        "next_start": _n(desc="Start of the worker's next booking, 24h HH:MM"),
        "reason": _n(),
        "log_text": {"type": "string", "description": "On Call Log explanation in the coordinator's style"},
        "follow_up": {"type": "boolean"},
    },
    "additionalProperties": False,
}
_REQUEST["required"] = list(_REQUEST["properties"])

SCHEMA = {
    "type": "object",
    "properties": {
        "caller_name": _n(desc="Name the caller gives, as said"),
        "summary": {"type": "string", "description": "One sentence for the coordinator"},
        "requests": {"type": "array", "items": _REQUEST},
    },
    "required": ["caller_name", "summary", "requests"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """\
You read transcripts of after-hours calls and voicemails to a care organization's on-call coordinator \
and extract what the caller needs. Programs: WP = Willow Place, 85NV = 85 Neeve, 87NV = 87 Neeve, \
OR = Outreach. Outreach workers visit clients at home in AM or PM bookings.

Rules:
- One entry in "requests" per thing the caller needs; usually one.
- Only fill a field if the transcript states it or it follows directly. Otherwise null. Never guess \
names, dates or times; the coordinator will be asked for anything null.
- Resolve relative dates ("tomorrow", "tonight", "Tuesday") from the time the call was received.
- Times are 24h HH:MM. Use AM/PM only when the transcript makes it clear; "7 to 12" for a day shift \
is 07:00-12:00.
- care_concern always has follow_up = true. Otherwise follow_up is true only if something is left for \
the next coordinator.
- log_text: short, past tense, like "Called in sick for Nov 24 7-12 WP shift." or \
"Client asked for booking times for Nov 25."
- If the transcript has no real request (silence, wrong number, hang-up), return an empty requests list.
"""


@dataclass
class Usage:
    model: str
    input_tokens: int
    output_tokens: int
    cache_read: int
    cache_write: int

    @property
    def cost(self) -> float:
        i, o = PRICES.get(self.model, (0.0, 0.0))
        return (self.input_tokens * i + self.output_tokens * o
                + self.cache_read * i * 0.1 + self.cache_write * i * 1.25) / 1e6


def user_message(call: Call, caller_hint: Optional[str]) -> str:
    return (
        f"Call received: {call.received_at:%A %Y-%m-%d %H:%M}\n"
        f"Line: {call.line.value} ({call.kind.value})\n"
        f"Caller ID: {caller_hint or 'unknown'}\n\n"
        f"Transcript:\n{call.transcript}"
    )


class Extractor:
    def __init__(self, client=None, model: str = DEFAULT_MODEL, effort: str = "low",
                 usage_log: Optional[Path] = None):
        if client is None:
            import anthropic
            client = anthropic.Anthropic()
        self.client, self.model, self.effort, self.usage_log = client, model, effort, usage_log

    def extract(self, call: Call, caller_hint: Optional[str] = None) -> tuple[dict, Optional[Usage]]:
        kw: dict[str, Any] = dict(
            model=self.model,
            max_tokens=8000,
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": SCHEMA}},
            system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user_message(call, caller_hint)}],
        )
        if self.model in ("claude-opus-5-5", "claude-sonnet-5-5"):
            kw.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        resp = self.client.beta.messages.create(**kw)

        u = getattr(resp, "usage", None)
        usage = Usage(self.model, u.input_tokens, u.output_tokens,
                      u.cache_read_input_tokens or 0, u.cache_creation_input_tokens or 0) if u else None
        if usage and self.usage_log:
            self._log_usage(call, usage)

        if resp.stop_reason in ("refusal", "max_tokens"):
            raise RuntimeError(f"Extraction stopped ({resp.stop_reason}); handle this call by hand.")
        text = next(b.text for b in resp.content if b.type == "text")
        return json.loads(text), usage

    def _log_usage(self, call: Call, u: Usage) -> None:
        new = not self.usage_log.exists()
        with open(self.usage_log, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["time", "call_id", "model", "input", "output", "cache_read", "cache_write", "usd"])
            w.writerow([datetime.now().isoformat(timespec="seconds"), call.call_id, u.model, u.input_tokens,
                        u.output_tokens, u.cache_read, u.cache_write, f"{u.cost:.5f}"])
