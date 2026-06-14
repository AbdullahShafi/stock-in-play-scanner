"""Minimal web dashboard — `sipscan serve`.

A dependency-free (stdlib http.server) web UI that runs the scan engine and
renders the Top-3 cards in a browser on live data. The same code deploys behind
a production WSGI server later; locally it's `sipscan serve` -> http://localhost:8000.

Security: honours the deploy guard (refuses synthetic data when SIP_DEPLOY=1) and,
if SIP_DASH_PASSWORD is set, requires HTTP Basic auth.
"""

from __future__ import annotations

import base64
import os
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import scanner
from .integrity import run_verify
from .report import shares


def _money(n) -> str:
    return f"${n:,.2f}" if n is not None else "—"


def _dir_badge(direction: str) -> str:
    if direction == "long":
        return '<span class="badge long">LONG</span>'
    return '<span class="badge short">SHORT</span>'


def _bar(label: str, value: float) -> str:
    pct = max(0, min(100, value))
    return (
        f'<div class="barrow"><span class="barlbl">{label}</span>'
        f'<span class="bartrack"><span class="barfill" style="width:{pct:.0f}%"></span></span>'
        f'<span class="barval">{value:.0f}</span></div>'
    )


def _card(rank: int, c) -> str:
    p, st, pl = c.participation, c.structure, c.plan
    rs = f" · RS {c.rel_strength:+.1f}" if c.rel_strength is not None else ""
    tags = "".join(f'<span class="tag">{escape(t)}</span>' for t in st.tags)
    plan = ""
    if pl:
        plan = (
            f'<div class="plan"><span class="chip">Entry <b>{_money(pl.entry_ref)}</b></span>'
            f'<span class="chip">Stop <b>{_money(pl.stop)}</b></span>'
            f'<span class="chip">T1 <b>{_money(pl.target1)}</b></span>'
            f'<span class="chip">T2 <b>{_money(pl.target2)}</b></span>'
            f'<span class="chip">{pl.rr}R</span></div>'
        )
    flags = ""
    if c.flags:
        flags = '<div class="flags">⚠ ' + escape("; ".join(c.flags)) + "</div>"
    gap_cls = "pos" if p.gap_pct >= 0 else "neg"
    return f"""
    <div class="card">
      <div class="chead">
        <div><span class="rank">#{rank}</span> <span class="tk">{escape(c.symbol)}</span>
          <span class="name">{escape(c.name)}</span></div>
        <div>{_dir_badge(c.direction)} <span class="comp">{c.composite}</span></div>
      </div>
      {_bar("Reason", c.reason_score)}
      {_bar("Participation", c.participation_score)}
      {_bar("Structure", c.structure_score)}
      <div class="metrics">gap <span class="{gap_cls}">{p.gap_pct:+.1f}%</span> · RVOL {escape(p.tier)}
        · ATR {_money(p.atr)} · ADV {shares(p.adv)}{rs}</div>
      <div class="cat">{escape(c.catalyst.headline or "(no catalyst)")} <em>({c.catalyst.tier})</em></div>
      <div class="tags">{tags}</div>
      {plan}{flags}
    </div>"""


