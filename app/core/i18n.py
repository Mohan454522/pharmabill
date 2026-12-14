"""Internationalization loader backed by locales/*.json."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.core.config import get_settings


@lru_cache(maxsize=8)
def load_locale(locale: str, locales_dir: str) -> dict[str, Any]:
    """Load and cache locale JSON dictionary."""
    path = Path(locales_dir) / f"{locale}.json"
    if not path.exists():
        raise FileNotFoundError(f"Locale file not found: {path}")
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def get_translations(locale: str | None = None, locales_dir: Path | None = None) -> dict[str, Any]:
    """Return full translation dictionary for active locale."""
    settings = get_settings()
    loc = locale or settings.default_locale
    loc_dir = locales_dir or settings.locales_dir
    return load_locale(loc, str(loc_dir))


def t(key: str, locale: str | None = None, **kwargs: Any) -> str:
    """Look up a dotted translation key and format placeholders if provided."""
    data = get_translations(locale=locale)
    cur: Any = data
    for part in key.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return key
    text = str(cur)
    if kwargs:
        return text.format(**kwargs)
    return text
