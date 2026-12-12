"""Command line entry point.

Every command is a dry run by default (shows the plan, touches nothing).
Add --execute to run it; each ZC action is then confirmed one by one.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import subprocess
import sys
from datetime import date, datetime, time
from pathlib import Path

from .adapters.excel import HRSickReport, ReferenceGuideWorkbook
from .adapters.manual import ManualCallLog, ManualLive, ManualTeams, ManualZC
from .adapters.zaqencare import make_zaqencare
from .config import Settings
from .models import Booking, Program, Session, Shift
from .workflows.booking_ended_early import EndedEarlyCall, plan_ended_early
from .workflows.plan import Runner
from .workflows.short_staffed import plan_short_staffed
from .workflows.sick_call import plan_sick_call


def _time(s: str) -> time:
    return datetime.strptime(s, "%H:%M").time()


def _date(s: str) -> date:
    return date.fromisoformat(s)


class _NoSickBank:
    def balance(self, employee):
        return None


class _NotOpened:
    """Stands in for ZC during a dry run so no browser is launched."""
    def __getattr__(self, name):
        raise RuntimeError("ZC is not opened in dry-run mode")


@contextlib.contextmanager
def _zc(settings: Settings, execute: bool):
    if not execute:
        yield _NotOpened()
        return
    with make_zaqencare(settings) as zc:
        yield zc


def cmd_sick(a, s: Settings) -> None:
    shift = Shift(a.employee, Program(a.program), _date(a.date), _time(a.start), _time(a.end))
    bank = HRSickReport(s.hr_report_path) if s.hr_report_path else _NoSickBank()
    with _zc(s, a.execute) as zc:
        plan = plan_sick_call(shift, datetime.now(), zc, ManualLive(), ManualTeams(), bank)
        Runner(ManualCallLog(), "confirm" if a.execute else "dry-run").run(plan)


def cmd_ended_early(a, s: Settings) -> None:
    booking = Booking(a.client, Session(a.session), _date(a.date), _time(a.booked_start), _time(a.booked_end), a.worker)
    call = EndedEarlyCall(a.worker, booking, _time(a.ended), _time(a.next_start), Program(a.go_to), a.cancelled)
    with _zc(s, a.execute) as zc:
        plan = plan_ended_early(call, datetime.now(), zc, s.min_gap_minutes)
        Runner(ManualCallLog(), "confirm" if a.execute else "dry-run").run(plan)


def cmd_trim(a, s: Settings) -> None:
    if not s.reference_guide_path:
        sys.exit("Set REFERENCE_GUIDE_PATH in .env")
    wiggle = ReferenceGuideWorkbook(s.reference_guide_path).wiggle_room()
    day = _date(a.date)
    # Until we can read bookings off the ZC page, take them from a CSV: client,session,start,end[,worker]
    with open(a.bookings, newline="", encoding="utf-8") as f:
        bookings = [Booking(r["client"], Session(r["session"]), day, _time(r["start"]), _time(r["end"]), r.get("worker"))
                    for r in csv.DictReader(f)]
    with _zc(s, a.execute) as zc:
        plan = plan_short_staffed(bookings, wiggle, a.minutes_short, datetime.now(), zc)
        Runner(ManualCallLog(), "confirm" if a.execute else "dry-run").run(plan)


def cmd_triage(a, s: Settings) -> None:
    """Recognise each call, extract the details (one Claude call), draft plans; coordinator approves."""
    from .agent.extract import Extractor
    from .agent.triage import Systems, Triage, preview
    from .intake.directory import Directory
    from .intake.models import Line
    from .intake.sources import FolderInbox, LocalWhisper

    transcriber = LocalWhisper() if a.whisper else None
    inbox = FolderInbox(a.inbox or s.inbox_dir, transcriber)
    if a.file:
        calls = [inbox.load(a.file)]
        if a.caller:
            calls[0].caller_number = a.caller
        if a.line:
            calls[0].line = Line(a.line)
    else:
        inbox.folder.mkdir(parents=True, exist_ok=True)
        calls = list(inbox.new_calls())
        if not calls:
            print(f"No calls in {inbox.folder}")
            return

    bank = HRSickReport(s.hr_report_path) if s.hr_report_path else _NoSickBank()
    directory = Directory.from_csv(s.staff_csv, s.clients_csv)
    extractor = Extractor(model=s.claude_model, effort=s.claude_effort, usage_log=s.usage_log)
    ask = (lambda q: input(f"  ? {q}\n  > ")) if a.interactive else (lambda q: "")

    with _zc(s, a.execute) as zc:
        systems = Systems(zc, ManualLive(), ManualTeams(), bank, directory, ask, s.min_gap_minutes)
        triage = Triage(extractor, systems)
        for call in calls:
            print(f"\n=== Call {call.call_id} ({call.received_at:%b %d %H:%M}, {call.line.value}) ===")
            result = triage.run(call)
            print(result.summary)
            if result.usage:
                print(f"(API cost for this call: ${result.usage.cost:.4f})")
            for s_ in result.skipped:
                print(f"SKIPPED: {s_}")
            for i, p in enumerate(result.proposals, 1):
                print(f"\n[{i}] {p.kind}: {p.summary}\n{preview(p.plan)}")
                if a.execute and input(f"Run proposal {i}? [y/N] ").strip().lower() == "y":
                    Runner(ManualCallLog(), "confirm").run(p.plan)
            if a.execute and not a.file:
                inbox.mark_done(call)


def _site_now(s: Settings) -> datetime:
    if not s.site_timezone:
        return datetime.now()
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo(s.site_timezone)).replace(tzinfo=None)


def _reports(a, s: Settings):
    from .ivr.data import Reports
    return Reports(s.ivr_dir / ("demo" if a.demo else "live") / "reports.db")


def cmd_ivr(a, s: Settings) -> None:
    """Answer calls that Asterisk sends us (see docker-compose.yml)."""
    import shutil
    from .ivr import flow
    from .ivr.data import CsvShifts, load_staff, write_demo
    from .ivr.server import IvrServer
    from .ivr.speech import Prompts

    if a.demo:
        staff_csv, shifts_csv = write_demo(s.ivr_dir / "demo", _site_now(s))
    elif s.staff_csv and s.shifts_csv:
        staff_csv, shifts_csv = s.staff_csv, s.shifts_csv
    else:
        sys.exit("Set STAFF_CSV and SHIFTS_CSV in .env, or add --demo to use made-up data")

    staff, shifts = load_staff(staff_csv), CsvShifts(shifts_csv)
    (s.ivr_dir / "recordings").mkdir(parents=True, exist_ok=True)
    prompts = Prompts(s.ivr_dir / "sounds")
    texts = list(flow.FIXED_PROMPTS)
    for e in staff.values():     # make the voice files now, so callers rarely wait for them
        for i, shift in enumerate(shifts.upcoming(e, _site_now(s), flow.MAX_SHIFTS), 1):
            texts += [flow.shift_option(i, shift), flow.shift_chosen(shift)]
    print("Preparing voice prompts...", flush=True)
    prompts.prepare(texts)
    # Asterisk plays this one by itself, so it needs a fixed name.
    shutil.copyfile(prompts.folder / f"{prompts.name(flow.UNAVAILABLE)}.wav", prompts.folder / "unavailable.wav")

    sick = flow.SickCallFlow(staff, shifts, _reports(a, s), lambda: _site_now(s), s.urgent_hours,
                             lambda msg: print(msg, flush=True))
    with IvrServer(("127.0.0.1", 4573), sick, prompts) as server:
        print(f"Ready for calls ({'made-up' if a.demo else 'real'} data). Ctrl+C to stop.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("Stopped")


def cmd_review(a, s: Settings) -> None:
    """Show reported sick calls with the drafted steps; with --execute, work through them."""
    reports = _reports(a, s)
    new = reports.new()
    if not new:
        print("No new sick calls")
        return
    bank = HRSickReport(s.hr_report_path) if s.hr_report_path and not a.demo else _NoSickBank()
    if a.demo or not s.zc_base_url:
        _review(a, s, reports, new, bank, ManualZC())      # made-up shifts are not in ZaqenCare
        return
    with _zc(s, a.execute) as zc:
        _review(a, s, reports, new, bank, zc)


def _review(a, s: Settings, reports, new, bank, zc) -> None:
    from .agent.triage import preview
    whisper = None
    for r in new:
        audio = s.ivr_dir / "recordings" / r.recording
        reason = r.reason
        if reason is None and a.whisper and audio.exists():
            from .intake.sources import LocalWhisper
            whisper = whisper or LocalWhisper()
            reason = whisper.transcribe(audio)
            reports.set_reason(r.id, reason)
        plan = plan_sick_call(r.shift, r.called_at, zc, ManualLive(), ManualTeams(), bank)
        if not r.number_matches:
            plan.notes.insert(0, f"CHECK WHO CALLED: {r.caller_number or 'hidden number'} is not "
                                 f"{r.shift.employee}'s number on file")
        print(f"\n=== #{r.id} {r.shift.employee}, called {r.called_at:%b %d %H:%M} ===")
        print(f"Message: {reason or (audio if audio.exists() else 'none left')}")
        print(preview(plan))
        if not a.execute:
            continue
        answer = input("Work on this one? [y = yes, d = dismiss, N = later] ").strip().lower()
        if answer == "d":
            reports.set_status(r.id, "dismissed")
        elif answer == "y":
            Runner(ManualCallLog(), "confirm").run(plan)
            if all(x.done for x in plan.actions):
                reports.set_status(r.id, "handled")
            else:
                print("Some steps were skipped, so this stays on the list")


def _twilio(s: Settings):
    from .intake.twilio import Twilio
    return Twilio(s.twilio_account_sid, s.twilio_auth_token)


def cmd_call_me(a, s: Settings) -> None:
    if not a.execute:
        print(f"Dry run: Twilio would ring {s.my_phone or '(MY_PHONE not set)'} from "
              f"{s.twilio_number or '(TWILIO_NUMBER not set)'} and record your message. Add --execute to call.")
        return
    sid = _twilio(s).call_me(s.my_phone, s.twilio_number)
    print(f"Calling {s.my_phone} ({sid}). After you hang up, run: python -m oncall twilio-pull")


def cmd_twilio_pull(a, s: Settings) -> None:
    saved, ignored = _twilio(s).pull(s.inbox_dir, s.twilio_allowed_callers, a.days)
    for f in saved:
        print(f"Saved {f}")
    print(f"{len(saved)} new recording(s), {ignored} ignored (caller not in TWILIO_ALLOWED_CALLERS)")
    if saved:
        print("Next: python -m oncall triage --whisper --interactive")


def cmd_zc_login(a, s: Settings) -> None:
    from .adapters.zaqencare.browser import interactive_login
    interactive_login(s)


def cmd_zc_codegen(a, s: Settings) -> None:
    """Record real ZC selectors by clicking through the app."""
    args = [sys.executable, "-m", "playwright", "codegen", "--target", "python"]
    if s.zc_storage_state.exists():
        args += ["--load-storage", str(s.zc_storage_state)]
    subprocess.run(args + [s.zc_base_url], check=False)


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="oncall", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    programs = [x.value for x in Program]

    sp = sub.add_parser("sick", help="Workflow A: staff sick call")
    sp.add_argument("--employee", required=True)
    sp.add_argument("--program", required=True, choices=programs)
    sp.add_argument("--date", required=True, help="YYYY-MM-DD")
    sp.add_argument("--start", required=True, help="HH:MM")
    sp.add_argument("--end", required=True, help="HH:MM")
    sp.add_argument("--execute", action="store_true")
    sp.set_defaults(fn=cmd_sick)

    ep = sub.add_parser("ended-early", help="Workflow C: booking ended early / client cancelled")
    ep.add_argument("--worker", required=True)
    ep.add_argument("--client", required=True)
    ep.add_argument("--session", required=True, choices=["AM", "PM"])
    ep.add_argument("--date", required=True)
    ep.add_argument("--booked-start", required=True)
    ep.add_argument("--booked-end", required=True)
    ep.add_argument("--ended", required=True, help="when it actually ended, HH:MM")
    ep.add_argument("--next-start", required=True, help="worker's next booking, HH:MM")
    ep.add_argument("--go-to", default="87NV", choices=["WP", "87NV"])
    ep.add_argument("--cancelled", metavar="REASON", help="client cancelled / not home")
    ep.add_argument("--execute", action="store_true")
    ep.set_defaults(fn=cmd_ended_early)

    tp = sub.add_parser("trim", help="Workflow B: short-staffed, trim outreach bookings")
    tp.add_argument("--date", required=True)
    tp.add_argument("--minutes-short", required=True, type=int)
    tp.add_argument("--bookings", required=True, type=Path, help="CSV: client,session,start,end[,worker]")
    tp.add_argument("--execute", action="store_true")
    tp.set_defaults(fn=cmd_trim)

    gp = sub.add_parser("triage", help="AI agent: read calls/voicemails, extract details, draft the workflow")
    gp.add_argument("file", nargs="?", type=Path, help="one transcript (.txt) or recording; default: whole inbox")
    gp.add_argument("--inbox", type=Path, help="folder of calls (default INBOX_DIR)")
    gp.add_argument("--caller", help="caller phone number (if no sidecar .json)")
    gp.add_argument("--line", choices=["coordinator", "client"])
    gp.add_argument("--whisper", action="store_true", help="transcribe audio locally with faster-whisper")
    gp.add_argument("--interactive", action="store_true", help="ask me for details the call left out")
    gp.add_argument("--execute", action="store_true", help="after review, run approved plans")
    gp.set_defaults(fn=cmd_triage)

    ip = sub.add_parser("ivr", help="Answer the sick-call phone menu (Asterisk must be running)")
    ip.add_argument("--demo", action="store_true", help="use made-up staff and shifts")
    ip.set_defaults(fn=cmd_ivr)

    rp = sub.add_parser("review", help="Review sick calls taken by the phone menu")
    rp.add_argument("--demo", action="store_true", help="review calls made with the made-up data")
    rp.add_argument("--whisper", action="store_true", help="transcribe messages locally with faster-whisper")
    rp.add_argument("--execute", action="store_true", help="work through the steps, confirming each")
    rp.set_defaults(fn=cmd_review)

    cp = sub.add_parser("call-me", help="Twilio rings MY_PHONE and records your message")
    cp.add_argument("--execute", action="store_true", help="really place the call (Twilio charges for it)")
    cp.set_defaults(fn=cmd_call_me)

    pp = sub.add_parser("twilio-pull", help="Download new Twilio recordings into the inbox")
    pp.add_argument("--days", type=int, default=2, help="how far back to look (default 2)")
    pp.set_defaults(fn=cmd_twilio_pull)

    sub.add_parser("zc-login", help="Log in to ZaqenCare once and save the session").set_defaults(fn=cmd_zc_login)
    sub.add_parser("zc-codegen", help="Record ZC selectors with Playwright codegen").set_defaults(fn=cmd_zc_codegen)

    a = p.parse_args(argv)
    from .adapters.zaqencare.api import ZaqenCareError
    from .intake.twilio import TwilioError
    try:
        a.fn(a, Settings.load())
    except (TwilioError, ZaqenCareError) as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
