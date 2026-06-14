"""Scoring + the avoidance gates that protect capital.

Composite = w_reason*Reason + w_participation*Participation + w_structure*Structure.
Hard gates run on top: dead stocks, weak relative volume, no man's land, and
comfort-trading all get filtered before the Top-N is chosen.
"""

from __future__ import annotations

from typing import List

from .indicators import clamp
from .models import Candidate, Participation, Plan


# ---------------------------------------------------------------------------
# Pillar scores
# ---------------------------------------------------------------------------
def rvol_tier_label(eff: float) -> str:
    if eff >= 1.0:
        return ">=100% ADV (trend day)"
    if eff >= 0.5:
        return ">=50% ADV"
    if eff >= 0.2:
        return ">=20% ADV"
    if eff >= 0.1:
        return ">=10% ADV (watch)"
    return "<10% ADV (weak)"


def score_participation(p: Participation, cfg) -> float:
    eff = p.effective_rvol
    if eff >= 1.0:
        rv = 100.0
    elif eff >= 0.5:
        rv = 88.0
    elif eff >= 0.2:
        rv = 72.0
    elif eff >= 0.1:
        rv = 56.0
    else:
        rv = clamp(eff / 0.1, 0.0, 1.0) * 40.0

    min_gap = cfg.filters.min_gap_pct
    gap_sub = clamp((abs(p.gap_pct) - min_gap) / (12.0 - min_gap), 0.0, 1.0) * 100.0

    adv_sub = clamp(p.adv / (cfg.filters.min_adv * 5.0), 0.0, 1.0) * 100.0
    atr_sub = clamp(p.atr / (cfg.filters.min_atr * 5.0), 0.0, 1.0) * 100.0
    liq = 0.6 * adv_sub + 0.4 * atr_sub

    return clamp(0.5 * rv + 0.3 * gap_sub + 0.2 * liq, 0.0, 100.0)


def score_structure(cand: Candidate, cfg) -> float:
    s = cand.structure.score if cand.structure else 0.0
    rs = cand.rel_strength or 0.0
    # Reward relative strength in the trade direction (RS of +/-5pts ~ full tilt).
    if cand.direction == "long":
        s += clamp(rs / 5.0, -1.0, 1.0) * 12.0
    else:
        s += clamp(-rs / 5.0, -1.0, 1.0) * 12.0
    return clamp(s, 0.0, 100.0)


def compute_scores(cand: Candidate, cfg) -> None:
    cand.reason_score = cand.catalyst.score if cand.catalyst else 0.0
    cand.participation_score = (
        score_participation(cand.participation, cfg) if cand.participation else 0.0
    )
    cand.structure_score = score_structure(cand, cfg)
    w = cfg.weights
    cand.composite = round(
        w.reason * cand.reason_score
        + w.participation * cand.participation_score
        + w.structure * cand.structure_score,
        1,
    )


# ---------------------------------------------------------------------------
# Avoidance gates
# ---------------------------------------------------------------------------
def _fmt_shares(n: float) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.0f}K"
    return f"{n:.0f}"


