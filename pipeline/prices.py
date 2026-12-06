"""Price data: current price and recent move per ticker (yfinance), plus a mock for dry runs."""
from __future__ import annotations

import datetime as dt
import hashlib
import random


def _pct(a: float, b: float) -> float | None:
    if a is None or b in (None, 0):
        return None
    return round((a / b - 1) * 100, 2)


def snapshot_from_closes(ticker: str, closes: list[tuple[dt.date, float]]) -> dict:
    """closes: ascending list of (date, close). Returns price + 1d/5d/21d moves."""
    if not closes:
        return {"ticker": ticker, "price": None, "as_of": None, "chg_1d_pct": None, "chg_5d_pct": None, "chg_1m_pct": None}
    last_d, last = closes[-1]

    def back(n):
        return closes[-1 - n][1] if len(closes) > n else None

    return {
        "ticker": ticker,
        "price": round(last, 2),
        "as_of": last_d.isoformat(),
        "chg_1d_pct": _pct(last, back(1)),
        "chg_5d_pct": _pct(last, back(5)),
        "chg_1m_pct": _pct(last, back(21)),
    }


class YFinancePrices:
    """Free, unofficial Yahoo Finance data. Good enough for research, not for trading."""

    def __init__(self):
        import yfinance  # imported lazily so dry runs and tests don't need network

        self.yf = yfinance

    def _closes(self, ticker: str, start: dt.date, end: dt.date) -> list[tuple[dt.date, float]]:
        try:
            hist = self.yf.Ticker(ticker).history(start=start.isoformat(), end=end.isoformat(), auto_adjust=False)
        except Exception as exc:  # network / delisted / bad symbol
            print(f"[prices] {ticker}: {type(exc).__name__}: {exc}")
            return []
        if hist is None or hist.empty or "Close" not in hist:
            return []
        return [(idx.date(), float(v)) for idx, v in hist["Close"].dropna().items()]

    def snapshot(self, ticker: str, as_of: dt.date) -> dict:
        closes = self._closes(ticker, as_of - dt.timedelta(days=45), as_of + dt.timedelta(days=1))
        return snapshot_from_closes(ticker, closes)

    def close_on_or_after(self, ticker: str, day: dt.date, today: dt.date) -> tuple[dt.date, float] | None:
        """First close on or after `day` (None if that session has not closed yet)."""
        if day >= today:
            return None
        closes = self._closes(ticker, day, min(day + dt.timedelta(days=8), today + dt.timedelta(days=1)))
        closes = [c for c in closes if day <= c[0] < today]
        return closes[0] if closes else None


    def next_earnings(self, ticker: str, as_of: dt.date) -> str | None:
        """Next scheduled earnings date (ISO) if Yahoo has one within 45 days, else None."""
        try:
            cal = self.yf.Ticker(ticker).calendar or {}
        except Exception as exc:
            print(f"[calendar] {ticker}: {type(exc).__name__}")
            return None
        dates = cal.get("Earnings Date") if isinstance(cal, dict) else None
        for d in dates or []:
            d = d.date() if isinstance(d, dt.datetime) else d
            if isinstance(d, dt.date) and as_of <= d <= as_of + dt.timedelta(days=45):
                return d.isoformat()
        return None


class MockPrices:
    """Deterministic fake prices (random walk seeded by ticker) for dry runs and tests."""

    def __init__(self, start: dt.date = dt.date(2026, 1, 1), end: dt.date = dt.date(2027, 12, 31)):
        self.start, self.end = start, end
        self._cache: dict[str, list[tuple[dt.date, float]]] = {}

    def _series(self, ticker: str) -> list[tuple[dt.date, float]]:
        if ticker not in self._cache:
            seed = int(hashlib.sha256(ticker.encode()).hexdigest()[:8], 16)
            rng = random.Random(seed)
            price = 20 + seed % 400
            d, out = self.start, []
            while d <= self.end:
                if d.weekday() < 5:
                    price *= 1 + rng.gauss(0.0004, 0.018)
                    out.append((d, round(price, 2)))
                d += dt.timedelta(days=1)
            self._cache[ticker] = out
        return self._cache[ticker]

    def snapshot(self, ticker: str, as_of: dt.date) -> dict:
        closes = [c for c in self._series(ticker) if c[0] < as_of]
        return snapshot_from_closes(ticker, closes[-30:])

    def close_on_or_after(self, ticker: str, day: dt.date, today: dt.date) -> tuple[dt.date, float] | None:
        for d, p in self._series(ticker):
            if day <= d < today:
                return d, p
        return None


    def next_earnings(self, ticker: str, as_of: dt.date) -> str | None:
        seed = int(hashlib.sha256(ticker.encode()).hexdigest()[:8], 16)
        return None if seed % 3 == 0 else (as_of + dt.timedelta(days=3 + seed % 30)).isoformat()


def get_snapshots(provider, tickers: list[str], as_of: dt.date) -> dict[str, dict]:
    snaps = {}
    for t in tickers:
        snap = provider.snapshot(t, as_of)
        snap["next_earnings"] = provider.next_earnings(t, as_of)
        snaps[t] = snap
    return snaps
