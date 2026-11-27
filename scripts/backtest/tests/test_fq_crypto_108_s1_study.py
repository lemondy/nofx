"""Unit and synthetic end-to-end tests for frozen fq_crypto K=19/20 S1 study."""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import io
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import warnings

import numpy as np
import pandas as pd

from scripts.backtest import fq_crypto_108_s1_study as mod
from scripts.backtest import fq_crypto_108_train_screen as b1
from scripts.backtest import fq_crypto_yaml_s1_study as fq_yaml
from scripts.backtest import nt_engine
from scripts.factor_mining import panel


def setUpModule() -> None:
    global _WARNING_CTX
    _WARNING_CTX = warnings.catch_warnings()
    _WARNING_CTX.__enter__()
    warnings.filterwarnings(
        "ignore",
        message="The 'generic' unit for NumPy timedelta is deprecated.*",
        category=DeprecationWarning,
    )


def tearDownModule() -> None:
    _WARNING_CTX.__exit__(None, None, None)


def _synthetic_panels_and_1h(n_days: int = 190) -> tuple[panel.Panels, dict[str, pd.DataFrame], list[dict]]:
    rng = np.random.default_rng(20261127)
    cols = list(b1.TOP20_PRETRAIN_1H)
    dates = pd.date_range("2025-01-01", periods=n_days, freq="1D")
    hours = pd.date_range("2025-01-01 00:00:00", periods=n_days * 24, freq="1h", tz="UTC")

    n_h = len(hours)
    btc_log = np.cumsum(rng.normal(0.0002, 0.006, n_h))
    btc_close = 40_000.0 * np.exp(btc_log)

    frames_1h: dict[str, pd.DataFrame] = {}
    daily_close: dict[str, np.ndarray] = {}
    daily_open: dict[str, np.ndarray] = {}
    daily_high: dict[str, np.ndarray] = {}
    daily_low: dict[str, np.ndarray] = {}
    daily_vol: dict[str, np.ndarray] = {}

    for i, sym in enumerate(cols):
        if sym == "BTCUSDT":
            c_h = btc_close
        elif i in (1, 2):
            # Zero-intercept strongly cointegrated pair with opposite-phase mean-reverting shocks so H2 trades cleanly
            noise = np.zeros(n_h)
            shock_sign = 1.0 if i == 1 else -1.0
            for t in range(1, n_h):
                noise[t] = 0.55 * noise[t - 1] + shock_sign * (12.0 * math.sin(t / 7.0) + rng.normal(0.0, 4.0))
            c_h = np.maximum(10.0, 0.05 * btc_close + noise)
        else:
            c_h = 100.0 * np.exp(np.cumsum(rng.normal(0.0001 * ((i % 3) - 1), 0.008, n_h)))
        o_h = np.concatenate([[c_h[0]], c_h[:-1]])
        h_h = np.maximum(o_h, c_h) * 1.003
        l_h = np.minimum(o_h, c_h) * 0.997
        v_h = np.full(n_h, 1000.0 + i * 50.0)
        df_1h = pd.DataFrame(
            {"open": o_h, "high": h_h, "low": l_h, "close": c_h, "volume": v_h},
            index=hours,
        )
        frames_1h[sym] = df_1h
        daily_close[sym] = df_1h["close"].resample("1D").last().to_numpy()
        daily_open[sym] = df_1h["open"].resample("1D").first().to_numpy()
        daily_high[sym] = df_1h["high"].resample("1D").max().to_numpy()
        daily_low[sym] = df_1h["low"].resample("1D").min().to_numpy()
        daily_vol[sym] = df_1h["volume"].resample("1D").sum().to_numpy()

    close_df = pd.DataFrame(daily_close, index=dates, columns=cols)
    open_df = pd.DataFrame(daily_open, index=dates, columns=cols)
    high_df = pd.DataFrame(daily_high, index=dates, columns=cols)
    low_df = pd.DataFrame(daily_low, index=dates, columns=cols)
    vol_df = pd.DataFrame(daily_vol, index=dates, columns=cols)
    fields = {
        "open": open_df,
        "high": high_df,
        "low": low_df,
        "close": close_df,
        "volume": vol_df,
        "vwap": close_df.copy(),
        "funding": close_df * 0.0 + 0.0001,
    }
    p_obj = panel.Panels(fields, close_df.notna(), windows={"train": 130, "val": 30, "holdout": 20})
    factors = [
        {"id": "f1", "horizon": 3, "expr": "$close / Ref($close, 5) - 1", "direction": -1},
        {"id": "f2", "horizon": 3, "expr": "$close / Ref($close, 10) - 1", "direction": -1},
    ]
    return p_obj, frames_1h, factors


