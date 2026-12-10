"""Settings, read from environment variables (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass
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
        )
