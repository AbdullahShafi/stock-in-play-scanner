"""Pluggable market-data providers.

`get_provider(name, cfg)` lazily imports the requested provider so that, for
example, running on sample data never needs `requests` installed.
"""

from __future__ import annotations


def get_provider(name: str, cfg):
    name = (name or "").lower()
    if name == "sample":
        from .sample import SampleProvider

        return SampleProvider(cfg)
    if name == "alpaca":
        from .alpaca import AlpacaProvider

        return AlpacaProvider(cfg)
    raise SystemExit(f"Unknown provider '{name}'. Use 'alpaca' or 'sample'.")
