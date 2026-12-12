"""Connects the menu to Asterisk over FastAGI.

Asterisk opens a connection for each call and runs the commands we send. The
dialplan sends callers to the coordinator unless we set NEXT=hangup, so a crash
here, or this program not running, still gets them to a person.
"""
from __future__ import annotations

import re
import socketserver
import traceback

from .flow import HANGUP, SickCallFlow
from .speech import Prompts

SOUNDS, RECORDINGS = "/oncall/sounds", "/oncall/recordings"   # as seen inside the Asterisk container
KEYS = "0123456789"


class CallerHungUp(Exception):
    pass


class AgiPhone:
    """Implements flow.Phone."""

    def __init__(self, rfile, wfile, prompts: Prompts):
        self.r, self.w, self.prompts = rfile, wfile, prompts
        self.env: dict[str, str] = {}
        while line := self._line():
            key, _, value = line.partition(":")
            self.env[key.strip()] = value.strip()

    def _line(self) -> str:
        raw = self.r.readline()
        if not raw:
            raise CallerHungUp
        return raw.decode("utf-8", "replace").strip()

    def _command(self, *parts) -> tuple[str, str]:
        """Returns (result, whole reply)."""
        line = " ".join(str(p) if re.fullmatch(r"[\w/.\-]+", str(p)) else '"' + str(p).replace('"', "") + '"'
                        for p in parts)
        try:
            self.w.write(line.encode() + b"\n")
            self.w.flush()
        except OSError:
            raise CallerHungUp from None
        reply = self._line()
        while reply == "HANGUP":
            reply = self._line()
        if reply.startswith("511"):
            raise CallerHungUp
        m = re.match(r"200 result=(-?[\d*#]*)", reply)
        if not m:
            raise RuntimeError(f"Asterisk replied {reply!r} to {line!r}")
        if m.group(1) == "-1":
            raise CallerHungUp
        return m.group(1), reply

    def _file(self, text: str) -> str:
        self.prompts.prepare([text])
        return f"{SOUNDS}/{self.prompts.name(text)}"

    def _play(self, text: str, keys: str) -> str:
        result, reply = self._command("STREAM", "FILE", self._file(text), keys)
        if result == "0" and reply.endswith("endpos=0"):
            raise RuntimeError(f"Asterisk could not play the prompt {text!r}")
        return "" if result == "0" else chr(int(result))

    def say(self, text: str) -> None:
        self._play(text, "")

    def menu(self, texts: list[str]) -> str:
        for t in texts:
            if key := self._play(t, KEYS):
                return key
        result, _ = self._command("WAIT", "FOR", "DIGIT", 6000)
        key = chr(int(result)) if result != "0" else ""
        return key if key in KEYS else ""

    def digits(self, text: str) -> str:
        return self._command("GET", "DATA", self._file(text), 8000, 10)[0]

    def record(self, name: str) -> None:
        # up to 30 seconds; stops on # or after 5 seconds of silence
        self._command("STREAM", "FILE", f"{SOUNDS}/beep", "")
        self._command("RECORD", "FILE", f"{RECORDINGS}/{name.removesuffix('.wav')}", "wav", "#", 30000, "s=5")

    def set_next(self, value: str) -> None:
        self._command("SET", "VARIABLE", "NEXT", value)


class IvrServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = False      # on Windows, reuse would let two copies run at once
    daemon_threads = True

    def __init__(self, address: tuple[str, int], flow: SickCallFlow, prompts: Prompts):
        self.flow, self.prompts = flow, prompts
        super().__init__(address, _Handler)


class _Handler(socketserver.StreamRequestHandler):
    server: IvrServer

    def handle(self) -> None:
        try:
            phone = AgiPhone(self.rfile, self.wfile, self.server.prompts)
            call_id = re.sub(r"\W", "-", phone.env.get("agi_uniqueid", "")) or "call"
            caller = phone.env.get("agi_callerid", "")
            if self.server.flow.run(phone, caller, call_id) == HANGUP:
                phone.set_next(HANGUP)
        except (CallerHungUp, ConnectionError):
            pass
        except Exception:
            print("Call handed to the coordinator because of an error:")
            traceback.print_exc()
