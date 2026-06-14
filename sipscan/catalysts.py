"""Catalyst engine — turns recent headlines into the 'Reason' pillar.

Rule of thumb from the framework: if the reason can't be explained in one
sentence, the stock gets downgraded. So we classify by keyword tier and surface
the single most relevant headline for the human to sanity-check.
"""

from __future__ import annotations

from typing import List

from .models import Catalyst, NewsItem


def _match(text: str, keywords: List[str]) -> List[str]:
    text = text.lower()
    return [kw for kw in keywords if kw in text]


def classify(items: List[NewsItem], cfg) -> Catalyst:
    primary_kw = cfg.catalyst.primary_keywords
    secondary_kw = cfg.catalyst.secondary_keywords

    if not items:
        return Catalyst(has_catalyst=False, tier="none", score=0.0, headline="")

    best_tier = "none"
    best_headline = items[0].headline  # default: most recent headline
    matched_all: List[str] = []

    for item in items:
        blob = f"{item.headline} {item.summary}"
        p = _match(blob, primary_kw)
        s = _match(blob, secondary_kw)
        if p:
            matched_all = p
            best_tier = "primary"
            best_headline = item.headline
            break  # most-recent primary wins (items are sorted newest-first)
        if s and best_tier != "secondary":
            matched_all = s
            best_tier = "secondary"
            best_headline = item.headline

    if best_tier == "primary":
        score = 90.0
    elif best_tier == "secondary":
        score = 60.0
    else:
        # Fresh news exists but doesn't classify — "something is happening",
        # but it's not a clean one-sentence reason. Low score.
        score = 25.0

    return Catalyst(
        has_catalyst=best_tier != "none",
        tier=best_tier,
        score=score,
        headline=best_headline,
        matched=matched_all,
        items=items,
    )
