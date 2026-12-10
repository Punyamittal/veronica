"""What the system knows about an incoming call before the agent sees it."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Optional


class Line(str, Enum):
    COORDINATOR = "coordinator"    # on-call coordinator line (staff calls)
    CLIENT = "client"              # outreach client line (often voicemail)


class CallKind(str, Enum):
    LIVE = "live"
    VOICEMAIL = "voicemail"


@dataclass
class Call:
    call_id: str
    received_at: datetime
    line: Line
    kind: CallKind
    caller_number: Optional[str] = None
    transcript: Optional[str] = None
    audio_path: Optional[Path] = None
