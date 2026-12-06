"""PULL: news from the Perplexity Sonar API, one query per catalyst category.

Every item must carry a source URL and a publish date. An item is only kept when its
URL matches a source Perplexity actually retrieved (its `citations` / `search_results`),
so a URL the model made up is dropped here, before Claude ever sees it.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
from dataclasses import dataclass

import requests

from .budget import Budget
from .guardrails import looks_like_injection
from .util import domain_of, normalize_url, parse_date

PERPLEXITY_URL = "https://api.perplexity.ai/chat/completions"

ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "headline": {"type": "string"},
                    "summary": {"type": "string"},
                    "tickers": {"type": "array", "items": {"type": "string"}},
                    "url": {"type": "string"},
                    "source": {"type": "string"},
                    "published_date": {"type": "string"},
                },
                "required": ["headline", "summary", "tickers", "url", "source", "published_date"],
            },
        }
    },
    "required": ["items"],
}

SYSTEM_PROMPT = (
    "You are a financial news retrieval assistant. Report only facts that appear in the "
    "articles you retrieve. Never speculate or invent events. For each news item give the "
    "exact article URL you read and its publication date (YYYY-MM-DD). Skip any item whose "
    "URL or date you cannot confirm. Output JSON only."
)


def build_query(topic: str, tickers: list[str] | None, category: dict, start: dt.date, end: dt.date) -> str:
    scope = f"the stocks {', '.join(tickers)}" if tickers else f"US-listed stocks in the theme '{topic}'"
    return (
        f"Find news published between {start.isoformat()} and {end.isoformat()} about {scope}, "
        f"focused on: {category['ask']}. "
        "Return up to 10 distinct items. For each: a factual headline, a 2-3 sentence summary of "
        "what happened (numbers where available), the US ticker symbols directly affected, the "
        "article URL, the publisher name, and the publish date as YYYY-MM-DD."
    )


@dataclass
class RawResponse:
    category: str
    payload: dict


class PerplexityClient:
    def __init__(self, settings: dict, budget: Budget, timeout: int = 90):
        key = os.environ.get("PERPLEXITY_API_KEY")
        if not key:
            raise RuntimeError("PERPLEXITY_API_KEY is not set (add it as a repository secret).")
        self._key = key  # never printed or logged
        self.model = settings["models"]["perplexity"]
        self.budget = budget
        self.timeout = timeout

    def search(self, query: str, category: str) -> RawResponse:
        self.budget.check("perplexity")
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": query},
            ],
            "search_recency_filter": "week",
            "response_format": {"type": "json_schema", "json_schema": {"schema": ITEM_SCHEMA}},
            "temperature": 0.1,
        }
        resp = requests.post(
            PERPLEXITY_URL,
            headers={"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"},
            json=body,
            timeout=self.timeout,
        )
        if resp.status_code != 200:
            # Body may echo the request, never the key; keep it short anyway.
            raise RuntimeError(f"Perplexity API error {resp.status_code}: {resp.text[:300]}")
        payload = resp.json()
        usage = payload.get("usage") or {}
        self.budget.record("perplexity", f"pull:{category}", usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))
        return RawResponse(category, payload)


def _extract_json(text: str) -> dict:
    text = (text or "").strip()
    # sonar-reasoning models may prefix <think>...</think>
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            pass
    return {"items": []}


def parse_response(raw: RawResponse, start: dt.date, end: dt.date, log: dict) -> list[dict]:
    """Turn one Perplexity response into verified news items."""
    payload = raw.payload
    content = ((payload.get("choices") or [{}])[0].get("message") or {}).get("content", "")
    data = _extract_json(content)

    # Sources Perplexity actually retrieved, with their dates when it reports them.
    retrieved: dict[str, str | None] = {}
    for url in payload.get("citations") or []:
        if isinstance(url, str):
            retrieved[normalize_url(url)] = None
    for sr in payload.get("search_results") or []:
        if isinstance(sr, dict) and sr.get("url"):
            retrieved[normalize_url(sr["url"])] = sr.get("date") or sr.get("last_updated")
    retrieved.pop("", None)

    items = []
    for it in data.get("items") or []:
        if not isinstance(it, dict):
            continue
        url = str(it.get("url") or "").strip()
        nurl = normalize_url(url)
        if not nurl:
            log["dropped_no_url"] = log.get("dropped_no_url", 0) + 1
            continue
        if retrieved and nurl not in retrieved:
            log["dropped_unverified_url"] = log.get("dropped_unverified_url", 0) + 1
            continue
        pub = parse_date(it.get("published_date")) or parse_date(retrieved.get(nurl))
        if pub is None:
            log["dropped_no_date"] = log.get("dropped_no_date", 0) + 1
            continue
        if pub < start - dt.timedelta(days=1) or pub > end + dt.timedelta(days=1):
            log["dropped_out_of_window"] = log.get("dropped_out_of_window", 0) + 1
            continue
        text = f"{it.get('headline', '')} {it.get('summary', '')}"
        if looks_like_injection(text):
            log["dropped_injection"] = log.get("dropped_injection", 0) + 1
            continue
        tickers = sorted({str(t).upper().lstrip("$").strip() for t in (it.get("tickers") or []) if str(t).strip()})
        tickers = [t for t in tickers if re.fullmatch(r"[A-Z]{1,5}([.\-][A-Z]{1,2})?", t)]
        items.append({
            "headline": str(it.get("headline", "")).strip(),
            "summary": str(it.get("summary", "")).strip(),
            "tickers": tickers,
            "url": url,
            "source": str(it.get("source") or domain_of(url)).strip(),
            "domain": domain_of(url),
            "published_date": pub.isoformat(),
            "query_category": raw.category,
        })
    return items


def dedupe(items: list[dict]) -> list[dict]:
    """Drop exact URL duplicates and near-identical headlines; merge ticker lists."""
    by_url: dict[str, dict] = {}
    for it in items:
        key = normalize_url(it["url"])
        if key in by_url:
            by_url[key]["tickers"] = sorted(set(by_url[key]["tickers"]) | set(it["tickers"]))
        else:
            by_url[key] = dict(it)
    seen_titles: dict[str, dict] = {}
    out = []
    for it in by_url.values():
        tkey = re.sub(r"[^a-z0-9]+", " ", it["headline"].lower()).strip()[:80]
        if tkey and tkey in seen_titles:
            keep = seen_titles[tkey]
            keep["tickers"] = sorted(set(keep["tickers"]) | set(it["tickers"]))
            keep.setdefault("also_reported_by", []).append(it["source"])
            continue
        seen_titles[tkey] = it
        out.append(it)
    out.sort(key=lambda x: x["published_date"], reverse=True)
    for i, it in enumerate(out, 1):
        it["id"] = f"N{i:03d}"
    return out


def pull_news(topic: str, tickers: list[str] | None, settings: dict, client, run_date: dt.date) -> tuple[list[dict], dict]:
    """Run every category query (within the call cap) and return verified, deduped items."""
    lookback = settings["news"]["lookback_days"]
    start, end = run_date - dt.timedelta(days=lookback), run_date
    log: dict = {"queries": 0, "source": getattr(client, "source_name", "perplexity")}
    all_items: list[dict] = []
    if getattr(client, "single_query", False):
        # Claude web search: one request covering every category (it runs several searches itself).
        combined = {"name": "all", "ask": "; ".join(c["ask"] for c in settings["news"]["categories"])}
        raw = client.search(build_query(topic, tickers, combined, start, end).replace("up to 10", "up to 25"), "all_categories")
        log["queries"] = 1
        all_items.extend(parse_response(raw, start, end, log))
        log["raw_items"] = len(all_items)
        items = dedupe(all_items)
        log["unique_items"] = len(items)
        return items, log
    cap = settings["budget"]["max_perplexity_calls"]
    for category in settings["news"]["categories"][:cap]:
        query = build_query(topic, tickers, category, start, end)
        raw = client.search(query, category["name"])
        log["queries"] += 1
        all_items.extend(parse_response(raw, start, end, log))
    log["raw_items"] = len(all_items)
    items = dedupe(all_items)
    log["unique_items"] = len(items)
    return items, log
