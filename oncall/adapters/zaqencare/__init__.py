"""Pick the ZaqenCare backend from settings. This is the only switch point."""
from __future__ import annotations

from ...config import Settings


def make_zaqencare(settings: Settings):
    if settings.zc_backend == "browser":
        from .browser import ZaqenCareBrowser  # imports Playwright lazily
        return ZaqenCareBrowser(settings)
    if settings.zc_backend == "api":
        from .api import ZaqenCareAPI
        return ZaqenCareAPI(settings)
    raise ValueError(f"Unknown ZC_BACKEND: {settings.zc_backend!r} (use 'browser' or 'api')")
