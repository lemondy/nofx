"""Unit tests for scripts.backtest.fq_us_1388_train_screen."""

from __future__ import annotations

import gzip
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.backtest import fq_us_1388_train_screen as ts


def _make_synth_frames(n_days: int = 620, n_stocks: int = 20) -> tuple[dict[str, pd.DataFrame], pd.DatetimeIndex]:
    dates = pd.bdate_range("2000-01-03", periods=n_days)
    rng = np.random.default_rng(42)
    frames: dict[str, pd.DataFrame] = {}
    for s_idx in range(n_stocks + 1):
        sym = "SPY" if s_idx == 0 else f"STK{s_idx:02d}"
        rets = rng.normal(0.0003, 0.015, size=n_days)
        close = 50.0 * np.cumprod(1.0 + rets)
        open_px = close * (1.0 + rng.normal(0.0, 0.002, size=n_days))
        high = np.maximum(open_px, close) * 1.008
        low = np.minimum(open_px, close) * 0.992
        vol = rng.uniform(500_000, 1_500_000, size=n_days)
        df = pd.DataFrame(
            {
                "open": open_px,
                "high": high,
                "low": low,
                "close": close,
                "volume": vol,
                "vwap": (high + low + close) / 3.0,
            },
            index=dates,
        )
        frames[sym] = df
    return frames, dates


