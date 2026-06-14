import unittest

from sipscan.indicators import (
    adv,
    atr,
    nearest_levels,
    return_pct,
    swing_levels,
    true_ranges,
)
from sipscan.models import Bar


def _flat_bars(n, close=100.0, half_range=1.0, vol=1000.0):
    """n bars, flat closes, constant high-low = 2*half_range."""
    return [Bar(t=str(i), o=close, h=close + half_range, l=close - half_range,
                c=close, v=vol) for i in range(n)]


class TestIndicators(unittest.TestCase):
    def test_true_ranges_constant(self):
        bars = _flat_bars(5, half_range=1.0)  # H-L = 2, no gaps
        self.assertEqual(true_ranges(bars), [2.0, 2.0, 2.0, 2.0])

    def test_atr_constant(self):
        bars = _flat_bars(40, half_range=1.5)  # every TR = 3.0
        self.assertAlmostEqual(atr(bars, 14), 3.0, places=6)

    def test_adv(self):
        bars = _flat_bars(30, vol=2_000_000)
        self.assertAlmostEqual(adv(bars, 20), 2_000_000, places=2)

    def test_return_pct(self):
        bars = [Bar(t=str(i), o=100, h=101, l=99, c=100 + i, v=1) for i in range(11)]
        ref = bars[-10].c  # close 10 bars back
        self.assertAlmostEqual(return_pct(bars, 120.0, 10), (120.0 - ref) / ref * 100, places=6)
        self.assertIsNone(return_pct(bars, 120.0, 11))  # not enough history

    def test_swing_and_nearest_levels(self):
        # craft a clear peak at index 5 and trough at index 10
        closes = [10, 11, 12, 13, 14, 20, 14, 13, 12, 11, 5, 11, 12, 13, 14, 15]
        bars = [Bar(t=str(i), o=c, h=c + 0.5, l=c - 0.5, c=c, v=1) for i, c in enumerate(closes)]
        highs, lows = swing_levels(bars, window=2)
        self.assertTrue(any(h >= 20 for h in highs))
        self.assertTrue(any(l <= 5 for l in lows))
        support, resistance = nearest_levels(13.0, highs, lows)
        self.assertIsNotNone(resistance)
        self.assertGreater(resistance, 13.0)


if __name__ == "__main__":
    unittest.main()
