"""Offline sample provider — deterministic synthetic data, no network, no keys.

It fabricates a small universe engineered to exercise the whole funnel: a few
clean 'Stock in Play' names plus one example of each rejection (thin liquidity,
small gap, low ATR / penny, dead stock, weak RVOL, no man's land, comfort name).
Great for demos and unit tests. Run it with `--provider sample`.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Dict, List

from ..models import Bar, NewsItem, Snapshot
from .base import MarketDataProvider

_REF = date(2026, 6, 12)  # the "trading day" the sample represents


def _bars_from_closes(closes: List[float], atr: float, adv: float) -> List[Bar]:
    bars: List[Bar] = []
    n = len(closes)
    for i, c in enumerate(closes):
        o = closes[i - 1] if i > 0 else c
        h = max(o, c) + atr * 0.5
        l = min(o, c) - atr * 0.5
        d = _REF - timedelta(days=(n - i))
        bars.append(Bar(t=d.isoformat(), o=round(o, 2), h=round(h, 2),
                        l=round(l, 2), c=round(c, 2), v=adv))
    return bars


def _rising_base(prev_close: float, atr: float, n: int, base_lb: int) -> List[float]:
    """Long uptrend into a tight base hugging prev_close (sets 52w high near now)."""
    start = prev_close * 0.72
    rise_n = n - base_lb
    closes = [start + (prev_close - start) * (i / (rise_n - 1)) for i in range(rise_n)]
    for j in range(base_lb):
        closes.append(prev_close + atr * 0.15 * (1 if j % 2 else -1))
    closes[-1] = prev_close
    return closes


def _falling_base(prev_close: float, atr: float, n: int, base_lb: int) -> List[float]:
    """Downtrend into a base near the lows (sets 52w low near now)."""
    start = prev_close * 1.30
    fall_n = n - base_lb
    closes = [start + (prev_close - start) * (i / (fall_n - 1)) for i in range(fall_n)]
    for j in range(base_lb):
        closes.append(prev_close + atr * 0.15 * (1 if j % 2 else -1))
    closes[-1] = prev_close
    return closes


def _nomans(prev_close: float, atr: float, n: int) -> List[float]:
    """Wide, choppy recent range with a swing high just overhead (no man's land)."""
    tail = [0.90, 0.96, 1.05, 1.10, 1.04, 0.95, 0.92, 0.98, 1.07, 1.11,
            1.03, 0.95, 0.93, 1.00, 1.08, 1.12, 1.06, 1.00, 1.07, 0.99]
    head = [prev_close * 0.92] * (n - len(tail))
    return head + [prev_close * f for f in tail]


# Each entry models a snapshot taken ~11:00 ET (cumulative volume present).
# Columns: symbol, name, prev_close, atr, adv, gap%, pm_rvol, cum_rvol, pattern, news
#   pm_rvol  = premarket volume / ADV
#   cum_rvol = cumulative volume so far today / ADV
_SPECS = [
    ("NVAX", "Novavax Inc",        18.0, 0.95, 9_000_000,  8.0, 0.60, 1.40, "rise",
     [("Novavax receives FDA approval for updated vaccine", "fda approval")]),
    ("SHIP", "Seaways Holdings",   42.0, 1.80, 4_500_000, 11.0, 0.80, 1.60, "rise",
     [("Seaways to be acquired in $2.5B takeover deal", "acquire takeover merger")]),
    ("PLAY", "Dave & Pinball Co",  55.0, 2.10, 3_200_000,  5.5, 0.35, 1.20, "rise",
     [("Dave & Pinball reports Q1 earnings beat, raises guidance", "earnings raises guidance")]),
    ("DROP", "Downtrend Pharma",   30.0, 1.40, 6_000_000, -7.0, 0.45, 1.30, "fall",
     [("Downtrend Pharma cuts full-year guidance, lowers outlook", "cuts forecast lowers guidance")]),
    ("BANK", "Midrange Bancorp",   40.0, 2.00, 5_000_000,  3.5, 0.25, 0.25, "nomans",
     [("Analyst upgrade: Midrange Bancorp price target raised", "upgrade price target")]),
    ("WEAK", "Lowvol Logistics",   25.0, 1.10, 3_000_000,  3.5, 0.05, 0.05, "rise",
     [("Lowvol announces new partnership", "partnership")]),
    ("DEAD", "Quiet Industries",   35.0, 1.20, 4_000_000,  3.6, 0.04, 0.04, "rise", []),
    ("SLOW", "Thintrade Micro",    20.0, 1.30,   600_000,  6.0, 0.50, 0.50, "rise",
     [("Thintrade wins small contract", "contract")]),
    ("FLAT", "Nogap Corp",         60.0, 1.50, 8_000_000,  1.5, 0.30, 0.30, "rise",
     [("Nogap Corp reports quarterly results", "results earnings")]),
    ("PENY", "Pennywise Mining",    1.20, 0.08, 12_000_000, 9.0, 0.40, 0.40, "rise",
     [("Pennywise Mining strikes new vein", "")]),
    ("TSLA", "Tesla Inc",         210.0, 6.50, 90_000_000, 3.2, 0.12, 0.12, "rise",
     [("Analyst initiates coverage on Tesla", "analyst initiates")]),
    # Benchmarks (mild risk-on backdrop). Small gaps -> never candidates.
    ("SPY", "S&P 500 ETF",        540.0, 4.50, 70_000_000, 0.6, 0.20, 0.20, "rise", []),
    ("QQQ", "Nasdaq 100 ETF",     470.0, 5.00, 45_000_000, 0.8, 0.20, 0.20, "rise", []),
    ("IWM", "Russell 2000 ETF",   205.0, 2.50, 30_000_000, 0.4, 0.20, 0.20, "rise", []),
]


class SampleProvider(MarketDataProvider):
    name = "sample"

    def __init__(self, cfg):
        self.cfg = cfg
        self._snapshots: Dict[str, Snapshot] = {}
        self._daily: Dict[str, List[Bar]] = {}
        self._news: Dict[str, List[NewsItem]] = {}
        self._names: Dict[str, str] = {}
        n = max(cfg.structure.lookback_days, 160)
        base_lb = cfg.structure.base_lookback

        for sym, name, prev, atr_v, adv_v, gap, pm, cum, pat, news in _SPECS:
            if pat == "rise":
                closes = _rising_base(prev, atr_v, n, base_lb)
            elif pat == "fall":
                closes = _falling_base(prev, atr_v, n, base_lb)
            else:
                closes = _nomans(prev, atr_v, n)
            self._daily[sym] = _bars_from_closes(closes, atr_v, adv_v)

            day_open = round(prev * (1 + gap / 100.0), 2)
            price = day_open
            self._snapshots[sym] = Snapshot(
                symbol=sym, price=price, prev_close=prev, day_open=day_open,
                day_high=round(price + atr_v * 0.6, 2),
                day_low=round(price - atr_v * 0.6, 2),
                day_volume=round(cum * adv_v), premarket_volume=round(pm * adv_v),
                session="regular", as_of=_REF.isoformat() + "T11:00:00-04:00",
            )
            self._news[sym] = [
                NewsItem(headline=h, summary=s, source="SAMPLE",
                         created_at=_REF.isoformat() + "T07:30:00-04:00")
                for (h, s) in news
            ]
            self._names[sym] = name

    # ---- universe --------------------------------------------------------
    def _candidate_syms(self) -> List[str]:
        bench = {"SPY", "QQQ", "IWM"}
        return [s for s in self._snapshots if s not in bench]

    def get_movers(self, top: int) -> List[str]:
        syms = self._candidate_syms()
        syms.sort(key=lambda s: abs(self._snapshots[s].gap_pct), reverse=True)
        return syms[:top]

    def get_most_actives(self, top: int) -> List[str]:
        syms = self._candidate_syms()
        syms.sort(key=lambda s: self._snapshots[s].day_volume, reverse=True)
        return syms[:top]

    # ---- data ------------------------------------------------------------
    def get_snapshots(self, symbols: List[str]) -> Dict[str, Snapshot]:
        return {s: self._snapshots[s] for s in symbols if s in self._snapshots}

    def get_daily_bars(
        self, symbols: List[str], lookback_days: int, through_now: bool = False
    ) -> Dict[str, List[Bar]]:
        return {s: self._daily[s][-lookback_days:] for s in symbols if s in self._daily}

    def get_news(self, symbol: str, start_iso: str, limit: int) -> List[NewsItem]:
        return self._news.get(symbol, [])[:limit]

    def get_asset_names(self, symbols: List[str]) -> Dict[str, str]:
        return {s: self._names.get(s, "") for s in symbols}

    def available_symbols(self):
        # Representative subset for `verify` (benchmarks + a few clean names).
        return ["SPY", "QQQ", "IWM", "NVAX", "SHIP", "DROP"]

    def get_intraday_bars(
        self, symbols: List[str], start_iso: str, timeframe: str = "1Min"
    ) -> Dict[str, List[Bar]]:
        out: Dict[str, List[Bar]] = {}
        open_dt = datetime(_REF.year, _REF.month, _REF.day, 9, 30)
        for sym in symbols:
            snap = self._snapshots.get(sym)
            daily = self._daily.get(sym)
            if not snap or not daily:
                continue
            adv_v = sum(b.v for b in daily[-20:]) / min(20, len(daily))
            long = snap.gap_pct >= 0
            o = snap.price
            cum_rvol = (snap.day_volume / adv_v) if adv_v else 0.0
            or_rvol = min(0.6, cum_rvol * 0.35)
            cum_target = max(cum_rvol, or_rvol) * adv_v
            bars: List[Bar] = []
            n_bars = 30
            for i in range(n_bars):
                t = (open_dt + timedelta(minutes=i)).isoformat()
                if long:
                    px = o * (1.0 + 0.0008 * i) if i >= 10 else o * (1 + 0.002 * (i / 10))
                    hi, lo = px * 1.002, px * 0.998
                else:
                    px = o * (1.0 - 0.0008 * i) if i >= 10 else o * (1 - 0.002 * (i / 10))
                    hi, lo = px * 1.002, px * 0.998
                vol = (or_rvol * adv_v) / 10 if i < 10 else (cum_target - or_rvol * adv_v) / 20
                bars.append(Bar(t=t, o=round(px, 2), h=round(hi, 2),
                                l=round(lo, 2), c=round(px, 2), v=max(0.0, vol)))
            out[sym] = bars
        return out
