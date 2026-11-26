"""Synthetic-only tests for the frozen YAML H1/H2 S1 experiment."""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
from pathlib import Path
import tempfile
import unittest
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


FACTORS = [dict(id="a", horizon=3, expr="$close", direction=-1),
           dict(id="b", horizon=3, expr="$close / Ref($close, 7)", direction=-1)]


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


if __name__ == "__main__":
    unittest.main()
