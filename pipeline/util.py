"""Small shared helpers: config loading, dates, slugs, URLs, ticker parsing."""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
EASTERN = ZoneInfo("America/New_York")


def load_yaml(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def load_settings(config_dir: Path | None = None) -> dict:
    return load_yaml((config_dir or REPO_ROOT / "config") / "settings.yaml")


def load_topics(config_dir: Path | None = None) -> dict:
    return load_yaml((config_dir or REPO_ROOT / "config") / "topics.yaml")


def today_eastern() -> dt.date:
    return dt.datetime.now(EASTERN).date()


def slugify(text: str, max_len: int = 50) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (slug[:max_len].rstrip("-")) or "topic"


TICKER_RE = re.compile(r"^\$?[A-Z]{1,5}([.\-][A-Z]{1,2})?$")


def parse_ticker_list(topic: str) -> list[str] | None:
    """Return tickers if the topic is a comma/space-separated ticker list, else None.

    "AAPL, NVDA, TSLA" -> ["AAPL", "NVDA", "TSLA"]; "AI chips" -> None.
    """
    parts = [p.strip() for p in re.split(r"[,\s]+", topic.strip()) if p.strip()]
    if not parts or not all(TICKER_RE.match(p) for p in parts):
        return None
    # A single all-caps word like "AI" is too ambiguous to treat as a ticker list.
    if len(parts) == 1 and len(parts[0].lstrip("$")) <= 2:
        return None
    return [p.lstrip("$").upper() for p in parts]


def normalize_url(url: str) -> str:
    """Lowercase host, drop query/fragment/trailing slash, for dedupe and matching."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    host = parts.netloc.lower().removeprefix("www.")
    path = parts.path.rstrip("/")
    return urlunsplit(("https", host, path, "", ""))


def domain_of(url: str) -> str:
    try:
        return urlsplit(url).netloc.lower().removeprefix("www.")
    except ValueError:
        return ""


DATE_FORMATS = ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%SZ", "%B %d, %Y", "%b %d, %Y", "%m/%d/%Y")


def parse_date(value) -> dt.date | None:
    if not value:
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    text = str(value).strip()
    try:
        return dt.datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    for fmt in DATE_FORMATS:
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    if m:
        try:
            return dt.date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return None
    return None


def add_trading_days(start: dt.date, n: int) -> dt.date:
    """Add n weekdays (US holidays are not modeled; grading uses the next available close)."""
    d = start
    while n > 0:
        d += dt.timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def clamp(x: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, x))
