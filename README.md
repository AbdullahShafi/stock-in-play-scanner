# Stock-in-Play Scanner

A swing/intraday **hybrid** market scanner that gives you **3 setups a day** — no more.
It implements the *"Stock in Play"* framework: a setup is only as good as the stock it
appears in, so every morning it ranks the universe on three pillars and locks a focused
**Top-3** watchlist:

> **Reason** (fresh catalyst)  ×  **Participation** (gap · relative volume · ATR · liquidity)  ×  **Structure** (clean levels, not no-man's-land)

Then intraday/mid-day commands confirm the names are actually participating before you act.

- **Data:** Alpaca (`data.alpaca.markets`) — reuses your existing `ALPACA_API_KEY` / `ALPACA_API_SECRET`.
- **No Yahoo** anywhere — Alpaca only.
- **Runs offline** out of the box on a deterministic sample provider (no keys, no installs).

> **Data accuracy is the #1 priority.** A scanner is only as good as its data — bad or stale
> inputs produce confident-but-wrong signals. The scan **drops** any name that fails validation
> and **flags** warnings; `sipscan verify` checks data quality before you rely on it; and a deploy
> guard refuses to serve synthetic data. **Validate data → then deploy**, never the reverse.

---

## Quick start

```bash
cd stock-in-play-scanner

# 1) See it work immediately on synthetic data (pure standard library — no pip needed):
python3 -m sipscan scan --provider sample

# 2) Go live on Alpaca:
pip install -r requirements.txt
cp ../Alpaca/.env .env          # reuse your existing Alpaca keys (or fill .env.example)
python3 -m sipscan scan         # provider defaults to alpaca via config.yaml
```

Optional install for a clean `sipscan` command: `pip install -e .` → then `sipscan scan`.

---

## The daily workflow (hybrid)

| When | Command | What it does |
|------|---------|--------------|
| First (any time) | `sipscan verify` | **Data-integrity check** — endpoint reachability + per-symbol data quality (price, ATR, ADV, bar count, freshness). Exit code ≠ 0 on FAIL, so it can gate a deploy. Run this before trusting live data. |
| Pre-open (8:30–9:15 ET) | `sipscan scan` | Runs the **Morning Routine**: gap scanner → catalyst → structure → ranks → saves your **Top 3** (Focus Cap). Writes `reports/scan_<date>.md/json`. |
| After the open (9:40 ET) | `sipscan intraday` | Confirms the saved Top 3: opening-range break + ≥30% ADV in the first 10 min, and whether price is **holding** the range. |
| 11:00 / 12:00 ET | `sipscan midday` | Secondary scan for late igniters — names that have now exceeded **100% of ADV** and moved **more than their daily ATR**. |

`intraday` reads the watchlist saved by the last `scan`. Override anytime: `sipscan intraday --symbols NVDA,SMCI,COIN`.

---

## Web dashboard

A browser UI over the same engine:

```bash
python3 -m sipscan serve                    # http://localhost:8000 on live Alpaca data
python3 -m sipscan serve --provider sample  # offline demo with the sample Top-3
```

Endpoints: `/` (dashboard, cache-busted with `/?refresh=1`), `/verify` (JSON data check),
`/healthz`. Set `SIP_DASH_PASSWORD` to require a login. To put it on a **public URL**, see
[DEPLOY.md](DEPLOY.md) (Docker + `render.yaml` included) — the deploy guard (`SIP_DEPLOY=1`)
refuses to serve synthetic data in production, and the dashboard shows a **DATA: validated /
SAMPLE** badge so you always know what you're looking at.

## How the framework maps to the code

| Framework element | Where it lives | Default |
|---|---|---|
| Gap filter (±3%) | `filters.min_gap_pct` | 3.0% |
| Liquidity (>2M ADV) | `filters.min_adv` | 2,000,000 |
| Volatility (ATR > $1) | `filters.min_atr` | $1.00 |
| Relative volume tiers (10/20/50/100%) | `rvol.*`, `scoring.score_participation` | — |
| Opening-range 30% ADV / 10 min | `rvol.opening_range_priority`, `run_intraday` | 0.30 |
| Mid-day >100% ADV & > daily ATR | `run_midday` | — |
| Catalyst engine (primary/secondary) | `catalysts.py` (Alpaca news) | keyword tiers |
| HTF structure, 52w, bases, room | `structure.py` | — |
| Market/sector alignment (SPY/QQQ/IWM) + relative strength | `scanner._market_context`, `indicators.relative_strength` | SPY |
| **No dead stocks** (no catalyst + no volume) | `scoring.apply_gates` | on |
| **Low-RV filter** | `scoring.apply_gates` | <10% ADV |
| **No-man's-land filter** | `structure.analyze` → gate | on |
| **Focus cap** (3 names) | `max_watchlist` | 3 |
| **No comfort trading** | `avoidance.comfort_*` | TSLA/AAPL/… unless composite ≥70 |
| If-Then plan (entry/stop/targets) | `scoring.build_plan` | 1×ATR stop, 1.5R / 3R |

Composite score = `0.35·Reason + 0.35·Participation + 0.30·Structure` (weights in `config.yaml`).
The hard avoidance gates run *on top* — a name is dropped before ranking if any gate trips.

---

## Example (sample provider)

```
  STOCK-IN-PLAY  ·  Top-3 Daily Scan
  Source: SAMPLE DATA (synthetic)  ·  Generated 2026-06-13 11:00 ET  ·  Session: regular
  Funnel: 11 universe → 9 gapped → 9 scored → 4 in play → 3 selected
  Market: SPY +0.60% (up)  QQQ +0.80% (up)  IWM +0.40% (up)   →  regime: risk-on

  #1  SHIP — Seaways Holdings   LONG    composite 91.4
      Scores    : Reason 90  ·  Participation 85  ·  Structure 100
      Metrics   : gap +11.0%  ·  RVOL >=100% ADV (trend day)  ·  ATR $2.15  ·  ADV 4.5M
      Reason    : Seaways to be acquired in $2.5B takeover deal
      Structure : base-breakout, at-52w-high, room-to-move
      ── plan ──
      Direction : LONG   IF break & hold above the opening-range high
      Entry ≈ $46.80   Stop: $44.65   Targets: T1 $50.02 · T2 $53.25  (~1.5R)
      ── checklist ──  [x] Gap  [x] ADV  [x] ATR  [x] Reason  [x] Participation  [x] clean structure
  ...
  Filtered out (5)  — capital-protection gates
    SLOW  → ADV 600K < 2.0M        TSLA → comfort name not strongly in play (68 < 70)
    WEAK  → low relative volume     BANK → no man's land        DEAD → no catalyst + no unusual volume
```

---

## Data integrity — accuracy first

Accuracy is treated as a hard requirement, not a nicety (`sipscan/integrity.py`):

- **The scan never computes on bad data.** Each candidate's snapshot + bars are validated;
  anything with a FAIL-level issue (no snapshot, bad/zero price, <20 bars, zero ADV/ATR) is
  **dropped** before scoring and counted in the funnel (`N dropped for data quality`). WARN-level
  issues (short history, stale snapshot, zero-volume bars, extreme unadjusted gap, premarket-on-iex)
  are attached to the name as flags.
- **`sipscan verify`** probes the data source and prints a per-symbol PASS/WARN/FAIL report:

  ```
  sipscan verify                 # default: benchmarks + a few liquid names
  sipscan verify --symbols NVDA,SMCI,COIN
  sipscan verify --format json   # for CI / scripting
  ```
  It returns a **non-zero exit code on FAIL**, so you can gate deployment on it.
- **Deploy guard.** Set `SIP_DEPLOY=1` in any hosted/production environment. The tool then
  **refuses to run on the `sample` (synthetic) provider** — a deployed instance must use a real,
  validated source.
- **Synthetic is never a pass.** `verify` on the sample provider always reports overall `WARN`
  with a banner, so synthetic data can't be mistaken for a real validation.

**Known accuracy caveat:** the free `iex` feed has limited premarket coverage. For accurate
premarket gap/RVOL, use `--feed sip` (paid). `verify` flags premarket-on-iex as a warning.

## Configuration

Edit `config.yaml` (auto-loaded from the working directory), or pass `--config path`.
Every threshold in the framework is exposed there. Common knobs:

```yaml
max_watchlist: 3            # Focus Cap
feed: iex                   # iex (free) | sip (paid, full premarket tape)
filters: { min_gap_pct: 3.0, min_adv: 2000000, min_atr: 1.00 }
weights: { reason: 0.35, participation: 0.35, structure: 0.30 }
universe: { watchlist_csv: "data/watchlist.example.csv" }   # always-include names
```

CLI flags override config: `--provider`, `--feed`, `--top N`, `--format text|json|md`, `--no-save`.

---

## Data-source notes (Alpaca)

- **Auth:** `ALPACA_API_KEY` / `ALPACA_API_SECRET` (same as the workspace's `Alpaca/` and `market-agent/`).
- **Feed:** `iex` (free) has limited premarket/extended-hours coverage; `sip` (paid) has the full tape.
  For real **premarket** gap/RVOL accuracy, use `--feed sip`. On `iex`, the morning scan leans on
  gap + catalyst + structure and fills participation once the regular session is underway.
- **Universe** is seeded from Alpaca's movers + most-actives screeners (plus any `watchlist_csv`),
  so it scans what's actually in play without pulling thousands of symbols.
- Every report is **attributed** with source, feed, date, and time (ET).

---

## Scheduling

Run the morning scan automatically (example cron, weekdays 8:35 ET):

```cron
35 8 * * 1-5  cd /path/to/stock-in-play-scanner && /usr/bin/python3 -m sipscan scan >> reports/cron.log 2>&1
```

---

## Extending / swapping the data source

Implement `sipscan/providers/base.py:MarketDataProvider` (six methods) and register it in
`sipscan/providers/__init__.py`. The engine (`indicators`, `structure`, `catalysts`, `scoring`,
`scanner`) is provider-agnostic and pure standard library. See `providers/sample.py` for a
complete reference implementation.

```
sipscan/
  config.py        # defaults + config.yaml merge
  models.py        # dataclasses (Bar, Snapshot, Candidate, Plan, ...)
  indicators.py    # ATR, ADV, RVOL, 52w, swing levels, relative strength
  catalysts.py     # news → Reason pillar
  structure.py     # bases, 52w, room-to-move, no-man's-land → Structure pillar
  scoring.py       # participation score, composite, avoidance gates, plan, Top-N
  scanner.py       # run_scan / run_intraday / run_midday
  report.py        # text / markdown / json renderers (with attribution header)
  providers/       # base, alpaca, sample
```

Run the tests: `python3 -m unittest discover -s tests`

---

## Disclaimer

Educational tool that surfaces candidates per your own "Stock in Play" rules. **Not financial
advice.** Suggested entries/stops/targets are skeletons to confirm yourself. Comply with your
broker's and local (e.g., TDRA) regulations. Markets carry risk; you are responsible for your trades.
