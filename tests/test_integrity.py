import os
import unittest

from sipscan.config import load_config
from sipscan.integrity import (
    FAIL,
    OK,
    assert_safe_for_deploy,
    check_bars,
    check_snapshot,
    run_verify,
    worst,
)
from sipscan.models import Bar, Snapshot
from sipscan.providers.sample import SampleProvider

CFG = load_config("/nonexistent-config")


def _bars(n, vol=1_000_000):
    return [Bar(t=f"2026-01-{i+1:02d}", o=100, h=101, l=99, c=100, v=vol) for i in range(n)]


class TestIntegrity(unittest.TestCase):
    def test_insufficient_history_fails(self):
        self.assertEqual(worst(check_bars("X", _bars(10), CFG)), FAIL)

    def test_zero_volume_fails(self):
        self.assertEqual(worst(check_bars("X", _bars(60, vol=0), CFG)), FAIL)

    def test_good_bars_ok(self):
        # strictly increasing timestamps, volume present, enough history
        bars = [Bar(t=f"2026-{(i//28)+1:02d}-{(i%28)+1:02d}", o=100, h=101, l=99, c=100, v=1e6)
                for i in range(210)]
        self.assertEqual(worst(check_bars("X", bars, CFG)), OK)

    def test_bad_price_fails(self):
        snap = Snapshot(symbol="X", price=0.0, prev_close=10.0, session="closed")
        self.assertEqual(worst(check_snapshot(snap, CFG, check_staleness=False)), FAIL)

    def test_good_snapshot_ok(self):
        snap = Snapshot(symbol="X", price=10.5, prev_close=10.0, session="closed")
        self.assertEqual(worst(check_snapshot(snap, CFG, check_staleness=False)), OK)

    def test_verify_sample_is_warn_not_fail(self):
        rep = run_verify(SampleProvider(CFG), CFG, ["SPY", "QQQ", "NVAX"])
        self.assertTrue(rep.synthetic)
        self.assertEqual(rep.status, "warn")  # synthetic can never be a real PASS
        self.assertFalse(any(v.status == FAIL for v in rep.symbols))

    def test_deploy_guard_blocks_synthetic(self):
        os.environ["SIP_DEPLOY"] = "1"
        try:
            with self.assertRaises(SystemExit):
                assert_safe_for_deploy(SampleProvider(CFG))
        finally:
            del os.environ["SIP_DEPLOY"]


if __name__ == "__main__":
    unittest.main()
