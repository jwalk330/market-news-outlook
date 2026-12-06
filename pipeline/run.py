"""Entry point: python -m pipeline.run --topic "AI chips" [--dry-run]

Order of work for each topic:
  0. grade older predictions whose horizon has passed
  1. PULL news (Perplexity) + prices (yfinance)
  2. ORGANIZE (Claude) + READ-THROUGH to related companies (Claude)
  3. RANK + write-up (Claude, scored in code)
  4. FORMAT/OUTPUT report .md/.json, PWA data, predictions.csv, usage log
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import sys
from pathlib import Path

from . import DISCLAIMER
from .budget import Budget, BudgetExceeded
from .guardrails import scrub_obj
from .llm import ClaudeLLM, LLMError, MockLLM
from .organize import group_by_ticker, organize
from .prices import MockPrices, YFinancePrices, get_snapshots
from .news_claude import ClaudeNewsClient
from .pull import PerplexityClient, RawResponse, pull_news
from .rank import rank, select_tickers
from .readthrough import find_readthrough
from .report import build_summary, write_outputs
from .tracking import append_predictions, grade, read_predictions, stats, write_predictions
from .util import REPO_ROOT, load_settings, load_topics, parse_ticker_list, slugify, today_eastern

FIXTURES = REPO_ROOT / "tests" / "fixtures"


# ---------------------------------------------------------------- dry-run fakes
def _fill_dates(text: str, run_date: dt.date) -> str:
    """Fixtures use {{D-3}} for 'three days before the run' so a dry run works on any date."""
    return re.sub(r"\{\{D-(\d+)\}\}", lambda m: (run_date - dt.timedelta(days=int(m[1]))).isoformat(), text)


class MockPerplexity:
    def __init__(self, budget: Budget, run_date: dt.date, path: Path = FIXTURES / "perplexity_responses.json"):
        self.budget = budget
        self.responses = json.loads(_fill_dates(path.read_text(encoding="utf-8"), run_date))
        self.i = 0

    def search(self, query: str, category: str) -> RawResponse:
        self.budget.check("perplexity")
        payload = self.responses[self.i % len(self.responses)]
        self.i += 1
        u = payload.get("usage", {})
        self.budget.record("perplexity", f"pull:{category} (mock)", u.get("prompt_tokens", 0), u.get("completion_tokens", 0))
        return RawResponse(category, payload)


def prepare_dry_root(root: Path, run_date: dt.date) -> None:
    if root.exists():
        shutil.rmtree(root)
    (root / "docs" / "data").mkdir(parents=True)
    seed_path = root / "predictions.csv"
    seed_path.write_text(_fill_dates((FIXTURES / "predictions_seed.csv").read_text(encoding="utf-8"), run_date), encoding="utf-8")
    # Give open seed predictions a realistic entry price from the mock price series.
    mock = MockPrices()
    rows = read_predictions(seed_path)
    for r in rows:
        if r["status"] == "open":
            snap = mock.snapshot(r["ticker"], dt.date.fromisoformat(r["date"]))
            r["entry_price"] = f"{snap['price']:.2f}"
    write_predictions(seed_path, rows)


# ---------------------------------------------------------------- topics
def resolve_topics(arg_topic: str | None, run_date: dt.date) -> list[str]:
    if arg_topic and arg_topic.strip():
        return [arg_topic.strip()[:120]]
    cfg = load_topics()
    topics = [t for t in cfg.get("topics", []) if str(t).strip()]
    if not topics:
        raise SystemExit("No topic given and config/topics.yaml has no topics.")
    if cfg.get("schedule_mode", "rotate") == "all":
        return topics
    week = run_date.isocalendar().week
    return [topics[week % len(topics)]]


# ---------------------------------------------------------------- one topic
def run_topic(topic: str, *, root: Path, dry_run: bool, run_date: dt.date, settings: dict) -> dict:
    topic_slug = slugify(topic)
    forced = parse_ticker_list(topic)
    budget = Budget(settings)
    print(f"\n=== {topic!r} ({topic_slug}) {run_date} {'[DRY RUN]' if dry_run else ''}")
    if forced:
        print(f"[topic] ticker list: {', '.join(forced)}")

    prices = MockPrices() if dry_run else YFinancePrices()
    if dry_run:
        news_client = MockPerplexity(budget, run_date)
    else:
        provider = settings["news"].get("provider", "auto")
        if provider == "auto":
            provider = "perplexity" if os.environ.get("PERPLEXITY_API_KEY") else "claude"
        news_client = PerplexityClient(settings, budget) if provider == "perplexity" else ClaudeNewsClient(settings, budget)
        print(f"[pull] news source: {provider}")
    llm = MockLLM(budget) if dry_run else ClaudeLLM(settings, budget)

    # 0. grade older predictions first
    pred_path = root / "predictions.csv"
    rows = read_predictions(pred_path)
    graded_now = grade(rows, prices, settings, run_date)
    print(f"[grade] graded {len(graded_now)} prediction(s) whose horizon passed")

    # 1. pull
    items, pull_log = pull_news(topic, forced, settings, news_client, run_date)
    print(f"[pull] {pull_log}")

    # 2. organize
    organized, org_log = organize(topic, items, llm, settings)
    print(f"[organize] {org_log}")
    groups = group_by_ticker(organized)

    # 2b. read-through: related companies affected by the news (theme topics only)
    derived, rt_log = ({}, {"skipped": "ticker-list topic"}) if forced else find_readthrough(topic, organized, groups, llm, settings)
    print(f"[readthrough] {rt_log}")

    # 1b. prices for the tickers we will rank (direct coverage first, then read-through)
    tickers = select_tickers(groups, forced, max(1, settings["prices"]["max_tickers"] - len(derived)))
    for t, items_ in derived.items():
        groups[t] = items_
        tickers.append(t)
    snapshots = get_snapshots(prices, tickers, run_date)
    print(f"[prices] {len(snapshots)} tickers: {', '.join(tickers)}")

    # 3. rank + write-up
    if tickers:
        ranked = rank(topic, organized, groups, snapshots, llm, settings, run_date)
    else:
        ranked = {"predictions": [], "sectors": [], "key_risks": [], "watch_next": [],
                  "market_context": "No verifiable, ticker-specific news was found for this topic in the lookback window."}

    # guardrails on every model-written string
    counter: dict = {}
    ranked = scrub_obj(ranked, counter)
    if counter.get("removed"):
        print(f"[guardrails] removed {counter['removed']} sentence(s) with trading-instruction or certainty language")

    # 4. tracking + output
    added = append_predictions(rows, ranked["predictions"], run_date, topic_slug, settings)
    write_predictions(pred_path, rows)
    all_stats = stats(rows, settings)

    rep = {
        "disclaimer": DISCLAIMER,
        "topic": topic,
        "topic_slug": topic_slug,
        "date": run_date.isoformat(),
        "dry_run": dry_run,
        "lookback_days": settings["news"]["lookback_days"],
        "market_context": ranked["market_context"],
        "summary": build_summary(ranked["predictions"], ranked["key_risks"], ranked["watch_next"]),
        "predictions": ranked["predictions"],
        "sectors": ranked["sectors"],
        "track_record": all_stats,
        "graded_this_run": graded_now,
        "stats": {"items_pulled": len(items), "items_used": len(organized), "predictions_logged": added},
        "run_meta": {
            "pull_log": pull_log,
            "organize_log": org_log,
            "readthrough_log": rt_log,
            "guardrail_removals": counter.get("removed", 0),
            "usage": budget.summary(),
            "model": getattr(llm, "model", "?"),
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        },
    }
    paths = write_outputs(rep, root, all_stats)
    budget.append_log(root / "logs" / "usage.csv", run_date, topic_slug, dry_run)
    u = budget.summary()
    print(f"[usage] total: {u['calls']} | in={u['input_tokens']} out={u['output_tokens']} | est ${u['est_cost_usd']:.4f} of ${u['cap_usd']:.2f} cap")
    print(f"[output] {paths['markdown']}\n[output] {paths['json']}")
    return rep


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="News research + directional outlook pipeline (not financial advice).")
    ap.add_argument("--topic", default=os.environ.get("TOPIC", ""), help='e.g. "AI chips" or "AAPL, NVDA, TSLA"; blank = config/topics.yaml')
    ap.add_argument("--dry-run", action="store_true", help="mock news, prices and Claude; no API calls, no credits")
    ap.add_argument("--root", type=Path, help="output root (default: repo root, or dryrun_output/ for dry runs)")
    ap.add_argument("--date", help="override run date YYYY-MM-DD (testing)")
    args = ap.parse_args(argv)

    run_date = dt.date.fromisoformat(args.date) if args.date else today_eastern()
    root = args.root or (REPO_ROOT / "dryrun_output" if args.dry_run else REPO_ROOT)
    if args.dry_run:
        prepare_dry_root(root, run_date)
    settings = load_settings()
    print(DISCLAIMER)

    failures = 0
    for topic in resolve_topics(args.topic, run_date):
        try:
            run_topic(topic, root=root, dry_run=args.dry_run, run_date=run_date, settings=settings)
        except BudgetExceeded as exc:
            print(f"[budget] stopped: {exc}", file=sys.stderr)
            failures += 1
        except (LLMError, RuntimeError) as exc:
            print(f"[error] {topic!r}: {exc}", file=sys.stderr)
            failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
