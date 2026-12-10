# zaqen: on-call coordinator automation

Automates the workflows in `On-Call Workflow Sick Calls, Booking Ended Early & Call Logging.pdf`.

ZaqenCare (ZC) has no API yet, so ZC is driven through the browser with Playwright. ZC sits behind one
interface (`oncall/ports.py → SchedulingSystem`). When ZC ships an API, fill in
`oncall/adapters/zaqencare/api.py` and set `ZC_BACKEND=api`. No workflow code changes.

```
oncall/
  models.py              domain types (Shift, Booking, OnCallLogEntry, ...)
  rules.py               pure rules from the PDF (Sick Paid/Unpaid, Teams subject, gap, trim order)
  ports.py               one interface per system: ZC, Live, Teams, On Call Log, HR report, Reference Guide
  workflows/             A sick_call, B short_staffed, C booking_ended_early; plan → approve → execute
  adapters/zaqencare/    browser.py (Playwright, now) | api.py (later) | selectors.py (all ZC selectors)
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

- **ZC selectors are placeholders.** Record real ones with `python -m oncall zc-codegen` and put them in
  `adapters/zaqencare/selectors.py`. `list_bookings` (reading the schedule) is not built.
- **Teams, Live, On Call Log** print instructions for now; Graph-backed adapters come next.
- **Excel layouts are assumed** (see tests). Check them against the real workbooks.
- **Rules marked (confirm) in the PDF** are flagged `CONFIRM` in `rules.py`: Sick Paid/Unpaid cut-off,
  minimum gap for a tile (30 min default), the WP staff office name, Rules/Seniority check.
