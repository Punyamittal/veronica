"""Settings, read from environment variables (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


@dataclass(frozen=True)
class Settings:
    zc_backend: str                 # "browser" now, "api" once ZC has one
    zc_base_url: str
    zc_storage_state: Path          # saved login session for Playwright
    headless: bool
    hr_report_path: Optional[Path]
    reference_guide_path: Optional[Path]
    min_gap_minutes: int
    staff_csv: Optional[Path] = None
    clients_csv: Optional[Path] = None
    inbox_dir: Path = ROOT / "inbox"
    claude_model: str = "claude-opus-5-5"
    claude_effort: str = "low"
    usage_log: Path = ROOT / "api_usage.csv"
    zc_api_url: str = ""
    shifts_csv: Optional[Path] = None
    ivr_dir: Path = ROOT / "ivr_data"
    urgent_hours: float = 4                        # a shift starting sooner also rings the coordinator
    site_timezone: str = ""                        # e.g. America/Toronto; empty = this computer's clock
    twilio_account_sid: str = ""
    twilio_auth_token: str = field(default="", repr=False)
    twilio_number: str = ""
    my_phone: str = ""
    twilio_allowed_callers: tuple[str, ...] = ()   # empty = accept every caller

    @classmethod
    def load(cls) -> "Settings":
        _load_dotenv(ROOT / ".env")
        env = os.environ.get
        hr = env("HR_REPORT_PATH")
        guide = env("REFERENCE_GUIDE_PATH")
        return cls(
            zc_backend=env("ZC_BACKEND", "browser"),
            zc_base_url=env("ZC_BASE_URL", ""),
            zc_storage_state=Path(env("ZC_STORAGE_STATE", str(ROOT / ".auth" / "zc.json"))),
            headless=env("HEADLESS", "false").lower() == "true",
            hr_report_path=Path(hr) if hr else None,
            reference_guide_path=Path(guide) if guide else None,
            min_gap_minutes=int(env("MIN_GAP_MINUTES", "30")),
            staff_csv=Path(env("STAFF_CSV")) if env("STAFF_CSV") else None,
            clients_csv=Path(env("CLIENTS_CSV")) if env("CLIENTS_CSV") else None,
            inbox_dir=Path(env("INBOX_DIR", str(ROOT / "inbox"))),
            claude_model=env("CLAUDE_MODEL", "claude-opus-5-5"),
            claude_effort=env("CLAUDE_EFFORT", "low"),
            usage_log=Path(env("USAGE_LOG", str(ROOT / "api_usage.csv"))),
            zc_api_url=env("ZC_API_URL", ""),
            shifts_csv=Path(env("SHIFTS_CSV")) if env("SHIFTS_CSV") else None,
            urgent_hours=float(env("URGENT_HOURS") or 4),
            site_timezone=env("SITE_TIMEZONE", ""),
            twilio_account_sid=env("TWILIO_ACCOUNT_SID", ""),
            twilio_auth_token=env("TWILIO_AUTH_TOKEN", ""),
            twilio_number=env("TWILIO_NUMBER", ""),
            my_phone=env("MY_PHONE", ""),
            twilio_allowed_callers=tuple(n.strip() for n in env("TWILIO_ALLOWED_CALLERS", "").split(",") if n.strip()),
        )
