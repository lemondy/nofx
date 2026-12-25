# DBMF Hedge Fund Replication (60-Day Rolling Ridge) & 60/40 Crisis-Alpha Blend (S1 Report)

- **Generated**: 2026-12-24T00:52:21.850714+00:00
- **Preregistration**: `docs/research/2026-12-24-dbmf-replication-s1-prereg.md` (`SHA-256: 0923878c952a019a2cb054ba56b358e344cb36f87e66f8ad3335ebc4d92bc425`)
- **Window**: `2019-08-05 .. 2026-06-08` (`1720` trading days, `86` 20td rebalances, `holdout 2026-06-18+` **SEALED**)
- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader `1.222.0` + QuantStats `0.0.86`, `next_open`, `5bp/3bp` + `2×` cost stress)

## Verdicts (`fq_us K=61–64`)
- `DBMF_REPL_60D` (`K=61`, H1a): **`partial`** — `{'corr_ge_050': True, 'sr_gt_live': True, 'ret_gt_live': True, 'z_week_ok': False, 'sr_vs_dbmf_bh_ok': False, 'cost_2x_pos': True, 'placebo_ok': False, 'pos_subperiods': 3, 'subperiod_ok': True}`
- `DBMF_REPL_60D_CAP1X` (`K=62`, H1b): **`partial`** — `{'corr_ge_050': True, 'sr_gt_live': True, 'ret_gt_live': True, 'z_week_ok': False, 'sr_vs_dbmf_bh_ok': False, 'cost_2x_pos': True, 'placebo_ok': False, 'pos_subperiods': 3, 'subperiod_ok': True}`
- `BLEND_60_40_LONG100_DBMF_BH` (`K=63`, H2a): **`partial`** — `{'sr_gt_live': True, 'ret_gt_live': True, 'cal_gt_live': True, 'z_week_ok': True, 'dd_vs_spy_minus_8pp': True, 'cal_gt_long100': True, 'beats_lc_blend_hurdle': False, 'pos_subperiods': 3, 'subperiod_3_of_3': True}`
- `BLEND_60_40_LONG100_DBMF_REPL` (`K=64`, H2b): **`partial`** — `{'sr_gt_live': True, 'ret_gt_live': True, 'cal_gt_live': True, 'z_week_ok': True, 'dd_vs_spy_minus_8pp': True, 'cal_gt_long100': False, 'beats_lc_blend_hurdle': False, 'pos_subperiods': 3, 'subperiod_3_of_3': True}`

## 1. Full-Window Performance (`2019-08-05 .. 2026-06-08`)

| Arm | Total Ret | CAGR | Ann Vol | Sharpe | MaxDD | Calmar | Avg Gross | Avg Turn |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `LIVE_EXACT` | -5.88% | -0.88% | 6.56% | -0.102 | -19.10% | -0.046 | 1.00x | 0.075 |
| `LONG100_UNGATED` | +251.61% | +20.24% | 20.03% | 1.021 | -27.57% | 0.734 | 1.00x | 0.072 |
| `TSMOM_BI_VOL15` | +43.31% | +5.42% | 7.66% | 0.727 | -13.08% | 0.414 | 1.15x | 0.173 |
| `TSMOM_LONG_CASH_VOL15` | +70.31% | +8.12% | 5.55% | 1.433 | -7.14% | 1.138 | 0.73x | 0.041 |
| `DBMF_BH` | +79.96% | +9.00% | 12.51% | 0.751 | -20.40% | 0.441 | 1.00x | 0.000 |
| `DBMF_REPL_60D` | +38.81% | +4.92% | 11.15% | 0.487 | -21.16% | 0.233 | 1.39x | 0.306 |
| `DBMF_REPL_60D_CAP1X` | +30.26% | +3.95% | 7.35% | 0.564 | -13.51% | 0.293 | 0.97x | 0.226 |
| `DBMF_REPL_60D_2XCOST` | +32.93% | +4.26% | 11.15% | 0.430 | -21.17% | 0.201 | 1.39x | 0.306 |
| `DBMF_REPL_60D_CAP1X_2XCOST` | +26.22% | +3.47% | 7.35% | 0.501 | -14.18% | 0.245 | 0.97x | 0.226 |
| `BLEND_60_40_LONG100_LC` | +170.21% | +15.69% | 13.24% | 1.167 | -18.95% | 0.828 | 0.89x | 0.060 |
| `BLEND_60_40_LONG100_DBMF_BH` | +178.36% | +16.19% | 14.25% | 1.125 | -20.16% | 0.803 | 1.00x | 0.043 |
| `BLEND_60_40_LONG100_DBMF_REPL` | +148.69% | +14.29% | 14.70% | 0.983 | -24.25% | 0.589 | 1.16x | 0.166 |
| `BLEND_60_20_20` | +174.71% | +15.97% | 13.58% | 1.159 | -19.55% | 0.817 | 0.95x | 0.051 |
| `SPY_BH` | +185.54% | +16.63% | 19.96% | 0.871 | -33.74% | 0.493 | 1.00x | 0.000 |

