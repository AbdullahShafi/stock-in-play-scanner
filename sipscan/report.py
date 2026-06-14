"""Render scan / intraday / midday results to text, markdown, or JSON.

Pure standard library so output is identical everywhere. ANSI colour is used
only when stdout is an interactive terminal.
"""

from __future__ import annotations

import json
import sys
from typing import List

from .integrity import FAIL, OK, VerifyReport
from .models import IntradayCheck, MiddayHit, ScanResult

_TTY = sys.stdout.isatty()
DISCLAIMER = (
    "Educational tool implementing your 'Stock in Play' framework. "
    "Not financial advice — confirm every plan, level, and catalyst yourself."
)


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _c(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _TTY else text


def bold(t):  return _c(t, "1")
def dim(t):   return _c(t, "2")
def green(t): return _c(t, "32")
def red(t):   return _c(t, "31")
def cyan(t):  return _c(t, "36")
def yellow(t): return _c(t, "33")


def shares(n: float) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.0f}K"
    return f"{n:.0f}"


def money(n) -> str:
    return f"${n:,.2f}" if n is not None else "—"


def dir_tag(direction: str) -> str:
    return green("LONG ") if direction == "long" else red("SHORT")


# ---------------------------------------------------------------------------
# attribution header (source • date/time • funnel)
# ---------------------------------------------------------------------------
def _header(result: ScanResult) -> str:
    src = "SAMPLE DATA (synthetic)" if result.source == "sample" else \
        f"ALPACA (price {result.feed} · bars {result.bars_feed})"
    ts = result.generated_at.replace("T", " ")[:16]
    c = result.counts
    line1 = bold("  STOCK-IN-PLAY  ·  Top-3 Daily Scan")
    line2 = dim(
        f"  Source: {src}  ·  {ts} ET  ·  Showing: {result.as_of_session or result.session}"
    )
    dd = c.get("data_dropped", 0)
    drop = f"   ({dd} dropped for data quality)" if dd else ""
    line3 = dim(
        f"  Funnel: {c['universe']} universe → {c['gap_prefilter']} gapped "
        f"→ {c['scored']} scored → {c['passed_gates']} in play → {c['top']} selected" + drop
    )
    bar = dim("─" * 72)
    return "\n".join([bar, line1, line2, line3, bar])


def _market_line(result: ScanResult) -> str:
    m = result.market
    if not m or not m.benchmarks:
        return dim("  Market: (no benchmark data)")
    parts = []
    for sym, b in m.benchmarks.items():
        chg = b["change_pct"]
        col = green if chg >= 0 else red
        parts.append(f"{sym} {col(f'{chg:+.2f}%')} ({b['trend']})")
    regime = m.regime
    rc = green(regime) if regime == "risk-on" else (red(regime) if regime == "risk-off" else yellow(regime))
    return f"  Market: {'  '.join(parts)}   →  regime: {rc}"


# ---------------------------------------------------------------------------
# Top-3 detail blocks
# ---------------------------------------------------------------------------
def _checklist(cand) -> List[str]:
    p, st, cat = cand.participation, cand.structure, cand.catalyst
    eff = p.effective_rvol
    items = [
        (abs(p.gap_pct) >= 3.0, f"Gap {p.gap_pct:+.1f}%  (need ±3%)"),
        (p.adv >= 2_000_000, f"ADV {shares(p.adv)}  (need >2M)"),
        (p.atr >= 1.0, f"ATR {money(p.atr)}  (need >$1)"),
        (cat.has_catalyst, f"Reason: {cat.tier} catalyst"),
        (eff >= 0.10, f"Participation: {p.tier}"),
        (not st.no_mans_land, "Structure: clean (not no-man's-land)"),
    ]
    out = []
    for ok, label in items:
        mark = green("[x]") if ok else red("[ ]")
        out.append(f"      {mark} {label}")
    return out


def _plan_lines(cand) -> List[str]:
    pl = cand.plan
    if not pl:
        return []
    return [
        f"      Direction : {dir_tag(pl.direction)}   ({pl.bias_reason})",
        f"      IF        : {pl.entry_trigger}",
        f"      Entry ≈   : {money(pl.entry_ref)}    Stop: {money(pl.stop)}",
        f"      Targets   : T1 {money(pl.target1)}  ·  T2 {money(pl.target2)}   "
        f"(~{pl.rr}R to T1)",
    ]


