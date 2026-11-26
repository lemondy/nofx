"""Synthetic-only tests for the frozen YAML H1/H2 S1 experiment."""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
from pathlib import Path
import tempfile
import unittest
import warnings
from unittest.mock import patch

import numpy as np
import pandas as pd

from scripts.backtest import fq_crypto_yaml_s1_study as mod
from scripts.factor_mining import ensemble, panel, quant_targets


def synthetic_panels(n=220, symbols=16):
    dates = pd.date_range("2025-01-01", periods=n)
    cols = ["BTCUSDT"] + [f"S{i:02d}USDT" for i in range(1, symbols)]
    rng = np.random.default_rng(903)
    close = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, .015, (n, symbols)), axis=0)),
                         index=dates, columns=cols)
    opens = close.shift(1).fillna(100.)
    fields = dict(open=opens, high=np.maximum(opens, close) * 1.01,
                  low=np.minimum(opens, close) * .99, close=close,
                  volume=close * 0 + 1e6, vwap=close.copy(), funding=close * 0 + .0001)
    return panel.Panels(fields, close.notna(), windows=dict(train=175, val=22, holdout=13))


def snapshot_signature(p):
    split = panel.make_splits(p.mask.index, h=3, windows=p.windows)
    windows = {}
    for name in ("val", "holdout"):
        dates = list(p.mask.index[split[name]])
        if name == "holdout":
            dates = [d for d in dates if d <= p.mask.index.max() - dt.timedelta(days=1)]
        windows[name] = [str(dates[0].date()), str(dates[-1].date()), len(dates)]
    return dict(start=str(p.mask.index.min().date()), end=str(p.mask.index.max().date()),
                days=len(p.mask), symbols=p.mask.shape[1], windows=windows)


FACTORS = [dict(id="a", horizon=3, expr="$close", direction=-1),
           dict(id="b", horizon=3, expr="$close / Ref($close, 7)", direction=-1)]


def setUpModule():
    # QuantStats 0.0.86 emits this NumPy compatibility warning per metric call.
    # Keep unittest errors and every other warning visible.
    global _warning_context
    _warning_context = warnings.catch_warnings()
    _warning_context.__enter__()
    warnings.filterwarnings("ignore", message="The 'generic' unit for NumPy timedelta is deprecated.*",
                            category=DeprecationWarning)


def tearDownModule():
    _warning_context.__exit__(None, None, None)