def _make_fake_pair(daily_returns_pair: list[pd.Series]) -> list[dict]:
    pair = []
    for r in daily_returns_pair:
        eq = pd.concat(
            [pd.Series([mod.INITIAL_CAPITAL], index=pd.DatetimeIndex([r.index[0] - dt.timedelta(days=1)])),
             (1.0 + r).cumprod() * mod.INITIAL_CAPITAL]
        )
        m = nt_engine.compute_metrics(eq, periods_per_year=365, initial_capital=mod.INITIAL_CAPITAL)
        pair.append(
            {
                "equity": eq,
                "metrics": m,
                "fill_count": 50,
                "turnover": 50_000.0,
                "commission": 25.0,
                "carry": {"funding_paid": 10.0},
                "risk_stats": {"stop_loss_count": 1, "rolling_exit_count": 0, "dd_trim_count": 0},
            }
        )
    return pair


class FrozenPreregAndSnapshotTests(unittest.TestCase):
    def test_frozen_prereg_hash_zero_middot_and_tamper_rejected(self) -> None:
        raw = mod.verify_prereg()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), mod.PREREG_SHA256)
        self.assertNotIn("\u00b7", raw.decode("utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "prereg.md"
            bad.write_bytes(raw + b"\n# edit\n")
            with patch.object(mod, "PREREG", bad), self.assertRaises(ValueError):
                mod.verify_prereg()

    def test_entry_sha_check_budget_and_snapshot_drift_guards(self) -> None:
        with (
            patch.object(mod, "verify_prereg", side_effect=ValueError("tampered")),
            patch.object(mod.panel, "load_panels", side_effect=AssertionError("must not read data")),
        ):
            with self.assertRaisesRegex(ValueError, "tampered"):
                mod.run_study(placebo_n=0, workers=1)

        with self.assertRaises(ValueError):
            mod.run_study(placebo_n=199, workers=1, write_ledger=True)

        p_obj, _, factors = _synthetic_panels_and_1h(190)
        with (
            patch.object(mod.panel, "load_panels", return_value=p_obj),
            patch.object(mod.b1, "load_current_frozen_factors", return_value=factors),
            patch.object(mod.nt_engine, "run_portfolio", side_effect=AssertionError("no bt")),
        ):
            with self.assertRaisesRegex(ValueError, "Frozen snapshot"):
                mod.run_study(placebo_n=0, workers=1, skip_snapshot_check=False)


class PlaceboGeneratorTests(unittest.TestCase):
    def test_h1_placebo_preserves_duty_cycle_min_shift_and_mask(self) -> None:
        p_obj, _, _ = _synthetic_panels_and_1h(190)
        # Mask out one coin on early dates
        p_obj.mask.iloc[:130, p_obj.mask.columns.get_loc("DOGEUSDT")] = False
        dates = list(p_obj.mask.index[100:180])
        m_mult = pd.Series(np.where(np.arange(len(p_obj.mask)) % 5 == 0, 0.5, 1.0), index=p_obj.mask.index)
        majors = set(b1.MAJORS7)
        h1_data = mod.prepare_h1_placebo_data(p_obj, m_mult, dates, universe_filter=majors)

        tgt1 = mod.generate_h1_placebo_targets(p_obj, m_mult, dates, np.random.default_rng(11), universe_filter=majors)
        tgt2 = mod.generate_h1_placebo_targets(p_obj, m_mult, dates, np.random.default_rng(12), universe_filter=majors)
        self.assertFalse(tgt1.equals(tgt2))
        self.assertTrue((tgt1.to_numpy() >= 0.0).all())
        non_majors = [c for c in tgt1.columns if c not in majors]
        self.assertTrue((tgt1[non_majors].to_numpy() == 0.0).all())
        # BTCUSDT is unmasked everywhere; verify exact nonzero active-rebalance count preserved
        btc_col = h1_data["columns"].index("BTCUSDT")
        expected_btc_active = int((h1_data["sig"][:, btc_col] & h1_data["elig"][:, btc_col]).sum())
        actual_btc_active = int((tgt1["BTCUSDT"] > 0.0).sum())
        self.assertEqual(actual_btc_active, expected_btc_active)
        # Verify unmasked Dogecoin dates receive zero allocation
        for ts in tgt1.index:
            if not p_obj.mask.loc[ts.tz_localize(None), "DOGEUSDT"]:
                self.assertEqual(tgt1.loc[ts, "DOGEUSDT"], 0.0)

    def test_h2_placebo_preserves_active_weeks_partial_tail_and_gross(self) -> None:
        hours = pd.date_range("2025-05-30 00:00:00", periods=360, freq="1h", tz="UTC")  # 168 + 168 + 24 partial
        cols = list(b1.TOP20_PRETRAIN_1H)
        alt_syms = [c for c in cols if c != "BTCUSDT"]
        arr = np.zeros((360, len(cols)), dtype=float)
        c1, c2 = cols.index("ETHUSDT"), cols.index("SOLUSDT")
        # Week 0 active, Week 1 flat, Week 2 (partial 24h) active
        arr[10:60, c1] = 0.6
        arr[10:60, c2] = -0.4
        arr[336 + 2:336 + 15, c1] = -0.35
        arr[336 + 2:336 + 15, c2] = 0.65
        tgt = pd.DataFrame(arr, index=hours, columns=cols)

        weeks = mod.extract_h2_active_weeks(tgt, trading_hours=168)
        self.assertEqual(len(weeks), 2)
        self.assertEqual((weeks[0]["start"], weeks[0]["end"]), (0, 168))
        self.assertEqual((weeks[1]["start"], weeks[1]["end"]), (336, 360))

        signs_seen = set()
        for seed in range(20):
            p_tgt = mod.generate_h2_placebo_targets(tgt, alt_syms, np.random.default_rng(100 + seed))
            self.assertEqual(list(p_tgt.index), list(tgt.index))
            self.assertTrue((p_tgt["BTCUSDT"].to_numpy() == 0.0).all())
            # Inactive Week 1 must remain strictly zero
            self.assertTrue((p_tgt.iloc[168:336].to_numpy() == 0.0).all())
            # Exact hourly gross exposure preserved row-for-row
            np.testing.assert_allclose(p_tgt.abs().sum(axis=1), tgt.abs().sum(axis=1), atol=1e-12)
            # Only 2 symbols active in Week 0
            nz_wk0 = [c for c in p_tgt.columns if (p_tgt.iloc[:168][c].abs() > 0).any()]
            self.assertEqual(len(nz_wk0), 2)
            signs_seen.add(tuple(np.sign(p_tgt.iloc[10][nz_wk0].tolist())))
        self.assertGreaterEqual(len(signs_seen), 2)


class VerdictAndLedgerTests(unittest.TestCase):
    def test_evaluate_arm_verdict_matrix_requires_replan_and_blend_invariance(self) -> None:
        rng = np.random.default_rng(42)
        val_idx = pd.date_range("2025-05-31", periods=140, freq="1D", tz="UTC")
        ho_idx = pd.date_range("2026-01-01", periods=70, freq="1D", tz="UTC")
        rb = [pd.Series(rng.normal(-0.0005, 0.01, len(val_idx)), index=val_idx),
              pd.Series(rng.normal(-0.0005, 0.01, len(ho_idx)), index=ho_idx)]
        base_pair = _make_fake_pair(rb)

        # 1. Fail (z < 1.0)
        rc_fail = [rb[0] + 0.0001, rb[1] - 0.0002]
        ev_fail = mod.evaluate_arm("H1", _make_fake_pair(rc_fail), base_pair, [-0.001] * 200)
        self.assertEqual(ev_fail["verdict"], "fail")
        self.assertTrue(ev_fail["counts_toward_k"])

        # 2. Fewer trades (positive delta + z >= 1, placebo < 0.90)
        rc_ft = [rb[0] + 0.0015 + rng.normal(0.0, 0.003, len(val_idx)),
                 rb[1] + 0.0015 + rng.normal(0.0, 0.003, len(ho_idx))]
        ev_ft = mod.evaluate_arm("H1", _make_fake_pair(rc_ft), base_pair, [0.01] * 200)
        self.assertEqual(ev_ft["verdict"], "fewer_trades")

        # 3. screen_pass (1.0 <= z < z_19, placebo >= 0.90, positive return, z_week >= 1.0)
        d_val = pd.Series(0.0025 + np.where(np.arange(len(val_idx)) % 2 == 0, 0.015, -0.015), index=val_idx)
        d_ho = pd.Series(0.0025 + np.where(np.arange(len(ho_idx)) % 2 == 0, 0.015, -0.015), index=ho_idx)
        rc_sp = [rb[0] + d_val, rb[1] + d_ho]
        ev_sp = mod.evaluate_arm("H1", _make_fake_pair(rc_sp), base_pair, [0.0001] * 200)
        self.assertEqual(ev_sp["verdict"], "screen_pass")
        self.assertGreaterEqual(ev_sp["paired"]["z_week"], 1.0)
        self.assertGreater(ev_sp["candidate"]["combined"]["total_return"], 0.0)
        self.assertFalse(ev_sp["requires_replan"])
        self.assertTrue(mod.needs_replan({"z_stat": 1.5, "z_week": 0.9}, "screen_pass", {"combined": {"total_return": 0.2}}))

        # Verify 50/50 capital blend preserves z_stat and z_week identically
        r_blend_val = 0.5 * rb[0] + 0.5 * rc_sp[0]
        r_blend_ho = 0.5 * rb[1] + 0.5 * rc_sp[1]
        p_blend = fq_yaml.paired_statistics(r_blend_val, r_blend_ho, rb[0], rb[1])
        self.assertAlmostEqual(p_blend["z_stat"], ev_sp["paired"]["z_stat"], places=10)
        self.assertAlmostEqual(p_blend["z_week"], ev_sp["paired"]["z_week"], places=10)

        # 4. strong (z >= z_19)
        rc_st = [rb[0] + 0.005 + rng.normal(0.0, 0.001, len(val_idx)),
                 rb[1] + 0.005 + rng.normal(0.0, 0.001, len(ho_idx))]
        ev_st = mod.evaluate_arm("H1", _make_fake_pair(rc_st), base_pair, [0.0001] * 200)
        self.assertEqual(ev_st["verdict"], "strong")

        # 5. Standalone non-positive total return triggers requires_replan even if screen_pass
        rb_deep_neg = [pd.Series(-0.005, index=val_idx), pd.Series(-0.005, index=ho_idx)]
        rc_less_neg = [pd.Series(-0.002 + rng.normal(0.0, 0.001, len(val_idx)), index=val_idx),
                       pd.Series(-0.002 + rng.normal(0.0, 0.001, len(ho_idx)), index=ho_idx)]
        ev_neg = mod.evaluate_arm("H2", _make_fake_pair(rc_less_neg), _make_fake_pair(rb_deep_neg), [0.0] * 200)
        self.assertIn(ev_neg["verdict"], ("screen_pass", "strong"))
        self.assertTrue(ev_neg["requires_replan"])

        # 6. Invalid arm
        ev_inv = mod.evaluate_arm("H2", None, base_pair, [], invalid_reason="zero_active_weeks")
        self.assertEqual(ev_inv["verdict"], "invalid")
        self.assertFalse(ev_inv["counts_toward_k"])

    def test_sequential_ledger_write_and_guards(self) -> None:
        paired = {
            "z_stat": 1.4, "z_week": 1.2, "z_nw3": 1.15, "mean_delta_raw": 0.001,
            "val_delta_raw": 0.0015, "ho_delta_raw": 0.0005, "n_days": 530,
        }
        res = {
            "baseline": {"combined": {"sharpe": -0.2, "max_drawdown": -0.3}},
            "arms": {
                arm: {
                    "verdict": "screen_pass",
                    "counts_toward_k": True,
                    "paired": paired,
                    "placebo": {"n": 200, "percentile": 0.95},
                    "requires_replan": False,
                    "candidate": {"combined": {"sharpe": 0.8, "max_drawdown": -0.15}},
                    "blend_50_50": {"combined": {"sharpe": 0.45, "max_drawdown": -0.18}},
                }
                for arm in ("H1", "H2")
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.jsonl"
            path.write_text(
                "".join(json.dumps({"track": "fq_crypto", "stage": "S1", "verdict": "fail"}) + "\n" for _ in range(18)),
                encoding="utf-8",
            )
            written = mod.write_ledger_results(res, ledger_path=path)
            self.assertEqual([r["K"] for r in written], [19, 20])
            self.assertEqual([r["change_type"] for r in written], ["E", "E"])
            self.assertEqual([r["idea_id"] for r in written], [mod.ARM_SPECS["H1"][2], mod.ARM_SPECS["H2"][2]])
            self.assertEqual(written[0]["blend_50_50_sharpe"], 0.45)

            before = path.read_bytes()
            with self.assertRaises(ValueError):
                mod.write_ledger_results(res, ledger_path=path)
            self.assertEqual(path.read_bytes(), before)

            bad = copy.deepcopy(res)
            bad["arms"]["H2"]["verdict"] = "invalid"
            with self.assertRaises(ValueError):
                mod.write_ledger_results(bad, ledger_path=path)
            self.assertEqual(path.read_bytes(), before)


class SyntheticEndToEndAndCliTests(unittest.TestCase):
    def test_synthetic_end_to_end_and_spawn_pool(self) -> None:
        p_obj, frames_1h, factors = _synthetic_panels_and_1h(190)
        with tempfile.TemporaryDirectory() as tmp:
            res = mod.run_study(
                placebo_n=2,
                workers=2,
                write_ledger=False,
                panels_obj=p_obj,
                factors=factors,
                frames_1h=frames_1h,
                cache_dir=Path(tmp),
                skip_snapshot_check=True,
            )
        self.assertEqual(res["backtest_errors"], {})
        self.assertIn(res["arms"]["H1"]["verdict"], ("fail", "fewer_trades", "insufficient_placebo", "screen_pass", "strong"))
        self.assertIn(res["arms"]["H2"]["verdict"], ("fail", "fewer_trades", "insufficient_placebo", "screen_pass", "strong"))
        self.assertEqual(res["arms"]["H1"]["placebo"]["n"], 2)
        self.assertEqual(res["arms"]["H2"]["placebo"]["n"], 2)
        self.assertGreater(res["arms"]["H2"]["candidate"]["combined"]["n_hours"], 500)
        self.assertIn("D1_netted_and_ALL4", res["diagnostics"])
        self.assertIn("D4_3sleeve_blend_and_correlations", res["diagnostics"])
        self.assertIn("pairwise_daily_correlations_530d", res["diagnostics"]["D4_3sleeve_blend_and_correlations"])
        from scripts.backtest import evolution_ledger
        encoded = json.dumps(evolution_ledger.json_safe(res), allow_nan=False)
        self.assertIn("fq-crypto-yaml-c1-tsmom30-majors7-v1", encoded)
        self.assertIn("fq-crypto-yaml-c6-copula-1h-eg-v1", encoded)
        self.assertEqual(res["arms"]["H1"]["planned_k"], 19)
        self.assertEqual(res["arms"]["H2"]["planned_k"], 20)

    def test_cli_defaults_and_exit_codes(self) -> None:
        with (
            patch.object(mod, "run_study", return_value={"ok": True}) as run_mock,
            patch("sys.stdout", new_callable=io.StringIO),
        ):
            self.assertEqual(mod.main([]), 0)
            run_mock.assert_called_once_with(
                placebo_n=200, workers=6, write_ledger=False, cache_dir=mod.DEFAULT_OUT_DIR
            )
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "out.json"
            with (
                patch.object(mod, "run_study", return_value={"ok": True}),
                patch("sys.stdout", new_callable=io.StringIO),
            ):
                self.assertEqual(mod.main(["--placebo-n", "2", "--workers", "1", "--out", str(dest)]), 0)
            self.assertEqual(json.loads(dest.read_text(encoding="utf-8")), {"ok": True})
        with (
            patch.object(mod, "run_study", return_value={"requires_replan": True}),
            patch("sys.stdout", new_callable=io.StringIO),
        ):
            self.assertEqual(mod.main([]), 2)
        with (
            patch.object(mod, "run_study", return_value={"arms": {"H2": {"verdict": "invalid"}}}),
            patch("sys.stdout", new_callable=io.StringIO),
        ):
            self.assertEqual(mod.main([]), 1)


if __name__ == "__main__":
    unittest.main()
