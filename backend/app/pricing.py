"""Estimated cost per request, from the token usage the API reports.

Prices are USD per million tokens (Anthropic first-party API list prices).
Check https://www.anthropic.com/pricing before relying on these for billing.
"""

from __future__ import annotations

# model: (input, output, cache_write_5m, cache_read)
PRICES: dict[str, tuple[float, float, float, float]] = {
    "claude-opus-5-5": (4.00, 20.00, 5.00, 0.20),
    "claude-opus-5": (5.00, 25.00, 6.25, 0.50),
    "claude-opus-4-8": (5.00, 25.00, 6.25, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00, 2.50, 0.10),
    "claude-sonnet-5": (2.00, 10.00, 2.50, 0.20),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
}


def estimate_cost(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_write_tokens: int = 0,
    cache_read_tokens: int = 0,
) -> float:
    price = PRICES.get(model)
    if price is None:
        # Unknown model (e.g. a newer one): fall back to the default model's price.
        price = PRICES["claude-opus-5-5"]
    p_in, p_out, p_cw, p_cr = price
    cost = (
        input_tokens * p_in
        + output_tokens * p_out
        + cache_write_tokens * p_cw
        + cache_read_tokens * p_cr
    ) / 1_000_000
    return round(cost, 6)
