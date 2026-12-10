"""Where calls come from, and how audio becomes text.

Today: an inbox folder. Drop in a transcript (.txt) or a recording (.wav/.mp3/.m4a),
optionally with a sidecar .json: {"caller_number": "...", "line": "coordinator|client",
"kind": "live|voicemail", "received_at": "2026-11-23T22:15:00"}.

Later, the same Call objects can come from the phone system (Webex/Bell call
recordings, a Twilio number) or from voicemail emails via Microsoft Graph;
only a new CallSource is needed.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Iterator, Optional, Protocol

from .models import Call, CallKind, Line

AUDIO = {".wav", ".mp3", ".m4a", ".ogg", ".webm"}


class Transcriber(Protocol):
    def transcribe(self, audio: Path) -> str: ...


class LocalWhisper:
    """Speech-to-text on this machine (faster-whisper), so audio never leaves it.
    Optional dependency: pip install faster-whisper"""

    def __init__(self, model_size: str = "small"):
        from faster_whisper import WhisperModel  # lazy: heavy import
        self.model = WhisperModel(model_size, device="auto", compute_type="int8")

    def transcribe(self, audio: Path) -> str:
        segments, _ = self.model.transcribe(str(audio), language="en", vad_filter=True)
        return " ".join(s.text.strip() for s in segments)


class CallSource(Protocol):
    def new_calls(self) -> Iterator[Call]: ...


class FolderInbox:
    def __init__(self, folder: Path, transcriber: Optional[Transcriber] = None):
        self.folder = folder
        self.transcriber = transcriber
        self.done_dir = folder / "processed"

    def new_calls(self) -> Iterator[Call]:
        for f in sorted(self.folder.iterdir()):
            if not f.is_file() or f.suffix.lower() not in AUDIO | {".txt"}:
                continue
            yield self.load(f)

    def load(self, f: Path) -> Call:
        meta = {}
        side = f.with_suffix(".json")
        if side.exists():
            meta = json.loads(side.read_text(encoding="utf-8"))
        received = (datetime.fromisoformat(meta["received_at"]) if meta.get("received_at")
                    else datetime.fromtimestamp(f.stat().st_mtime))
        call = Call(
            call_id=f.stem,
            received_at=received,
            line=Line(meta.get("line", "coordinator")),
            kind=CallKind(meta.get("kind", "live")),
            caller_number=meta.get("caller_number"),
        )
        if f.suffix.lower() == ".txt":
            call.transcript = f.read_text(encoding="utf-8")
        else:
            call.audio_path = f
            if self.transcriber is None:
                raise RuntimeError(f"{f.name} is audio but no transcriber is set (pip install faster-whisper)")
            call.transcript = self.transcriber.transcribe(f)
        return call

    def mark_done(self, call: Call) -> None:
        self.done_dir.mkdir(exist_ok=True)
        for f in self.folder.glob(call.call_id + ".*"):
            f.rename(self.done_dir / f.name)