class RankAndTrancheTests(unittest.TestCase):
    def test_frozen_hash_and_tamper_rejected(self):
        raw = mod.verify_prereg()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), mod.PREREG_SHA256)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prereg.md"
            path.write_bytes(raw + b"tampered")
            with patch.object(mod, "PREREG", path), self.assertRaises(ValueError):
                mod.verify_prereg()

    def test_midrank_ties_direction_and_finite_factor_average(self):
        idx = pd.date_range("2025-01-01", periods=5)
        close = pd.DataFrame({"A": [1., 2., 2., 4., np.nan]}, index=idx)
        p = panel.Panels({k: close.copy() for k in panel.FIELD_NAMES}, close.notna())
        factor = dict(expr="$close", direction=1)
        score = mod.compute_ts_own_rank_scores([factor], p, window=3, min_history=2)
        self.assertTrue(score.iloc[:2].isna().all().all())
        self.assertAlmostEqual(score.iloc[2, 0], 2 * ((1 + .5 + .5) / 3 - .5))
        self.assertAlmostEqual(score.iloc[3, 0], .75)
        self.assertTrue(np.isnan(score.iloc[4, 0]))
        neg = mod.compute_ts_own_rank_scores([dict(factor, direction=-1)], p, 3, 2)
        pd.testing.assert_frame_equal(neg, -score)
        avg = mod.compute_ts_own_rank_scores([factor, dict(factor, direction=-1)], p, 3, 2)
        np.testing.assert_allclose(avg.iloc[2:4], 0., atol=1e-15)
        p.fields["volume"] = close.copy()
        p.fields["volume"].iloc[:3] = np.nan
        available = mod.compute_ts_own_rank_scores(
            [factor, dict(expr="$volume", direction=1)], p, 3, 2)
        pd.testing.assert_frame_equal(available, score)

    def test_history_182_boundary_mask_and_window(self):
        idx = pd.date_range("2025-01-01", periods=367)
        close = pd.DataFrame({"A": np.arange(367, dtype=float)}, index=idx)
        p = panel.Panels({k: close.copy() for k in panel.FIELD_NAMES}, close.notna())
        s = mod.compute_ts_own_rank_scores([dict(expr="$close", direction=1)], p)
        self.assertTrue(s.iloc[:182].isna().all().all())
        self.assertAlmostEqual(s.iloc[182, 0], 182 / 183)
        self.assertAlmostEqual(s.iloc[366, 0], 364 / 365)
        self.assertTrue((s.dropna().abs() < 1).all().all())
        p.mask.iloc[0, 0] = False
        masked = mod.compute_ts_own_rank_scores([dict(expr="$close", direction=1)], p)
        self.assertTrue(np.isnan(masked.iloc[182, 0]))
        self.assertTrue(np.isfinite(masked.iloc[183, 0]))

    def test_tranche_netting_rounding_sparse_and_cash_days(self):
        dates = list(pd.date_range("2025-01-03", periods=5))
        daily = {dates[0] - dt.timedelta(days=2): {"A": .1, "B": -.1},
                 dates[0] - dt.timedelta(days=1): {"A": -.1, "C": .1},
                 dates[0]: {"B": .1, "D": -.1}}
        out = mod.build_overlapping_tranche_targets(daily, dates)
        self.assertEqual(out.index.tz, dt.timezone.utc)
        self.assertEqual(out.iloc[0].to_dict(), dict(A=0., B=0., C=.033333, D=-.033333))
        self.assertEqual(out.iloc[1].to_dict(), dict(A=-.05, B=.05, C=.05, D=-.05))
        self.assertEqual(out.iloc[2].to_dict(), dict(A=0., B=.1, C=0., D=-.1))
        self.assertTrue((out.iloc[3:] == 0).all().all())
        self.assertFalse(out.isna().any().any())

    def test_future_changes_cannot_change_scores_or_tranches(self):
        p = synthetic_panels()
        cutoff = p.mask.index[200]
        later = p.mask.index > cutoff
        altered = copy.deepcopy(p)
        for name in ("open", "high", "low", "close", "volume"):
            altered.fields[name].loc[later] *= 1000
        s1 = mod.compute_ts_own_rank_scores(FACTORS, p)
        s2 = mod.compute_ts_own_rank_scores(FACTORS, altered)
        pd.testing.assert_frame_equal(s1.loc[:cutoff], s2.loc[:cutoff])
        dates = list(p.mask.index[190:210])
        daily1 = mod.build_daily_targets(p, ensemble.ensemble_scores(FACTORS, p), dates)
        daily2 = mod.build_daily_targets(altered, ensemble.ensemble_scores(FACTORS, altered), dates)
        t1 = mod.build_overlapping_tranche_targets(daily1["weights"], dates)
        t2 = mod.build_overlapping_tranche_targets(daily2["weights"], dates)
        pd.testing.assert_frame_equal(t1.loc[:str(cutoff.date())], t2.loc[:str(cutoff.date())])