## 2. Tracking Fidelity, Cost Stress & Placebos

| Pair | Corr | Corr² | R² Track | TE Ann | Beta | Alpha Ann | IS R² (mean) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `DBMF_REPL_60D_vs_DBMF_BH` | 0.629 | 0.395 | 0.326 | 10.27% | 0.560 | +0.17% | 0.679 |
| `DBMF_REPL_60D_CAP1X_vs_DBMF_BH` | 0.649 | 0.422 | 0.418 | 9.54% | 0.382 | +0.56% | 0.679 |
| `TSMOM_BI_vs_DBMF_BH` | 0.608 | 0.369 | 0.369 | 9.93% | 0.372 | +2.07% | - |
| `TSMOM_LC_vs_DBMF_BH` | 0.482 | 0.232 | 0.231 | 10.97% | 0.214 | +5.95% | - |
| `KMLM_REPL_60D_vs_KMLM_BH` | 0.637 | 0.406 | 0.406 | 11.32% | 0.416 | -0.77% | 0.556 |

- **Placebo `DBMF_REPL_60D`** (`N=20`, seed `20261224`): median SR `0.860`, max `1.338`, **`p=0.8095`**
- **Placebo `DBMF_REPL_60D_CAP1X`**: median SR `0.574`, max `0.962`, **`p=0.5238`**
- **`KMLM` generalization (`2021-03-03..2026-06-08`)**: `KMLM_BH +23.95% / SR 0.352 / DD -31.02%` vs `KMLM_REPL_60D +4.97% / SR 0.145 / DD -29.30%`

## 3. Paired Weekly-Clustered Comparisons (`z_week`)

- `repl_2x_vs_live`: `+2.42 bps/d (z=+1.42)`
- `repl_2x_vs_dbmf_bh`: `-1.57 bps/d (z=-1.14)`
- `repl_1x_vs_live`: `+1.91 bps/d (z=+1.51)`
- `repl_1x_vs_dbmf_bh`: `-2.08 bps/d (z=-1.59)`
- `blend_dbmf_bh_vs_live`: `+6.63 bps/d (z=+3.21)`
- `blend_dbmf_bh_vs_lc`: `+0.23 bps/d (z=+0.37)`
- `blend_dbmf_repl_vs_live`: `+6.00 bps/d (z=+2.77)`
- `blend_dbmf_repl_vs_lc`: `-0.40 bps/d (z=-0.71)`
- `blend_60_20_20_vs_live`: `+6.51 bps/d (z=+3.24)`
- `blend_60_20_20_vs_lc`: `+0.11 bps/d (z=+0.37)`

## 4. Sub-Periods (Return / Sharpe / MaxDD)

