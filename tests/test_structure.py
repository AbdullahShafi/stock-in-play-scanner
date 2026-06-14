import unittest

from sipscan.config import load_config
from sipscan.models import Bar
from sipscan.structure import analyze

CFG = load_config("/nonexistent-config")  # force pure defaults


def _bars(closes, atr=1.0):
    return [Bar(t=str(i), o=(closes[i - 1] if i else c), h=max(closes[i - 1] if i else c, c) + atr * 0.5,
                l=min(closes[i - 1] if i else c, c) - atr * 0.5, c=c, v=1_000_000)
            for i, c in enumerate(closes)]


class TestStructure(unittest.TestCase):
    def test_base_breakout_into_blue_sky(self):
        # long uptrend into a tight base at 100, then price breaks out to 108
        closes = [70 + (30 * i / 200) for i in range(200)] + [100.0] * 15
        bars = _bars(closes, atr=1.0)
        info = analyze(bars, price=108.0, atr_val=1.0, direction="long", cfg=CFG)
        self.assertTrue(info.base_breakout)
        self.assertTrue(info.near_52w_high)
        self.assertFalse(info.no_mans_land)
        self.assertGreater(info.score, 70)

    def test_no_mans_land_midrange(self):
        # reuse the exact generator the sample's BANK uses: choppy wide range,
        # today's gap lands in the messy middle with a level <1 ATR overhead.
        from sipscan.indicators import atr as atr_fn
        from sipscan.providers.sample import _bars_from_closes, _nomans

        closes = _nomans(40.0, 2.0, CFG.structure.lookback_days)
        bars = _bars_from_closes(closes, 2.0, 5_000_000)
        atr_val = atr_fn(bars, 14)  # use the real computed ATR, like the scanner
        info = analyze(bars, price=41.4, atr_val=atr_val, direction="long", cfg=CFG)
        self.assertTrue(info.no_mans_land)
        self.assertLess(info.score, 50)


if __name__ == "__main__":
    unittest.main()
