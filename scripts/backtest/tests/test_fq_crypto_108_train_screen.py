"""Comprehensive unit and synthetic integration tests for fq_crypto_108_train_screen."""
from __future__ import annotations

import copy
import datetime as dt
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
from scipy import integrate, stats

from scripts.backtest import fq_crypto_108_train_screen as mod, nt_engine
from scripts.factor_mining import panel


FACTORS = [
    {"id": "a", "horizon": 3, "expr": "$close", "direction": -1},
    {"id": "b", "horizon": 3, "expr": "$close / Ref($close, 7)", "direction": -1},
]


def _synthetic_panels_with_val_holdout(n_days: int = 310, n_syms: int = 22) -> panel.Panels:
    dates = pd.date_range("2024-09-01", periods=n_days)  # extends well past MAX_BAR_DATE (2025-05-25)
    syms = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "ADAUSDT", "DOGEUSDT"] + [
        f"ALT{i}USDT" for i in range(n_syms - 7)
    ]
    rng = np.random.default_rng(42)
    # Create 2 correlated blocks for Louvain testing + trending/mean-reverting dynamics.
    common_a = rng.normal(0.0005, 0.02, n_days)
    common_b = rng.normal(-0.0002, 0.02, n_days)
    closes = {}
    for idx, s in enumerate(syms):
        factor = common_a if idx < n_syms // 2 else common_b
        rets = 0.65 * factor + 0.35 * rng.normal(0.0, 0.02, n_days)
        closes[s] = 100.0 * (idx + 1) * np.exp(np.cumsum(rets))
    close_df = pd.DataFrame(closes, index=dates)
    open_df = close_df.shift(1).bfill() * (1.0 + rng.normal(0.0, 0.002, close_df.shape))
    high_df = np.maximum(open_df, close_df) * 1.01
    low_df = np.minimum(open_df, close_df) * 0.99
    vol_df = pd.DataFrame(1_000_000.0 / close_df.to_numpy() * rng.uniform(0.5, 2.5, close_df.shape),
                          index=dates, columns=syms)
    vwap_df = 0.5 * (open_df + close_df)
    funding_df = pd.DataFrame(0.0001, index=dates, columns=syms)
    premium_df = pd.DataFrame(0.0, index=dates, columns=syms)
    mask_df = pd.DataFrame(True, index=dates, columns=syms)
    return panel.Panels(
        fields={"open": open_df, "high": high_df, "low": low_df, "close": close_df,
                "volume": vol_df, "vwap": vwap_df, "funding": funding_df, "premium": premium_df},
        mask=mask_df,
        windows={"train": 90, "val": 20, "holdout": 20},
    )


def _synthetic_1h_frames(train_start: str, n_hours: int = 2400) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(123)
    start_ts = pd.Timestamp(train_start, tz="UTC") - dt.timedelta(hours=720)
    idx = pd.date_range(start_ts, periods=n_hours, freq="1h", tz="UTC")
    rw_btc = 20_000.0 * np.exp(np.cumsum(rng.normal(0.0, 0.004, n_hours)))
    # Generate strongly cointegrated alts with stationary AR(1) deviations from BTCUSDT.
    frames = {}
    frames["BTCUSDT"] = pd.DataFrame({
        "open": rw_btc, "high": rw_btc * 1.003, "low": rw_btc * 0.997, "close": rw_btc, "volume": 5000.0
    }, index=idx)
    for j, sym in enumerate(("ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT")):
        beta_true = 10.0 + j * 3.0
        err = np.zeros(n_hours)
        for t in range(1, n_hours):
            err[t] = 0.85 * err[t - 1] + rng.normal(0.0, 80.0)
        p = np.maximum(1.0, (rw_btc + err) / beta_true)
        frames[sym] = pd.DataFrame({
            "open": p, "high": p * 1.003, "low": p * 0.997, "close": p, "volume": 10_000.0
        }, index=idx)
    return frames


def _copula_numerical_cdf(family: str, rot: int, params: tuple[float, ...], u1: float, u2: float) -> float:
    """Numerical bivariate CDF by 2D adaptive quadrature of the exact copula density."""
    if family == "indep":
        return u1 * u2
    def integrand(y: float, x: float) -> float:
        lc, _, _ = mod.copula_logpdf_and_h(family, rot, params, np.array([x]), np.array([y]))
        return float(np.exp(lc[0]))
    val, _ = integrate.dblquad(integrand, 1e-4, u1, 1e-4, u2, epsabs=1e-6, epsrel=1e-5)
    return val


