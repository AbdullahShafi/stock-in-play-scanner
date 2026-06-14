"""Pure technical indicators over lists of Bar (oldest -> newest)."""

from __future__ import annotations

from typing import List, Optional, Tuple

from .models import Bar


def clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def true_ranges(bars: List[Bar]) -> List[float]:
    out: List[float] = []
    for i in range(1, len(bars)):
        cur, prev = bars[i], bars[i - 1]
        tr = max(
            cur.h - cur.l,
            abs(cur.h - prev.c),
            abs(cur.l - prev.c),
        )
        out.append(tr)
    return out


def atr(bars: List[Bar], period: int = 14) -> float:
    """Wilder's ATR. Falls back to a simple mean of available TRs if short."""
    trs = true_ranges(bars)
    if not trs:
        return 0.0
    if len(trs) < period:
        return sum(trs) / len(trs)
    val = sum(trs[:period]) / period
    for tr in trs[period:]:
        val = (val * (period - 1) + tr) / period
    return val


def adv(bars: List[Bar], period: int = 20) -> float:
    """Average daily volume over the last `period` bars."""
    if not bars:
        return 0.0
    window = bars[-period:]
    return sum(b.v for b in window) / len(window)


def high_low_52w(bars: List[Bar], lookback: int = 252) -> Tuple[Optional[float], Optional[float]]:
    window = bars[-lookback:]
    if not window:
        return None, None
    return max(b.h for b in window), min(b.l for b in window)


def return_pct(bars: List[Bar], price: float, lookback: int) -> Optional[float]:
    """Percent return of `price` vs the close `lookback` bars ago."""
    if len(bars) <= lookback:
        return None
    ref = bars[-lookback].c
    if not ref:
        return None
    return (price - ref) / ref * 100.0


def relative_strength(
    sym_bars: List[Bar],
    sym_price: float,
    bench_bars: List[Bar],
    bench_price: float,
    lookback: int,
) -> Optional[float]:
    """Symbol return minus benchmark return over `lookback` (pct-points)."""
    s = return_pct(sym_bars, sym_price, lookback)
    b = return_pct(bench_bars, bench_price, lookback)
    if s is None or b is None:
        return None
    return s - b


def swing_levels(bars: List[Bar], window: int = 3) -> Tuple[List[float], List[float]]:
    """Local swing highs/lows (a pivot is the extreme of a +/-`window` span)."""
    highs: List[float] = []
    lows: List[float] = []
    n = len(bars)
    for i in range(window, n - window):
        hi = bars[i].h
        lo = bars[i].l
        if all(hi >= bars[j].h for j in range(i - window, i + window + 1)):
            highs.append(hi)
        if all(lo <= bars[j].l for j in range(i - window, i + window + 1)):
            lows.append(lo)
    return highs, lows


def nearest_levels(
    price: float, highs: List[float], lows: List[float]
) -> Tuple[Optional[float], Optional[float]]:
    """Nearest resistance above and support below the current price."""
    above = [h for h in highs if h > price]
    below = [l for l in lows if l < price]
    resistance = min(above) if above else None
    support = max(below) if below else None
    return support, resistance