class PlaceboAndEngineTests(unittest.TestCase):
    def test_h1_native_short_guard_can_change_realized_exposure(self):
        # §4.1 freezes the permutation and the native rule, not post-filter
        # exposure. This fixed example catches accidental exposure rematching.
        p = synthetic_panels()
        base = ensemble.ensemble_scores(FACTORS, p)
        h1 = mod.compute_ts_own_rank_scores(FACTORS, p)
        d = p.mask.index[195]
        candidate = mod._target_from_scores(p, h1.loc[d], d)["weights"]
        randomized = mod.h1_placebo_scores(p, base, h1, d, np.random.default_rng(0))
        placebo = mod._target_from_scores(p, randomized, d)["weights"]
        self.assertEqual((len(candidate), len(placebo)), (5, 6))
        self.assertAlmostEqual(sum(abs(w) for w in candidate.values()), .5)
        self.assertAlmostEqual(sum(abs(w) for w in placebo.values()), .6)

    def _synthetic_placebo_context(self):
        p = synthetic_panels()
        splits = [list(p.mask.index[195:203]), list(p.mask.index[208:218])]
        base = ensemble.ensemble_scores(FACTORS, p)
        h1 = mod.compute_ts_own_rank_scores(FACTORS, p)
        bundles = [mod.build_split_targets(p, base, h1, dates) for dates in splits]
        frames = mod.frames_from_panels(p)
        carry = mod.ltw._build_crypto_carry(p)
        bts = mod._run_pair(frames, [b["targets"]["B_S20"] for b in bundles], splits, carry)
        return dict(panels=p, z_base=base, s_ts=h1, frames=frames, carry=carry,
                    splits=splits, bundles=bundles, columns=sorted(frames), base_returns=mod._returns(bts))

    def test_placebo_pool_matches_serial_deterministically(self):
        import io
        ctx = self._synthetic_placebo_context()
        serial = mod.placebo_distributions(ctx, 1, 1)
        with patch("sys.stderr", new_callable=io.StringIO):
            parallel = mod.placebo_distributions(ctx, 1, 2)
        self.assertEqual(serial, parallel)
        for values in parallel.values():
            self.assertEqual(len(values), 1)
            self.assertTrue(np.isfinite(values).all())

    def test_batched_placebo_pools_match_serial_across_multiple_batches(self):
        import io
        ctx = self._synthetic_placebo_context()
        serial = mod.placebo_distributions(ctx, placebo_n=3, workers=1)
        stderr = io.StringIO()
        with patch.object(mod, "PLACEBO_BATCH_PER_WORKER", 1), patch("sys.stderr", stderr):
            batched = mod.placebo_distributions(ctx, placebo_n=3, workers=2)
        self.assertEqual(serial, batched)
        for arm in mod.ARM_SPECS:
            self.assertEqual(len(batched[arm]), 3)
            self.assertTrue(np.isfinite(batched[arm]).all())
        self.assertIn("[placebo] 6/6 draws done", stderr.getvalue())

    def test_h1_placebo_exact_rank_delta_permutation_and_eligibility(self):
        p = synthetic_panels()
        dates = list(p.mask.index[195:205])
        base = p.fields["close"].pct_change(7).rank(axis=1)
        h1 = base.copy()
        for d in dates:
            ordered = list(base.loc[d].sort_values().index)
            h1.loc[d, ordered[:2]] = h1.loc[d, ordered[:2]].to_numpy()[::-1]
        d = dates[0]
        p.mask.loc[d, p.mask.columns[0]] = False
        h1.loc[d, p.mask.columns[1]] = np.nan
        seed = 83
        vol = p.fields["close"].pct_change(fill_method=None).rolling(30).std(ddof=1)
        elig = p.mask.loc[d] & np.isfinite(base.loc[d]) & np.isfinite(h1.loc[d]) & vol.loc[d].gt(0)
        b = base.loc[d, elig].rank(pct=True)
        h = h1.loc[d, elig].rank(pct=True)
        expected = b + np.random.default_rng(seed).permutation((h - b).to_numpy())
        score = mod.h1_placebo_scores(p, base, h1, d, np.random.default_rng(seed))
        pd.testing.assert_series_equal(score, expected)
        self.assertEqual(set(score.index), set(b.index))
        # With all 16 names eligible and the bottom ranks perturbed only locally,
        # the native short guard does not alter the matched sleeve size.
        p.mask.loc[d] = True
        h1.loc[d] = base.loc[d]
        for seed in range(5):
            out = mod.generate_h1_placebo_targets(p, base, h1, dates, np.random.default_rng(seed))
            self.assertEqual(len(out), len(dates[::3]))
            for _, row in out.iterrows():
                self.assertEqual(int((row > 0).sum()), 3)
                self.assertEqual(int((row < 0).sum()), 3)
                self.assertAlmostEqual(float(row.abs().sum()), .6)
        pd.testing.assert_frame_equal(
            mod.generate_h1_placebo_targets(p, base, h1, dates, np.random.default_rng(17)),
            mod.generate_h1_placebo_targets(p, base, h1, dates, np.random.default_rng(17)))

    def test_h2_placebo_preserves_anchors_counts_and_signed_weight_vectors(self):
        dates = list(pd.date_range("2025-01-01", periods=9))
        daily = {d: {"A": .1, "B": .07, "C": -.08, "D": -.09} for d in dates}
        eligible = {d: list("ABCDEFGHIJK") for d in dates}
        anchor = set(dates[2::3])  # Warmup days are non-anchors, too.
        original = copy.deepcopy(daily)
        out = mod.generate_h2_placebo_daily_targets(daily, eligible, anchor, np.random.default_rng(7))
        self.assertEqual(daily, original)
        for d in dates:
            self.assertEqual(sorted(out[d].values()), sorted(daily[d].values()))
            self.assertEqual(len(out[d]), 4)
            if d in anchor:
                self.assertEqual(out[d], daily[d])
        self.assertTrue(any(out[d] != daily[d] for d in dates if d not in anchor))
        self.assertEqual(out, mod.generate_h2_placebo_daily_targets(
            daily, eligible, anchor, np.random.default_rng(7)))
        with self.assertRaises(ValueError):
            mod.generate_h2_placebo_daily_targets(daily, {d: ["A"] for d in dates},
                                                 anchor, np.random.default_rng(7))

    def test_nautilus_end_to_end_three_books(self):
        p = synthetic_panels()
        dates = list(p.mask.index[194:214])
        base = ensemble.ensemble_scores(FACTORS, p)
        h1 = mod.compute_ts_own_rank_scores(FACTORS, p)
        bundle = mod.build_split_targets(p, base, h1, dates)
        frames = mod.frames_from_panels(p)
        carry = mod.ltw._build_crypto_carry(p)
        for name in ("B_S20", "H1", "H2"):
            with self.subTest(name=name):
                targets = bundle["targets"][name]
                self.assertFalse(targets.empty)
                self.assertFalse(targets.isna().any().any())
                result = mod.run_split(frames, targets, dates, carry)
                self.assertEqual(result["engine"], "nautilus_trader")
                self.assertEqual(len(result["equity"]), len(dates))
                self.assertTrue(np.isfinite(result["equity"]).all())
                self.assertGreater(result["equity"].min(), 0)
                self.assertGreater(result["fill_count"], 0)
                self.assertGreater(result["commission"], 0)
                for key in ("total_return", "sharpe", "sortino", "calmar", "max_drawdown"):
                    self.assertTrue(np.isfinite(result["metrics"][key]))
        self.assertEqual(mod.nt_engine.nt_version(), "1.222.0")
        import importlib.metadata
        self.assertEqual(importlib.metadata.version("quantstats"), "0.0.86")

    def test_pair_statistics_daily_weekly_and_nw3(self):
        dates = pd.date_range("2025-01-01", periods=56, tz="UTC")
        values = np.random.default_rng(3).normal(.001, .002, 56)
        v, h = pd.Series(values[:28], index=dates[:28]), pd.Series(values[28:], index=dates[28:])
        got = mod.paired_statistics(v, h, v * 0., h * 0.)
        self.assertAlmostEqual(got["z_stat"], values.mean() / (values.std(ddof=1) / np.sqrt(56)))
        weekly = mod.incremental_filter.weekly_statistics(list(zip(dates.to_pydatetime(), values)))
        self.assertAlmostEqual(got["z_week"], values.mean() / weekly["se"])
        nw = mod.ltw.newey_west_ols(values, np.ones((56, 1)), lags=3)
        self.assertAlmostEqual(got["z_nw3"], nw["t"][0])
        self.assertAlmostEqual(got["mean_delta_daily_bps"], values.mean() * 1e4)
        with self.assertRaises(ValueError):
            mod.paired_statistics(v, h, v.iloc[1:], h * 0.)


