"""Quotes. The numbers live in settings; they are placeholders until pricing is decided."""

from __future__ import annotations

from a11y_engine.config import Settings


def quote(pages: int, settings: Settings) -> float:
    if pages < 1:
        raise ValueError("pages must be at least 1")
    return round(max(settings.min_order_usd, pages * settings.price_per_page_usd), 2)
