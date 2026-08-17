"""Turning token counts into money, from checked-in configuration.

Prices live in `backend/pricing.json`, never in code, and carry the URL they came
from and the date they were read. Two rules hold throughout:

  * **A missing price yields None, not zero.** An unpriced model must not be
    silently costed at nothing.
  * **A missing measurement yields None, not zero.** If the provider reported no
    tokens for a call, its cost is unknown; reporting $0.00 would say the call
    was free, which is a different and false claim.

Reasoning tokens are priced once, at the output rate, because they are already
inside `output_tokens` — which is also how the provider's own pricing table
labels that row ("Output price (including thinking tokens)").
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger(__name__)

PRICING_PATH = Path(__file__).resolve().parent.parent / "pricing.json"

_cache: Optional[dict] = None


def load_pricing(path: Optional[Path] = None, *, refresh: bool = False) -> dict:
    """The pricing table. Cached, since it is read once per model call."""
    global _cache
    if path is not None:
        with path.open() as f:
            return json.load(f)
    if _cache is None or refresh:
        try:
            with PRICING_PATH.open() as f:
                _cache = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            log.warning("no usable pricing file at %s (%s); costs unavailable",
                        PRICING_PATH, e)
            _cache = {"currency": None, "models": {}}
    return _cache


def currency(pricing: Optional[dict] = None) -> Optional[str]:
    return (pricing or load_pricing()).get("currency")


def price_for(model: Optional[str], pricing: Optional[dict] = None) -> Optional[dict]:
    """The entry for `model`, or None if it has no usable pair of prices."""
    if not model:
        return None
    entry = ((pricing or load_pricing()).get("models") or {}).get(model)
    if not entry:
        return None
    if entry.get("input_per_1m") is None or entry.get("output_per_1m") is None:
        return None
    return entry


def cost_of_call(
    *,
    model: Optional[str],
    input_tokens: Optional[int],
    output_tokens: Optional[int],
    cached_input_tokens: Optional[int] = None,
    pricing: Optional[dict] = None,
) -> Optional[float]:
    """Money for one call, or None if it cannot be known.

    None when the model has no price, and None when neither token count was
    reported. A call that reported only one of the two is costed on what it did
    report, which understates rather than invents.
    """
    entry = price_for(model, pricing)
    if entry is None:
        return None
    if input_tokens is None and output_tokens is None:
        return None

    cached = cached_input_tokens or 0
    plain_input = max(0, (input_tokens or 0) - cached)
    cached_rate = entry.get("cached_input_per_1m")
    if cached_rate is None:
        cached_rate = entry["input_per_1m"]

    total = (
        plain_input / 1_000_000 * float(entry["input_per_1m"])
        + cached / 1_000_000 * float(cached_rate)
        # Reasoning tokens are inside output_tokens and are billed as output, so
        # they are covered here and must not be charged again.
        + (output_tokens or 0) / 1_000_000 * float(entry["output_per_1m"])
    )
    return round(total, 6)


def unpriced_models(models: Any, pricing: Optional[dict] = None) -> list[str]:
    """Which of `models` have no usable price. Named, never guessed."""
    table = pricing or load_pricing()
    return sorted({m for m in models if m and price_for(m, table) is None})
