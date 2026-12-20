"""Unit tests for causal crypto order-flow & trade-intensity microstructure features."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from scripts.factor_mining import qlib_kernel


def _make_synthetic_crypto_env(tmpdir: Path, n_days: int = 80, n_syms: int = 4) -> tuple[dict[str, pd.DataFrame], list[str]]:
    dates = pd.date_range("2025-01-01", periods=n_days, freq="D")
    syms = [f"COIN{i}USDT" for i in range(n_syms)]
    rng = np.random.default_rng(20261217)

    close = pd.DataFrame(
        100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.02, size=(n_days, n_syms)), axis=0)),
        index=dates, columns=syms,
    )
    high = close * 1.02
    low = close * 0.98
    volume = pd.DataFrame(rng.uniform(1e5, 1e6, size=(n_days, n_syms)), index=dates, columns=syms)
    vwap = close * 1.001

    alt_root = tmpdir / "crypto" / "alt_daily"
    for f in ("taker_buy_volume", "taker_buy_quote_volume", "trade_count"):
        (alt_root / f).mkdir(parents=True, exist_ok=True)

    for s in syms:
        tbr = rng.uniform(0.35, 0.65, size=n_days)
        tbv = volume[s].to_numpy() * tbr
        tbqv = tbv * vwap[s].to_numpy()
        cnt = rng.integers(500, 5000, size=n_days).astype(float)
        for fname, arr in (
            ("taker_buy_volume", tbv),
            ("taker_buy_quote_volume", tbqv),
            ("trade_count", cnt),
        ):
            rows = [[d.strftime("%Y-%m-%d"), float(v)] for d, v in zip(dates, arr)]
            (alt_root / fname / f"{s}.json").write_text(json.dumps(rows), encoding="utf-8")

    fields = {"open": close, "high": high, "low": low, "close": close, "volume": volume, "vwap": vwap}
    return fields, syms


class TestCryptoMicrostructureFeatures(unittest.TestCase):
    def test_subsets_and_shapes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fields, _ = _make_synthetic_crypto_env(root)
            f12 = qlib_kernel.compute_crypto_microstructure_features(fields, root, subset="micro12")
            f7 = qlib_kernel.compute_crypto_microstructure_features(fields, root, subset="ofi7")
            f5 = qlib_kernel.compute_crypto_microstructure_features(fields, root, subset="activity5")
            self.assertEqual(set(f12.keys()), set(qlib_kernel.CRYPTO_MICROSTRUCTURE_SUBSETS["micro12"]))
            self.assertEqual(set(f7.keys()), set(qlib_kernel.CRYPTO_MICROSTRUCTURE_SUBSETS["ofi7"]))
            self.assertEqual(set(f5.keys()), set(qlib_kernel.CRYPTO_MICROSTRUCTURE_SUBSETS["activity5"]))
            self.assertEqual(len(f12), 12)
            self.assertEqual(len(f7), 7)
            self.assertEqual(len(f5), 5)
            for name, df in f12.items():
                self.assertEqual(df.shape, fields["close"].shape, msg=name)
                self.assertTrue(np.isfinite(df.iloc[-1].to_numpy()).all(), msg=f"{name} tail not finite")

    def test_strict_causality(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fields, syms = _make_synthetic_crypto_env(root, n_days=80)
            base = qlib_kernel.compute_crypto_microstructure_features(fields, root, subset="micro12")

            # Perturb the last 10 days of raw microstructure & close data; days 0..69 must remain identical.
            cutoff = 70
            fields_pert = {k: v.copy() for k, v in fields.items()}
            fields_pert["close"].iloc[cutoff:] *= 1.5
            fields_pert["volume"].iloc[cutoff:] *= 3.0
            for s in syms:
                for fname in ("taker_buy_volume", "taker_buy_quote_volume", "trade_count"):
                    p = root / "crypto" / "alt_daily" / fname / f"{s}.json"
                    rows = json.loads(p.read_text(encoding="utf-8"))
                    for i in range(cutoff, len(rows)):
                        rows[i][1] *= 2.5
                    p.write_text(json.dumps(rows), encoding="utf-8")

            pert = qlib_kernel.compute_crypto_microstructure_features(fields_pert, root, subset="micro12")
            for name in base:
                a = base[name].iloc[:cutoff]
                b = pert[name].iloc[:cutoff]
                pd.testing.assert_frame_equal(a, b, check_exact=False, rtol=1e-12, atol=1e-12)


if __name__ == "__main__":
    unittest.main()
