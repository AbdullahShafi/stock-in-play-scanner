"""Data models shared across the scanner.

These are plain dataclasses — no third-party dependencies — so the whole
engine can be imported and tested without installing anything.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class Bar:
    """A single OHLCV bar (daily or intraday)."""

    t: str  # ISO-8601 timestamp
    o: float
    h: float
    l: float
    c: float
    v: float


@dataclass
class Snapshot:
    """Point-in-time view of a symbol used for the gap / participation math."""

    symbol: str
    price: float                      # latest trade / close
    prev_close: float                 # prior session close
    day_open: Optional[float] = None  # today's official open (None before the open)
    day_high: Optional[float] = None
    day_low: Optional[float] = None
    day_volume: float = 0.0           # cumulative volume traded so far today
    premarket_volume: Optional[float] = None
    session: str = "regular"          # premarket | regular | afterhours | closed
    as_of: Optional[str] = None

    @property
    def gap_pct(self) -> float:
        """Gap vs prior close. Uses today's open if available, else last price."""
        ref = self.day_open if self.day_open else self.price
        if not self.prev_close:
            return 0.0
        return (ref - self.prev_close) / self.prev_close * 100.0


@dataclass
class NewsItem:
    headline: str
    summary: str = ""
    source: str = ""
    created_at: str = ""
    url: str = ""


@dataclass
class Catalyst:
    """The 'Reason'. If it can't be said in one sentence, it gets downgraded."""

    has_catalyst: bool
    tier: str                 # primary | secondary | none
    score: float              # 0-100
    headline: str = ""        # the one-sentence reason (top matching headline)
    matched: List[str] = field(default_factory=list)
    items: List[NewsItem] = field(default_factory=list)


@dataclass
class Participation:
    """The quantitative 'Participation' pillar."""

    score: float
    gap_pct: float
    rvol_cumulative: float                  # fraction of ADV traded so far today
    premarket_rvol: Optional[float]         # premarket volume / ADV
    adv: float                              # average daily volume (shares)
    atr: float                              # average true range ($)
    tier: str = ""                          # human label for the RVOL bucket

    @property
    def effective_rvol(self) -> float:
        return max(self.rvol_cumulative or 0.0, self.premarket_rvol or 0.0)


@dataclass
class StructureInfo:
    """The 'Structure' pillar — clean battlefield vs no man's land."""

    score: float
    tags: List[str] = field(default_factory=list)
    near_52w_high: bool = False
    near_52w_low: bool = False
    base_breakout: bool = False
    no_mans_land: bool = False
    room_to_move_atr: float = 0.0
    range_pos: float = 0.5
    nearest_support: Optional[float] = None
    nearest_resistance: Optional[float] = None
    high_52w: Optional[float] = None
    low_52w: Optional[float] = None


@dataclass
class Plan:
    """A skeleton if-then plan. Suggested, not advice — the trader confirms it."""

    direction: str
    bias_reason: str = ""
    entry_trigger: str = ""
    entry_ref: Optional[float] = None
    stop: Optional[float] = None
    target1: Optional[float] = None
    target2: Optional[float] = None
    rr: Optional[float] = None


@dataclass
class Candidate:
    symbol: str
    name: str = ""
    snapshot: Optional[Snapshot] = None
    participation: Optional[Participation] = None
    catalyst: Optional[Catalyst] = None
    structure: Optional[StructureInfo] = None
    rel_strength: Optional[float] = None     # pct-points vs benchmark over lookback

    reason_score: float = 0.0
    participation_score: float = 0.0
    structure_score: float = 0.0
    composite: float = 0.0

    direction: str = "long"
    plan: Optional[Plan] = None

    rejected: bool = False
    reject_reasons: List[str] = field(default_factory=list)
    flags: List[str] = field(default_factory=list)


@dataclass
class MarketContext:
    as_of: str
    feed: str
    benchmarks: dict = field(default_factory=dict)  # symbol -> {price, change_pct, trend}
    regime: str = "unknown"                          # risk-on | risk-off | mixed
    note: str = ""


@dataclass
class ScanResult:
    generated_at: str
    source: str
    feed: str
    session: str
    universe_size: int
    market: Optional[MarketContext]
    candidates: List[Candidate]          # everything that was scored
    top: List[Candidate]                 # the focused Top-N (passed all gates)
    counts: dict = field(default_factory=dict)
    bars_feed: str = ""
    watchlist: List[Candidate] = field(default_factory=list)  # top names by score, always populated
    as_of_session: str = ""              # which session the data is from (live / last completed)


@dataclass
class IntradayCheck:
    symbol: str
    direction: str
    or_high: Optional[float] = None
    or_low: Optional[float] = None
    or_rvol: Optional[float] = None        # opening-range vol / ADV
    cum_rvol: Optional[float] = None
    last_price: Optional[float] = None
    holding: bool = False                  # holding the OR in trade direction
    confirmed: bool = False
    note: str = ""


@dataclass
class MiddayHit:
    symbol: str
    rvol_cumulative: float
    day_range: float
    atr: float
    moved_beyond_atr: bool
    gap_pct: float
