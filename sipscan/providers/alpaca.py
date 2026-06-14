"""Alpaca market-data provider.

Uses the same auth convention as the rest of this workspace:
ALPACA_API_KEY / ALPACA_API_SECRET -> APCA-API-KEY-ID / APCA-API-SECRET-KEY,
data from https://data.alpaca.markets, feed configurable (iex free / sip paid).

Endpoints used:
  - /v1beta1/screener/stocks/movers          (gap seed)
  - /v1beta1/screener/stocks/most-actives     (volume seed)
  - /v2/stocks/snapshots                       (gap / participation)
  - /v2/stocks/bars (1Day / 1Min)              (ATR, ADV, levels, intraday)
  - /v1beta1/news                              (catalyst engine)
"""

from __future__ import annotations

import os
import time
from datetime import timedelta
from typing import Dict, List, Optional

from ..clock import now_et, session_for
from ..models import Bar, NewsItem, Snapshot
from .base import MarketDataProvider

DATA_URL = "https://data.alpaca.markets"
_CHUNK = 100


class AlpacaProvider(MarketDataProvider):
    name = "alpaca"

    def __init__(self, cfg):
        self.cfg = cfg
        self.feed = cfg.feed                                   # real-time price (snapshots)
        self.bars_feed = getattr(cfg, "bars_feed", None) or "sip"  # volume/bars (ADV/ATR/RVOL)
        self.key = os.getenv("ALPACA_API_KEY")
        self.secret = os.getenv("ALPACA_API_SECRET")
        if not self.key or not self.secret:
            raise SystemExit(
                "Alpaca keys missing. Set ALPACA_API_KEY and ALPACA_API_SECRET "
                "(e.g. in a .env file). Or run with --provider sample."
            )
        try:
            import requests  # noqa: F401
        except ImportError as exc:
            raise SystemExit(
                "The alpaca provider needs `requests`. Run "
                "`pip install -r requirements.txt`, or use --provider sample."
            ) from exc
        self._session = None

    # ---- low-level -------------------------------------------------------
    def _headers(self) -> dict:
        return {
            "APCA-API-KEY-ID": self.key,
            "APCA-API-SECRET-KEY": self.secret,
        }

    def _http(self):
        if self._session is None:
            import requests

            self._session = requests.Session()
            self._session.headers.update(self._headers())
        return self._session

    def _get(self, url: str, params: dict) -> dict:
        for attempt in range(4):
            resp = self._http().get(url, params=params, timeout=30)
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code == 429:  # rate limited — back off
                time.sleep(1.5 * (attempt + 1))
                continue
            raise SystemExit(
                f"Alpaca request failed ({resp.status_code}) {url}: {resp.text[:200]}"
            )
        raise SystemExit(f"Alpaca rate-limited after retries: {url}")

    @staticmethod
    def _chunks(items: List[str], size: int = _CHUNK):
        for i in range(0, len(items), size):
            yield items[i : i + size]

    # ---- universe seeds --------------------------------------------------
    def get_movers(self, top: int) -> List[str]:
        data = self._get(f"{DATA_URL}/v1beta1/screener/stocks/movers", {"top": top})
        out = [m["symbol"] for m in data.get("gainers", [])]
        out += [m["symbol"] for m in data.get("losers", [])]
        return out

    def get_most_actives(self, top: int) -> List[str]:
        data = self._get(
            f"{DATA_URL}/v1beta1/screener/stocks/most-actives",
            {"by": "volume", "top": top},
        )
        return [m["symbol"] for m in data.get("most_actives", [])]

    # ---- snapshots -------------------------------------------------------
    def get_snapshots(self, symbols: List[str]) -> Dict[str, Snapshot]:
        out: Dict[str, Snapshot] = {}
        today = now_et().date().isoformat()
        sess = session_for(now_et())
        for chunk in self._chunks(symbols):
            data = self._get(
                f"{DATA_URL}/v2/stocks/snapshots",
                {"symbols": ",".join(chunk), "feed": self.feed},
            )
            snaps = data.get("snapshots", data)
            for sym, snap in snaps.items():
                if not isinstance(snap, dict) or sym in ("next_page_token",):
                    continue
                parsed = self._parse_snapshot(sym, snap, today, sess)
                if parsed:
                    out[sym] = parsed
        return out

    @staticmethod
    def _parse_snapshot(sym, snap, today, sess) -> Optional[Snapshot]:
        daily = snap.get("dailyBar") or {}
        prev = snap.get("prevDailyBar") or {}
        minute = snap.get("minuteBar") or {}
        trade = snap.get("latestTrade") or {}

        price = trade.get("p") or minute.get("c") or daily.get("c")
        if not price:
            return None

        # Is the snapshot's dailyBar actually *today's* bar yet?
        daily_is_today = str(daily.get("t", ""))[:10] == today
        if daily_is_today:
            prev_close = prev.get("c")
            day_open = daily.get("o")
            day_high = daily.get("h")
            day_low = daily.get("l")
            day_volume = daily.get("v", 0.0)
        else:
            # Pre-open: today's daily bar doesn't exist; dailyBar IS the last close.
            prev_close = daily.get("c")
            day_open = None
            day_high = None
            day_low = None
            day_volume = 0.0

        if not prev_close:
            return None

        return Snapshot(
            symbol=sym, price=float(price), prev_close=float(prev_close),
            day_open=day_open, day_high=day_high, day_low=day_low,
            day_volume=float(day_volume or 0.0),
            premarket_volume=None, session=sess,
            as_of=trade.get("t") or minute.get("t"),
        )

    def _recent_cap(self) -> Optional[str]:
        """Free-tier SIP rejects data <15 min old — cap `end` to 16 min ago."""
        if self.bars_feed == "sip":
            return (now_et() - timedelta(minutes=16)).isoformat()
        return None

    def get_premarket_volume(self, symbols: List[str]) -> Dict[str, float]:
        """Sum today's 04:00-09:30 ET minute volume (consolidated via bars_feed)."""
        et = now_et()
        start = et.replace(hour=4, minute=0, second=0, microsecond=0).isoformat()
        end = et.replace(hour=9, minute=30, second=0, microsecond=0).isoformat()
        cap = self._recent_cap()
        if cap and cap < end:
            end = cap
        bars = self._fetch_bars(symbols, "1Min", start, end, self.bars_feed)
        return {s: sum(b.v for b in bl) for s, bl in bars.items()}

    def get_today_volume(self, symbols: List[str]) -> Dict[str, float]:
        """Consolidated cumulative volume so far today (04:00 ET → ~now), 15-min delayed."""
        et = now_et()
        start = et.replace(hour=4, minute=0, second=0, microsecond=0).isoformat()
        bars = self._fetch_bars(symbols, "1Min", start, self._recent_cap(), self.bars_feed)
        return {s: sum(b.v for b in bl) for s, bl in bars.items()}

    # ---- bars ------------------------------------------------------------
    def get_daily_bars(
        self, symbols: List[str], lookback_days: int, through_now: bool = False
    ) -> Dict[str, List[Bar]]:
        start = (now_et().date() - timedelta(days=int(lookback_days * 1.6) + 5)).isoformat()
        if through_now:
            # Include the most recent COMPLETED session (e.g. Friday on a weekend).
            end = self._recent_cap()
        else:
            # Completed sessions only (exclude today's partial bar) for clean ADV/ATR/52w.
            end = now_et().replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        return self._fetch_bars(symbols, "1Day", start, end, self.bars_feed)

    def get_intraday_bars(
        self, symbols: List[str], start_iso: str, timeframe: str = "1Min"
    ) -> Dict[str, List[Bar]]:
        return self._fetch_bars(symbols, timeframe, start_iso, self._recent_cap(), self.bars_feed)

    def _fetch_bars(self, symbols, timeframe, start, end, feed=None) -> Dict[str, List[Bar]]:
        feed = feed or self.feed
        out: Dict[str, List[Bar]] = {s: [] for s in symbols}
        for chunk in self._chunks(symbols):
            page_token = None
            while True:
                params = {
                    "symbols": ",".join(chunk),
                    "timeframe": timeframe,
                    "start": start,
                    "adjustment": "all",
                    "feed": feed,
                    "limit": 10000,
                    "sort": "asc",
                }
                if end:
                    params["end"] = end
                if page_token:
                    params["page_token"] = page_token
                data = self._get(f"{DATA_URL}/v2/stocks/bars", params)
                for sym, rows in (data.get("bars") or {}).items():
                    out.setdefault(sym, []).extend(
                        Bar(t=r["t"], o=r["o"], h=r["h"], l=r["l"], c=r["c"], v=r["v"])
                        for r in rows
                    )
                page_token = data.get("next_page_token")
                if not page_token:
                    break
        return out

    # ---- news ------------------------------------------------------------
    def get_news(self, symbol: str, start_iso: str, limit: int) -> List[NewsItem]:
        data = self._get(
            f"{DATA_URL}/v1beta1/news",
            {"symbols": symbol, "start": start_iso, "limit": limit, "sort": "desc"},
        )
        return [
            NewsItem(
                headline=a.get("headline", ""),
                summary=a.get("summary", ""),
                source=a.get("source", ""),
                created_at=a.get("created_at", ""),
                url=a.get("url", ""),
            )
            for a in data.get("news", [])
        ]