class ZeroLeakageAndEngineTests(unittest.TestCase):
    def test_truncate_panels_isolates_val_holdout_mutations(self):
        p1 = _synthetic_panels_with_val_holdout()
        p2 = copy.deepcopy(p1)
        cutoff = pd.Timestamp(mod.MAX_BAR_DATE)
        p2.fields["close"].loc[p2.fields["close"].index > cutoff] *= 50.0
        p2.fields["funding"].loc[p2.fields["funding"].index > cutoff] = -0.25
        p2.mask.loc[p2.mask.index > cutoff] = False

        t1 = mod.truncate_panels_to_train(p1, mod.MAX_BAR_DATE)
        t2 = mod.truncate_panels_to_train(p2, mod.MAX_BAR_DATE)
        self.assertLessEqual(t1.mask.index.max(), cutoff)
        pd.testing.assert_frame_equal(t1.mask, t2.mask)
        for k in t1.fields:
            pd.testing.assert_frame_equal(t1.fields[k], t2.fields[k])

    def test_nt_engine_1h_execution_and_causality(self):
        idx = pd.date_range("2024-01-01 00:00", periods=48, freq="1h", tz="UTC")
        px_a = np.linspace(100.0, 110.0, 48)
        px_b = np.linspace(200.0, 190.0, 48)
        frames = {
            "BTCUSDT": pd.DataFrame({"open": px_a, "high": px_a * 1.01, "low": px_a * 0.99, "close": px_a, "volume": 1e5}, index=idx),
            "ETHUSDT": pd.DataFrame({"open": px_b, "high": px_b * 1.01, "low": px_b * 0.99, "close": px_b, "volume": 1e5}, index=idx),
        }
        tgt = pd.DataFrame(0.0, index=idx[:15], columns=["BTCUSDT", "ETHUSDT"])
        tgt.iloc[1] = [0.5, -0.5]  # submitted at bar 1 close (01:59:58) -> filled at bar 2 open (02:00)
        res1 = nt_engine.run_portfolio(frames, tgt, bar_interval="1h", execution="next_open", commission=0.0005, slippage=0.0003)

        frames_fut = copy.deepcopy(frames)
        frames_fut["BTCUSDT"].iloc[10:, :] *= 3.0
        res2 = nt_engine.run_portfolio(frames_fut, tgt, bar_interval="1h", execution="next_open", commission=0.0005, slippage=0.0003)
        pd.testing.assert_series_equal(res1["equity"].iloc[:10], res2["equity"].iloc[:10])
        self.assertAlmostEqual(float(res1["equity"].iloc[0]), 100_000.0)
        self.assertEqual(res1["equity"].index.freqstr or str(res1["equity"].index[1] - res1["equity"].index[0]), "0 days 01:00:00")

        with self.assertRaises(ValueError):
            nt_engine.run_portfolio(frames, tgt, bar_interval="5m")


