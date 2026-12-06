"""FORMAT + OUTPUT: report JSON and Markdown, one-screen summary, and the PWA's data files."""
from __future__ import annotations

import json
from pathlib import Path

from . import DISCLAIMER


SIGNAL_LABELS = {"direct": "direct news", "read_through": "read-through", "earnings_drift": "earnings drift",
                 "earnings_in_window": "earnings inside horizon"}


def build_summary(predictions: list[dict], key_risks: list[str], watch_next: list[str]) -> dict:
    def brief(p):
        return {"ticker": p["ticker"], "company": p["company"], "confidence": p["confidence"], "horizon": p["horizon"],
                "headline": (p["evidence"][0]["headline"] if p["evidence"] else p["thesis"])[:160]}

    ups = [p for p in predictions if p["direction"] == "UP"]
    downs = [p for p in predictions if p["direction"] == "DOWN"]
    return {
        "top_up": [brief(p) for p in sorted(ups, key=lambda p: -p["confidence"])[:3]],
        "top_down": [brief(p) for p in sorted(downs, key=lambda p: -p["confidence"])[:3]],
        "key_risks": key_risks[:5],
        "watch_next": watch_next[:5],
        "upcoming_earnings": sorted(
            ({"ticker": p["ticker"], "date": p["next_earnings"]} for p in predictions if p.get("next_earnings")),
            key=lambda x: x["date"])[:8],
        "drift_candidates": [p["ticker"] for p in predictions if "earnings_drift" in p.get("signals", [])],
        "read_through": [p["ticker"] for p in predictions if "read_through" in p.get("signals", []) and p["direction"] != "NEUTRAL"],
    }


def _fmt_pct(v):
    return "n/a" if v is None else f"{v:+.1f}%"


def _bar(conf: int) -> str:
    filled = round(conf / 10)
    return "█" * filled + "░" * (10 - filled)


