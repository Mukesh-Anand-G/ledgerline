"""Token pricing for the cost dashboard and the llm_calls table."""
from __future__ import annotations

# USD per MILLION tokens: (input, output).
# Fixed the 1,000x bug where per-1K prices were stored in USD_PER_MTOK and divided by 1,000,000.
USD_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-opus-4-5": (5.00, 25.00),
    "claude-sonnet-4-5": (3.00, 15.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gemini-3.1-flash-lite": (0.075, 0.30),
    "gemini-3.1-flash-lite-preview": (0.075, 0.30),
    "gemini-2.5-flash-lite": (0.075, 0.30),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-3-flash-preview": (0.15, 0.60),
    "fake": (0.0, 0.0),
}


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    clean_model = model.removeprefix("models/")
    input_price, output_price = USD_PER_MTOK.get(clean_model, (0.15, 0.60) if clean_model != "fake" else (0.0, 0.0))
    return (input_tokens * input_price + output_tokens * output_price) / 1_000_000
