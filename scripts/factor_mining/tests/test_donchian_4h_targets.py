"""Unit tests for scripts.factor_mining.donchian_4h_targets."""
from __future__ import annotations

import datetime as dt
import unittest

import numpy as np
import pandas as pd

from scripts.factor_mining import donchian_4h_targets as d4


def _make_4h_df(closes: list[float], *, spread: float = 0.002, start: str = "2026-01-01") -> pd.DataFrame:
    idx = pd.date_range(start=start, periods=len(closes), freq="4h", tz="UTC")
    arr = np.asarray(closes, dtype=float)
    return pd.DataFrame(
        {
            "open": arr,
            "high": arr * (1.0 + spread),
            "low": arr * (1.0 - spread),
            "close": arr,
            "volume": np.full(len(arr), 1000.0),
        },
        index=idx,
    )


class Donchian4hTargetsTests(unittest.TestCase):
    def test_breakout_entry_and_breakdown_exit_causal(self) -> None:
        # 200 flat-ish bars, sharp breakout at bar 200, then breakdown at bar 230.
        closes = [100.0 + (0.05 if i % 2 == 0 else -0.05) for i in range(200)]
        closes += [105.0 + i * 0.2 for i in range(30)]
        closes += [80.0] * 10
        df = _make_4h_df(closes, spread=0.001)

        w_df, state = d4.compute_donchian_4h_vol_history({"BTCUSDT": df}, vol_target_ann=0.25)
        self.assertIsNotNone(state)
        self.assertEqual(float(w_df.iloc[199]["BTCUSDT"]), 0.0)
        self.assertGreater(float(w_df.iloc[200]["BTCUSDT"]), 0.0)
        self.assertEqual(float(w_df.iloc[230]["BTCUSDT"]), 0.0)
        self.assertEqual(state["weights"], {})
        self.assertEqual(state["signals"]["BTCUSDT"], 0)

    def test_vol_scaling_clamps_high_and_low_vol(self) -> None:
        # High-vol series alternates +-5% every bar -> ann_vol >> 0.25 -> clamped to 0.25
        hi = [100.0 * (1.05 if i % 2 == 0 else 0.95) for i in range(200)]
        hi += [130.0] * 5
        # Low-vol series tiny oscillation -> ann_vol << 0.25 -> clamped to 1.0
        lo = [100.0 * (1.0005 if i % 2 == 0 else 0.9995) for i in range(200)]
        lo += [102.0] * 5

        _, st = d4.compute_donchian_4h_vol_history(
            {"BTCUSDT": _make_4h_df(lo, spread=0.0002), "ETHUSDT": _make_4h_df(hi, spread=0.0002)},
            vol_target_ann=0.25,
        )
        self.assertIsNotNone(st)
        self.assertAlmostEqual(st["vol_scales"]["BTCUSDT"], 1.0, places=6)
        self.assertAlmostEqual(st["vol_scales"]["ETHUSDT"], 0.25, places=6)
        self.assertAlmostEqual(st["weights"]["BTCUSDT"], 0.50, places=6)
        self.assertAlmostEqual(st["weights"]["ETHUSDT"], 0.125, places=6)

    def test_anti_churn_locks_weights_between_flips_and_42_bar_refresh(self) -> None:
        closes = [100.0 + (0.01 if i % 2 == 0 else -0.01) for i in range(185)]
        closes += [105.0]  # bar 185: breakout flips state 0->1 (triggers lock)
        # Keep gently rising above lower channel with varying vol for 40 bars
        for j in range(1, 41):
            closes.append(105.0 + (0.8 if j % 2 == 0 else -0.3) + j * 0.1)
        df = _make_4h_df(closes, spread=0.001)

        w_df, _ = d4.compute_donchian_4h_vol_history({"BTCUSDT": df}, vol_target_ann=0.25, rebal_bars=42)
        entry_w = float(w_df.iloc[185]["BTCUSDT"])
        self.assertGreater(entry_w, 0.0)
        # Weights stay strictly identical across bars 185..205 (no flip, no 42-bar refresh boundary)
        slice_vals = w_df.iloc[185:206]["BTCUSDT"].to_numpy()
        # Even if a scheduled multiple of 42 happens to sit inside 185..205, at most 1 refresh occurs
        unique_cnt = len(set(round(float(x), 8) for x in slice_vals))
        self.assertLessEqual(unique_cnt, 2)
        # Check exact flat hold on consecutive non-multiple bars
        self.assertEqual(float(w_df.iloc[186]["BTCUSDT"]), float(w_df.iloc[185]["BTCUSDT"]))

    def test_build_targets_schema_and_flat_empty_weights(self) -> None:
        closes = [100.0 + (0.05 if i % 2 == 0 else -0.05) for i in range(210)]
        df = _make_4h_df(closes, spread=0.002, start="2026-11-01")
        doc = d4.build_targets(
            vol_target_ann=0.25,
            frames_4h={"BTCUSDT": df, "ETHUSDT": df},
            sources_used={"BTCUSDT": "test", "ETHUSDT": "test"},
            now=dt.datetime(2026, 12, 6, 1, 0, tzinfo=dt.timezone.utc),
        )
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["market"], "crypto")
        self.assertEqual(doc["status"], "ok")
        self.assertEqual(doc["horizon"], 1)
        self.assertEqual(doc["weights"], {})
        self.assertRegex(doc["as_of"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertRegex(doc["run_id"], r"^donchian-4h-vol25-\d{4}-\d{2}-\d{2}T\d{2}:00Z$")
        self.assertEqual(doc["diagnostics"]["gross_exposure"], 0.0)


if __name__ == "__main__":
    unittest.main()
