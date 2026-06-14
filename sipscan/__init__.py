"""Stock-in-Play Scanner.

A hybrid swing/intraday market scanner that implements the "Stock in Play"
framework: a setup is only as good as the stock it appears in. Each morning it
ranks the universe on three pillars — Reason (catalyst), Participation
(gap / relative volume / ATR / liquidity), and Structure (clean levels) — and
locks a focused Top-3 watchlist. Intraday and mid-day commands then confirm
that the names are actually participating.

Core engine is pure standard library. Live data comes from Alpaca
(`sipscan.providers.alpaca`); an offline `SampleProvider` lets the whole tool
run with zero setup for demos and tests.
"""

__version__ = "0.1.0"