def render_markdown(rep: dict) -> str:
    L = [f"> **{DISCLAIMER}**", ""]
    L += [f"# {rep['topic']} — news outlook", "",
          f"**Date:** {rep['date']} · **Lookback:** last {rep['lookback_days']} days · "
          f"**Tickers ranked:** {len(rep['predictions'])} · **Sources used:** {rep['stats']['items_used']}"
          + (" · **DRY RUN (mock data)**" if rep["dry_run"] else ""), ""]
    if rep.get("market_context"):
        L += [rep["market_context"], ""]

    s = rep["summary"]
    L += ["## One-screen summary", ""]
    L += ["**Top UP outlooks**", ""]
    L += [f"- **{p['ticker']}** · {p['confidence']}/100 · {p['horizon']} — {p['headline']}" for p in s["top_up"]] or ["- None: no ticker cleared the evidence bar."]
    L += ["", "**Top DOWN outlooks**", ""]
    L += [f"- **{p['ticker']}** · {p['confidence']}/100 · {p['horizon']} — {p['headline']}" for p in s["top_down"]] or ["- None: no ticker cleared the evidence bar."]
    L += ["", "**Key risks**", ""] + [f"- {r}" for r in s["key_risks"]]
    L += ["", "**What to watch next**", ""] + [f"- {w}" for w in s["watch_next"]]
    if s.get("upcoming_earnings"):
        L += [f"- Earnings dates: " + ", ".join(f"{e['ticker']} {e['date']}" for e in s["upcoming_earnings"])]
    if s.get("drift_candidates"):
        L += [f"- Possible post-earnings drift: {', '.join(s['drift_candidates'])}"]
    if s.get("read_through"):
        L += [f"- Read-through calls (second-order effects): {', '.join(s['read_through'])}"]
    L += [""]

    t = rep["track_record"]
    L += ["## Prediction track record", ""]
    if t["overall"]["n"]:
        L += [f"Overall: **{t['overall']['hit_rate']}%** hit rate on {t['overall']['n']} graded predictions "
              f"({t['open']} still open).", "", "| Confidence band | Graded | Hits | Hit rate |", "|---|---:|---:|---:|"]
        for b in t["by_confidence_band"]:
            L.append(f"| {b['band']} | {b['n']} | {b['hits']} | {'—' if b['hit_rate'] is None else str(b['hit_rate']) + '%'} |")
        L.append("")
        sig_rows = [(k, v) for k, v in t.get("by_signal", {}).items() if v["n"]]
        if sig_rows:
            L += ["| Signal | Graded | Hit rate |", "|---|---:|---:|"]
            L += [f"| {SIGNAL_LABELS.get(k, k)} | {v['n']} | {v['hit_rate']}% |" for k, v in sig_rows]
            L.append("")
    else:
        L += [f"No predictions graded yet ({t['open']} open). Hit rates appear once horizons pass.", ""]
    if rep["graded_this_run"]:
        L += ["**Graded this run**", "", "| Date | Ticker | Call | Horizon | Conf | Entry | Exit | Return | Result |",
              "|---|---|---|---|---:|---:|---:|---:|---|"]
        for g in rep["graded_this_run"][:20]:
            L.append(f"| {g['date']} | {g['ticker']} | {g['direction']} | {g['horizon']} | {g['confidence']} | "
                     f"{g['entry_price']} | {g['exit_price']} | {float(g['return_pct']):+.2f}% | {'hit' if g['hit'] == '1' else 'miss'} |")
        L.append("")

    L += ["## Ranked outlooks", "", "| # | Ticker | Direction | Horizon | Confidence | Price | 5d move | Sources |",
          "|---:|---|---|---|---|---:|---:|---:|"]
    for p in rep["predictions"]:
        price = "n/a" if p["price"] is None else f"{p['price']:.2f}"
        L.append(f"| {p['rank']} | {p['ticker']} | {p['direction']} | {p['horizon']} | {_bar(p['confidence'])} {p['confidence']} | "
                 f"{price} | {_fmt_pct(p['recent_move_pct']['5d'])} | {p['scores'].get('independent_sources', 0)} |")
    L.append("")

    L += ["## Details", ""]
    for p in rep["predictions"]:
        L += [f"### {p['ticker']} — {p['direction']} ({p['horizon']}, confidence {p['confidence']}/100)", ""]
        if p["company"] != p["ticker"]:
            L.append(f"*{p['company']} · {p['sector']}*  ")
        if p.get("neutral_reason"):
            note = f" The model leaned {p['model_direction']}." if p.get("model_direction") not in (None, "NEUTRAL") else ""
            L.append(f"*NEUTRAL because: {p['neutral_reason']}.{note}*  ")
        if p.get("signals"):
            L.append("Signals: " + ", ".join(SIGNAL_LABELS.get(x, x) for x in p["signals"]) + "  ")
        for n in p.get("signal_notes", []):
            L.append(f"*{n}*  ")
        sc = p["scores"]
        if sc:
            L.append(f"Scores — strength {sc['news_strength']}, source quality {sc['source_quality']}, recency {sc['recency']}, "
                     f"agreement {sc['agreement']}, priced-in {sc['priced_in']}  ")
        L.append(f"Price {p['price'] if p['price'] is not None else 'n/a'} (as of {p['price_as_of'] or 'n/a'}); "
                 f"1d {_fmt_pct(p['recent_move_pct']['1d'])}, 5d {_fmt_pct(p['recent_move_pct']['5d'])}, "
                 f"1m {_fmt_pct(p['recent_move_pct']['1m'])}")
        L.append("")
        if p["thesis"]:
            L += [f"**Thesis:** {p['thesis']}", ""]
        if p["evidence"]:
            L.append("**Evidence**")
            L.append("")
            for e in p["evidence"]:
                rt = f"**Read-through ({e['relationship']} of {e['related_to']}):** " if e.get("derived") else ""
                L.append(f"- {rt}[{e['headline']}]({e['url']}) — {e['source']}, {e['published_date']} "
                         f"· {e['catalyst_type']} · {e['sentiment']}. {e['why']}")
            L.append("")
        if p["bear_case"]:
            L += [f"**Bear case:** {p['bear_case']}", ""]
        if p["invalidation"]:
            L += [f"**Invalidated if:** {p['invalidation']}", ""]

    if rep["sectors"]:
        L += ["## Sector view", "", "| Sector | Direction | Net score | Tickers | Note |", "|---|---|---:|---:|---|"]
        for s_ in rep["sectors"]:
            L.append(f"| {s_['sector']} | {s_['direction']} | {s_['net_score']:+d} | {s_['tickers']} | {s_['rationale']} |")
        L.append("")

    m = rep["run_meta"]
    L += ["## Method and run log", "",
          f"News from {'Claude web search' if m['pull_log'].get('source') == 'claude_web_search' else 'the Perplexity Sonar API'} "
          "(last 7 days, URL and date required, URL must match a retrieved source). "
          "Claude tags and ranks; confidence is computed in code from news strength, source quality, recency, "
          "agreement across sources, and a penalty when the recent price move already reflects the news. "
          "Thin, mixed or single-source evidence is reported as NEUTRAL. Extra signals: read-through to suppliers, "
          "customers and competitors (capped confidence when it is the only evidence), a bonus for large earnings "
          "surprises with a small price reaction so far (post-earnings drift), and a discount when earnings fall "
          "inside the horizon.", "",
          f"- Read-through: {json.dumps(m.get('readthrough_log', {}))}",
          f"- Pull: {json.dumps(m['pull_log'])}",
          f"- Organize: {json.dumps(m['organize_log'])}",
          f"- Guardrail removals: {m['guardrail_removals']}",
          f"- API usage: {m['usage']['calls']} calls, {m['usage']['input_tokens']} input / {m['usage']['output_tokens']} output tokens, "
          f"est. ${m['usage']['est_cost_usd']:.2f} (cap ${m['usage']['cap_usd']:.2f})",
          f"- Model: {m['model']}", "", f"> {DISCLAIMER}", ""]
    return "\n".join(L)


