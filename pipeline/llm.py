"""Claude API wrapper (structured JSON output, streaming, usage logging) and a mock for dry runs."""
from __future__ import annotations

import json

from .budget import Budget


class LLMError(RuntimeError):
    pass


class ClaudeLLM:
    def __init__(self, settings: dict, budget: Budget):
        import os

        import anthropic

        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise RuntimeError("ANTHROPIC_API_KEY is not set (add it as a repository secret).")
        self.anthropic = anthropic
        self.client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY; never printed
        m = settings["models"]
        self.model = m["claude"]
        self.effort = m.get("claude_effort", "high")
        self.max_tokens = int(m.get("claude_max_tokens", 32000))
        self.use_fallbacks = bool(m.get("claude_use_fallbacks", True))
        self.budget = budget

    def run(self, step: str, system: str, user: str, schema: dict, context: dict | None = None) -> dict:
        self.budget.check("claude")
        kwargs = dict(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
        )
        if self.use_fallbacks:
            # On a safety-classifier decline, the API re-runs the request on a fallback model.
            kwargs.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        try:
            with self.client.beta.messages.stream(**kwargs) as stream:
                msg = stream.get_final_message()
        except self.anthropic.AuthenticationError as exc:
            raise LLMError("Claude API rejected the key (check the ANTHROPIC_API_KEY secret)") from exc
        except self.anthropic.RateLimitError as exc:
            raise LLMError("Claude API rate limit hit after retries; try again later") from exc
        except self.anthropic.APIStatusError as exc:
            raise LLMError(f"Claude API error {exc.status_code}: {exc.message}") from exc
        except self.anthropic.APIConnectionError as exc:
            raise LLMError("Could not reach the Claude API") from exc

        u = msg.usage
        self.budget.record(
            "claude",
            step,
            (u.input_tokens or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0),
            u.output_tokens or 0,
            {"model": msg.model, "stop_reason": msg.stop_reason},
        )
        if msg.stop_reason == "refusal":
            raise LLMError(f"Claude declined the {step} step")
        if msg.stop_reason == "max_tokens":
            raise LLMError(f"{step}: output hit max_tokens ({self.max_tokens}); raise claude_max_tokens in settings.yaml")
        text = next((b.text for b in msg.content if b.type == "text"), "")
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMError(f"{step}: response was not valid JSON") from exc


# ---------------------------------------------------------------------------
# Mock: deterministic keyword heuristics so the whole pipeline runs with no API.
# ---------------------------------------------------------------------------

_CATALYST_WORDS = [
    ("earnings", ["earnings", "revenue", "eps", "quarter", "guidance", "outlook", "forecast"]),
    ("analyst", ["upgrade", "downgrade", "price target", "analyst", "rating", "overweight", "underweight"]),
    ("macro", ["fed", "rate", "inflation", "cpi", "jobs", "tariff", "treasury", "yield"]),
    ("regulatory", ["export", "regulat", "antitrust", "lawsuit", "ban", "probe", "sec ", "ftc", "doj"]),
    ("insider_institutional", ["insider", "stake", "buyback", "13f", "offering", "activist"]),
    ("supply_chain", ["supply", "capacity", "shortage", "fab", "production", "factory"]),
    ("product", ["launch", "contract", "deal", "order", "unveil", "partnership", "customer"]),
]
_POS = ["beat", "raise", "raised", "upgrade", "record", "surge", "jump", "strong", "win", "approval", "buyback", "above", "growth", "expands", "rally"]
_NEG = ["miss", "cut", "downgrade", "probe", "lawsuit", "ban", "restrict", "weak", "decline", "fall", "slump", "delay", "below", "sell", "warning", "shortfall"]
_QUALITY = {"reuters.com": "high", "bloomberg.com": "high", "wsj.com": "high", "ft.com": "high", "cnbc.com": "high",
            "sec.gov": "high", "marketwatch.com": "medium", "barrons.com": "high", "investors.com": "medium"}
_SECTORS = {"NVDA": "Semiconductors", "AMD": "Semiconductors", "AVGO": "Semiconductors", "INTC": "Semiconductors",
            "TSM": "Semiconductors", "MU": "Semiconductors", "ASML": "Semiconductor equipment", "AAPL": "Consumer tech",
            "TSLA": "Autos/EV", "XOM": "Energy", "CVX": "Energy"}


def _sentiment(text: str) -> str:
    t = text.lower()
    p = sum(w in t for w in _POS)
    n = sum(w in t for w in _NEG)
    return "positive" if p > n else "negative" if n > p else "neutral"


def _catalyst(text: str, fallback: str) -> str:
    t = text.lower()
    for name, words in _CATALYST_WORDS:
        if any(w in t for w in words):
            return name
    return {"supply_chain_product": "product", "insider_institutional": "insider_institutional"}.get(fallback, "other")


def _surprise(text: str) -> str:
    t = text.lower()
    if not any(w in t for w in ("earnings", "revenue", "eps", "guid", "outlook")):
        return "none"
    big = any(w in t for w in ("record", "raised", "well above", "far below", "warned"))
    if any(w in t for w in ("beat", "above", "raised")):
        return "large_beat" if big else "small_beat"
    if any(w in t for w in ("miss", "below", "cut", "warned")):
        return "large_miss" if big else "small_miss"
    return "none"