class StrategyMathTests(unittest.TestCase):
    def test_c1_crash_halving_and_cash_remainder(self):
        dates = pd.date_range("2024-01-01", periods=50)
        syms = ["BTCUSDT", "ETHUSDT", "ALT0USDT"]
        # First 40 bars rise steadily, last 10 bars drop >20% to trigger D_t < -0.15
        px = np.concatenate([np.linspace(100.0, 140.0, 40), np.linspace(135.0, 100.0, 10)])
        close_df = pd.DataFrame({s: px * (i + 1) for i, s in enumerate(syms)}, index=dates)
        # Flip ALT0USDT downward vs BTC/ETH on last bar to test cash remainder
        close_df.loc[close_df.index[:40], "ALT0USDT"] = 300.0
        close_df.loc[close_df.index[40:], "ALT0USDT"] = 200.0
        mask_df = pd.DataFrame(True, index=dates, columns=syms)
        p = panel.Panels(fields={"close": close_df}, mask=mask_df)
        m = mod.compute_c1_market_multiplier(p)
        self.assertAlmostEqual(float(m.iloc[39]), 1.0)
        self.assertAlmostEqual(float(m.iloc[-1]), 0.5)
        tgt = mod.build_c1_tsmom_targets(p, m, [dates[-1]], universe_filter=None, lookback=30, horizon=3)
        # All 3 down over 30d -> cash remainder (sum abs = 0)
        self.assertAlmostEqual(float(tgt.iloc[-1].abs().sum()), 0.0)
        # Reverse BTC upward so 1/3 is >0 while N_t=3 and m_t=0.5 => weight=0.5/3
        close_df.loc[close_df.index[-1], "BTCUSDT"] = 200.0
        m2 = mod.compute_c1_market_multiplier(p)
        tgt2 = mod.build_c1_tsmom_targets(p, m2, [dates[-1]], lookback=30, horizon=3)
        if float(m2.iloc[-1]) < 1.0:
            self.assertAlmostEqual(float(tgt2.loc[mod._utc(dates[-1]), "BTCUSDT"]), round(0.5 / 3.0, 6))
            self.assertAlmostEqual(float(tgt2.loc[mod._utc(dates[-1]), "ETHUSDT"]), 0.0)

    def test_c2_calibration_and_restart_trigger(self):
        rng = np.random.default_rng(7)
        x_cal = rng.normal(0.002, 0.02, 200)
        cal = mod.calibrate_dd_modulation_gamma(x_cal, n_paths=100, n_steps=60)
        self.assertGreaterEqual(cal["gamma_star"], 0.0)
        self.assertLessEqual(cal["gamma_star"], cal["g_hi"] + 1e-9)

        dates = list(pd.date_range("2024-01-01", periods=10))
        base_w = {d.tz_localize(None): {"BTCUSDT": 0.5, "ETHUSDT": -0.5} for d in dates}
        # Large consecutive losses force d(k) > 0.18 => restart triggers
        loss_r = pd.Series([-0.25, -0.25, -0.25, -0.25, 0.02, 0.02, 0.02, 0.02, 0.02, 0.02],
                           index=pd.DatetimeIndex(dates, tz="UTC"))
        _, meta = mod.build_c2_dd_mod_targets(base_w, loss_r, dates, ["BTCUSDT", "ETHUSDT"], gamma_star=5.0)
        self.assertGreaterEqual(meta["restarts"], 1)
        self.assertLessEqual(meta["max_k"], 1.0)
        self.assertGreaterEqual(meta["min_k"], 0.0)

    def test_c3_amihud_boundary_and_double_sort(self):
        p = _synthetic_panels_with_val_holdout(n_days=220, n_syms=20)
        c14, i14, listing_ok = mod.compute_c3_amihud_and_mom(p, mom_window=14, illiq_window=14, min_listing_days=182)
        self.assertFalse(bool(listing_ok.iloc[180].any()))
        self.assertTrue(bool(listing_ok.iloc[181].all()))
        dates = list(p.mask.index[185:215])
        z_base = p.fields["close"].pct_change(3).rank(axis=1)
        out = mod.build_c3_targets(p, z_base, dates)
        self.assertEqual(set(out), {"T05_C3_amihud_cond_blend_h3", "T06_C3_umd_liquid_h14", "T07_C3_iml_losers_h14"})
        self.assertFalse(out["T05_C3_amihud_cond_blend_h3"].empty)

    def test_c4_dlp_smpc_moments_mc_and_analytical_gradients(self):
        rng = np.random.default_rng(11)
        v_l, v_s, mu, sigma2 = 0.55, 0.45, 0.008, 0.0012
        w = np.array([0.3, 0.5, 0.2, 0.4, 0.1])
        mean_y, var_y, d_mean, d_var = mod.dlp_smpc_moments_and_grads(w, v_l, v_s, mu, sigma2)
        # Monte Carlo verification with 150,000 i.i.d. paths
        draws = rng.normal(mu, math.sqrt(sigma2), size=(150_000, len(w)))
        bl = np.prod(1.0 + draws * w[None, :], axis=1)
        bs = np.prod(1.0 - draws * w[None, :], axis=1)
        yh = v_l * bl + v_s * bs
        self.assertAlmostEqual(mean_y, float(yh.mean()), delta=1e-3)
        self.assertAlmostEqual(var_y, float(yh.var()), delta=1e-4)

        eps = 1e-6
        for j in range(len(w)):
            wp, wm = w.copy(), w.copy()
            wp[j] += eps
            wm[j] -= eps
            mp, vp, _, _ = mod.dlp_smpc_moments_and_grads(wp, v_l, v_s, mu, sigma2)
            mm, vm, _, _ = mod.dlp_smpc_moments_and_grads(wm, v_l, v_s, mu, sigma2)
            self.assertAlmostEqual(float(d_mean[j]), (mp - mm) / (2 * eps), delta=1e-6)
            self.assertAlmostEqual(float(d_var[j]), (vp - vm) / (2 * eps), delta=1e-6)

        opt_w = mod.solve_dlp_smpc_step(v_l, v_s, 0.005, 0.0005, 6, 0.1, 0.8)
        self.assertTrue(((opt_w >= 0.0) & (opt_w <= 0.8 + 1e-9)).all())
        m_opt, _, _, _ = mod.dlp_smpc_moments_and_grads(opt_w, v_l, v_s, 0.005, 0.0005)
        self.assertGreaterEqual(m_opt, v_l + v_s - 1e-5)

    def test_c5_mst_louvain_and_closeness(self):
        # Build star graph: node 0 connected to 1..5 cleanly
        p = _synthetic_panels_with_val_holdout(n_days=220, n_syms=16)
        log_ret = np.log(p.fields["close"] / p.fields["close"].shift(1))
        elig = list(p.mask.columns)
        comm_map, cc = mod.mst_communities_and_centrality(log_ret, elig, min_obs=182)
        self.assertGreaterEqual(len(set(comm_map.values())), 2)
        self.assertEqual(len(cc), len(elig))
        chosen = mod._select_with_community_quota(elig, 6, comm_map)
        self.assertEqual(len(chosen), 6)

    def test_c6_copula_derivatives_and_cointegration(self):
        rng = np.random.default_rng(99)
        cases = [
            ("gaussian", 0, (0.65,)),
            ("gaussian", 0, (-0.55,)),
            ("t", 0, (0.60, 6.0)),
            ("frank", 0, (4.5,)),
            ("frank", 0, (-4.5,)),
            ("clayton", 0, (2.2,)),
            ("clayton", 90, (2.2,)),
            ("clayton", 180, (2.2,)),
            ("clayton", 270, (2.2,)),
            ("gumbel", 0, (2.0,)),
            ("gumbel", 90, (2.0,)),
            ("gumbel", 180, (2.0,)),
            ("gumbel", 270, (2.0,)),
        ]
        u1, u2 = 0.37, 0.61
        eps = 2e-4
        for fam, rot, params in cases:
            with self.subTest(fam=fam, rot=rot, params=params):
                _, h12, h21 = mod.copula_logpdf_and_h(fam, rot, params, np.array([u1]), np.array([u2]))
                c_v_hi = _copula_numerical_cdf(fam, rot, params, u1, u2 + eps)
                c_v_lo = _copula_numerical_cdf(fam, rot, params, u1, u2 - eps)
                c_u_hi = _copula_numerical_cdf(fam, rot, params, u1 + eps, u2)
                c_u_lo = _copula_numerical_cdf(fam, rot, params, u1 - eps, u2)
                self.assertAlmostEqual(float(h12[0]), (c_v_hi - c_v_lo) / (2 * eps), delta=1.5e-3)
                self.assertAlmostEqual(float(h21[0]), (c_u_hi - c_u_lo) / (2 * eps), delta=1.5e-3)

        # Stationary AR(1) vs pure random walk
        e = np.zeros(500)
        for t in range(1, 500):
            e[t] = 0.8 * e[t - 1] + rng.normal(0.0, 1.0)
        rw = np.cumsum(rng.normal(0.0, 1.0, 500))
        self.assertLess(mod._eg_adf_tstat(e), -3.04)
        self.assertGreater(mod._eg_adf_tstat(rw), -3.04)
        self.assertLess(mod._kss_tstat(e), -1.92)

    def test_zero_leakage_1h_loader_parses_epoch_ms_and_rejects_date_truncated(self) -> None:
        import tempfile
        from unittest import mock

        base_ms = int(pd.Timestamp("2025-05-24 00:00:00", tz="UTC").timestamp() * 1000)

        def _fake_rows(sym: str, **kwargs):
            self.assertEqual(kwargs.get("fmt"), "market_cache")
            self.assertEqual(kwargs.get("interval"), "1h")
            return [
                [base_ms + h * 3_600_000, 100.0 + h, 101.0 + h, 99.0 + h, 100.5 + h, 10.0, 1005.0]
                for h in range(48)
            ]

        class _DummyCli:
            def __init__(self, cfg):
                self.cfg = cfg

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with tempfile.TemporaryDirectory() as td:
            cache = Path(td) / "nas_1h.pkl.gz"
            with (
                mock.patch.object(mod.nas_klines, "load_config", return_value=object()),
                mock.patch.object(mod.nas_klines, "ReadOnlyMysqlClient", _DummyCli),
                mock.patch.object(mod.nas_klines, "fetch_crypto_bars", side_effect=_fake_rows),
            ):
                frames = mod.load_or_fetch_nas_1h_train_frames(
                    ("BTCUSDT", "ETHUSDT"),
                    cache_path=cache,
                    start="2025-05-24",
                    end="2025-05-25",
                )
            self.assertEqual(sorted(frames.keys()), ["BTCUSDT", "ETHUSDT"])
            self.assertEqual(len(frames["BTCUSDT"]), 48)
            self.assertTrue(frames["BTCUSDT"].index.is_unique)
            self.assertEqual(
                frames["BTCUSDT"].index.max(),
                pd.Timestamp("2025-05-25 23:00:00", tz="UTC"),
            )
            self.assertEqual(
                frames["BTCUSDT"].index[1] - frames["BTCUSDT"].index[0],
                pd.Timedelta(hours=1),
            )
            cached = mod.load_or_fetch_nas_1h_train_frames(
                ("BTCUSDT", "ETHUSDT"),
                cache_path=cache,
                start="2025-05-24",
                end="2025-05-25",
            )
            self.assertEqual(len(cached["ETHUSDT"]), 48)

        bad_idx = pd.to_datetime(["2025-05-24", "2025-05-24"], utc=True)
        bad_df = pd.DataFrame(
            {"open": [1.0, 1.0], "high": [1.0, 1.0], "low": [1.0, 1.0], "close": [1.0, 1.0], "volume": [1.0, 1.0]},
            index=bad_idx,
        )
        with self.assertRaises(ValueError):
            mod._validate_1h_frames({"BTCUSDT": bad_df}, pd.Timestamp("2025-05-25 23:59:59", tz="UTC"))


