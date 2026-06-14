"""End-to-end test on the deterministic sample provider."""

import unittest

from sipscan.config import load_config
from sipscan.providers.sample import SampleProvider
from sipscan.scanner import run_intraday, run_midday, run_scan

CFG = load_config("/nonexistent-config")  # force pure defaults


class TestEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.provider = SampleProvider(CFG)
        cls.result = run_scan(cls.provider, CFG)

    def test_top3_selection_and_focus_cap(self):
        symbols = [c.symbol for c in self.result.top]
        self.assertEqual(symbols, ["SHIP", "NVAX", "DROP"])
        self.assertLessEqual(len(self.result.top), CFG.max_watchlist)

    def test_direction_inference(self):
        by_sym = {c.symbol: c for c in self.result.top}
        self.assertEqual(by_sym["SHIP"].direction, "long")
        self.assertEqual(by_sym["DROP"].direction, "short")

    def test_each_avoidance_gate_fires(self):
        reasons = {c.symbol: " ".join(c.reject_reasons) for c in self.result.candidates if c.rejected}
        self.assertIn("dead stock", reasons.get("DEAD", ""))
        self.assertIn("low relative volume", reasons.get("WEAK", ""))
        self.assertIn("no man's land", reasons.get("BANK", ""))
        self.assertIn("ADV", reasons.get("SLOW", ""))          # liquidity gate
        self.assertIn("comfort name", reasons.get("TSLA", ""))  # comfort gate

    def test_plans_present_for_top(self):
        for c in self.result.top:
            self.assertIsNotNone(c.plan)
            self.assertIsNotNone(c.plan.entry_ref)
            self.assertIsNotNone(c.plan.stop)

    def test_intraday_confirms_watchlist(self):
        checks = run_intraday(self.provider, CFG, ["SHIP", "NVAX", "DROP"])
        self.assertTrue(all(c.confirmed for c in checks))

    def test_midday_surfaces_igniters(self):
        hits = {h.symbol for h in run_midday(self.provider, CFG)}
        self.assertIn("SHIP", hits)
        self.assertIn("DROP", hits)


if __name__ == "__main__":
    unittest.main()