class MockLLM:
    """Stands in for Claude in dry runs. Uses the structured `context`, not the prompt text."""

    model = "mock-llm"

    def __init__(self, budget: Budget):
        self.budget = budget

    def run(self, step: str, system: str, user: str, schema: dict, context: dict | None = None) -> dict:
        self.budget.check("claude")
        context = context or {}
        if step == "organize":
            out = self._organize(context)
        elif step == "readthrough":
            out = self._readthrough(context)
        else:
            out = self._rank(context)
        # Rough token estimate so the usage log and cost cap are exercised.
        self.budget.record("claude", f"{step} (mock)", len(system + user) // 4, len(json.dumps(out)) // 4, {"model": "mock"})
        return out

    def _organize(self, ctx: dict) -> dict:
        out = []
        for it in ctx["items"]:
            text = f"{it['headline']} {it['summary']}"
            tickers = it["tickers"]
            out.append({
                "id": it["id"],
                "keep": bool(tickers),
                "drop_reason": "" if tickers else "no specific company affected",
                "tickers": tickers,
                "sector": _SECTORS.get(tickers[0], "Other") if tickers else "Other",
                "catalyst_type": _catalyst(text, it.get("query_category", "")),
                "sentiment": _sentiment(text),
                "time_sensitivity": "days",
                "source_quality": _QUALITY.get(it["domain"], "low"),
                "key_fact": it["headline"],
                "surprise": _surprise(text),
            })
        return {"items": out, "notes": "mock organize"}

    _LINKS = {"NVDA": ("SMCI", "Super Micro Computer", "customer"), "AVGO": ("ANET", "Arista Networks", "customer"),
              "MU": ("AMAT", "Applied Materials", "supplier"), "INTC": ("ASML", "ASML Holding", "supplier")}

    def _readthrough(self, ctx: dict) -> dict:
        links, seen = [], set()
        for it in ctx["items"]:
            for t in it["tickers"]:
                if t in self._LINKS and t not in seen:
                    seen.add(t)
                    rel, name, kind = self._LINKS[t]
                    links.append({"ticker": rel, "company": name, "relationship": kind, "related_to": t,
                                  "effect": it["sentiment"], "item_ids": [i["id"] for i in ctx["items"] if t in i["tickers"] and i["sentiment"] == it["sentiment"]],
                                  "rationale": f"Mock: {name} is a {kind} of {t}."})
        links.append({"ticker": "FAKE", "company": "Invented", "relationship": "supplier", "related_to": "NVDA",
                      "effect": "positive", "item_ids": ["N999"], "rationale": "Mock: cites a non-existent item; must be rejected."})
        return {"links": links}

    def _rank(self, ctx: dict) -> dict:
        rows = []
        sectors: dict[str, list[int]] = {}
        for ticker, items in ctx["by_ticker"].items():
            pos = [i for i in items if i["sentiment"] == "positive"]
            neg = [i for i in items if i["sentiment"] == "negative"]
            direction = "UP" if len(pos) > len(neg) else "DOWN" if len(neg) > len(pos) else "NEUTRAL"
            n = len(items)
            q = {"high": 85, "medium": 60, "low": 35}
            sector = items[0]["sector"] if items else "Other"
            sectors.setdefault(sector, []).append(1 if direction == "UP" else -1 if direction == "DOWN" else 0)
            support = pos if direction == "UP" else neg if direction == "DOWN" else items
            rows.append({
                "ticker": ticker,
                "company": ticker,
                "sector": sector,
                "direction": direction,
                "horizon": "1m" if any(i.get("surprise", "none").startswith("large") for i in support) else "1w",
                "news_strength": min(95, 25 + 15 * len(support)),
                "source_quality": round(sum(q[i["source_quality"]] for i in items) / max(n, 1)),
                "agreement": round(100 * max(len(pos), len(neg)) / max(n, 1)),
                "thesis": "; ".join(i["key_fact"] for i in support[:2]) or "No clear catalyst.",
                "evidence": [{"item_id": i["id"], "why": i["key_fact"]} for i in support[:4]],
                "bear_case": "The news may already be reflected in the price, and sector-wide moves can swamp single-stock news.",
                "invalidation": "A reversal in the cited catalyst (for example a guidance cut or a reversed rating change), or the stock moving 5% against the call.",
            })
        sector_rows = [
            {"sector": s, "direction": "UP" if sum(v) > 0 else "DOWN" if sum(v) < 0 else "NEUTRAL",
             "rationale": f"{len(v)} tickers ranked; net signal {sum(v):+d}."}
            for s, v in sectors.items()
        ]
        return {
            "tickers": rows,
            "sectors": sector_rows,
            "key_risks": ["Mock risk: a broad market sell-off would override company news.",
                          "Mock risk: macro data (CPI, Fed) could shift rate expectations."],
            "watch_next": ["Mock: upcoming earnings dates for ranked tickers.", "Mock: next Fed meeting and CPI release."],
            "market_context": "Mock run with fixture data. No real news or prices were used.",
        }
