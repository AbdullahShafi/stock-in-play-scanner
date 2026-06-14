"""Provider interface. Implement these to plug in any data source."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Dict, List

from ..models import Bar, NewsItem, Snapshot


class MarketDataProvider(ABC):
    name: str = "base"

    @abstractmethod
    def get_movers(self, top: int) -> List[str]:
        """Symbols of the biggest gainers + losers."""

    @abstractmethod
    def get_most_actives(self, top: int) -> List[str]:
        """Symbols with the highest volume."""

    @abstractmethod
    def get_snapshots(self, symbols: List[str]) -> Dict[str, Snapshot]:
        """Latest snapshot (price, prev close, today's open/volume) per symbol."""

    @abstractmethod
    def get_daily_bars(
        self, symbols: List[str], lookback_days: int, through_now: bool = False
    ) -> Dict[str, List[Bar]]:
        """Daily OHLCV bars (oldest -> newest) per symbol.

        through_now=True includes the most recent completed session's bar (used
        in EOD mode when the market is closed); False excludes today's partial bar.
        """

    @abstractmethod
    def get_intraday_bars(
        self, symbols: List[str], start_iso: str, timeframe: str = "1Min"
    ) -> Dict[str, List[Bar]]:
        """Intraday bars from `start_iso` (oldest -> newest) per symbol."""

    @abstractmethod
    def get_news(self, symbol: str, start_iso: str, limit: int) -> List[NewsItem]:
        """Recent news for one symbol, newest first."""

    def get_asset_names(self, symbols: List[str]) -> Dict[str, str]:
        """Optional: map symbol -> company name. Default: unknown."""
        return {}

    def available_symbols(self):
        """Optional: a representative symbol set for `verify`. None = use defaults."""
        return None
