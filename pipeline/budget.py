"""Per-run spending cap: limits API calls and logs token usage and estimated cost."""
from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class Budget:
    settings: dict
    calls: dict = field(default_factory=lambda: {"perplexity": 0, "claude": 0})
    entries: list = field(default_factory=list)

    @property
    def cfg(self) -> dict:
        return self.settings["budget"]

    def spent_usd(self) -> float:
        return round(sum(e["est_cost_usd"] for e in self.entries), 4)

    def check(self, service: str) -> None:
        """Call before every API request. Raises BudgetExceeded if the cap is hit."""
        limit = self.cfg[f"max_{service}_calls"]
        if self.calls[service] >= limit:
            raise BudgetExceeded(f"{service}: call cap of {limit} per run reached")
        if self.spent_usd() >= self.cfg["max_estimated_cost_usd"]:
            raise BudgetExceeded(
                f"estimated spend ${self.spent_usd():.2f} reached the per-run cap "
                f"${self.cfg['max_estimated_cost_usd']:.2f}"
            )
        self.calls[service] += 1

    def record(self, service: str, step: str, input_tokens: int, output_tokens: int, extra: dict | None = None,
               extra_cost: float = 0.0) -> None:
        c = self.cfg
        if service == "claude":
            cost = input_tokens / 1e6 * c["claude_input_per_mtok"] + output_tokens / 1e6 * c["claude_output_per_mtok"]
        else:
            cost = (
                c["perplexity_per_request"]
                + input_tokens / 1e6 * c["perplexity_input_per_mtok"]
                + output_tokens / 1e6 * c["perplexity_output_per_mtok"]
            )
        cost += extra_cost  # e.g. web search fees
        entry = {
            "service": service,
            "step": step,
            "input_tokens": int(input_tokens or 0),
            "output_tokens": int(output_tokens or 0),
            "est_cost_usd": round(cost, 5),
        }
        if extra:
            entry.update(extra)
        self.entries.append(entry)
        print(
            f"[usage] {service:<10} {step:<28} in={entry['input_tokens']:>7} "
            f"out={entry['output_tokens']:>6} est=${entry['est_cost_usd']:.4f}"
        )

    def summary(self) -> dict:
        return {
            "calls": dict(self.calls),
            "input_tokens": sum(e["input_tokens"] for e in self.entries),
            "output_tokens": sum(e["output_tokens"] for e in self.entries),
            "est_cost_usd": self.spent_usd(),
            "cap_usd": self.cfg["max_estimated_cost_usd"],
            "entries": self.entries,
        }

    def append_log(self, path: Path, run_date: dt.date, topic_slug: str, dry_run: bool) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists()
        with open(path, "a", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            if new:
                w.writerow(["date", "topic", "dry_run", "service", "step", "input_tokens", "output_tokens", "est_cost_usd"])
            for e in self.entries:
                w.writerow([run_date.isoformat(), topic_slug, dry_run, e["service"], e["step"],
                            e["input_tokens"], e["output_tokens"], e["est_cost_usd"]])
