"""Orchestration: the morning scan, intraday confirmation, and mid-day re-scan."""

from __future__ import annotations

from datetime import timedelta
from typing import List, Optional

from .catalysts import classify
from .clock import now_et, session_for
from .indicators import adv, atr, relative_strength
from .integrity import FAIL, WARN, candidate_issues, worst
from .models import (
    Candidate,
    IntradayCheck,
    MarketContext,
    MiddayHit,
    Participation,
    ScanResult,
    Snapshot,
)
from .scoring import (
    apply_gates,
    build_plan,
    compute_scores,
    rvol_tier_label,
    score_participation,
    score_structure,
    select_top,
)
from .structure import analyze
from .universe import build_universe


def _build_candidate(sym, snap, bars, bench_bars, bench_price, name, cfg) -> Candidate:
    atr_v = atr(bars, 14)
    adv_v = adv(bars, 20)
    gap = snap.gap_pct
    direction = "long" if gap >= 0 else "short"

    rvol_cum = snap.day_volume / adv_v if adv_v else 0.0
    pm_rvol = (snap.premarket_volume / adv_v) if (snap.premarket_volume and adv_v) else None

    part = Participation(
        score=0.0, gap_pct=gap, rvol_cumulative=rvol_cum, premarket_rvol=pm_rvol,
        adv=adv_v, atr=atr_v, tier=rvol_tier_label(max(rvol_cum, pm_rvol or 0.0)),
    )
    rs = (
        relative_strength(bars, snap.price, bench_bars, bench_price,
                          cfg.relative_strength.lookback_days)
        if bench_price else None
    )
    struct = analyze(bars, snap.price, atr_v, direction, cfg)

    cand = Candidate(
        symbol=sym, name=name, snapshot=snap, participation=part,
        structure=struct, rel_strength=rs, direction=direction,
    )
    # Pre-score the two data-only pillars so we can prioritise news fetches.
    cand.participation_score = score_participation(part, cfg)
    cand.structure_score = score_structure(cand, cfg)
    return cand


def _market_context(snaps, bars, cfg, now, feed) -> MarketContext:
    bench = {}
    score = 0
    for sym in cfg.relative_strength.benchmarks:
        snap = snaps.get(sym)
        b = bars.get(sym) or []
        if not snap:
            continue
        chg = snap.gap_pct
        sma20 = sum(x.c for x in b[-20:]) / min(20, len(b)) if b else None
        trend = "up" if (sma20 and snap.price >= sma20) else ("down" if sma20 else "n/a")
        bench[sym] = {"price": snap.price, "change_pct": round(chg, 2), "trend": trend}
        if chg > 0 and trend == "up":
            score += 1
        elif chg < 0 and trend == "down":
            score -= 1
    regime = "risk-on" if score > 0 else ("risk-off" if score < 0 else "mixed")
    return MarketContext(as_of=now.isoformat(), feed=feed, benchmarks=bench, regime=regime)


def _eod_snapshots(bars) -> dict:
    """Build snapshots from the most recent COMPLETED daily bar (e.g. Friday on a
    weekend) so the scan reflects the last real session when the market is shut."""
    out = {}
    for sym, b in bars.items():
        if len(b) < 2:
            continue
        sb, pb = b[-1], b[-2]
        out[sym] = Snapshot(
            symbol=sym, price=sb.c, prev_close=pb.c, day_open=sb.o,
            day_high=sb.h, day_low=sb.l, day_volume=sb.v,
            premarket_volume=None, session="closed", as_of=sb.t,
        )
    return out


def _session_label(snaps, eod: bool) -> str:
    date = None
    for s in snaps.values():
        if s.as_of:
            date = str(s.as_of)[:10]
            break
    if eod:
        return f"{date} close · last completed session" if date else "last completed session"
    return f"live · {date}" if date else "live"


