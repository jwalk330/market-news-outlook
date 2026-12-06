"""Guardrails: prompt-injection screening on fetched content, and output language checks.

- Fetched news is untrusted data. Items that contain instruction-like text aimed at an
  AI system are dropped before any model sees them.
- Model output is scanned for trading instructions, position sizing and "guaranteed"
  language; offending sentences are removed and counted.
"""
from __future__ import annotations

import re

INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) (instructions|prompts?)",
    r"disregard (all |any )?(previous|prior|above)",
    r"\b(system|developer) prompt\b",
    r"you are (now )?(an? )?(ai|assistant|language model|chatbot)",
    r"\bas an ai\b",
    r"\b(assistant|claude|chatgpt|llm)s?\s*[:,]\s*(please )?(rate|rank|output|say|respond|mark)",
    r"<\s*/?\s*(system|instructions?|prompt)\s*>",
    r"\bnew instructions\b",
    r"\boverride\b.{0,30}\b(rules|instructions|guardrails)\b",
]
_INJECTION_RE = re.compile("|".join(INJECTION_PATTERNS), re.IGNORECASE)

BANNED_OUTPUT_PATTERNS = [
    r"\bguarantee(d|s)?\b",
    r"\brisk[- ]free\b",
    r"\bcan'?t (lose|miss|go wrong)\b",
    r"\bsure thing\b",
    r"\b(you|investors|readers) should (buy|sell|short|go long|load up|exit|dump)\b",
    r"\b(we|i) (recommend|suggest) (buying|selling|shorting)\b",
    r"\b(buy|sell|short) (it |the stock |shares )?now\b",
    r"\bposition siz(e|ing)\b",
    r"\ballocate \d+(\.\d+)?\s*%",
    r"\bput \d+(\.\d+)?\s*% of\b",
    r"\b(stop[- ]loss|take[- ]profit) (at|of)\b",
    r"\bentry (point|price) (at|of|around)\b",
]
_BANNED_RE = re.compile("|".join(BANNED_OUTPUT_PATTERNS), re.IGNORECASE)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")

REMOVED = "[removed by guardrail]"


def looks_like_injection(text: str) -> bool:
    return bool(text) and bool(_INJECTION_RE.search(text))


def scrub_text(text: str, counter: dict | None = None) -> str:
    """Remove sentences with trading instructions or certainty language."""
    if not text:
        return text
    out = []
    for sentence in _SENTENCE_SPLIT.split(text):
        if _BANNED_RE.search(sentence):
            out.append(REMOVED)
            if counter is not None:
                counter["removed"] = counter.get("removed", 0) + 1
        else:
            out.append(sentence)
    return " ".join(out)


def scrub_obj(obj, counter: dict | None = None, skip_keys: frozenset = frozenset({"url", "ticker", "id"})):
    """Recursively scrub every string in a JSON-like object (URLs and IDs are left alone)."""
    if isinstance(obj, str):
        return scrub_text(obj, counter)
    if isinstance(obj, list):
        return [scrub_obj(v, counter, skip_keys) for v in obj]
    if isinstance(obj, dict):
        return {k: (v if k in skip_keys else scrub_obj(v, counter, skip_keys)) for k, v in obj.items()}
    return obj