class TestTrainScreen1388(unittest.TestCase):
    def test_zero_leakage_guard_rejects_post_2012_bars(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "leak.json.gz"
            payload = {
                "SPY": [
                    ["2012-10-31", 100.0, 101.0, 99.0, 100.5, 1_000_000.0, 100.2],
                    ["2012-11-01", 100.5, 101.5, 100.0, 101.0, 1_000_000.0, 100.8],
                ]
            }
            with gzip.open(p, "wt", encoding="utf-8") as fh:
                json.dump(payload, fh)
            with self.assertRaisesRegex(ValueError, "Zero-leakage violation"):
                ts.load_pre_d3_frames(p)

    def test_lagged_maxdd_exact_math_and_causality(self) -> None:
        dates = pd.bdate_range("2000-01-03", periods=560)
        px = np.full(560, 100.0)
        # Drawdown of 50% inside [t-504, t-252] when t=520 (index 16..268)
        px[100] = 200.0
        px[110] = 100.0  # 50% peak-to-trough drop inside lag window
        # Crash after t-252 (must be ignored by lagged MaxDD[-24,-12])
        px[400] = 10.0
        close_df = pd.DataFrame({"AAA": px, "BBB": np.linspace(50.0, 80.0, 560)}, index=dates)
        mdd = ts.compute_lagged_maxdd_df(close_df, start_lag=504, end_lag=252)
        self.assertAlmostEqual(float(mdd.iloc[520]["AAA"]), 0.50, places=6)

        # Future perturbation after day 520 cannot alter day 520 value
        close_mod = close_df.copy()
        close_mod.iloc[521:] = 1.0
        mdd_mod = ts.compute_lagged_maxdd_df(close_mod, start_lag=504, end_lag=252)
        self.assertAlmostEqual(float(mdd.iloc[520]["AAA"]), float(mdd_mod.iloc[520]["AAA"]), places=10)

    def test_bbm_signs_and_orthogonality_causality(self) -> None:
        dates = pd.bdate_range("2005-01-03", periods=40)
        up = 50.0 * np.cumprod(np.full(40, 1.01))
        down = 50.0 * np.cumprod(np.full(40, 0.99))
        close_df = pd.DataFrame(
            {f"U{i}": up for i in range(4)} | {f"D{i}": down for i in range(4)},
            index=dates,
        )
        neg_bbm, neg_orth = ts.compute_bbm_signals(close_df)
        # All positive returns => BBM = +1 => -BBM = -1
        self.assertAlmostEqual(float(neg_bbm.iloc[30]["U0"]), -1.0, places=6)
        self.assertAlmostEqual(float(neg_bbm.iloc[30]["D0"]), 1.0, places=6)
        self.assertTrue(np.isfinite(float(neg_orth.iloc[30]["U0"])))

        # Mutate days after 30 -> identical at day 30
        close_mod = close_df.copy()
        close_mod.iloc[31:] *= 0.5
        neg_bbm2, _ = ts.compute_bbm_signals(close_mod)
        self.assertAlmostEqual(float(neg_bbm.iloc[30]["U0"]), float(neg_bbm2.iloc[30]["U0"]), places=10)

    def test_cross_sectional_rank_blend_shapes(self) -> None:
        frames, dates = _make_synth_frames(n_days=50, n_stocks=18)
        syms = [s for s in frames if s != "SPY"]
        close_df = pd.DataFrame({s: frames[s]["close"] for s in syms}, index=dates)
        sig_a = close_df.pct_change(5)
        sig_b = -close_df.pct_change(1)
        elig = close_df.notna()
        blend = ts.build_cross_sectional_rank_blend(sig_a, sig_b, elig)
        self.assertEqual(blend.shape, close_df.shape)
        self.assertTrue(blend.iloc[10].notna().all())

    def test_convex_portfolio_solvers_satisfy_constraints(self) -> None:
        rng = np.random.default_rng(7)
        mat = rng.normal(0.0005, 0.015, size=(252, 12))
        w_dr = ts.solve_drvol0_weights(mat, gross_sum=0.5, max_w=0.10)
        self.assertEqual(len(w_dr), 12)
        self.assertTrue((w_dr >= -1e-9).all())
        self.assertAlmostEqual(float(w_dr.sum()), 0.50, places=5)
        self.assertLessEqual(float(w_dr.max()), 0.10 + 1e-6)

        w_rbmv = ts.solve_rbmv_weights(mat, alpha=0.5, gross_sum=0.5, max_w=0.10, is_short_leg=False)
        self.assertEqual(len(w_rbmv), 12)
        self.assertTrue((w_rbmv >= -1e-9).all())
        self.assertAlmostEqual(float(w_rbmv.sum()), 0.50, places=5)
        self.assertLessEqual(float(w_rbmv.max()), 0.10 + 1e-6)

        prev_w = np.array([0.5, 0.3, 0.2])
        w_mvo = ts.solve_simple_markowitz_etf(mat[:, :3], prev_w, w_tgt=prev_w, sigma_tgt=0.07)
        self.assertTrue((w_mvo >= -1e-9).all())
        self.assertLessEqual(float(w_mvo.sum()), 1.0 + 1e-6)

        # Boundary check on n=5 equal cap (0.5 / 5 == 0.10)
        w_eq5 = ts.project_simplex_capped(np.array([5.0, 1.0, 0.5, 0.2, 0.1]), target_sum=0.5, max_w=0.10)
        self.assertAlmostEqual(float(w_eq5.sum()), 0.5, places=9)
        self.assertLessEqual(float(w_eq5.max()), 0.10 + 1e-12)

    def test_etf_builders_emit_nonzero_causal_targets(self) -> None:
        frames, dates = _make_synth_frames(n_days=620, n_stocks=3)
        etf_map = {"SPY": frames["SPY"], "QQQ": frames["STK01"], "TLT": frames["STK02"], "GLD": frames["STK03"]}
        s_start, s_end = dates[260], dates[-1]
        for strat in (
            "ETF_7318318_MktMom_SPY",
            "ETF_7564983_SMARelVol_SPY",
            "ETF_2603_01298_ClosedLoop_L10",
            "ETF_2607_19497_TSMOM_LS",
            "ETF_2607_19497_EuroTF_LS",
            "ETF_2101_01006_CompSig_LS",
        ):
            tgt = ts.build_etf_targets(etf_map, ["SPY", "QQQ"], s_start, s_end, strat)
            self.assertFalse(tgt.empty, msg=f"Empty target DataFrame for {strat}")
            self.assertTrue((tgt.abs() > 0).any().any(), msg=f"All-zero weights emitted for {strat}")


if __name__ == "__main__":
    unittest.main()
