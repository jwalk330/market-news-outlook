"""Prediction tracking: append to predictions.csv, grade due predictions, compute hit rates.

Entry price = last close before the run. A prediction is due at the close N trading days
after the run date (1d=1, 1w=5, 1m=21; set in settings.yaml) and graded on the first
available close on or after that day.
Hit rules: UP hits if the return is > 0, DOWN if < 0, NEUTRAL if |return| stays inside
the neutral band for its horizon.
"""
from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path

from .util import add_trading_days, parse_date

FIELDS = ["id", "date", "topic", "ticker", "direction", "horizon", "confidence", "entry_price",
          "due_date", "status", "exit_date", "exit_price", "return_pct", "hit", "signals"]


def read_predictions(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return [dict(r) for r in csv.DictReader(fh)]


def write_predictions(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDS})


def grade(rows: list[dict], prices, settings: dict, today: dt.date) -> list[dict]:
    """Grade every open prediction whose due date has passed. Returns the rows graded now."""
    band = settings["grading"]["neutral_band_pct"]
    graded_now = []
    for r in rows:
        if r.get("status") != "open":
            continue
        due = parse_date(r.get("due_date"))
        if due is None or due >= today:
            continue
        try:
            entry = float(r["entry_price"])
        except (TypeError, ValueError):
            r["status"] = "no_price"
            continue
        found = prices.close_on_or_after(r["ticker"], due, today)
        if not found:
            if (today - due).days > 10:
                r["status"] = "no_price"  # delisted / bad symbol; stop retrying
            continue
        exit_d, exit_p = found
        ret = (exit_p / entry - 1) * 100
        d = r["direction"]
        if d == "UP":
            hit = ret > 0
        elif d == "DOWN":
            hit = ret < 0
        else:
            hit = abs(ret) <= float(band.get(r["horizon"], 2.5))
        r.update({
            "status": "graded", "exit_date": exit_d.isoformat(), "exit_price": f"{exit_p:.2f}",
            "return_pct": f"{ret:.2f}", "hit": "1" if hit else "0",
        })
        graded_now.append(dict(r))
    return graded_now


def append_predictions(rows: list[dict], predictions: list[dict], run_date: dt.date, topic_slug: str, settings: dict) -> int:
    """Add this run's predictions. Re-running the same topic on the same day replaces its open rows."""
    rows[:] = [r for r in rows if not (r["date"] == run_date.isoformat() and r["topic"] == topic_slug and r["status"] == "open")]
    days = settings["grading"]["horizon_trading_days"]
    added = 0
    for p in predictions:
        if p.get("price") is None:
            continue  # cannot grade without an entry price
        rows.append({
            "id": f"{run_date.isoformat()}-{topic_slug}-{p['ticker']}",
            "date": run_date.isoformat(),
            "topic": topic_slug,
            "ticker": p["ticker"],
            "direction": p["direction"],
            "horizon": p["horizon"],
            "confidence": str(p["confidence"]),
            "entry_price": f"{p['price']:.2f}",
            "due_date": add_trading_days(run_date, int(days[p["horizon"]])).isoformat(),
            "status": "open",
            "exit_date": "", "exit_price": "", "return_pct": "", "hit": "",
            "signals": "+".join(p.get("signals") or []),
        })
        added += 1
    return added


def _rate(rows: list[dict]) -> dict:
    n = len(rows)
    hits = sum(r["hit"] == "1" for r in rows)
    return {"n": n, "hits": hits, "hit_rate": round(100 * hits / n, 1) if n else None}


def stats(rows: list[dict], settings: dict) -> dict:
    graded = [r for r in rows if r.get("status") == "graded"]
    bands = []
    for lo, hi in settings["grading"]["confidence_bands"]:
        in_band = [r for r in graded if lo <= int(float(r["confidence"] or 0)) <= hi]
        bands.append({"band": f"{lo}-{hi}", **_rate(in_band)})
    by_dir = {d: _rate([r for r in graded if r["direction"] == d]) for d in ("UP", "DOWN", "NEUTRAL")}
    by_h = {h: _rate([r for r in graded if r["horizon"] == h]) for h in ("1d", "1w", "1m")}
    # Which idea is working? A call can carry several signals; it counts under each.
    by_sig = {s: _rate([r for r in graded if s in (r.get("signals") or "").split("+")])
              for s in ("direct", "read_through", "earnings_drift", "earnings_in_window")}
    return {
        "overall": _rate(graded),
        "by_confidence_band": bands,
        "by_direction": by_dir,
        "by_horizon": by_h,
        "by_signal": by_sig,
        "open": sum(r.get("status") == "open" for r in rows),
        "total": len(rows),
    }