def write_outputs(rep: dict, root: Path, all_stats: dict) -> dict:
    """Write reports/<name>.md|json and the PWA data under docs/data/. Returns written paths."""
    name = f"{rep['date']}-{rep['topic_slug']}"
    reports = root / "reports"
    data = root / "docs" / "data"
    (data / "reports").mkdir(parents=True, exist_ok=True)
    reports.mkdir(parents=True, exist_ok=True)

    md_path, json_path = reports / f"{name}.md", reports / f"{name}.json"
    md_path.write_text(render_markdown(rep), encoding="utf-8")
    body = json.dumps(rep, indent=2, ensure_ascii=False)
    json_path.write_text(body, encoding="utf-8")
    (data / "reports" / f"{name}.json").write_text(body, encoding="utf-8")

    index_path = data / "index.json"
    index = json.loads(index_path.read_text()) if index_path.exists() else {"reports": []}
    entry = {
        "id": name, "date": rep["date"], "topic": rep["topic"], "dry_run": rep["dry_run"],
        "ups": len([p for p in rep["predictions"] if p["direction"] == "UP"]),
        "downs": len([p for p in rep["predictions"] if p["direction"] == "DOWN"]),
        "top_up": [p["ticker"] for p in rep["summary"]["top_up"]],
        "top_down": [p["ticker"] for p in rep["summary"]["top_down"]],
    }
    index["reports"] = [r for r in index["reports"] if r["id"] != name] + [entry]
    index["reports"].sort(key=lambda r: (r["date"], r["id"]), reverse=True)
    index["disclaimer"] = DISCLAIMER
    index_path.write_text(json.dumps(index, indent=2), encoding="utf-8")
    (data / "stats.json").write_text(json.dumps({"updated": rep["date"], **all_stats}, indent=2), encoding="utf-8")
    return {"markdown": str(md_path), "json": str(json_path)}