PAGE_CSS = """
*{box-sizing:border-box} body{font-family:-apple-system,Segoe UI,Roboto,sans-serif;
margin:0;background:#0f1115;color:#e6e8ee;line-height:1.5}
.wrap{max-width:860px;margin:0 auto;padding:24px 18px 60px}
h1{font-size:20px;font-weight:600;margin:0}
.sub{color:#9aa3b2;font-size:13px;margin-top:4px}
.badges{margin:10px 0 0}.pill{display:inline-block;font-size:12px;padding:3px 10px;border-radius:8px;margin-right:6px}
.ok{background:#143524;color:#5fd39b}.warn{background:#3a3110;color:#e7c14b}.synth{background:#3a2a10;color:#e7a64b}
.mkt{margin:16px 0;color:#c4ccda;font-size:14px}
.funnel{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0 18px}
.mc{background:#171a21;border-radius:8px;padding:8px 12px;min-width:96px}
.mc .l{color:#9aa3b2;font-size:12px}.mc .v{font-size:18px;font-weight:600}
.card{background:#171a21;border:1px solid #232834;border-radius:12px;padding:16px 18px;margin-bottom:12px}
.chead{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px}
.rank{color:#6b7686;font-size:13px}.tk{font-family:ui-monospace,Menlo,monospace;font-weight:600;font-size:17px}
.name{color:#9aa3b2;font-size:13px;margin-left:6px}
.badge{font-size:12px;font-weight:600;padding:3px 10px;border-radius:8px}
.long{background:#143524;color:#5fd39b}.short{background:#3a1717;color:#e98080}
.comp{font-size:18px;font-weight:600;margin-left:8px}
.barrow{display:flex;align-items:center;gap:8px;margin:3px 0}
.barlbl{color:#9aa3b2;font-size:12px;width:96px}.bartrack{flex:1;height:6px;background:#232834;border-radius:4px;overflow:hidden}
.barfill{display:block;height:100%;background:#3f8cff}.barval{font-size:12px;width:28px;text-align:right}
.metrics{font-size:13px;color:#c4ccda;margin:10px 0 4px}.pos{color:#5fd39b}.neg{color:#e98080}
.cat{font-size:13px;margin:4px 0}.cat em{color:#9aa3b2}
.tags{margin:8px 0}.tag{display:inline-block;font-size:12px;background:#232834;color:#c4ccda;border-radius:8px;padding:3px 9px;margin:0 6px 6px 0}
.plan{margin-top:6px}.chip{display:inline-block;font-size:12px;background:#1d212b;border-radius:8px;padding:4px 9px;margin:0 6px 6px 0}
.flags{color:#e7c14b;font-size:12px;margin-top:6px}
.none{color:#e7c14b;font-size:15px;margin:20px 0}
.rej{font-size:13px;color:#9aa3b2;margin:4px 0}
.disc{color:#6b7686;font-size:12px;margin-top:24px;border-top:1px solid #232834;padding-top:12px}
a.refresh{color:#3f8cff;text-decoration:none;font-size:13px}
.showing{font-size:14px;color:#c4ccda;margin:8px 0 0}.showing b{color:#fff}
.sech{font-size:16px;font-weight:500;margin:22px 0 10px;color:#e6e8ee}
.wl{width:100%;border-collapse:collapse;font-size:13px}
.wl th{text-align:left;color:#9aa3b2;font-weight:500;padding:6px 8px;border-bottom:1px solid #232834;white-space:nowrap}
.wl td{padding:6px 8px;border-bottom:1px solid #1b1f27;white-space:nowrap}
.wl td.reason{white-space:normal;color:#c4ccda}
.okp{background:#143524;color:#5fd39b;border-radius:6px;padding:2px 7px;font-size:12px}
.rejp{background:#2a2f3a;color:#9aa3b2;border-radius:6px;padding:2px 7px;font-size:12px}
"""


def _watchlist_table(result) -> str:
    rows = result.watchlist or []
    if not rows:
        return ""
    body = ""
    for i, c in enumerate(rows, 1):
        p = c.participation
        gap_cls = "pos" if p.gap_pct >= 0 else "neg"
        if c.rejected:
            reason = (c.reject_reasons[0].split("—")[0].split("(")[0].strip()
                      if c.reject_reasons else "filtered")
            status = f'<span class="rejp">{escape(reason)}</span>'
        else:
            status = '<span class="okp">in play</span>'
        rvol = escape(p.tier.split("(")[0].strip())
        cat = escape((c.catalyst.headline or "")[:48]) if c.catalyst else ""
        body += (
            f"<tr><td>{i}</td><td class='tk'>{escape(c.symbol)}</td>"
            f"<td>{c.direction}</td><td class='{gap_cls}'>{p.gap_pct:+.1f}%</td>"
            f"<td>{rvol}</td><td>{_money(p.atr)}</td><td>{shares(p.adv)}</td>"
            f"<td>{c.composite}</td><td class='reason'>{cat}</td><td>{status}</td></tr>"
        )
    return (
        f'<h2 class="sech">In play this session — top {len(rows)} by score</h2>'
        f'<table class="wl"><thead><tr><th>#</th><th>Sym</th><th>Dir</th><th>Gap</th>'
        f'<th>RVOL</th><th>ATR</th><th>ADV</th><th>Score</th><th>Reason</th><th>Status</th>'
        f'</tr></thead><tbody>{body}</tbody></table>'
    )