def run_scan(provider, cfg) -> ScanResult:
    now = now_et()
    sess = session_for(now)
    # EOD mode: when the market is shut, show the last completed session (e.g. Friday
    # on a weekend) from daily bars so the dashboard is never empty. The synthetic
    # sample provider keeps its built-in scenario.
    eod = sess == "closed" and getattr(provider, "name", "") != "sample"

    universe = build_universe(provider, cfg)

    if eod:
        bars = provider.get_daily_bars(universe, cfg.structure.lookback_days, through_now=True)
        snaps = _eod_snapshots(bars)
    else:
        snaps = provider.get_snapshots(universe)
        bars = {}

    # Pre-filter on the cheap gates (gap + price) before pulling history.
    pre: List[str] = []
    f = cfg.filters
    for sym, snap in snaps.items():
        if abs(snap.gap_pct) < f.min_gap_pct:
            continue
        if f.min_price and snap.price < f.min_price:
            continue
        if f.max_price and snap.price > f.max_price:
            continue
        pre.append(sym)

    if not eod:
        bars = provider.get_daily_bars(pre, cfg.structure.lookback_days) if pre else {}

    # Benchmarks / market context (same session basis as the scan).
    bench_syms = cfg.relative_strength.benchmarks
    if eod:
        bench_bars = provider.get_daily_bars(bench_syms, cfg.structure.lookback_days, through_now=True)
        bench_snaps = _eod_snapshots(bench_bars)
    else:
        bench_bars = provider.get_daily_bars(bench_syms, cfg.structure.lookback_days)
        bench_snaps = provider.get_snapshots(bench_syms)
    market = _market_context(bench_snaps, bench_bars, cfg, now, cfg.feed)
    primary = cfg.relative_strength.benchmark
    spy_bars = bench_bars.get(primary, [])
    spy_price = bench_snaps[primary].price if primary in bench_snaps else None

    # Best-effort premarket volume top-up (Alpaca live; sample already has it).
    if sess == "premarket" and hasattr(provider, "get_premarket_volume"):
        need = [s for s in pre if snaps[s].premarket_volume is None]
        if need:
            try:
                for s, v in provider.get_premarket_volume(need).items():
                    if s in snaps:
                        snaps[s].premarket_volume = v
            except SystemExit:
                pass

    # During the session, replace the (exchange-only) snapshot volume with
    # consolidated cumulative volume so RVOL is accurate.
    if sess in ("regular", "afterhours") and hasattr(provider, "get_today_volume"):
        try:
            for s, v in provider.get_today_volume(pre).items():
                if s in snaps and v:
                    snaps[s].day_volume = v
        except SystemExit:
            pass

    try:
        names = provider.get_asset_names(pre)
    except Exception:
        names = {}

    # Data-integrity gate: drop anything that FAILs validation (never compute on
    # bad data); attach WARNs as flags so the user sees them.
    synthetic = getattr(provider, "name", "") == "sample"
    cands: List[Candidate] = []
    data_dropped = []
    for sym in pre:
        b = bars.get(sym) or []
        snap = snaps[sym]
        issues = candidate_issues(sym, snap, b, cfg, synthetic=synthetic, now=now)
        if worst(issues) == FAIL:
            data_dropped.append((sym, [i.message for i in issues if i.level == FAIL]))
            continue
        cand = _build_candidate(sym, snap, b, spy_bars, spy_price, names.get(sym, ""), cfg)
        cand.flags += [f"data — {i.message}" for i in issues if i.level == WARN]
        cands.append(cand)

    # Reason pillar: fetch news only for the strongest names (saves API calls).
    # When showing a past session (EOD), widen the window to catch that day's news.
    cands.sort(key=lambda c: c.participation_score + c.structure_score, reverse=True)
    lookback_h = cfg.catalyst.lookback_hours + (96 if eod else 0)
    start_iso = (now - timedelta(hours=lookback_h)).isoformat()
    for idx, cand in enumerate(cands):
        if idx < cfg.news_fetch_limit:
            try:
                items = provider.get_news(cand.symbol, start_iso, 10)
            except SystemExit:
                items = []
            cand.catalyst = classify(items, cfg)
        else:
            cand.catalyst = classify([], cfg)

    # Final scores, gates, and plans.
    for cand in cands:
        compute_scores(cand, cfg)
        apply_gates(cand, cfg)
        if not cand.rejected:
            cand.plan = build_plan(cand, cfg)

    top = select_top(cands, cfg)
    # Always-on watchlist: the strongest names by composite, gates passed or not,
    # so the dashboard is never empty (you still see the session's most in-play names).
    watchlist = sorted(cands, key=lambda c: c.composite, reverse=True)[:10]

    passed = [c for c in cands if not c.rejected]
    reason_tally = {}
    for c in cands:
        for r in c.reject_reasons:
            key = r.split("(")[0].split("—")[0].strip()
            reason_tally[key] = reason_tally.get(key, 0) + 1

    counts = {
        "universe": len(universe),
        "snapshots": len(snaps),
        "gap_prefilter": len(pre),
        "data_dropped": len(data_dropped),
        "data_dropped_detail": dict(data_dropped),
        "scored": len(cands),
        "passed_gates": len(passed),
        "top": len(top),
        "reject_reasons": reason_tally,
    }

    return ScanResult(
        generated_at=now.isoformat(),
        source=provider.name,
        feed=cfg.feed,
        bars_feed=getattr(cfg, "bars_feed", ""),
        session=sess,
        universe_size=len(universe),
        market=market,
        candidates=cands,
        top=top,
        counts=counts,
        watchlist=watchlist,
        as_of_session=_session_label(snaps, eod),
    )