class SyntheticEndToEndTests(unittest.TestCase):
    def test_run_screen_end_to_end_12_trials(self):
        p = _synthetic_panels_with_val_holdout(n_days=310, n_syms=22)
        # Override train window dates inside MAX_BAR_DATE cleanly for synthetic end-to-end check
        train_start = str(p.mask.index[190].date())
        train_end = str(p.mask.index[275].date())
        max_bar = str(p.mask.index[276].date())
        f1h = _synthetic_1h_frames(train_start, n_hours=2800)

        with tempfile.TemporaryDirectory() as tmp:
            out_json = Path(tmp) / "screen.json"
            with patch.object(mod, "TRAIN_START", train_start), \
                    patch.object(mod, "TRAIN_END", train_end), \
                    patch.object(mod, "MAX_BAR_DATE", max_bar), \
                    patch.object(mod.panel, "load_panels", return_value=p), \
                    patch.object(mod, "load_current_frozen_factors", return_value=FACTORS), \
                    patch.object(mod, "load_or_fetch_nas_1h_train_frames", return_value=f1h):
                res = mod.run_screen(cache_dir=Path(tmp))
                out_json.write_text("ok")

        self.assertEqual(res["stage"], "Phase_B1_train_only_screen")
        self.assertFalse(res["zero_leakage_guard"]["val_or_holdout_touched"])
        self.assertLessEqual(res["zero_leakage_guard"]["daily_panel_max_bar"], max_bar)
        self.assertEqual(len(res["trials"]), 12)
        for name, info in res["trials"].items():
            self.assertIn("total_return", info["metrics"], name)
            self.assertIn("z_week", info["vs_B_S20"], name)


if __name__ == "__main__":
    unittest.main()