class StudyAndGovernanceTests(unittest.TestCase):
    def test_nas_parity_uses_only_mocked_source_and_reports_missing_symbols(self):
        p = synthetic_panels()
        base = ensemble.ensemble_scores(FACTORS, p)
        h1 = mod.compute_ts_own_rank_scores(FACTORS, p)
        splits = [list(p.mask.index[195:203]), list(p.mask.index[208:218])]
        bundles = [mod.build_split_targets(p, base, h1, dates) for dates in splits]
        frames = mod.frames_from_panels(p)
        carry = mod.ltw._build_crypto_carry(p)
        with patch.object(mod.ltw, "_fetch_nas_crypto_frames", return_value=(frames, pd.DataFrame())):
            got = mod._nas_parity(frames, splits, bundles, carry)
        self.assertEqual(got["status"], "ok")
        self.assertFalse(got["counts_toward_k"])
        for book in got["books"].values():
            self.assertEqual(book["local"], book["nas"])
        with patch.object(mod.ltw, "_fetch_nas_crypto_frames", return_value=({}, pd.DataFrame())):
            self.assertEqual(mod._nas_parity(frames, splits, bundles, carry)["status"], "invalid")

    def test_native_failure_is_invalid_and_cannot_be_written(self):
        p = synthetic_panels()
        with patch.object(mod.panel, "load_panels", return_value=p), \
                patch.object(mod, "FROZEN_SNAPSHOT", snapshot_signature(p)), \
                patch.object(mod, "load_frozen_factors", return_value=FACTORS), \
                patch.object(mod.nt_engine, "run_portfolio", side_effect=RuntimeError("engine failed")), \
                patch.object(mod.evolution_ledger, "append_event", side_effect=AssertionError("ledger forbidden")):
            got = mod.run_study(placebo_n=0, workers=1)
        for arm in got["arms"].values():
            self.assertEqual(arm["verdict"], "invalid")
            self.assertFalse(arm["counts_toward_k"])
        self.assertIn("engine failed", str(got["backtest_errors"]))

    def test_frozen_factor_loader_selects_h3_and_rejects_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zoo = {"factors": FACTORS + [dict(FACTORS[0], horizon=7, expr="$open")]}
            documents = {"zoo.json": zoo, "ensemble.json": {"horizons": {"3": {"factor_ids": ["a", "b"]}}}}
            hashes = {}
            import json
            for name, doc in documents.items():
                raw = json.dumps(doc).encode()
                (root / name).write_bytes(raw)
                hashes[name] = hashlib.sha256(raw).hexdigest()
            with patch.object(mod, "ARTIFACT_SHA256", hashes):
                self.assertEqual(mod.load_frozen_factors(root), FACTORS)
                (root / "zoo.json").write_text("changed")
                with self.assertRaises(ValueError):
                    mod.load_frozen_factors(root)

    def test_synthetic_run_study_and_default_off_nas(self):
        p = synthetic_panels()
        original = mod.nt_engine.run_portfolio
        with patch.object(mod.panel, "load_panels", return_value=p), \
                patch.object(mod, "FROZEN_SNAPSHOT", snapshot_signature(p)), \
                patch.object(mod, "load_frozen_factors", return_value=FACTORS), \
                patch.object(mod.ltw, "_fetch_nas_crypto_frames", side_effect=AssertionError("NAS forbidden")), \
                patch.object(mod.nt_engine, "run_portfolio", wraps=original) as native:
            result = mod.run_study(placebo_n=1, workers=1)
        self.assertEqual(result["prereg_sha256"], mod.PREREG_SHA256)
        self.assertFalse(result["nas_parity"]["enabled"])
        self.assertEqual(result["windows"]["holdout"][1], str(p.mask.index[-2].date()))
        self.assertEqual(set(result["arms"]), {"H1", "H2"})
        self.assertEqual(set(result["diagnostics"]["anchor_phases"]["phases"]), {"0", "1", "2"})
        self.assertEqual(set(result["diagnostics"]["overlays"]), {"ALL4_live_paper", "ALL4_minus_vol_adaptive"})
        for arm, k in (("H1", 17), ("H2", 18)):
            self.assertEqual(result["arms"][arm]["planned_k"], k)
            self.assertEqual(result["arms"][arm]["placebo"]["n"], 1)
            for name in ("z_stat", "z_week", "z_nw3", "mean_delta_daily_bps", "val_delta_daily_bps", "ho_delta_daily_bps"):
                self.assertIn(name, result["arms"][arm]["paired"])
        for call in native.call_args_list:
            opts = call.kwargs
            self.assertEqual((opts["market"], opts["initial_capital"], opts["execution"]),
                             ("crypto", 100000., "next_open"))
            self.assertEqual((opts["commission"], opts["slippage"], opts["periods_per_year"]), (.0005, .0003, 365))
            self.assertEqual(opts["risk_overlay"].long_stop_pct, .2)
            self.assertEqual(opts["risk_overlay"].short_stop_pct, .2)

    def test_snapshot_drift_rejected_before_backtesting(self):
        with patch.object(mod.panel, "load_panels", return_value=synthetic_panels()), \
                patch.object(mod, "load_frozen_factors", return_value=FACTORS), \
                patch.object(mod.nt_engine, "run_portfolio", side_effect=AssertionError("backtest forbidden")):
            with self.assertRaisesRegex(ValueError, "Frozen snapshot"):
                mod.run_study(placebo_n=0, workers=1)

    def test_entry_sha_check_precedes_any_data_access_and_budget_guard(self):
        with patch.object(mod, "verify_prereg", side_effect=ValueError("tampered")), \
                patch.object(mod.panel, "load_panels", side_effect=AssertionError("data accessed")):
            with self.assertRaisesRegex(ValueError, "tampered"):
                mod.run_study()
        with self.assertRaises(ValueError):
            mod.run_study(placebo_n=199, write_ledger=True)

    def test_invalid_identical_targets_and_split_metric_escalation(self):
        p = synthetic_panels()
        dates = list(p.mask.index[194:214])
        bundle = mod.build_split_targets(p, ensemble.ensemble_scores(FACTORS, p),
                                         mod.compute_ts_own_rank_scores(FACTORS, p), dates)
        targets = [bundle["targets"]["B_S20"]] * 2
        invalid = mod.evaluate_arm("H1", None, None, targets, targets, [])
        self.assertEqual(invalid["verdict"], "invalid")
        self.assertFalse(invalid["counts_toward_k"])
        self.assertTrue(mod.needs_replan(dict(z_stat=1.1, z_week=.9)))
        self.assertFalse(mod.needs_replan(dict(z_stat=.9, z_week=.1)))

    def test_sequential_ledger_records_exact_k_and_statistics(self):
        import json
        paired = dict(z_stat=1.2, z_week=1.1, z_nw3=1.05, mean_delta_raw=.001,
                      val_delta_raw=.002, ho_delta_raw=.0005, n_days=50)
        result = {"arms": {arm: dict(verdict="screen_pass", counts_toward_k=True,
                    paired=paired, placebo=dict(n=200, percentile=.95), requires_replan=False,
                    candidate={"combined": dict(sharpe=1., max_drawdown=-.1)}) for arm in ("H1", "H2")},
                  "baseline": {"combined": dict(sharpe=.5, max_drawdown=-.2)}}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.jsonl"
            path.write_text("".join(json.dumps(dict(track="fq_crypto", stage="S1", verdict="fail")) + "\n" for _ in range(16)))
            with patch.object(mod, "LEDGER", path):
                written = mod.write_ledger_results(result)
            self.assertEqual([r["K"] for r in written], [17, 18])
            self.assertEqual([r["change_type"] for r in written], ["E", "C"])
            self.assertEqual([r["preregistered_K"] for r in written], [17, 18])
            self.assertEqual([r["idea_id"] for r in written], [mod.ARM_SPECS[a][2] for a in ("H1", "H2")])
            for row in written:
                self.assertEqual(row["z_week"], paired["z_week"])
                self.assertEqual(row["daily_z"], paired["z_stat"])
                self.assertEqual(row["stage"], "S1")
            before = path.read_bytes()
            with patch.object(mod, "LEDGER", path), self.assertRaises(ValueError):
                mod.write_ledger_results(result)
            self.assertEqual(path.read_bytes(), before)
            bad = copy.deepcopy(result)
            bad["arms"]["H2"]["verdict"] = "invalid"
            with patch.object(mod, "LEDGER", path), self.assertRaises(ValueError):
                mod.write_ledger_results(bad)
            self.assertEqual(path.read_bytes(), before)

    def test_cli_defaults_and_flags(self):
        import io
        import json
        with patch.object(mod, "run_study", return_value={"ok": True}) as run, \
                patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(mod.main([]), 0)
            run.assert_called_once_with(placebo_n=200, workers=6, write_ledger=False, nas_parity=False)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "out.json"
            with patch.object(mod, "run_study", return_value={"ok": True}) as run, \
                    patch("sys.stdout", new_callable=io.StringIO):
                mod.main(["--placebo-n", "3", "--workers", "1", "--nas-parity", "--out", str(dest)])
            self.assertEqual(json.loads(dest.read_text()), {"ok": True})
            self.assertTrue(run.call_args.kwargs["nas_parity"])
        with patch.object(mod, "run_study", return_value={"requires_replan": True}), \
                patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(mod.main([]), 2)
        with patch.object(mod, "run_study", return_value={"arms": {"H1": {"verdict": "invalid"}}}), \
                patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(mod.main([]), 1)


if __name__ == "__main__":
    unittest.main()
