"""Token prices and cost calculation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from triumvirate.providers.base import Usage


@dataclass(frozen=True)
class Price:
    input: float
    output: float
    cached_input: float
    cache_write: float


class PriceBook:
    """Looks up per-model prices (USD per 1M tokens), honouring dated schedules."""

    def __init__(self, table: dict[str, Any], today: date | None = None):
        self._table = table
        self._today = today

    def price(self, model: str) -> Price:
        entry = self._table.get(model)
        if entry is None:
            raise KeyError(f"No price configured for model '{model}'")
        today = self._today or date.today()
        chosen: dict[str, Any] = entry
        for period in entry.get("schedule", []) or []:
            until = period.get("until")
            if until is None:
                continue
            until_date = until if isinstance(until, date) else date.fromisoformat(str(until))
            if today <= until_date:
                chosen = period
                break
        base_input = float(chosen.get("input", entry.get("input", 0.0)))
        return Price(
            input=base_input,
            output=float(chosen.get("output", entry.get("output", 0.0))),
            cached_input=float(chosen.get("cached_input", entry.get("cached_input", base_input))),
            cache_write=float(chosen.get("cache_write", entry.get("cache_write", base_input))),
        )

    def cost(self, model: str, usage: Usage) -> float:
        p = self.price(model)
        return (
            usage.input_tokens * p.input
            + usage.cached_input_tokens * p.cached_input
            + usage.cache_write_tokens * p.cache_write
            + usage.output_tokens * p.output
        ) / 1_000_000

    def projected(self, model: str, input_tokens: int, output_tokens: int) -> float:
        p = self.price(model)
        return (input_tokens * max(p.input, p.cache_write) + output_tokens * p.output) / 1_000_000


def estimate_tokens(text: str) -> int:
    """Rough token estimate (~4 characters per token for English and code)."""
    return max(1, len(text) // 4)


def usd(amount: float) -> str:
    if 0 < amount < 0.0001:
        return "<$0.0001"
    if 0 < amount < 0.01:
        return f"${amount:.4f}"
    return f"${amount:,.2f}"
