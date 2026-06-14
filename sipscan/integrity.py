"""Data-integrity layer — accuracy is the non-negotiable #1 priority.

Bad or stale data produces confident-but-wrong signals, which is worse than no
signal. So we validate every input before trusting it: the scan drops anything
that FAILs and flags anything that WARNs, `verify` reports data quality up front,
and a deploy guard refuses to serve synthetic data in production.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import List, Optional

from .clock import ET, now_et
from .indicators import adv, atr
from .models import Bar, Snapshot

OK = "ok"
WARN = "warn"
FAIL = "fail"
_RANK = {OK: 0, WARN: 1, FAIL: 2}


@dataclass
class DataIssue:
    level: str   # ok | warn | fail
    code: str
    message: str


def worst(issues: List[DataIssue]) -> str:
    level = OK
    for i in issues:
        if _RANK[i.level] > _RANK[level]:
            level = i.level
    return level


def _parse_ts(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ET)
    return dt


# ---------------------------------------------------------------------------
# individual checks
# ---------------------------------------------------------------------------
def check_snapshot(snap: Optional[Snapshot], cfg, now=None, check_staleness: bool = True) -> List[DataIssue]:
    if snap is None:
        return [DataIssue(FAIL, "no_snapshot", "no snapshot returned by provider")]
    now = now or now_et()
    issues: List[DataIssue] = []

    if not snap.price or snap.price <= 0:
        issues.append(DataIssue(FAIL, "bad_price", f"price={snap.price}"))
    if not snap.prev_close or snap.prev_close <= 0:
        issues.append(DataIssue(FAIL, "bad_prev_close", f"prev_close={snap.prev_close}"))

    if check_staleness and snap.session in ("premarket", "regular", "afterhours"):
        dt = _parse_ts(snap.as_of)
        if dt is None:
            issues.append(DataIssue(WARN, "no_timestamp", "snapshot has no usable as_of timestamp"))
        else:
            age_min = max(0.0, (now - dt).total_seconds() / 60.0)
            if age_min > 90:
                issues.append(DataIssue(FAIL, "stale", f"snapshot {age_min:.0f} min old (>90)"))
            elif age_min > 20:
                issues.append(DataIssue(WARN, "stale", f"snapshot {age_min:.0f} min old (>20)"))
    return issues


def check_bars(symbol: str, bars: List[Bar], cfg) -> List[DataIssue]:
    n = len(bars)
    if n == 0:
        return [DataIssue(FAIL, "no_bars", f"{symbol}: no daily bars returned")]
    issues: List[DataIssue] = []
    if n < 20:
        issues.append(DataIssue(FAIL, "insufficient_history",
                                f"{symbol}: only {n} bars (<20; ATR/ADV unreliable)"))
    elif n < 200:
        issues.append(DataIssue(WARN, "short_history",
                                f"{symbol}: {n} bars (<200; 52-week levels incomplete)"))

    if adv(bars, 20) <= 0:
        issues.append(DataIssue(FAIL, "zero_volume", f"{symbol}: ADV(20) is zero"))
    if atr(bars, 14) <= 0:
        issues.append(DataIssue(FAIL, "zero_atr", f"{symbol}: ATR(14) is zero"))

    recent = bars[-20:]
    zeros = sum(1 for b in recent if not b.v)
    if zeros:
        issues.append(DataIssue(WARN, "zero_vol_bars",
                                f"{symbol}: {zeros}/{len(recent)} recent bars have 0 volume"))

    ts = [b.t for b in bars]
    if any(ts[i] >= ts[i + 1] for i in range(len(ts) - 1)):
        issues.append(DataIssue(WARN, "unordered_bars", f"{symbol}: bar timestamps not strictly increasing"))
    return issues


def check_gap(snap: Optional[Snapshot]) -> List[DataIssue]:
    if snap and snap.prev_close and abs(snap.gap_pct) > 50:
        return [DataIssue(WARN, "extreme_gap",
                          f"gap {snap.gap_pct:+.0f}% — verify split-adjustment / bad print")]
    return []


def check_feed(snap: Optional[Snapshot], cfg) -> List[DataIssue]:
    issues: List[DataIssue] = []
    if getattr(cfg, "bars_feed", "sip") == "iex":
        issues.append(DataIssue(
            WARN, "iex_volume",
            "bars_feed=iex → volume is IEX-exchange only (~3% of consolidated); "
            "ADV gate & RVOL are unreliable. Set bars_feed: sip."))
    return issues


def candidate_issues(symbol, snap, bars, cfg, synthetic=False, now=None) -> List[DataIssue]:
    return (
        check_snapshot(snap, cfg, now=now, check_staleness=not synthetic)
        + check_bars(symbol, bars, cfg)
        + check_gap(snap)
        + check_feed(snap, cfg)
    )


# ---------------------------------------------------------------------------
# deploy guard
# ---------------------------------------------------------------------------
def assert_safe_for_deploy(provider) -> None:
    """Refuse to serve synthetic data when SIP_DEPLOY is set (production)."""
    deploy = (os.getenv("SIP_DEPLOY") or "").strip().lower() in ("1", "true", "yes", "on")
    if deploy and getattr(provider, "name", "") == "sample":
        raise SystemExit(
            "REFUSING TO RUN: SIP_DEPLOY is set but provider is 'sample' (synthetic data). "
            "A deployed instance must use a real, validated data source. Set provider: alpaca "
            "and run `sipscan verify` first."
        )


# ---------------------------------------------------------------------------
# verify command
# ---------------------------------------------------------------------------
@dataclass
class SymbolVerdict:
    symbol: str
    status: str
    issues: List[DataIssue] = field(default_factory=list)
    facts: dict = field(default_factory=dict)


@dataclass
class VerifyReport:
    source: str
    feed: str
    generated_at: str
    synthetic: bool
    endpoints: List[DataIssue]
    symbols: List[SymbolVerdict]
    status: str
    bars_feed: str = ""


def default_verify_symbols(cfg, provider=None) -> List[str]:
    avail = provider.available_symbols() if provider is not None else None
    syms = list(avail) if avail else list(cfg.relative_strength.benchmarks) + ["AAPL", "MSFT", "NVDA"]
    seen, out = set(), []
    for s in syms:
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _probe(label, fn) -> DataIssue:
    try:
        result = fn()
    except SystemExit as exc:
        return DataIssue(FAIL, label, f"{label}: unreachable — {exc}")
    except Exception as exc:  # network/parse errors
        return DataIssue(FAIL, label, f"{label}: error — {exc}")
    if isinstance(result, (list, dict)) and not result:
        return DataIssue(WARN, label, f"{label}: reachable but returned empty")
    count = len(result) if hasattr(result, "__len__") else "ok"
    return DataIssue(OK, label, f"{label}: reachable ({count})")


def run_verify(provider, cfg, symbols: List[str]) -> VerifyReport:
    now = now_et()
    synthetic = getattr(provider, "name", "") == "sample"

    endpoints = [
        _probe("movers", lambda: provider.get_movers(5)),
        _probe("most_actives", lambda: provider.get_most_actives(5)),
    ]

    snaps = provider.get_snapshots(symbols)
    bars = provider.get_daily_bars(symbols, cfg.structure.lookback_days)
    start_iso = (now - timedelta(hours=cfg.catalyst.lookback_hours)).isoformat()

    verdicts: List[SymbolVerdict] = []
    all_issues: List[DataIssue] = list(endpoints)
    for sym in symbols:
        snap = snaps.get(sym)
        b = bars.get(sym) or []
        issues = candidate_issues(sym, snap, b, cfg, synthetic=synthetic, now=now)
        news_count = None
        try:
            news_count = len(provider.get_news(sym, start_iso, 5))
        except (SystemExit, Exception) as exc:  # noqa: BLE001
            issues.append(DataIssue(WARN, "news", f"{sym}: news fetch failed — {exc}"))
        facts = {
            "price": snap.price if snap else None,
            "prev_close": snap.prev_close if snap else None,
            "gap_pct": round(snap.gap_pct, 2) if snap else None,
            "atr": round(atr(b, 14), 2) if b else None,
            "adv": round(adv(b, 20)) if b else None,
            "bars": len(b),
            "news": news_count,
            "as_of": snap.as_of if snap else None,
            "session": snap.session if snap else None,
        }
        verdicts.append(SymbolVerdict(sym, worst(issues), issues, facts))
        all_issues.extend(issues)

    status = worst(all_issues)
    if synthetic and status != FAIL:
        # synthetic data can never be a real "pass"
        status = WARN
    return VerifyReport(
        source=getattr(provider, "name", "?"), feed=cfg.feed,
        bars_feed=getattr(cfg, "bars_feed", ""),
        generated_at=now.isoformat(), synthetic=synthetic,
        endpoints=endpoints, symbols=verdicts, status=status,
    )
