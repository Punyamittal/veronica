# zaqen: on-call coordinator automation

Automates the workflows in `On-Call Workflow Sick Calls, Booking Ended Early & Call Logging.pdf`.

ZaqenCare (ZC) is changed through the internal API its own website uses (`ZC_BACKEND=api`,
`oncall/adapters/zaqencare/api.py`). It is undocumented, so a ZC update may break it. So far it can mark someone
unavailable (sick); it refuses unless exactly one scheduled shift matches. The other actions are not built.
ZC sits behind one interface (`oncall/ports.py → SchedulingSystem`), so workflows do not depend on this.
`python -m oncall zc-login` saves a login that lasts about 8 hours.

```
oncall/
  models.py              domain types (Shift, Booking, OnCallLogEntry, ...)
  rules.py               pure rules from the PDF (Sick Paid/Unpaid, Teams subject, gap, trim order)
  ports.py               one interface per system: ZC, Live, Teams, On Call Log, HR report, Reference Guide
  workflows/             A sick_call, B short_staffed, C booking_ended_early; plan → approve → execute
  adapters/zaqencare/    api.py (in use) | browser.py (Playwright, unchecked) | selectors.py (placeholders)
  adapters/excel.py      HR Sick Entitlement tab, Reference Guide OR Wiggle Room tab
  adapters/manual.py     Teams / Live / On Call Log: print what to paste until Graph access exists
```

## AI call triage (`python -m oncall triage`)

```
call / voicemail ──► intake (caller number, line, time, transcript) ──► Claude agent ──► drafted plans ──► coordinator approves ──► ZC / Live / Teams / Log
                     oncall/intake/                                     oncall/agent/      workflows A, C, D     Runner (y/N per step)
```

- **Recognising the call:** `intake/directory.py` matches the caller number and names heard in the call
  against `STAFF_CSV` / `CLIENTS_CSV` (fuzzy, because transcripts misspell names).
- **Getting the information:** exactly **one** Claude call per phone call (`agent/extract.py`, low effort,
  structured JSON output, cached instructions). Everything else is free code (`agent/triage.py`): name
  matching, sick hours, asking the coordinator for missing details (`--interactive`), building plans.
  Empty transcripts make no API call. Spend per call is printed and logged to `api_usage.csv`.
  Model is one setting: `CLAUDE_MODEL` (default `claude-opus-5-5`; `claude-haiku-5-5` is ~40x cheaper).
- **Nothing changes without approval.** `--execute` asks before each plan and each step.
- **Calls in:** today a folder (`inbox/`) of transcripts or recordings with an optional sidecar `.json`
  (`caller_number`, `line`, `kind`, `received_at`). Recordings are transcribed on this machine with
  faster-whisper (`--whisper`). Live phone capture is a new `CallSource`, not a rewrite.

```
python -m oncall triage inbox/call1.txt --caller 4165550101 --interactive --verbose
python -m oncall triage --execute          # every call in inbox/, then move to inbox/processed/
```

## Sick-call phone menu (pilot)

Callers press 1, type their employee number, pick their shift and leave a short message. The menu only saves
the report; the coordinator reviews the drafted steps. Pressing 0, pressing nothing, repeated mistakes, a shift
starting within `URGENT_HOURS`, or any failure rings the coordinator.

```
softphone ──SIP──► Asterisk (Docker, telephony/) ──FastAGI──► python -m oncall ivr ──► ivr_data/*/reports.db ──► review
```

Try it with made-up data (Docker Desktop must be running, and `SIP_PASSWORD` set in `.env`):

```
docker compose up -d --build              # phone system
python -m oncall ivr --demo               # menu; leave this window open
python -m oncall review --demo            # drafted steps; --whisper to transcribe, --execute to work through them
docker compose down                       # stop the phone system
```

Softphone account: user `worker`, server `127.0.0.1`, UDP, password = `SIP_PASSWORD`. Dial **600**.
Demo employee numbers: 1001 (three shifts), 1002 (starts soon), 1003 (no shifts). A second softphone logged in
as `coordinator` receives the transferred calls.

Files: `oncall/ivr/flow.py` (menu and wording), `server.py` (Asterisk connection), `speech.py` (voice), `data.py`.

Before real use: a phone line (SIP trunk), an always-on server, a carrier-level fallback to the on-call phone,
a real schedule export, alerts to the coordinator, and a decision on how long recordings are kept.

## Phone calls through Twilio

```
python -m oncall call-me --execute               # Twilio rings MY_PHONE; speak after the beep, hang up
python -m oncall twilio-pull                     # download new recordings into inbox/
python -m oncall triage --whisper --interactive  # transcribe locally, draft plans
```

Fill in the Twilio block in `.env`. Recordings are polled, so no web server or tunnel is needed.
To let people dial in, put `RECORD_TWIML` from `oncall/intake/twilio.py` in a TwiML Bin and select it as
the Twilio number's "A call comes in" handler. Recordings also stay in the Twilio account until deleted there.

## Setup

```
pip install -r requirements.txt
python -m playwright install chromium
copy .env.example .env        # fill in ZC_BASE_URL and workbook paths
python -m oncall zc-login     # log in once by hand; session saved to .auth/ (no password stored)
```

## Use

Every command is a **dry run** unless you add `--execute`; then each ZC action asks y/N first.

```
python -m oncall sick --employee "Jane Doe" --program WP --date 2026-11-24 --start 07:00 --end 12:00
python -m oncall ended-early --worker Sam --client "Mr Smith" --session AM --date 2026-11-24 \
    --booked-start 10:00 --booked-end 11:00 --ended 10:50 --next-start 11:45 --go-to 87NV
python -m oncall trim --date 2026-11-24 --minutes-short 60 --bookings bookings.csv
python -m pytest
```

## Not done yet

- **ZaqenCare:** only marking someone sick is built. Assigning, adding, editing, cancelling and listing are not.
  The browser backend's selectors are still placeholders.
- **Teams, Live, On Call Log** print instructions for now; Graph-backed adapters come next.
- **Excel layouts are assumed** (see tests). Check them against the real workbooks.
- **Rules marked (confirm) in the PDF** are flagged `CONFIRM` in `rules.py`: Sick Paid/Unpaid cut-off,
  minimum gap for a tile (30 min default), the WP staff office name, Rules/Seniority check.
