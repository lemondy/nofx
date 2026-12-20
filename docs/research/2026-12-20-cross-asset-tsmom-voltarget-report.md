# Cross-Asset TSMOM + Vol-Target & 60/40 All-Weather Blend (S1 Report, 2013–2026H1)

- **Generated**: 2026-12-19T17:19:14.599225+00:00
- **Preregistration**: `docs/research/2026-12-20-cross-asset-tsmom-voltarget-prereg.md` (`SHA-256: 5a16c873299fb8b5a3e81d6e3e3c1b83c423322be63383aa6d8bf520951820ad`)
- **Window**: `2013-01-02 .. 2026-06-08` (`3378` trading days, `169` rebalances, `holdout 2026-06-18+` **SEALED**)
- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader 1.222.0 + QuantStats, `next_open`, 5bp/3bp, `cash_rate=0%`)
- **Live Baseline**: `LIVE_EXACT` (`mom_ls_invvol_v1` `0.50/0.50`, `±20%` stops, `drawdown_scale=True`, `us_broad` `541` syms)

## Verdicts
- `TSMOM_BI_VOL15` (`K=50`): **`partial`** — `{'sr_ge_070': True, 'sr_gt_live': True, 'ret_gt_live': True, 'z_week_ok': True, 'placebo_ok': False, 'pos_subperiods': 3, 'subperiod_ok': True}`
- `TSMOM_LONG_CASH_VOL15` (`K=51`): **`partial`** — `{'sr_ge_070': True, 'sr_gt_live': True, 'ret_gt_live': True, 'z_week_ok': True, 'placebo_ok': False, 'pos_subperiods': 3, 'subperiod_ok': True}`
- `BLEND_60_40_LONG100_TSMOM` (`K=52`): **`screen_pass`** — `{'sr_gt_live': True, 'cal_gt_live': True, 'ret_gt_live': True, 'z_week_ok': True, 'dd_vs_spy_minus_8pp': True, 'dd_lt_long100': True, 'cal_gt_long100': True}`

## 1. Full 13.4-Year Performance (`2013-01-02 .. 2026-06-08`)

| Arm | Total Ret | CAGR | Ann Vol | Sharpe | MaxDD | Calmar | Avg Gross | Avg Turn |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `LIVE_EXACT` | -9.16% | -0.71% | 4.59% | -0.133 | -22.40% | -0.032 | 1.00x | 0.075 |
| `LONG100_UNGATED` | +777.78% | +17.60% | 17.71% | 1.005 | -30.89% | 0.570 | 1.00x | 0.073 |
| `TSMOM_BI_VOL15` | +102.30% | +5.40% | 7.43% | 0.745 | -13.93% | 0.388 | 1.35x | 0.199 |
| `TSMOM_LONG_CASH_VOL15` | +141.30% | +6.79% | 5.23% | 1.284 | -6.99% | 0.972 | 0.77x | 0.042 |
| `TSMOM_EX_CRYPTO_VOL15` | +74.39% | +4.24% | 7.72% | 0.576 | -16.81% | 0.252 | 1.52x | 0.219 |
| `TSMOM_BI_VOL15_CAP1X` | +65.92% | +3.85% | 5.55% | 0.709 | -11.61% | 0.332 | 0.97x | 0.133 |
| `BLEND_60_40_LONG100_TSMOM` | +410.14% | +12.93% | 12.02% | 1.072 | -20.80% | 0.622 | 1.14x | 0.123 |
| `BLEND_60_40_EX_CRYPTO` | +380.80% | +12.43% | 12.08% | 1.030 | -20.17% | 0.616 | 1.21x | 0.131 |
| `BLEND_60_40_LIVE_TSMOM` | +26.29% | +1.76% | 4.59% | 0.402 | -10.09% | 0.174 | 1.14x | 0.124 |
| `SPY_BH` | +535.66% | +14.80% | 16.83% | 0.905 | -33.72% | 0.439 | 1.00x | 0.000 |

## 2. Paired Comparisons & Circular Sign-Shift Placebos (`N=20`)

- `TSMOM_BI_VOL15` vs `LIVE_EXACT`: `+2.44 bps/d (z=+3.12)` | placebo med SR `0.423` (`p=0.2381`)
- `TSMOM_LONG_CASH_VOL15` vs `LIVE_EXACT`: `+2.91 bps/d (z=+4.33)` | placebo med SR `1.022` (`p=0.1905`)
- `TSMOM_EX_CRYPTO_VOL15` vs `LIVE_EXACT`: `+2.01 bps/d (z=+2.59)`
- `BLEND_60_40_LONG100_TSMOM` vs `LIVE_EXACT`: `+5.36 bps/d (z=+4.45)`
- `BLEND_60_40_LONG100_TSMOM` vs `LONG100_UNGATED`: `-1.95 bps/d (z=-2.82)`
- `BLEND_60_40_LONG100_TSMOM` vs `SPY_BH`: `-0.93 bps/d (z=-0.94)`
- `BLEND_60_40_LIVE_TSMOM` vs `LIVE_EXACT`: `+0.98 bps/d (z=+3.12)`