def render_dashboard_html(result, data_status: str) -> str:
    m = result.market
    src = ("SAMPLE DATA (synthetic)" if result.source == "sample"
           else f"Alpaca · price {result.feed} · bars {result.bars_feed}")
    ts = result.generated_at.replace("T", " ")[:16]
    c = result.counts

    if result.source == "sample":
        badge = '<span class="pill synth">DATA: SAMPLE (synthetic)</span>'
    elif data_status == "ok":
        badge = '<span class="pill ok">DATA: validated</span>'
    else:
        badge = f'<span class="pill warn">DATA: {escape(data_status)}</span>'

    mkt = ""
    if m and m.benchmarks:
        parts = []
        for s, b in m.benchmarks.items():
            cls = "pos" if b["change_pct"] >= 0 else "neg"
            parts.append(f'{s} <span class="{cls}">{b["change_pct"]:+.2f}%</span>')
        mkt = "  ·  ".join(parts) + f'  →  regime: {escape(m.regime)}'

    funnel = "".join(
        f'<div class="mc"><div class="l">{lbl}</div><div class="v">{val}</div></div>'
        for lbl, val in [
            ("Universe", c.get("universe", 0)), ("Gapped", c.get("gap_prefilter", 0)),
            ("Scored", c.get("scored", 0)), ("In play", c.get("passed_gates", 0)),
            ("Selected", c.get("top", 0)),
        ]
    )

    if result.top:
        cards = "".join(_card(i, cand) for i, cand in enumerate(result.top, 1))
    else:
        cards = ('<div class="none">No names cleared every gate this session — '
                 'see the full watchlist below.</div>')

    watchlist = _watchlist_table(result)

    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="180"><title>Stock-in-Play · Top 3</title>
<style>{PAGE_CSS}</style></head><body><div class="wrap">
<h1>Stock-in-Play · Top 3 daily scan</h1>
<div class="sub">Source: {escape(src)} · Generated {ts} ET
&nbsp; <a class="refresh" href="/?refresh=1">↻ refresh</a></div>
<div class="showing">Showing: <b>{escape(result.as_of_session)}</b></div>
<div class="badges">{badge}</div>
<div class="mkt">{mkt}</div>
<div class="funnel">{funnel}</div>
<h2 class="sech">Top setups — cleared every gate</h2>
{cards}
{watchlist}
<div class="disc">Educational tool implementing the "Stock in Play" framework.
Not financial advice — confirm every plan, level, and catalyst yourself.</div>
</div></body></html>"""


class _Cache:
    html = None
    ts = 0.0
    counter = 0  # avoids time-based staleness without a clock dependency


def _make_handler(cfg, provider):
    password = os.getenv("SIP_DASH_PASSWORD")

    class Handler(BaseHTTPRequestHandler):
        def _auth_ok(self):
            if not password:
                return True
            hdr = self.headers.get("Authorization", "")
            if hdr.startswith("Basic "):
                try:
                    decoded = base64.b64decode(hdr[6:]).decode()
                    return decoded.split(":", 1)[-1] == password
                except Exception:
                    return False
            return False

        def _send(self, code, body, ctype="text/html; charset=utf-8"):
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):  # noqa: N802
            if self.path.startswith("/healthz"):
                return self._send(200, "ok", "text/plain")
            if not self._auth_ok():
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="sipscan"')
                self.end_headers()
                return
            try:
                if self.path.startswith("/verify"):
                    from .integrity import default_verify_symbols
                    rep = run_verify(provider, cfg, default_verify_symbols(cfg, provider))
                    from .report import render_verify_json
                    return self._send(200, render_verify_json(rep), "application/json")
                refresh = "refresh=1" in self.path
                if refresh or _Cache.html is None:
                    result = scanner.run_scan(provider, cfg)
                    rep = run_verify(provider, cfg, [c.symbol for c in result.top] or ["SPY"])
                    _Cache.html = render_dashboard_html(result, rep.status)
                return self._send(200, _Cache.html)
            except SystemExit as exc:
                return self._send(500, f"<pre>Scan error: {escape(str(exc))}</pre>")

        def log_message(self, *args):  # quiet
            pass

    return Handler


def serve(cfg, provider, host="127.0.0.1", port=8000):
    handler = _make_handler(cfg, provider)
    srv = ThreadingHTTPServer((host, port), handler)
    auth = "ON (SIP_DASH_PASSWORD)" if os.getenv("SIP_DASH_PASSWORD") else "OFF (set SIP_DASH_PASSWORD to enable)"
    print(f"sipscan dashboard → http://{host}:{port}   (auth: {auth})")
    print("Ctrl-C to stop.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()
