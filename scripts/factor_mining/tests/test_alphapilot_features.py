"""Unit tests for strictly PIT-causal AlphaPilot US event & crypto OI/spot features."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from scripts.factor_mining import alphapilot_data, qlib_kernel


class TestAlphaPilotFeatures(unittest.TestCase):
    def test_us_events_strict_pit_causality_and_subsets(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ap_dir = Path(td)
            (ap_dir / "events" / "1d" / "us").mkdir(parents=True)
            (ap_dir / "earnings").mkdir(parents=True)

            dates = pd.date_range("2025-01-02", periods=90, freq="B")
            syms = ["AAPL", "MSFT", "NVDA"]
            rng = np.random.default_rng(20261218)
            close = pd.DataFrame(
                100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.015, size=(len(dates), len(syms))), axis=0)),
                index=dates, columns=syms,
            )
            fields = {"open": close, "high": close * 1.01, "low": close * 0.99, "close": close, "volume": close * 1000.0}

            # Synthetic events/1d/us (available at date t) and earnings/us (shifted +1d)
            ev_rows = []
            ea_rows = []
            for s_i, s in enumerate(syms):
                ev_rows.append({
                    "datetime": pd.Timestamp("2025-01-15"),
                    "coin": s,
                    "eps_surprise": 0.05 * (s_i + 1),
                    "dividend_ttm": 1.0 + s_i,
                    "insider_buy_90d": 1e5 * (s_i + 1),
                    "insider_sell_90d": 5e5,
                })
                ev_rows.append({
                    "datetime": pd.Timestamp("2025-04-15"),
                    "coin": s,
                    "eps_surprise": -0.08,
                    "dividend_ttm": 1.1 + s_i,
                    "insider_buy_90d": 2e5,
                    "insider_sell_90d": 1e6,
                })
                ea_rows.append({"date": "2025-01-14", "symbol": s, "eps": 2.1, "eps_consensus": 2.0, "analysts": 10.0})
                ea_rows.append({"date": "2025-04-14", "symbol": s, "eps": 1.8, "eps_consensus": 2.0, "analysts": 10.0})

            pd.DataFrame(ev_rows).to_parquet(ap_dir / "events" / "1d" / "us" / "2025.parquet", index=False)
            pd.DataFrame(ea_rows).to_parquet(ap_dir / "earnings" / "us.parquet", index=False)

            f4 = qlib_kernel.compute_us_ap_events_features(fields, subset="us_sue4", ap_dir=ap_dir)
            f7 = qlib_kernel.compute_us_ap_events_features(fields, subset="us_events7", ap_dir=ap_dir)
            self.assertEqual(set(f4.keys()), set(qlib_kernel.AP_US_EVENTS_SUBSETS["us_sue4"]))
            self.assertEqual(set(f7.keys()), set(qlib_kernel.AP_US_EVENTS_SUBSETS["us_events7"]))
            self.assertEqual(len(f4), 4)
            self.assertEqual(len(f7), 7)

            # Before 2025-01-15, eps_surprise must be NaN (strict zero lookahead!)
            pre = f7["AP_EPS_SURP"].loc[:"2025-01-14"]
            self.assertTrue(pre.isna().all().all())

            # Perturb the April 15 event heavily; all rows strictly before April 15 must be identical
            ev_rows2 = [dict(r) for r in ev_rows]
            for r in ev_rows2:
                if r["datetime"] == pd.Timestamp("2025-04-15"):
                    r["eps_surprise"] = 0.99
                    r["insider_buy_90d"] = 9e8
            pd.DataFrame(ev_rows2).to_parquet(ap_dir / "events" / "1d" / "us" / "2025.parquet", index=False)
            f7_pert = qlib_kernel.compute_us_ap_events_features(fields, subset="us_events7", ap_dir=ap_dir)
            for name in f7:
                pd.testing.assert_frame_equal(
                    f7[name].loc[:"2025-04-14"],
                    f7_pert[name].loc[:"2025-04-14"],
                    check_exact=False, rtol=1e-12, atol=1e-12,
                )

    def test_crypto_ap_features_causality_and_1000x_mapping(self) -> None:
        self.assertEqual(alphapilot_data._crypto_symbol_to_ap_coin("BTCUSDT"), ("BTC", 1.0))
        self.assertEqual(alphapilot_data._crypto_symbol_to_ap_coin("1000PEPEUSDT"), ("PEPE", 1000.0))

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dates = pd.date_range("2025-01-01", periods=60, freq="D")
            syms = ["BTCUSDT", "1000PEPEUSDT"]
            rng = np.random.default_rng(20261218)
            close = pd.DataFrame(
                100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.02, size=(len(dates), len(syms))), axis=0)),
                index=dates, columns=syms,
            )
            vol = pd.DataFrame(rng.uniform(1e5, 5e5, size=close.shape), index=dates, columns=syms)
            fields = {"open": close, "high": close * 1.02, "low": close * 0.98, "close": close, "volume": vol, "vwap": close}

            alt_root = root / "crypto" / "alt_daily"
            for f in alphapilot_data.AP_CRYPTO_ALT_FIELDS:
                (alt_root / f).mkdir(parents=True, exist_ok=True)
            for s in syms:
                oi = rng.uniform(1e6, 5e6, size=len(dates))
                tpr = rng.uniform(0.8, 2.0, size=len(dates))
                ar = rng.uniform(0.8, 2.5, size=len(dates))
                sc = close[s].to_numpy() * rng.uniform(0.998, 1.002, size=len(dates))
                sv = vol[s].to_numpy() * rng.uniform(0.3, 1.5, size=len(dates))
                stbv = sv * rng.uniform(0.4, 0.6, size=len(dates))
                for fname, arr in (
                    ("ap_open_interest", oi),
                    ("ap_top_position_ratio", tpr),
                    ("ap_account_ratio", ar),
                    ("ap_spot_close", sc),
                    ("ap_spot_volume", sv),
                    ("ap_spot_taker_buy_volume", stbv),
                ):
                    rows = [[d.strftime("%Y-%m-%d"), float(v)] for d, v in zip(dates, arr)]
                    (alt_root / fname / f"{s}.json").write_text(json.dumps(rows), encoding="utf-8")

            f7 = qlib_kernel.compute_crypto_ap_features(fields, root, subset="crypto_oi7")
            f11 = qlib_kernel.compute_crypto_ap_features(fields, root, subset="crypto_oi_spot11")
            self.assertEqual(len(f7), 7)
            self.assertEqual(len(f11), 11)

            # Perturb last 10 days -> first 50 days must be strictly unchanged
            cutoff = 50
            for s in syms:
                for fname in alphapilot_data.AP_CRYPTO_ALT_FIELDS:
                    p = alt_root / fname / f"{s}.json"
                    rows = json.loads(p.read_text(encoding="utf-8"))
                    for i in range(cutoff, len(rows)):
                        rows[i][1] *= 3.0
                    p.write_text(json.dumps(rows), encoding="utf-8")
            f11_pert = qlib_kernel.compute_crypto_ap_features(fields, root, subset="crypto_oi_spot11")
            for name in f11:
                pd.testing.assert_frame_equal(
                    f11[name].iloc[:cutoff],
                    f11_pert[name].iloc[:cutoff],
                    check_exact=False, rtol=1e-12, atol=1e-12,
                )


if __name__ == "__main__":
    unittest.main()