## 3. Sub-Periods & 2022 Crisis Isolation (Return / Sharpe / MaxDD)

| Arm | `2013-2017` | `2018-2021` | `2022-2026H1` | `2022 only` |
|---|---|---|---|---|
| `LIVE_EXACT` | -2.40% / -0.07 / -14.1% | -9.95% / -0.45 / -14.3% | +3.46% / 0.30 / -3.9% | -0.01% / 0.01 / -2.5% |
| `LONG100_UNGATED` | +136.02% / 1.31 / -14.2% | +76.89% / 0.79 / -30.9% | +107.88% / 0.99 / -22.8% | -6.74% / -0.23 / -18.8% |
| `TSMOM_BI_VOL15` | +36.77% / 0.95 / -7.6% | +12.42% / 0.40 / -13.9% | +29.31% / 0.84 / -11.6% | +5.71% / 0.74 / -6.2% |
| `TSMOM_LONG_CASH_VOL15` | +33.38% / 1.23 / -6.4% | +35.73% / 1.35 / -7.0% | +33.24% / 1.29 / -5.6% | +0.90% / 0.28 / -2.5% |
| `TSMOM_EX_CRYPTO_VOL15` | +21.54% / 0.61 / -13.2% | +7.45% / 0.25 / -15.5% | +30.92% / 0.82 / -11.5% | +5.80% / 0.71 / -8.3% |
| `TSMOM_BI_VOL15_CAP1X` | +22.27% / 0.90 / -5.2% | +10.01% / 0.44 / -8.5% | +21.80% / 0.74 / -11.6% | +5.74% / 0.76 / -6.2% |
| `BLEND_60_40_LONG100_TSMOM` | +91.89% / 1.43 / -8.4% | +50.05% / 0.78 / -20.8% | +74.75% / 1.09 / -16.9% | -1.27% / -0.05 / -10.1% |
| `BLEND_60_40_EX_CRYPTO` | +83.02% / 1.33 / -7.6% | +47.42% / 0.75 / -20.2% | +75.59% / 1.09 / -17.5% | -1.23% / -0.04 / -10.6% |
| `BLEND_60_40_LIVE_TSMOM` | +12.00% / 0.49 / -10.1% | -1.21% / -0.03 / -7.4% | +13.40% / 0.78 / -6.4% | +2.30% / 0.55 / -3.4% |
| `SPY_BH` | +101.98% / 1.25 / -13.0% | +89.40% / 0.87 / -33.7% | +64.04% / 0.73 / -24.5% | -18.65% / -0.74 / -24.5% |

## 4. Daily Return Correlations

| | `LIVE_EXACT` | `LONG100_UNGATED` | `SPY_BH` | `TSMOM_BI_VOL15` | `TSMOM_LONG_CASH_VOL15` | `TSMOM_EX_CRYPTO_VOL15` |
|---|---:|---:|---:|---:|---:|---:|
| `LIVE_EXACT` | +1.000 | +0.325 | -0.048 | +0.287 | +0.201 | +0.311 |
| `LONG100_UNGATED` | +0.325 | +1.000 | +0.867 | +0.360 | +0.446 | +0.360 |
| `SPY_BH` | -0.048 | +0.867 | +1.000 | +0.259 | +0.367 | +0.255 |
| `TSMOM_BI_VOL15` | +0.287 | +0.360 | +0.259 | +1.000 | +0.643 | +0.927 |
| `TSMOM_LONG_CASH_VOL15` | +0.201 | +0.446 | +0.367 | +0.643 | +1.000 | +0.583 |
| `TSMOM_EX_CRYPTO_VOL15` | +0.311 | +0.360 | +0.255 | +0.927 | +0.583 | +1.000 |

## 5. Frictionless Per-Asset Attribution Diagnostic (`TSMOM_BI_VOL15`)

| Asset | Sum Approx Ret | Avg |Weight| | Active Days | Long Frac |
|---|---:|---:|---:|---:|
| `SPY` | +20.64% | 0.148 | 3377 | 89.4% |
| `EFA` | +9.34% | 0.138 | 3377 | 71.0% |
| `IEF` | +2.16% | 0.331 | 3377 | 52.7% |
| `TLT` | -2.85% | 0.144 | 3377 | 49.7% |
| `GLD` | +6.85% | 0.132 | 3377 | 59.2% |
| `DBC` | +9.05% | 0.128 | 3377 | 47.3% |
| `UUP` | +7.76% | 0.288 | 3377 | 62.7% |
| `BTC` | +19.59% | 0.024 | 2677 | 74.7% |
| `ETH` | +4.66% | 0.013 | 1897 | 58.0% |

*Note: Headline portfolio results are 100% NautilusTrader 1.222.0 executions (`next_open`, 5bp/3bp). Attribution above is a frictionless diagnostic only. Live configs untouched.*