def apply_gates(cand: Candidate, cfg) -> None:
    """Populate cand.reject_reasons / cand.flags. Run after compute_scores."""
    p = cand.participation
    c = cand.catalyst
    st = cand.structure
    snap = cand.snapshot
    f = cfg.filters
    reasons: List[str] = []

    # ---- Quantitative gates (Participation) -----------------------------
    if abs(p.gap_pct) < f.min_gap_pct:
        reasons.append(f"gap {p.gap_pct:+.1f}% < {f.min_gap_pct:.0f}%")
    if p.adv < f.min_adv:
        reasons.append(f"ADV {_fmt_shares(p.adv)} < {_fmt_shares(f.min_adv)}")
    if p.atr < f.min_atr:
        reasons.append(f"ATR ${p.atr:.2f} < ${f.min_atr:.2f}")
    if snap and f.min_price and snap.price < f.min_price:
        reasons.append(f"price ${snap.price:.2f} < ${f.min_price:.2f}")
    if snap and f.max_price and snap.price > f.max_price:
        reasons.append(f"price ${snap.price:.2f} > ${f.max_price:.2f}")

    eff = p.effective_rvol
    pm = p.premarket_rvol or 0.0

    # ---- Dead stock: no catalyst AND no unusual volume ------------------
    if cfg.avoidance.block_dead_stocks:
        no_reason = (c is None) or (c.tier == "none")
        no_volume = eff < 1.0 and pm < cfg.rvol.premarket_trend_floor
        if no_reason and no_volume:
            reasons.append("dead stock — no catalyst + no unusual volume")

    # ---- Low relative volume (unless a primary catalyst leads it) -------
    if cfg.avoidance.block_low_rv:
        if eff < cfg.rvol.min_rvol_gate and (c is None or c.tier != "primary"):
            reasons.append(f"low relative volume ({eff * 100:.0f}% ADV)")

    # ---- No man's land --------------------------------------------------
    if cfg.avoidance.exclude_no_mans_land and st and st.no_mans_land:
        reasons.append("no man's land — messy mid-range, no clean level")

    # ---- Comfort trading ------------------------------------------------
    if cand.symbol in cfg.avoidance.comfort_names:
        if cand.composite < cfg.avoidance.comfort_min_composite:
            reasons.append(
                f"comfort name not strongly in play "
                f"(score {cand.composite:.0f} < {cfg.avoidance.comfort_min_composite})"
            )
        else:
            cand.flags.append("comfort name — allowed (strongly in play)")

    cand.reject_reasons = reasons
    cand.rejected = bool(reasons)


# ---------------------------------------------------------------------------
# If-then plan skeleton
# ---------------------------------------------------------------------------
def build_plan(cand: Candidate, cfg) -> Plan:
    p = cand.participation
    snap = cand.snapshot
    st = cand.structure
    atr_val = p.atr if p else 0.0
    ref = (snap.day_high if cand.direction == "long" else snap.day_low) if snap else None
    if ref is None and snap:
        ref = snap.price

    pcfg = cfg.plan
    if cand.direction == "long":
        entry = ref
        stop = round(entry - pcfg.stop_atr_mult * atr_val, 2) if entry else None
        trigger = "break & hold above the premarket / opening-range high"
    else:
        entry = ref
        stop = round(entry + pcfg.stop_atr_mult * atr_val, 2) if entry else None
        trigger = "break & hold below the premarket / opening-range low"

    risk = abs(entry - stop) if (entry and stop) else None
    if entry and risk:
        if cand.direction == "long":
            t1 = round(entry + pcfg.target1_r * risk, 2)
            t2 = round(entry + pcfg.target2_r * risk, 2)
        else:
            t1 = round(entry - pcfg.target1_r * risk, 2)
            t2 = round(entry - pcfg.target2_r * risk, 2)
        rr = round(pcfg.target1_r, 2)
    else:
        t1 = t2 = rr = None

    bias = []
    if cand.catalyst and cand.catalyst.has_catalyst:
        bias.append(cand.catalyst.tier + " catalyst")
    if st and st.base_breakout:
        bias.append("base breakout")
    if st and (st.near_52w_high or st.near_52w_low):
        bias.append("at 52w extreme")
    if cand.rel_strength is not None:
        bias.append(f"RS {cand.rel_strength:+.1f}pts vs benchmark")

    return Plan(
        direction=cand.direction,
        bias_reason=", ".join(bias) if bias else "in play",
        entry_trigger=trigger,
        entry_ref=round(entry, 2) if entry else None,
        stop=stop,
        target1=t1,
        target2=t2,
        rr=rr,
    )


# ---------------------------------------------------------------------------
# Selection (Focus Cap)
# ---------------------------------------------------------------------------
def select_top(cands: List[Candidate], cfg) -> List[Candidate]:
    survivors = [c for c in cands if not c.rejected]
    survivors.sort(key=lambda c: c.composite, reverse=True)
    return survivors[: cfg.max_watchlist]