def _levels_line(cand) -> str:
    st = cand.structure
    bits = []
    if st.high_52w:
        bits.append(f"52w H {money(st.high_52w)}")
    if st.low_52w:
        bits.append(f"52w L {money(st.low_52w)}")
    if st.nearest_resistance:
        bits.append(f"res {money(st.nearest_resistance)}")
    if st.nearest_support:
        bits.append(f"sup {money(st.nearest_support)}")
    bits.append(f"room {st.room_to_move_atr}×ATR")
    return "      Levels    : " + "  ·  ".join(bits)


def _top_block(rank: int, cand) -> str:
    p = cand.participation
    name = f" — {cand.name}" if cand.name else ""
    title = f"  {bold('#' + str(rank))}  {bold(cyan(cand.symbol))}{name}   {dir_tag(cand.direction)}   composite {bold(str(cand.composite))}"
    scores = (
        f"      Scores    : Reason {cand.reason_score:.0f}  ·  "
        f"Participation {cand.participation_score:.0f}  ·  Structure {cand.structure_score:.0f}"
    )
    metrics = (
        f"      Metrics   : gap {p.gap_pct:+.1f}%  ·  RVOL {p.tier}  ·  "
        f"ATR {money(p.atr)}  ·  ADV {shares(p.adv)}"
        + (f"  ·  RS {cand.rel_strength:+.1f}pts" if cand.rel_strength is not None else "")
    )
    catalyst = f"      Reason    : {cand.catalyst.headline or '(none)'}"
    tags = f"      Structure : {', '.join(cand.structure.tags) or 'n/a'}"
    flags = (f"      {yellow('⚠ ' + '; '.join(cand.flags))}") if cand.flags else None

    lines = [title, scores, metrics, catalyst, tags, _levels_line(cand)]
    if flags:
        lines.append(flags)
    lines.append(dim("      ── plan ──"))
    lines += _plan_lines(cand)
    lines.append(dim("      ── checklist ──"))
    lines += _checklist(cand)
    return "\n".join(lines)


def _filtered_section(result: ScanResult) -> str:
    rejects = [c for c in result.candidates if c.rejected]
    rejects.sort(key=lambda c: c.composite, reverse=True)
    lines = [bold(f"  Filtered out ({len(rejects)})") + dim("  — capital-protection gates")]
    tally = result.counts.get("reject_reasons", {})
    if tally:
        summary = "  ·  ".join(f"{k}: {v}" for k, v in sorted(tally.items(), key=lambda x: -x[1]))
        lines.append(dim("    " + summary))
    for c in rejects[:8]:
        reason = c.reject_reasons[0] if c.reject_reasons else ""
        lines.append(dim(f"    {c.symbol:<6} gap {c.snapshot.gap_pct:+5.1f}%  → {reason}"))
    if len(rejects) > 8:
        lines.append(dim(f"    … and {len(rejects) - 8} more"))
    return "\n".join(lines)


def render_scan_text(result: ScanResult) -> str:
    out = [_header(result), _market_line(result), ""]
    if result.top:
        for i, cand in enumerate(result.top, 1):
            out.append(_top_block(i, cand))
            out.append("")
    else:
        out.append(yellow("  No 'Stock in Play' setups passed all gates today. "
                          "Patience is a position."))
        out.append("")
    out.append(_filtered_section(result))
    out.append("")
    out.append(dim("  " + DISCLAIMER))
    return "\n".join(out)


# ---------------------------------------------------------------------------
# structured exports
# ---------------------------------------------------------------------------
def _cand_dict(c) -> dict:
    return {
        "symbol": c.symbol,
        "name": c.name,
        "direction": c.direction,
        "composite": c.composite,
        "scores": {
            "reason": round(c.reason_score, 1),
            "participation": round(c.participation_score, 1),
            "structure": round(c.structure_score, 1),
        },
        "gap_pct": round(c.snapshot.gap_pct, 2),
        "rvol_tier": c.participation.tier,
        "effective_rvol": round(c.participation.effective_rvol, 3),
        "atr": round(c.participation.atr, 2),
        "adv": round(c.participation.adv),
        "rel_strength": c.rel_strength,
        "catalyst": {"tier": c.catalyst.tier, "headline": c.catalyst.headline},
        "structure_tags": c.structure.tags,
        "levels": {
            "high_52w": c.structure.high_52w,
            "low_52w": c.structure.low_52w,
            "nearest_support": c.structure.nearest_support,
            "nearest_resistance": c.structure.nearest_resistance,
            "room_to_move_atr": c.structure.room_to_move_atr,
        },
        "plan": None if not c.plan else {
            "direction": c.plan.direction,
            "trigger": c.plan.entry_trigger,
            "entry": c.plan.entry_ref,
            "stop": c.plan.stop,
            "target1": c.plan.target1,
            "target2": c.plan.target2,
            "rr_to_t1": c.plan.rr,
        },
        "flags": c.flags,
        "rejected": c.rejected,
        "reject_reasons": c.reject_reasons,
    }


