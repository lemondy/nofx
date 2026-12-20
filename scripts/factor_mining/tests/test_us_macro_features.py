"""Unit tests for US macro PIT alignment, 20 cross-sectional features, and H2 stress scaler."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from scripts.factor_mining import macro_data, qlib_kernel


def _make_synthetic_root(tmp: Path, n_days: int = 360, n_syms: int = 12, perturb_after: int | None = None):
    cal = pd.bdate_range("2022-01-03", periods=n_days)
    rng = np.random.default_rng(12345)
    # Build synthetic macro series
    m_dir = tmp / "us" / "macro"
    m_dir.mkdir(parents=True, exist_ok=True)

    dgs10 = 3.5 + np.cumsum(rng.normal(0.0, 0.05, n_days))
    dgs2 = 4.0 + np.cumsum(rng.normal(0.0, 0.05, n_days))
    t10y2y = dgs10 - dgs2
    dff = np.repeat(np.linspace(1.0, 5.0, 12), n_days // 12 + 1)[:n_days]
    dfii10 = 1.5 + np.cumsum(rng.normal(0.0, 0.04, n_days))
    vix = 18.0 * np.exp(np.cumsum(rng.normal(0.0, 0.03, n_days)))
    hyg = 80.0 * np.exp(np.cumsum(rng.normal(0.0, 0.005, n_days)))
    lqd = 110.0 * np.exp(np.cumsum(rng.normal(0.0, 0.004, n_days)))
    dxy = 100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.004, n_days)))
    wti = 75.0 * np.exp(np.cumsum(rng.normal(0.0, 0.015, n_days)))
    gold = 2000.0 * np.exp(np.cumsum(rng.normal(0.0, 0.008, n_days)))

    if perturb_after is not None:
        dgs10[perturb_after:] += 2.5
        dgs2[perturb_after:] -= 1.5
        t10y2y[perturb_after:] += 4.0
        dff[perturb_after:] += 3.0
        dfii10[perturb_after:] += 2.0
        vix[perturb_after:] *= 2.5
        hyg[perturb_after:] *= 0.7
        dxy[perturb_after:] *= 1.3
        wti[perturb_after:] *= 1.5
        gold[perturb_after:] *= 1.4

    def _dump(name: str, dates, vals):
        rows = [[pd.Timestamp(d).strftime("%Y-%m-%d"), float(v)] for d, v in zip(dates, vals)]
        (m_dir / f"{name}.json").write_text(json.dumps(rows), encoding="utf-8")

    for name, arr in [
        ("DGS10", dgs10), ("DGS2", dgs2), ("T10Y2Y", t10y2y), ("DFF", dff),
        ("DFII10", dfii10), ("VIXCLS", vix), ("HYG", hyg), ("LQD", lqd),
        ("DXY", dxy), ("WTI", wti), ("GOLD", gold),
    ]:
        _dump(name, cal, arr)

    # Weekly & monthly series starting earlier so 252d YoY diff is populated
    months = pd.date_range("2020-01-01", "2024-06-01", freq="MS")
    unrate = 3.5 + 0.03 * np.arange(len(months)) + rng.normal(0, 0.1, len(months))
    emratio = 60.0 - 0.01 * np.arange(len(months)) + rng.normal(0, 0.1, len(months))
    payems = 150000.0 * np.exp(0.002 * np.arange(len(months)))
    cpi = 260.0 * np.exp(0.003 * np.arange(len(months)))
    weeks = pd.date_range("2020-01-04", "2024-06-01", freq="W-SAT")
    icsa = 210000.0 + rng.normal(0, 8000.0, len(weeks))

    if perturb_after is not None:
        cut_date = cal[perturb_after]
        unrate = np.where(months >= cut_date, unrate + 5.0, unrate)
        emratio = np.where(months >= cut_date, emratio - 5.0, emratio)
        payems = np.where(months >= cut_date, payems * 1.5, payems)
        cpi = np.where(months >= cut_date, cpi * 1.5, cpi)
        icsa = np.where(weeks >= cut_date, icsa * 2.0, icsa)

    _dump("UNRATE", months, unrate)
    _dump("EMRATIO", months, emratio)
    _dump("PAYEMS", months, payems)
    _dump("CPIAUCSL", months, cpi)
    _dump("ICSA", weeks, icsa)

    # Synthetic equities with heterogeneous sensitivities
    syms = [f"S{i:02d}" for i in range(n_syms)]
    closes = {}
    for i, s in enumerate(syms):
        r = rng.normal(0.0003, 0.015, n_days) + (i - n_syms / 2) * 0.002 * np.diff(dgs10, prepend=dgs10[0])
        closes[s] = 100.0 * np.exp(np.cumsum(r))
    close_df = pd.DataFrame(closes, index=cal)
    fields = {
        "open": close_df * 0.999,
        "high": close_df * 1.01,
        "low": close_df * 0.99,
        "close": close_df,
        "volume": pd.DataFrame(1e6, index=cal, columns=syms),
        "vwap": close_df,
    }
    bm = pd.Series(400.0 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, n_days))), index=cal)
    return cal, fields, bm


class TestUsMacroFeatures(unittest.TestCase):
    def test_pit_alignment_rules_strictly_causal(self):
        cal = pd.bdate_range("2025-01-01", "2025-03-31")
        # Monthly employment stamped 2025-01-01 -> available >= 2025-02-10
        emp = macro_data.align_series_pit([["2025-01-01", 4.1]], cal, "monthly_emp")
        self.assertTrue(emp.loc[:"2025-02-09"].isna().all())
        self.assertAlmostEqual(float(emp.loc["2025-02-10"]), 4.1)

        # Monthly CPI stamped 2025-01-01 -> available >= 2025-02-18
        cpi = macro_data.align_series_pit([["2025-01-01", 315.0]], cal, "monthly_cpi")
        self.assertTrue(cpi.loc[:"2025-02-17"].isna().all())
        self.assertAlmostEqual(float(cpi.loc["2025-02-18"]), 315.0)

        # Daily FRED stamped 2025-01-06 -> available >= 2025-01-07
        d10 = macro_data.align_series_pit([["2025-01-06", 4.5]], cal, "daily_t1")
        self.assertTrue(np.isnan(d10.loc["2025-01-06"]))
        self.assertAlmostEqual(float(d10.loc["2025-01-07"]), 4.5)

        # Weekly ICSA stamped Saturday 2025-01-04 -> available >= Friday 2025-01-10
        icsa = macro_data.align_series_pit([["2025-01-04", 210000.0]], cal, "weekly_thu")
        self.assertTrue(icsa.loc[:"2025-01-09"].isna().all())
        self.assertAlmostEqual(float(icsa.loc["2025-01-10"]), 210000.0)

    def test_20_features_cross_sectional_variance_and_causality(self):
        with tempfile.TemporaryDirectory() as td1, tempfile.TemporaryDirectory() as td2:
            cal1, fields1, bm1 = _make_synthetic_root(Path(td1), perturb_after=None)
            cal2, fields2, bm2 = _make_synthetic_root(Path(td2), perturb_after=300)
            base1 = qlib_kernel.compute_alpha158_features(fields1)
            base2 = qlib_kernel.compute_alpha158_features(fields2)
            f1 = qlib_kernel.compute_us_macro_features(fields1, td1, base1, bm1)
            f2 = qlib_kernel.compute_us_macro_features(fields2, td2, base2, bm2)

            self.assertEqual(len(f1), 20)
            self.assertEqual(set(qlib_kernel.compute_us_macro_features(fields1, td1, base1, bm1, subset="rates4")), set(qlib_kernel.US_MACRO_SUBSETS["rates4"]))
            self.assertEqual(set(qlib_kernel.compute_us_macro_features(fields1, td1, base1, bm1, subset="risk4")), set(qlib_kernel.US_MACRO_SUBSETS["risk4"]))
            self.assertEqual(set(qlib_kernel.compute_us_macro_features(fields1, td1, base1, bm1, subset="core6")), set(qlib_kernel.US_MACRO_SUBSETS["core6"]))
            for name, df in f1.items():
                # Strictly causal before perturbation index 300
                np.testing.assert_allclose(
                    df.iloc[:300].to_numpy(),
                    f2[name].iloc[:300].to_numpy(),
                    equal_nan=True,
                    err_msg=f"Future macro leak detected in {name}",
                )
                # Non-zero cross-sectional variance in the mature tail
                cs_std = df.iloc[260:].std(axis=1).mean()
                self.assertGreater(float(cs_std), 0.0, f"{name} has zero cross-sectional variance")

            s1 = qlib_kernel.compute_us_macro_stress_scale(cal1, td1)
            s2 = qlib_kernel.compute_us_macro_stress_scale(cal2, td2)
            self.assertTrue(((s1 >= 0.5) & (s1 <= 1.0)).all())
            np.testing.assert_allclose(s1.iloc[:300].to_numpy(), s2.iloc[:300].to_numpy(), equal_nan=True)


if __name__ == "__main__":
    unittest.main()
