"""Unit tests for scripts.backtest.fq_us_1388_s1_study."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.backtest import fq_us_1388_s1_study as s1388
from scripts.backtest import fq_us_1388_train_screen as ts


def _make_synth_universe(n_days: int = 340, n_stocks: int = 25) -> tuple[dict[str, pd.DataFrame], list[str], pd.DatetimeIndex]:
    dates = pd.bdate_range("2021-01-04", periods=n_days)
    rng = np.random.default_rng(123)
    frames: dict[str, pd.DataFrame] = {}
    universe: list[str] = []
    for idx in range(n_stocks):
        sym = f"SYM{idx:02d}"
        universe.append(sym)
        rets = rng.normal(0.0004, 0.016, size=n_days)
        close = 40.0 * np.cumprod(1.0 + rets)
        open_px = close * (1.0 + rng.normal(0.0, 0.002, size=n_days))
        high = np.maximum(open_px, close) * 1.01
        low = np.minimum(open_px, close) * 0.99
        vol = rng.uniform(600_000, 2_000_000, size=n_days)
        frames[sym] = pd.DataFrame(
            {"open": open_px, "high": high, "low": low, "close": close, "volume": vol, "vwap": (high + low + close) / 3.0},
            index=dates,
        )
    return frames, universe, dates


class TestFqUs1388S1Study(unittest.TestCase):
    def test_verify_prereg_matches_committed_file_and_rejects_drift(self) -> None:
        raw = s1388.verify_prereg()
        self.assertGreater(len(raw), 500)
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "prereg.md"
            bad.write_bytes(raw + b"\n# tampered\n")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                s1388.verify_prereg(bad, s1388.PREREG_SHA256)
        hashes = s1388.vs.guard_hashes(("D1", "D2", "D3"), allow_input_drift=False)[0]
        self.assertEqual(set(hashes), {"D1", "D2", "D3"})

    def test_build_arm_targets_and_matched_placebos_constraints(self) -> None:
        frames, universe, calendar = _make_synth_universe(n_days=340, n_stocks=25)
        built = s1388._build_arm_targets_for_dataset(frames, universe, calendar)
        for arm in s1388.ALL_ARMS:
            tgt = built["targets"][arm]
            self.assertFalse(tgt.empty, msg=f"Missing target rows for {arm}")
            self.assertTrue((tgt.abs() > 0).any().any(), msg=f"Zero weights for {arm}")

        rng = np.random.default_rng(999)
        for p_kind in ("K16_dirichlet", "K17_perm_bbm", "K18_perm_scale"):
            p_df = s1388.make_placebo_targets(p_kind, built["rebal_snap"], built["targets"]["B_S20"], rng)
            self.assertEqual(len(p_df), len(built["targets"]["B_S20"]))
            self.assertTrue((p_df.abs() > 0).any().any())
            # Max single position magnitude strictly bounded <= 0.105 (rounding)
            self.assertLessEqual(float(p_df.abs().max().max()), 0.100001)

    def test_grade_candidate_threshold_half_placebo_and_veto_gates(self) -> None:
        strong_d3 = {"mean_delta_raw": 0.005, "z_stat": 3.20, "half1_delta_bps": 40.0, "half2_delta_bps": 60.0}
        ok_d2 = {"mean_delta_bps": 25.0, "mean_delta_raw": 0.0025}
        low_draws = [0.0005] * 40
        g_strong = s1388.grade_candidate(
            k_num=16,
            d3_paired=strong_d3,
            d3_draws=low_draws,
            min_placebo_n=40,
            d2_paired=ok_d2,
            d2_mdd_cand=-0.18,
            d2_mdd_base=-0.25,
            d2_draws=[0.0005] * 100,
        )
        self.assertEqual(g_strong["verdict"], "strong")

        # Vetoed on D2 delta < -20 bps
        veto_d2 = {"mean_delta_bps": -25.0, "mean_delta_raw": -0.0025}
        g_veto = s1388.grade_candidate(
            k_num=16,
            d3_paired=strong_d3,
            d3_draws=low_draws,
            min_placebo_n=40,
            d2_paired=veto_d2,
            d2_mdd_cand=-0.18,
            d2_mdd_base=-0.25,
            d2_draws=[0.0] * 100,
        )
        self.assertEqual(g_veto["verdict"], "fail")
        self.assertEqual(g_veto["verdict_reason"], "d2_deployability_veto")

        # Fail if one D3 half is <= 0 despite high z
        bad_half = {"mean_delta_raw": 0.005, "z_stat": 3.50, "half1_delta_bps": -1.0, "half2_delta_bps": 80.0}
        g_half = s1388.grade_candidate(
            k_num=17,
            d3_paired=bad_half,
            d3_draws=low_draws,
            min_placebo_n=40,
            d2_paired=ok_d2,
            d2_mdd_cand=-0.18,
            d2_mdd_base=-0.25,
            d2_draws=[0.0] * 100,
        )
        self.assertEqual(g_half["verdict"], "fail")


if __name__ == "__main__":
    unittest.main()
