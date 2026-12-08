"""Unit tests for fq_crypto S1 (K=23,24,25) helpers & preregistration freeze."""
from __future__ import annotations

from types import SimpleNamespace
import unittest

import numpy as np
import pandas as pd

from scripts.backtest import fq_crypto_arith_decoupled_s1_study as s1


class TestFQCryptoArithDecoupledS1Study(unittest.TestCase):
    def test_prereg_and_frozen_inputs_verify(self):
        raw = s1.verify_inputs()
        self.assertGreater(len(raw), 100)

    def test_apply_h1_bearcap_and_conc(self):
        # 10 longs (0.37) / 14 shorts (-0.63) -> caps shorts <= 0.50, restores longs 0.50, keeps Top 8 each
        w = {f"L{i:02d}": 0.037 for i in range(10)}
        pct = {f"L{i:02d}": 0.8 + i * 0.01 for i in range(10)}
        for i in range(14):
            w[f"S{i:02d}"] = -0.045
            pct[f"S{i:02d}"] = 0.01 * i
        out = s1.apply_h1_bearcap_and_conc(w, pct, max_per_side=8, max_short_gross=0.50)
        longs = {k: v for k, v in out.items() if v > 0}
        shorts = {k: v for k, v in out.items() if v < 0}
        self.assertEqual(len(longs), 8)
        self.assertEqual(len(shorts), 8)
        self.assertAlmostEqual(sum(longs.values()), 0.50, places=4)
        self.assertAlmostEqual(sum(-v for v in shorts.values()), 0.50, places=4)
        self.assertIn("L09", longs)
        self.assertNotIn("L00", longs)
        self.assertIn("S00", shorts)
        self.assertNotIn("S13", shorts)

    def test_build_h2_decoupled_long_weights_preserves_shorts_and_gross(self):
        dates = pd.date_range("2025-01-01", periods=130, freq="D")
        syms = [f"C{i:02d}" for i in range(20)]
        rng = np.random.default_rng(1)
        close = pd.DataFrame(100.0 * np.exp(rng.normal(0.001, 0.02, (130, 20))).cumsum(axis=0), index=dates, columns=syms)
        # Higher dollar volume on C10..C19 so they pass >= median ADV20
        vol = pd.DataFrame(10.0, index=dates, columns=syms)
        vol.loc[:, syms[10:]] = 1000.0
        mask = pd.DataFrame(True, index=dates, columns=syms)
        panels_obj = SimpleNamespace(fields={"close": close, "volume": vol}, mask=mask)
        adv20, r21, vol30, history = s1.precompute_adv20_and_r21(panels_obj)

        base = {"C00": -0.25, "C01": -0.25, "C02": 0.20, "C03": 0.30}
        out = s1.build_h2_decoupled_long_weights(
            base, panels_obj, dates[-1], adv20, r21, vol30, history, max_longs=4
        )
        self.assertEqual(out["C00"], -0.25)
        self.assertEqual(out["C01"], -0.25)
        longs = {k: v for k, v in out.items() if v > 0}
        self.assertEqual(len(longs), 4)
        self.assertAlmostEqual(sum(longs.values()), 0.50, places=4)
        self.assertTrue(all(k in syms[10:] for k in longs))

    def test_summarize_nt_handles_carry_dict(self):
        idx_v = pd.date_range("2025-06-07", periods=10, freq="D", tz="UTC")
        idx_h = pd.date_range("2025-06-20", periods=10, freq="D", tz="UTC")
        eq_v = pd.Series(10000.0 * np.linspace(1.0, 1.05, 10), index=idx_v)
        eq_h = pd.Series(10000.0 * np.linspace(1.0, 1.03, 10), index=idx_h)
        bt_v = {"commission": 12.34, "carry": {"total_carry_paid": 5.67}, "fill_count": 20, "risk_stats": {"stop_loss_count": 1}}
        bt_h = {"commission": 8.90, "carry": {"total_carry_paid": 2.10}, "fill_count": 10, "risk_stats": {"stop_loss_count": 2}}
        out = s1._summarize_nt(eq_v, eq_h, bt_v, bt_h)
        self.assertAlmostEqual(out["fees"], 21.24, places=2)
        self.assertAlmostEqual(out["funding"], 7.77, places=2)
        self.assertEqual(out["fills"], 30)
        self.assertEqual(out["stops"], 3)


if __name__ == "__main__":
    unittest.main()
