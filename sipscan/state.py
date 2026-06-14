"""Persist the day's Top-N watchlist so intraday/midday can reference it."""

from __future__ import annotations

import json
import os
from typing import Optional

from .models import ScanResult


def save_scan(result: ScanResult, cfg) -> str:
    d = cfg.output.state_dir
    os.makedirs(d, exist_ok=True)
    day = result.generated_at[:10]
    payload = {
        "generated_at": result.generated_at,
        "date": day,
        "source": result.source,
        "top": [c.symbol for c in result.top],
        "directions": {c.symbol: c.direction for c in result.top},
    }
    path = os.path.join(d, f"scan_{day}.json")
    with open(path, "w") as f:
        json.dump(payload, f, indent=2)
    with open(os.path.join(d, "latest.json"), "w") as f:
        json.dump(payload, f, indent=2)
    return path


def load_latest(cfg) -> Optional[dict]:
    path = os.path.join(cfg.output.state_dir, "latest.json")
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f)