def render_scan_json(result: ScanResult) -> str:
    payload = {
        "generated_at": result.generated_at,
        "source": result.source,
        "feed": result.feed,
        "session": result.session,
        "as_of_session": result.as_of_session,
        "counts": result.counts,
        "market": None if not result.market else {
            "regime": result.market.regime,
            "benchmarks": result.market.benchmarks,
        },
        "top": [_cand_dict(c) for c in result.top],
        "watchlist": [_cand_dict(c) for c in result.watchlist],
        "filtered": [_cand_dict(c) for c in result.candidates if c.rejected],
        "disclaimer": DISCLAIMER,
    }
    return json.dumps(payload, indent=2)


def render_scan_markdown(result: ScanResult) -> str:
    src = ("SAMPLE DATA (synthetic)" if result.source == "sample"
           else f"Alpaca (price {result.feed} · bars {result.bars_feed})")
    ts = result.generated_at.replace("T", " ")[:16]
    c = result.counts
    lines = [
        "# Stock-in-Play — Top-3 Daily Scan",
        "",
        f"- **Source:** {src}",
        f"- **Generated:** {ts} ET  ·  **Session:** {result.session}",
        f"- **Funnel:** {c['universe']} universe → {c['gap_prefilter']} gapped → "
        f"{c['scored']} scored → {c['passed_gates']} in play → {c['top']} selected",
    ]
    if result.market and result.market.benchmarks:
        bm = "  ".join(
            f"{s} {b['change_pct']:+.2f}% ({b['trend']})"
            for s, b in result.market.benchmarks.items()
        )
        lines.append(f"- **Market:** {bm} → regime **{result.market.regime}**")
    lines += ["", "## Top 3", ""]
    if not result.top:
        lines.append("_No setups passed all gates today._")
    for i, cand in enumerate(result.top, 1):
        p, st, pl = cand.participation, cand.structure, cand.plan
        lines += [
            f"### {i}. {cand.symbol} — {cand.direction.upper()} · composite {cand.composite}",
            f"- **Scores:** Reason {cand.reason_score:.0f} · Participation "
            f"{cand.participation_score:.0f} · Structure {cand.structure_score:.0f}",
            f"- **Metrics:** gap {p.gap_pct:+.1f}% · RVOL {p.tier} · ATR {money(p.atr)} · ADV {shares(p.adv)}",
            f"- **Reason:** {cand.catalyst.headline or '(none)'} _({cand.catalyst.tier})_",
            f"- **Structure:** {', '.join(st.tags) or 'n/a'} · room {st.room_to_move_atr}×ATR",
        ]
        if pl:
            lines.append(
                f"- **Plan ({pl.direction}):** {pl.entry_trigger} → entry ≈ {money(pl.entry_ref)}, "
                f"stop {money(pl.stop)}, T1 {money(pl.target1)}, T2 {money(pl.target2)} (~{pl.rr}R)"
            )
        if cand.flags:
            lines.append(f"- ⚠ {'; '.join(cand.flags)}")
        lines.append("")
    rejects = [c for c in result.candidates if c.rejected]
    lines += [f"## Filtered out ({len(rejects)})", ""]
    for c in rejects:
        reason = c.reject_reasons[0] if c.reject_reasons else ""
        lines.append(f"- `{c.symbol}` gap {c.snapshot.gap_pct:+.1f}% — {reason}")
    lines += ["", f"> {DISCLAIMER}"]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# intraday / midday
