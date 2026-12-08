"""Unit tests for causal train-only arithmetic net-Sharpe + convexity factor selector."""
from __future__ import annotations

import unittest
from types import SimpleNamespace

import numpy as np
import pandas as pd

from scripts.factor_mining import arith_selector
from scripts.factor_mining.config import MARKETS
from scripts.factor_mining.panel import forward_target, make_splits


class TestArithSelector(unittest.TestCase):
    def test_selects_high_sortino_rejects_short_blowup_and_deduplicates_clones(self):
        dates = pd.date_range("2022-01-01", periods=900, freq="D")
        syms = [f"C{i:02d}" for i in range(15)]
        rng = np.random.default_rng(20261205)

        # Synthetic close returns
        rets = pd.DataFrame(rng.normal(0.0, 0.015, size=(900, 15)), index=dates, columns=syms)
        close = 100.0 * np.exp(rets.cumsum())
        funding = pd.DataFrame(0.0001, index=dates, columns=syms)
        mask = pd.DataFrame(True, index=dates, columns=syms)
        panels = SimpleNamespace(
            fields={"open": close, "close": close, "funding": funding},
            mask=mask,
            windows=None,
            benchmark_open=None,
        )
        cfg = dict(MARKETS["crypto"], horizons=[3], min_names=6)
        splits = {3: make_splits(dates, h=3, windows=None)}
        excess, raw = forward_target(panels, 3)

        # Build causal forward raw truth ONLY on train rows to construct contrasting synthetic signals
        train_idx = splits[3]["train"]
        # f_good: positively aligns with train returns cleanly
        v_good = raw.shift(0).fillna(0.0) + pd.DataFrame(rng.normal(0, 0.008, (900, 15)), index=dates, columns=syms)
        # f_clone: correlated with f_good but noisier (lower Sortino, must be deduplicated)
        v_clone = v_good + pd.DataFrame(rng.normal(0, 0.015, (900, 15)), index=dates, columns=syms)
        # f_toxic: inverse signal (negative net Sharpe)
        v_toxic = -v_good
        # f_orth: orthogonal noisy factor that predicts a separate component we embed in synthetic returns?
        # Even simpler: verify f_good kept, f_clone deduplicated, f_toxic rejected!
        values_cache = {"f_good": v_good, "f_clone": v_clone, "f_toxic": v_toxic}
        factors = [
            {
                "id": "f_toxic", "expr": "$close", "horizon": 3, "status": "accepted", "direction": 1,
                "train": {"t": 8.0, "ls_sharpe": 0.1},
            },
            {
                "id": "f_good", "expr": "$close", "horizon": 3, "status": "candidate", "direction": 1,
                "train": {"t": 5.5, "ls_sharpe": 2.0},
            },
            {
                "id": "f_clone", "expr": "$close", "horizon": 3, "status": "accepted", "direction": 1,
                "train": {"t": 5.0, "ls_sharpe": 1.9},
            },
            {
                "id": "f_rejected_by_ic", "expr": "$close", "horizon": 3, "status": "rejected", "direction": 1,
                "train": {"t": 1.0, "ls_sharpe": 5.0},
            },
        ]

        selected, diagnostics = arith_selector.select_arith_factors(
            factors, panels, raw, splits[3]["train"], h=3, cfg=cfg,
            values_cache=values_cache, pool_limit=10, max_factors=5,
            min_net_sharpe=0.5, min_sortino=0.6, min_cvar5=-0.12, max_corr=0.50,
        )
        ids = [f["id"] for f in selected]
        self.assertEqual(ids, ["f_good"])
        self.assertEqual(diagnostics["rejected_train_ic_pool"], 1)
        self.assertIn("f_toxic", diagnostics["filtered_out"])
        self.assertIn("f_clone", diagnostics["dedup_dropped"])

    def test_strictly_ignores_val_returns_and_val_status(self):
        # Verify val-segment poisoning cannot alter selection
        dates = pd.date_range("2022-01-01", periods=900, freq="D")
        syms = [f"S{i:02d}" for i in range(15)]
        rng = np.random.default_rng(7)
        rets = pd.DataFrame(rng.normal(0.0, 0.015, size=(900, 15)), index=dates, columns=syms)
        close = 100.0 * np.exp(rets.cumsum())
        mask = pd.DataFrame(True, index=dates, columns=syms)
        panels = SimpleNamespace(fields={"open": close, "close": close}, mask=mask, windows=None, benchmark_open=None)
        cfg = dict(MARKETS["crypto"], horizons=[3], min_names=6)
        splits = {3: make_splits(dates, h=3, windows=None)}
        _, raw = forward_target(panels, 3)

        val_mask = splits[3]["val"]
        v1 = raw.fillna(0.0) + pd.DataFrame(rng.normal(0, 0.012, (900, 15)), index=dates, columns=syms)
        v1_poisoned = v1.copy()
        v1_poisoned.loc[val_mask] = -999.0  # Poison val rows violently

        factors = [
            {"id": "f1", "expr": "$close", "horizon": 3, "status": "candidate", "direction": 1, "train": {"t": 5.0, "ls_sharpe": 1.0}},
        ]
        sel_a, diag_a = arith_selector.select_arith_factors(
            factors, panels, raw, splits[3]["train"], h=3, cfg=cfg,
            values_cache={"f1": v1}, min_net_sharpe=0.3, min_sortino=0.3, min_cvar5=-0.20,
        )
        sel_b, diag_b = arith_selector.select_arith_factors(
            factors, panels, raw, splits[3]["train"], h=3, cfg=cfg,
            values_cache={"f1": v1_poisoned}, min_net_sharpe=0.3, min_sortino=0.3, min_cvar5=-0.20,
        )
        self.assertEqual(sel_a, sel_b)
        self.assertEqual(diag_a["metrics"], diag_b["metrics"])


if __name__ == "__main__":
    unittest.main()
