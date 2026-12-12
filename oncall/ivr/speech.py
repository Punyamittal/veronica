"""Turn prompt text into sound files Asterisk can play (8 kHz mono WAV).

Uses the voice built into Windows: free and offline. Each sentence is made once
and reused. For production, recorded prompts or Piper can replace _synthesize.
"""
from __future__ import annotations

import hashlib
import json
import math
import struct
import subprocess
import sys
import threading
import wave
from pathlib import Path
from typing import Iterable

_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$reader = New-Object IO.StreamReader([Console]::OpenStandardInput(), [Text.Encoding]::UTF8)
$jobs = $reader.ReadToEnd() | ConvertFrom-Json
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(8000, 'Sixteen', 'Mono')
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
foreach ($job in $jobs) { $voice.SetOutputToWaveFile($job.file, $format); $voice.Speak($job.text) }
$voice.Dispose()
"""


class Prompts:
    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with wave.open(str(folder / "beep.wav"), "wb") as w:     # 0.4 s tone; Asterisk has none of its own
            w.setparams((1, 2, 8000, 0, "NONE", ""))
            w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 1000 * i / 8000)))
                                   for i in range(3200)))

    def name(self, text: str) -> str:
        return hashlib.sha256(text.encode()).hexdigest()[:20]

    def prepare(self, texts: Iterable[str]) -> None:
        with self._lock:
            jobs = {self.name(t): t for t in texts if not (self.folder / f"{self.name(t)}.wav").exists()}
            if not jobs:
                return
            self._synthesize({self.folder / f"{n}.part": t for n, t in jobs.items()})
            for n in jobs:
                (self.folder / f"{n}.part").replace(self.folder / f"{n}.wav")

    def _synthesize(self, jobs: dict[Path, str]) -> None:
        if sys.platform != "win32":
            raise RuntimeError("Prompts use the Windows voice; on other systems add Piper in speech.py")
        payload = json.dumps([{"file": str(p), "text": t} for p, t in jobs.items()])
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _SCRIPT],
                           input=payload.encode(), capture_output=True, timeout=120)
        if r.returncode:
            raise RuntimeError("Could not create voice prompts: " + r.stderr.decode(errors="replace")[:500])