# ---------------------------------------------------------------------------
def render_intraday_text(checks: List[IntradayCheck]) -> str:
    out = [bold("  Intraday confirmation — opening-range participation"), dim("─" * 64)]
    for c in checks:
        if c.confirmed:
            badge = green("● CONFIRMED")
        elif c.holding:
            badge = yellow("● holding (light vol)")
        else:
            badge = red("● stand down")
        out.append(f"  {bold(cyan(c.symbol)):<14} {dir_tag(c.direction)}  {badge}")
        if c.or_high is not None:
            out.append(dim(
                f"      OR {money(c.or_low)}–{money(c.or_high)}  ·  last {money(c.last_price)}  ·  "
                f"OR-vol {c.or_rvol * 100:.0f}% ADV  ·  cum {c.cum_rvol * 100:.0f}% ADV"
            ))
        out.append(dim(f"      {c.note}"))
    out.append("")
    out.append(dim("  " + DISCLAIMER))
    return "\n".join(out)


def render_intraday_json(checks: List[IntradayCheck]) -> str:
    return json.dumps([vars(c) for c in checks], indent=2)


def render_midday_text(hits: List[MiddayHit]) -> str:
    out = [bold("  Mid-day re-scan — names that ignited after the open"), dim("─" * 64)]
    if not hits:
        out.append(dim("  Nothing has exceeded 100% ADV with a >ATR move yet."))
    for h in hits:
        out.append(
            f"  {bold(cyan(h.symbol)):<14} gap {h.gap_pct:+.1f}%  ·  "
            f"RVOL {green(f'{h.rvol_cumulative:.1f}×')}  ·  range {money(h.day_range)} "
            f"(> ATR {money(h.atr)})"
        )
    out.append("")
    out.append(dim("  " + DISCLAIMER))
    return "\n".join(out)


def render_midday_json(hits: List[MiddayHit]) -> str:
    return json.dumps([vars(h) for h in hits], indent=2)


# ---------------------------------------------------------------------------
# data-integrity verify
# ---------------------------------------------------------------------------
def _status_badge(level: str) -> str:
    if level == FAIL:
        return red("FAIL")
    if level == OK:
        return green("PASS")
    return yellow("WARN")


def render_verify_text(rep: VerifyReport) -> str:
    src = "SAMPLE DATA (synthetic)" if rep.synthetic else f"ALPACA (price {rep.feed} · bars {rep.bars_feed})"
    ts = rep.generated_at.replace("T", " ")[:16]
    out = [bold("  Data-integrity check"),
           dim(f"  Source: {src}  ·  {ts} ET"),
           dim("─" * 68)]
    if rep.synthetic:
        out.append(yellow("  ⚠ Synthetic provider — this is NOT a real data validation."))
        out.append(yellow("    Run `sipscan verify --provider alpaca` (with keys) to validate live data."))
        out.append("")
    out.append(bold("  Endpoints"))
    for e in rep.endpoints:
        out.append(f"    {_status_badge(e.level)}  {e.message}")
    out.append("")
    out.append(bold("  Symbols"))
    for v in rep.symbols:
        f = v.facts
        adv_s = shares(f["adv"]) if f.get("adv") else "—"
        out.append(
            f"    {_status_badge(v.status)}  {bold(cyan(v.symbol)):<14} "
            f"px {money(f.get('price'))} · gap {f.get('gap_pct')}% · ATR {money(f.get('atr'))} · "
            f"ADV {adv_s} · {f.get('bars')} bars · news {f.get('news')}"
        )
        for i in v.issues:
            if i.level != OK:
                out.append(dim(f"        - {i.level.upper()}: {i.message}"))
    out.append("")
    out.append(f"  Overall: {_status_badge(rep.status)}")
    if rep.status == FAIL:
        out.append(red("  Data has FAIL-level issues — do not trade or deploy on this feed."))
    elif rep.status == "warn" and not rep.synthetic:
        out.append(yellow("  Data usable, but review the warnings before relying on it."))
    out.append("")
    out.append(dim("  " + DISCLAIMER))
    return "\n".join(out)


def render_verify_json(rep: VerifyReport) -> str:
    return json.dumps({
        "source": rep.source,
        "feed": rep.feed,
        "generated_at": rep.generated_at,
        "synthetic": rep.synthetic,
        "status": rep.status,
        "endpoints": [vars(e) for e in rep.endpoints],
        "symbols": [
            {"symbol": v.symbol, "status": v.status, "facts": v.facts,
             "issues": [vars(i) for i in v.issues]}
            for v in rep.symbols
        ],
    }, indent=2)
