"""Unit tests for Crypto Multi-Engine & Weekend 38h S1 Study."""
from __future__ import annotations

import json
import unittest

import numpy as np
import pandas as pd

from scripts.backtest import crypto_multi_engine_weekend_s1_study as mod


class CryptoMultiEngineWeekendStudyTests(unittest.TestCase):
    def test_guard_prereg_matches_frozen_sha(self) -> None:
        self.assertEqual(mod.guard_prereg(), mod.PREREG_SHA256)

    def test_ema_cta_targets_symmetry_and_caps(self) -> None:
        dates = pd.date_range("2025-01-01", periods=100, freq="1D")
        data = {}
        for idx, sym in enumerate(mod.MAJORS):
            drift = 0.012 if idx < 5 else -0.012
            data[sym] = 100.0 * np.exp(np.arange(100) * drift)
        close_1d = pd.DataFrame(data, index=dates)

        targets = mod._build_ema_cta_targets(close_1d, list(dates[-20:]))
        self.assertFalse(targets.empty)
        last_row = targets.iloc[-1]
        for sym in mod.MAJORS[:5]:
            self.assertGreater(float(last_row[sym]), 0.0)
        for sym in mod.MAJORS[5:]:
            self.assertLess(float(last_row[sym]), 0.0)
        self.assertLessEqual(float(last_row.abs().max()), 0.20 + 1e-6)
        self.assertLessEqual(float(last_row.abs().sum()), 1.0 + 1e-6)

        placebo = mod._build_ema_cta_targets(
            close_1d,
            list(dates[-40:]),
            rng=np.random.default_rng(7),
        )
        self.assertFalse(placebo.empty)
        self.assertLessEqual(float(placebo.abs().max().max()), 0.20 + 1e-6)

    def test_weekend_1h_targets_window_and_flatten(self) -> None:
        # Start Mon 2025-05-05 00:00 UTC through Mon 2025-05-12 23:00 UTC (8 full days)
        hours = pd.date_range("2025-05-05 00:00:00", "2025-05-12 23:00:00", freq="1h", tz="UTC")
        frames_1h: dict[str, pd.DataFrame] = {}
        n_h = len(hours)
        base = np.full(n_h, 100.0)
        for idx, sym in enumerate(mod.MAJORS):
            c = base.copy()
            # Mild weekday oscillation so rolling 72h std is well-defined and non-trivial
            c += 0.2 * np.sin(np.arange(n_h) / 3.0 + idx)
            # Inject strong cross-sectional dislocation across Fri night .. Sun midday
            mask = hours >= pd.Timestamp("2025-05-09 18:00:00", tz="UTC")
            if idx in (0, 1):
                c[mask] *= 0.85
            elif idx in (8, 9):
                c[mask] *= 1.18
            frames_1h[sym] = pd.DataFrame(
                {
                    "open": c,
                    "high": c * 1.001,
                    "low": c * 0.999,
                    "close": c,
                    "volume": np.full(n_h, 1000.0),
                },
                index=hours,
            )

        targets, diag = mod._build_weekend_1h_targets(frames_1h, "2025-05-05", "2025-05-12")
        self.assertGreater(diag["active_weekend_slots"], 0)
        self.assertFalse(targets.empty)

        for ts in targets.index:
            wd, hr = int(ts.weekday()), int(ts.hour)
            self.assertIn(wd, (5, 6))
            if wd == 6 and hr == 13:
                self.assertAlmostEqual(float(targets.loc[ts].abs().sum()), 0.0, places=9)

        # Verify Sat 00:00 UTC picks oversold majors 0,1 (+0.25) and overbought 8,9 (-0.25)
        sat0 = pd.Timestamp("2025-05-10 00:00:00", tz="UTC")
        self.assertIn(sat0, targets.index)
        self.assertAlmostEqual(float(targets.loc[sat0, mod.MAJORS[0]]), 0.25, places=6)
        self.assertAlmostEqual(float(targets.loc[sat0, mod.MAJORS[1]]), 0.25, places=6)
        self.assertAlmostEqual(float(targets.loc[sat0, mod.MAJORS[8]]), -0.25, places=6)
        self.assertAlmostEqual(float(targets.loc[sat0, mod.MAJORS[9]]), -0.25, places=6)

        # Strict flatten at Sun 13:00 UTC (executes at Sun 14:00 next_open)
        sun13 = pd.Timestamp("2025-05-11 13:00:00", tz="UTC")
        self.assertIn(sun13, targets.index)
        self.assertAlmostEqual(float(targets.loc[sun13].abs().sum()), 0.0, places=9)

        placebo, p_diag = mod._build_weekend_1h_targets(
            frames_1h,
            "2025-05-05",
            "2025-05-12",
            rng=np.random.default_rng(99),
        )
        self.assertEqual(p_diag["active_weekend_slots"], diag["active_weekend_slots"])
        self.assertEqual(len(placebo.index), len(targets.index))

    def test_weekday_weekend_diag_splits_days_accurately(self) -> None:
        dates = pd.date_range("2025-05-04", "2025-05-18", freq="1D", tz="UTC")
        vals = [100_000.0]
        for d in dates[1:]:
            r = -0.01 if d.weekday() >= 5 else 0.01
            vals.append(vals[-1] * (1.0 + r))
        eq = pd.Series(vals, index=dates)

        diag = mod._weekday_weekend_diag(eq)
        wk = diag["weekday_mon_fri"]
        we = diag["weekend_sat_sun"]
        self.assertEqual(wk["n_days"], 10)
        self.assertEqual(we["n_days"], 4)
        self.assertAlmostEqual(wk["mean_bps"], 100.0, places=2)
        self.assertAlmostEqual(we["mean_bps"], -100.0, places=2)
        self.assertEqual(wk["win_rate"], 1.0)
        self.assertEqual(we["win_rate"], 0.0)

    def test_ledger_has_sequential_k_and_no_duplicate_keys(self) -> None:
        self.assertTrue(mod.LEDGER.exists())
        events = [
            json.loads(line)
            for line in mod.LEDGER.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        dedupe_keys = [e["dedupe_key"] for e in events if "dedupe_key" in e]
        self.assertEqual(len(dedupe_keys), len(set(dedupe_keys)))

        fq_crypto_ks = [
            e["K"]
            for e in events
            if e.get("track") == "fq_crypto" and e.get("counts_toward_k") is True
        ]
        self.assertEqual(fq_crypto_ks, list(range(1, len(fq_crypto_ks) + 1)))

        by_idea = {e.get("idea_id"): e for e in events}
        for idea_id, expected_k in (
            ("fq-crypto-ema6-60-blend-v1", 33),
            ("fq-crypto-weekend38h-blend-v1", 34),
            ("fq-crypto-multi-engine-3way-v1", 35),
        ):
            ev = by_idea[idea_id]
            self.assertEqual(ev["K"], expected_k)
            self.assertEqual(ev["verdict"], "partial")
            self.assertEqual(ev["prereg_sha256"], mod.PREREG_SHA256)

    def test_pack_metrics_maps_cagr_to_annual_return(self) -> None:
        packed = mod._pack_metrics(
            {
                "total_return": 0.12,
                "cagr": 0.2345678,
                "sharpe": 1.25,
                "calmar": 2.1,
                "max_drawdown": -0.05,
            }
        )
        self.assertAlmostEqual(packed["annual_return"], 0.234568, places=6)
        self.assertAlmostEqual(packed["total_return"], 0.12, places=6)


if __name__ == "__main__":
    unittest.main()
