"""Configuration: defaults + optional YAML/JSON overrides + env overrides.

Every threshold in the "Stock in Play" framework lives here so the strategy is
tunable without touching code. `DEFAULTS` is the documented schema; a user
`config.yaml` is deep-merged on top, then a few environment variables win last.
"""

from __future__ import annotations

import json
import os
from copy import deepcopy
from types import SimpleNamespace
from typing import Any, Dict, Optional

# ---------------------------------------------------------------------------
# Default strategy parameters (the framework, as numbers)
# ---------------------------------------------------------------------------
DEFAULTS: Dict[str, Any] = {
    "provider": "alpaca",            # alpaca | sample
    "feed": "iex",                   # snapshot/real-time PRICE feed: iex (free) | sip (paid realtime)
    "bars_feed": "sip",              # BAR/VOLUME feed for ADV/ATR/RVOL — sip = true consolidated
                                     # volume (free for data >15min old). iex = IEX-exchange only
                                     # (~3% of real volume) and WILL break the ADV gate.
    "timezone": "America/New_York",
    "max_watchlist": 3,              # Focus Cap — never more than 3 names
    "news_fetch_limit": 20,          # only pull news for the strongest N (cost saver)

    # ---- Universe construction -------------------------------------------
    "universe": {
        "use_movers": True,          # seed from biggest gainers/losers
        "use_most_actives": True,    # seed from highest-volume names
        "movers_top": 50,
        "actives_top": 50,
        "watchlist_csv": "",         # optional path; a 'symbol' column is read
        "extra_symbols": [],         # always include these
        "exclude_symbols": [],       # never include these
    },

    # ---- Quantitative gates (Participation) ------------------------------
    "filters": {
        "min_gap_pct": 3.0,          # must gap +/- 3% pre-open
        "min_adv": 2_000_000,        # average daily volume > 2M shares
        "min_atr": 1.00,             # ATR > $1.00
        "min_price": 3.0,            # avoid sub-$3 noise (tunable)
        "max_price": 0.0,            # 0 = no cap
    },

    # ---- Relative volume (Arvol) -----------------------------------------
    "rvol": {
        "premarket_trend_floor": 0.10,        # >=10% premarket => possible trend day
        "premarket_priority": [0.20, 0.50, 1.00],
        "opening_range_priority": 0.30,       # 30% of ADV in first 10 min = high priority
        "min_rvol_gate": 0.10,                # below this => Low-RV reject (unless primary catalyst)
    },

    # ---- Catalyst engine (Reason) ----------------------------------------
    "catalyst": {
        "lookback_hours": 36,
        "primary_keywords": [
            "earnings", "eps", "quarterly results", "results", "guidance",
            "outlook", "raises", "cuts forecast", "lowers", "fda", "approval",
            "approved", "phase 3", "phase 2", "trial", "merger", "acquire",
            "acquisition", "acquires", "buyout", "takeover", "to be acquired",
            "regulatory", "antitrust", "ruling", "settlement reached",
        ],
        "secondary_keywords": [
            "lawsuit", "litigation", "investigation", "contract", "awarded",
            "wins", "deal", "partnership", "ceo", "cfo", "resign", "appoint",
            "steps down", "upgrade", "downgrade", "price target", "initiated",
            "reiterates", "analyst", "short report", "insider",
        ],
    },

    # ---- Structure -------------------------------------------------------
    "structure": {
        "lookback_days": 252,         # ~1y for 52-week levels
        "base_lookback": 15,          # bars used to detect a tight base
        "base_max_range_pct": 10.0,   # base = range tighter than this %
        "near_52w_pct": 3.0,          # within 3% of 52w high/low
        "range_lookback": 20,         # recent range for no-man's-land test
        "nomans_band": [0.35, 0.65],  # middle of the recent range
        "min_room_atr": 1.0,          # need >= 1 ATR of clear air to a level
    },

    # ---- Relative strength / market context ------------------------------
    "relative_strength": {
        "benchmark": "SPY",
        "benchmarks": ["SPY", "QQQ", "IWM"],
        "lookback_days": 21,
    },

    # ---- Composite weights -----------------------------------------------
    "weights": {
        "reason": 0.35,
        "participation": 0.35,
        "structure": 0.30,
    },

    # ---- Avoidance rules (capital protection) ----------------------------
    "avoidance": {
        "block_dead_stocks": True,    # no catalyst AND no unusual volume
        "block_low_rv": True,         # weak relative volume
        "exclude_no_mans_land": True, # messy mid-range, no clean level
        "comfort_names": [
            "TSLA", "AAPL", "AMZN", "NVDA", "MSFT", "META",
            "GOOGL", "GOOG", "SPY", "QQQ", "AMD", "NFLX",
        ],
        "comfort_min_composite": 70,  # familiar names only allowed if strongly in play
    },

    # ---- If-then plan skeleton -------------------------------------------
    "plan": {
        "stop_atr_mult": 1.0,
        "target1_r": 1.5,
        "target2_r": 3.0,
    },

    # ---- Output ----------------------------------------------------------
    "output": {
        "reports_dir": "reports",
        "state_dir": ".sip_state",
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


def _to_ns(obj: Any) -> Any:
    if isinstance(obj, dict):
        return SimpleNamespace(**{k: _to_ns(v) for k, v in obj.items()})
    return obj


def _load_file(path: str) -> dict:
    with open(path, "r") as f:
        text = f.read()
    if path.endswith((".yaml", ".yml")):
        try:
            import yaml  # type: ignore
        except ImportError as exc:  # pragma: no cover - depends on env
            raise SystemExit(
                f"Config '{path}' is YAML but PyYAML is not installed. "
                "Run `pip install pyyaml` or use a .json config."
            ) from exc
        return yaml.safe_load(text) or {}
    return json.loads(text)


def load_config(path: Optional[str] = None) -> SimpleNamespace:
    """Return merged config as a namespace. `cfg._raw` keeps the plain dict."""
    merged = deepcopy(DEFAULTS)

    # Auto-discover config.yaml / config.json next to CWD if not given.
    if path is None:
        for candidate in ("config.yaml", "config.yml", "config.json"):
            if os.path.exists(candidate):
                path = candidate
                break

    if path and os.path.exists(path):
        _deep_merge(merged, _load_file(path))

    # Environment overrides (highest priority for a couple of common knobs).
    if os.getenv("SIP_FEED"):
        merged["feed"] = os.getenv("SIP_FEED")
    if os.getenv("SIP_BARS_FEED"):
        merged["bars_feed"] = os.getenv("SIP_BARS_FEED")
    if os.getenv("SIP_PROVIDER"):
        merged["provider"] = os.getenv("SIP_PROVIDER")

    cfg = _to_ns(merged)
    cfg._raw = merged
    cfg._path = path
    return cfg