| Arm | `2019-2021` | `2022_only` | `2023-2026H1` |
|---|---|---|---|
| `LIVE_EXACT` | -12.87% / -0.57 / -17.6% | +1.51% / 0.39 / -2.6% | +6.82% / 0.45 / -5.4% |
| `LONG100_UNGATED` | +57.59% / 0.94 / -27.6% | -6.63% / -0.24 / -19.3% | +141.72% / 1.55 / -23.1% |
| `TSMOM_BI_VOL15` | +15.12% / 0.75 / -8.4% | +7.61% / 0.94 / -6.1% | +14.64% / 0.60 / -8.9% |
| `TSMOM_LONG_CASH_VOL15` | +29.81% / 1.77 / -7.1% | +1.55% / 0.50 / -2.4% | +29.23% / 1.37 / -5.6% |
| `DBMF_BH` | +20.49% / 0.67 / -10.4% | +20.53% / 1.29 / -11.8% | +23.11% / 0.60 / -15.6% |
| `DBMF_REPL_60D` | +6.67% / 0.27 / -21.2% | +12.96% / 1.07 / -10.7% | +14.62% / 0.49 / -12.2% |
| `DBMF_REPL_60D_CAP1X` | +6.84% / 0.39 / -11.5% | +8.91% / 0.99 / -9.2% | +11.43% / 0.53 / -8.1% |
| `DBMF_REPL_60D_2XCOST` | +4.89% / 0.22 / -21.2% | +12.42% / 1.03 / -10.7% | +12.17% / 0.42 / -12.7% |
| `DBMF_REPL_60D_CAP1X_2XCOST` | +5.57% / 0.33 / -11.5% | +8.53% / 0.95 / -9.2% | +9.65% / 0.45 / -8.5% |
| `BLEND_60_40_LONG100_LC` | +47.58% / 1.15 / -19.0% | -2.94% / -0.18 / -11.1% | +89.95% / 1.61 / -16.4% |
| `BLEND_60_40_LONG100_DBMF_BH` | +43.24% / 0.98 / -20.2% | +4.46% / 0.43 / -9.0% | +86.82% / 1.48 / -17.1% |
| `BLEND_60_40_LONG100_DBMF_REPL` | +35.90% / 0.81 / -24.3% | +1.60% / 0.19 / -9.7% | +80.99% / 1.40 / -17.3% |
| `BLEND_60_20_20` | +45.47% / 1.07 / -19.6% | +0.73% / 0.12 / -10.0% | +88.52% / 1.56 / -16.7% |
| `SPY_BH` | +73.04% / 1.08 / -33.7% | -18.66% / -0.74 / -24.5% | +102.54% / 1.44 / -18.8% |

## 5. Daily Return Correlation Matrix

| | `LIVE_EXACT` | `LONG100_UNGATED` | `TSMOM_LONG_CASH_VOL15` | `DBMF_BH` | `DBMF_REPL_60D` | `SPY_BH` |
|---|---:|---:|---:|---:|---:|---:|
| `LIVE_EXACT` | 1.000 | 0.277 | 0.131 | 0.192 | 0.110 | -0.121 |
| `LONG100_UNGATED` | 0.277 | 1.000 | 0.485 | 0.279 | 0.482 | 0.849 |
| `TSMOM_LONG_CASH_VOL15` | 0.131 | 0.485 | 1.000 | 0.482 | 0.567 | 0.428 |
| `DBMF_BH` | 0.192 | 0.279 | 0.482 | 1.000 | 0.629 | 0.181 |
| `DBMF_REPL_60D` | 0.110 | 0.482 | 0.567 | 0.629 | 1.000 | 0.449 |
| `SPY_BH` | -0.121 | 0.849 | 0.428 | 0.181 | 0.449 | 1.000 |

## 6. `DBMF_REPL_60D` Average Weights

| ETF | Full Mean | Full Mean |w| | 2022 Mean |
|---|---:|---:|---:|
| `SPY` | +0.127 | 0.160 | -0.041 |
| `EFA` | +0.168 | 0.197 | -0.028 |
| `IEF` | -0.072 | 0.319 | -0.262 |
| `TLT` | +0.007 | 0.115 | -0.097 |
| `GLD` | +0.060 | 0.129 | -0.058 |
| `DBC` | +0.089 | 0.119 | +0.191 |
| `UUP` | +0.208 | 0.352 | +0.493 |
