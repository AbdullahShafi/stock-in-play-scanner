"""Build the candidate universe from movers, most-actives, and watchlists."""

from __future__ import annotations

import csv
import os
from typing import List


def _valid(sym: str) -> bool:
    sym = sym.strip().upper()
    return bool(sym) and sym.isalnum() and 1 <= len(sym) <= 5


def _read_csv(path: str) -> List[str]:
    if not os.path.exists(path):
        return []
    out: List[str] = []
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        field = None
        for name in (reader.fieldnames or []):
            if name and name.strip().lower() in ("symbol", "ticker", "sym"):
                field = name
                break
        if field is None:
            return []
        for row in reader:
            val = (row.get(field) or "").strip()
            if val:
                out.append(val)
    return out


def build_universe(provider, cfg) -> List[str]:
    u = cfg.universe
    syms = set()
    if u.use_movers:
        syms.update(provider.get_movers(u.movers_top))
    if u.use_most_actives:
        syms.update(provider.get_most_actives(u.actives_top))
    syms.update(u.extra_symbols or [])
    if u.watchlist_csv:
        syms.update(_read_csv(u.watchlist_csv))
    syms.difference_update(set(u.exclude_symbols or []))

    return sorted({s.strip().upper() for s in syms if _valid(s)})
