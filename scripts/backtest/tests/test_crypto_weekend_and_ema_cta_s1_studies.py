"""Unit tests for Weekend Gate S1 and Standalone EMA6/60 CTA S1 studies."""
from __future__ import annotations

import json
import unittest

import numpy as np
import pandas as pd

from scripts.backtest import (
    crypto_ema6_60_cta_s1_study as cta,
    crypto_weekend_gate_s1_study as wg,
)


class CryptoWeekendAndEmaCtaStudyTests(unittest.TestCase):
    def test_prereg_hashes_match_frozen_files(self) -> None:
        self.assertEqual(wg.guard_prereg(), wg.PREREG_SHA256)
        self.assertEqual(cta.guard_prereg(), cta.PREREG_SHA256)

    def test_apply_calendar_gate_aligns_next_open_weekend_and_restores_monday(self) -> None:
        # 2025-05-05 (Mon) through 2025-05-12 (Mon)
        dates = list(pd.date_range("2025-05-05", "2025-05-12", freq="1D"))
        rebal = dates[::3]  # Mon 05, Thu 08, Sun 11
        cols = ["BTCUSDT", "ETHUSDT"]
        base_rows = {
            pd.Timestamp(rebal[0], tz="UTC"): {"BTCUSDT": 0.5, "ETHUSDT": -0.5},
            pd.Timestamp(rebal[1], tz="UTC"): {"BTCUSDT": 0.4, "ETHUSDT": -0.4},
            pd.Timestamp(rebal[2], tz="UTC"): {"BTCUSDT": 0.3, "ETHUSDT": -0.3},
        }
        t_base = pd.DataFrame.from_dict(base_rows, orient="index")
        is_weekend = lambda hd: int(hd.weekday()) in (5, 6)

        gated_flat = wg.apply_calendar_gate(dates, t_base, is_held_day_blocked=is_weekend, weekend_scale=0.0)
        # Fri 2025-05-09 close -> Sat 00:00 open flattens cleanly to 0.0
        fri = pd.Timestamp("2025-05-09", tz="UTC")
        self.assertIn(fri, gated_flat.index)
        self.assertAlmostEqual(float(gated_flat.loc[fri].abs().sum()), 0.0)
        # Sat 2025-05-10 is not blocked redundantly (no duplicate zero row needed)
        sat = pd.Timestamp("2025-05-10", tz="UTC")
        self.assertNotIn(sat, gated_flat.index)
        # Sun 2025-05-11 close (scheduled rebal on Sun) -> Mon 00:00 open restores latest 1.0x Sun signal
        sun = pd.Timestamp("2025-05-11", tz="UTC")
        self.assertIn(sun, gated_flat.index)
        self.assertAlmostEqual(float(gated_flat.loc[sun, "BTCUSDT"]), 0.3, places=6)
        self.assertAlmostEqual(float(gated_flat.loc[sun, "ETHUSDT"]), -0.3, places=6)

        # Half-scale mode scales Thu weights on Fri close and restores on Sun close
        gated_half = wg.apply_calendar_gate(dates, t_base, is_held_day_blocked=is_weekend, weekend_scale=0.50)
        self.assertAlmostEqual(float(gated_half.loc[fri, "BTCUSDT"]), 0.2, places=6)
        self.assertAlmostEqual(float(gated_half.loc[fri, "ETHUSDT"]), -0.2, places=6)
        self.assertAlmostEqual(float(gated_half.loc[sun, "BTCUSDT"]), 0.3, places=6)

    def test_apply_calendar_gate_ignores_sat_rebal_under_flat_and_scales_under_half(self) -> None:
        # 2025-05-07 (Wed) and 2025-05-10 (Sat) rebalances
        dates = list(pd.date_range("2025-05-05", "2025-05-12", freq="1D"))
        base_rows = {
            pd.Timestamp("2025-05-07", tz="UTC"): {"BTCUSDT": 0.5, "ETHUSDT": -0.5},
            pd.Timestamp("2025-05-10", tz="UTC"): {"BTCUSDT": 0.2, "ETHUSDT": -0.2},
        }
        t_base = pd.DataFrame.from_dict(base_rows, orient="index")
        is_weekend = lambda hd: int(hd.weekday()) in (5, 6)

        flat = wg.apply_calendar_gate(dates, t_base, is_held_day_blocked=is_weekend, weekend_scale=0.0)
        self.assertNotIn(pd.Timestamp("2025-05-10", tz="UTC"), flat.index)
        # Sun close restores Sat's causal signal (0.2 / -0.2) for Monday open
        sun = pd.Timestamp("2025-05-11", tz="UTC")
        self.assertAlmostEqual(float(flat.loc[sun, "BTCUSDT"]), 0.2, places=6)

        half = wg.apply_calendar_gate(dates, t_base, is_held_day_blocked=is_weekend, weekend_scale=0.50)
        sat = pd.Timestamp("2025-05-10", tz="UTC")
        self.assertIn(sat, half.index)
        self.assertAlmostEqual(float(half.loc[sat, "BTCUSDT"]), 0.1, places=6)
        self.assertAlmostEqual(float(half.loc[sun, "BTCUSDT"]), 0.2, places=6)

    def test_placebo_blockers_cover_all_6_non_weekend_shifts_and_2_days_per_week(self) -> None:
        dates = list(pd.date_range("2025-05-30", "2025-08-31", freq="1D"))
        blockers = wg._make_placebo_blockers(dates, 20, wg.SEED)
        self.assertEqual(len(blockers), 20)
        shift_names = [b[0] for b in blockers[:6]]
        self.assertEqual(shift_names, ["shift_6_0", "shift_0_1", "shift_1_2", "shift_2_3", "shift_3_4", "shift_4_5"])
        for _name, fn in blockers:
            # Verify blocked held days is ~2/7 of window (between 24% and 33%)
            frac = sum(1 for d in dates if fn(d + pd.Timedelta(days=1))) / len(dates)
            self.assertGreater(frac, 0.24)
            self.assertLess(frac, 0.33)

    def test_cta_vol20_scales_down_high_vol_and_respects_floor(self) -> None:
        dates = list(pd.date_range("2024-01-01", periods=140, freq="1D"))
        rng = np.random.default_rng(42)
        data = {}
        for idx, sym in enumerate(cta.MAJORS):
            sign = 1.0 if idx < 5 else -1.0
            # High volatility oscillating uptrend/downtrend (~75% ann vol)
            shocks = rng.normal(0.004 * sign, 0.04, size=len(dates))
            data[sym] = 100.0 * np.exp(np.cumsum(shocks))
        close_1d = pd.DataFrame(data, index=dates)

        t_raw = cta.build_ema_cta_targets(close_1d, dates[-45:], vol_target_ann=None)
        t_v20 = cta.build_ema_cta_targets(close_1d, dates[-45:], vol_target_ann=0.20)
        self.assertEqual(list(t_raw.index), list(t_v20.index))
        gross_raw = float(t_raw.iloc[-1].abs().sum())
        gross_v20 = float(t_v20.iloc[-1].abs().sum())
        self.assertAlmostEqual(gross_raw, 1.0, delta=1e-4)
        self.assertGreaterEqual(gross_v20, 0.25 - 1e-4)
        self.assertLess(gross_v20, gross_raw)

    def test_ledger_recorded_k37_to_k40_sequentially_with_no_duplicates(self) -> None:
        self.assertTrue(wg.LEDGER.exists())
        events = [json.loads(line) for line in wg.LEDGER.read_text(encoding="utf-8").splitlines() if line.strip()]
        keys = [e["dedupe_key"] for e in events if "dedupe_key" in e]
        self.assertEqual(len(keys), len(set(keys)))

        fq_crypto_ks = [e["K"] for e in events if e.get("track") == "fq_crypto" and e.get("counts_toward_k") is True]
        self.assertEqual(fq_crypto_ks, list(range(1, len(fq_crypto_ks) + 1)))

        by_idea = {e.get("idea_id"): e for e in events}
        self.assertEqual(by_idea["fq-crypto-weekend-flat-v1"]["K"], 37)
        self.assertEqual(by_idea["fq-crypto-weekend-flat-v1"]["verdict"], "fail")
        self.assertEqual(by_idea["fq-crypto-weekend-half-v1"]["K"], 38)
        self.assertEqual(by_idea["fq-crypto-weekend-half-v1"]["verdict"], "fail")
        self.assertEqual(by_idea["fq-crypto-ema6-60-cta-v1"]["K"], 39)
        self.assertEqual(by_idea["fq-crypto-ema6-60-cta-v1"]["verdict"], "partial")
        self.assertEqual(by_idea["fq-crypto-ema6-60-vol20-v1"]["K"], 40)
        self.assertEqual(by_idea["fq-crypto-ema6-60-vol20-v1"]["verdict"], "partial")


if __name__ == "__main__":
    unittest.main()
