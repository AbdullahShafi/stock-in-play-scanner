"""Structure pillar — is this a clean battlefield or 'no man's land'?

We look for: a tight base that today is gapping out of, proximity to 52-week
extremes, and clear air ('room to move') to the next level. We penalise names
stuck in the messy middle of a recent range with a level on both sides.
"""

from __future__ import annotations

from typing import List

from .indicators import clamp, high_low_52w, nearest_levels, swing_levels
from .models import Bar, StructureInfo


def analyze(bars: List[Bar], price: float, atr_val: float, direction: str, cfg) -> StructureInfo:
    s = cfg.structure
    if not bars:
        return StructureInfo(score=0.0, tags=["no-data"])

    high_52w, low_52w = high_low_52w(bars, s.lookback_days)

    # --- recent range / position within it -------------------------------
    recent = bars[-s.range_lookback:]
    range_high = max(b.h for b in recent)
    range_low = min(b.l for b in recent)
    span = range_high - range_low
    range_pos = clamp((price - range_low) / span, 0.0, 1.0) if span > 0 else 0.5

    # --- base detection (tight consolidation) ----------------------------
    base = bars[-s.base_lookback:]
    base_high = max(b.h for b in base)
    base_low = min(b.l for b in base)
    base_range_pct = (base_high - base_low) / base_low * 100.0 if base_low else 999.0
    is_base = base_range_pct <= s.base_max_range_pct
    if direction == "long":
        base_breakout = is_base and price > base_high
    else:
        base_breakout = is_base and price < base_low

    # --- 52-week proximity -----------------------------------------------
    near_high = bool(high_52w) and price >= high_52w * (1 - s.near_52w_pct / 100.0)
    near_low = bool(low_52w) and price <= low_52w * (1 + s.near_52w_pct / 100.0)

    # --- nearest levels + room to move -----------------------------------
    highs, lows = swing_levels(bars[-s.lookback_days:])
    support, resistance = nearest_levels(price, highs, lows)

    if direction == "long":
        if resistance is None:  # breaking into blue sky
            room = 5.0
        else:
            room = (resistance - price) / atr_val if atr_val else 0.0
    else:
        if support is None:
            room = 5.0
        else:
            room = (price - support) / atr_val if atr_val else 0.0
    room = max(0.0, room)

    # --- no man's land: stuck mid-range, no breakout, no clean air --------
    lo_band, hi_band = s.nomans_band
    no_mans_land = (
        lo_band < range_pos < hi_band
        and not base_breakout
        and not (near_high or near_low)
        and room < s.min_room_atr
    )

    # --- score ------------------------------------------------------------
    tags: List[str] = []
    score = 50.0
    if base_breakout:
        score += 18.0
        tags.append("base-breakout")
    if (direction == "long" and near_high) or (direction == "short" and near_low):
        score += 15.0
        tags.append("at-52w-" + ("high" if direction == "long" else "low"))
    room_bonus = clamp(room / 3.0, 0.0, 1.0) * 17.0
    score += room_bonus
    if room >= 3.0:
        tags.append("room-to-move")
    if no_mans_land:
        score -= 40.0
        tags.append("no-mans-land")

    return StructureInfo(
        score=clamp(score, 0.0, 100.0),
        tags=tags,
        near_52w_high=near_high,
        near_52w_low=near_low,
        base_breakout=base_breakout,
        no_mans_land=no_mans_land,
        room_to_move_atr=round(room, 2),
        range_pos=round(range_pos, 2),
        nearest_support=support,
        nearest_resistance=resistance,
        high_52w=high_52w,
        low_52w=low_52w,
    )