def run_intraday(provider, cfg, symbols: List[str]) -> List[IntradayCheck]:
    now = now_et()
    start = now.replace(hour=9, minute=30, second=0, microsecond=0).isoformat()
    intraday = provider.get_intraday_bars(symbols, start, "1Min")
    daily = provider.get_daily_bars(symbols, cfg.structure.lookback_days)
    snaps = provider.get_snapshots(symbols)

    checks: List[IntradayCheck] = []
    for sym in symbols:
        ibars = intraday.get(sym) or []
        d = daily.get(sym) or []
        snap = snaps.get(sym)
        direction = "long" if (snap and snap.gap_pct >= 0) else "short"
        if not ibars or not d:
            checks.append(IntradayCheck(symbol=sym, direction=direction,
                                        note="no intraday data yet"))
            continue
        adv_v = adv(d, 20)
        or_bars = ibars[:10]
        or_high = max(b.h for b in or_bars)
        or_low = min(b.l for b in or_bars)
        or_vol = sum(b.v for b in or_bars)
        cum_vol = sum(b.v for b in ibars)
        or_rvol = or_vol / adv_v if adv_v else 0.0
        cum_rvol = cum_vol / adv_v if adv_v else 0.0
        last = ibars[-1].c
        holding = last > or_high if direction == "long" else last < or_low
        confirmed = holding and or_rvol >= cfg.rvol.opening_range_priority
        if confirmed:
            note = "CONFIRMED — OR break holding on strong opening volume"
        elif holding:
            note = "holding direction but opening volume light"
        else:
            note = "not holding the opening range — stand down"
        checks.append(IntradayCheck(
            symbol=sym, direction=direction, or_high=round(or_high, 2),
            or_low=round(or_low, 2), or_rvol=round(or_rvol, 3),
            cum_rvol=round(cum_rvol, 3), last_price=round(last, 2),
            holding=holding, confirmed=confirmed, note=note,
        ))
    return checks


def run_midday(provider, cfg) -> List[MiddayHit]:
    universe = build_universe(provider, cfg)
    snaps = provider.get_snapshots(universe)
    syms = list(snaps)
    bars = provider.get_daily_bars(syms, cfg.structure.lookback_days)

    hits: List[MiddayHit] = []
    for sym in syms:
        b = bars.get(sym) or []
        if not b:
            continue
        snap = snaps[sym]
        adv_v = adv(b, 20)
        atr_v = atr(b, 14)
        rvol = snap.day_volume / adv_v if adv_v else 0.0
        day_range = (snap.day_high - snap.day_low) if (snap.day_high and snap.day_low) else 0.0
        moved = day_range > atr_v
        if rvol >= 1.0 and moved:
            hits.append(MiddayHit(symbol=sym, rvol_cumulative=round(rvol, 2),
                                  day_range=round(day_range, 2), atr=round(atr_v, 2),
                                  moved_beyond_atr=moved, gap_pct=round(snap.gap_pct, 2)))
    hits.sort(key=lambda h: h.rvol_cumulative, reverse=True)
    return hits
