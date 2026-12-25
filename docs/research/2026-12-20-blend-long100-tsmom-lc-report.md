# Unlevered 60/40 All-Weather Core: `LONG100 + TSMOM_LONG_CASH_VOL15` (S1 Report)

- **Generated**: 2026-12-20T00:48:56.806651+00:00
- **Preregistration**: `docs/research/2026-12-20-blend-long100-tsmom-lc-prereg.md` (`SHA-256: 686e850a0d126a88b4372cf245ac831615cb5e5fa58853fbd37bafa4d0c4df5d`)
- **Window**: `2013-01-02 .. 2026-06-08` (`3378` trading days, `holdout 2026-06-18+` **SEALED**)
- **Note**: Separate preregistration from frozen Scheme 2 (`5a16c873...`). `TSMOM_LONG_CASH_VOL15` was observed in Scheme 2 (`K=51`), so live confirmation still requires sealed holdout / forward S2 paper.

## Verdicts
- `BLEND_60_40_LONG100_LC` (`K=53`): **`screen_pass`** — `{'sr_gt_105': True, 'sr_gt_live': True, 'ret_gt_live': True, 'cal_gt_live': True, 'z_week_ok': True, 'dd_vs_spy_minus_10pp': True, 'dd_lt_long100': True, 'cal_gt_long100': True, 'pos_subperiods': 3, 'subperiod_3_of_3': True}`
- `BLEND_60_40_LONG100_LC_EX_CRYPTO` (`K=54`): **`screen_pass`** — `{'sr_gt_105': True, 'sr_gt_live': True, 'ret_gt_live': True, 'cal_gt_live': True, 'z_week_ok': True, 'dd_vs_spy_minus_10pp': True, 'dd_lt_long100': True, 'cal_gt_long100': True, 'pos_subperiods': 3, 'subperiod_3_of_3': True}`

## 1. Full 13.4-Year Performance

| Arm | Total Ret | CAGR | Ann Vol | Sharpe | MaxDD | Calmar | Avg Gross | Avg Turn |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `LIVE_EXACT` | -9.16% | -0.71% | 4.59% | -0.133 | -22.40% | -0.032 | 1.00x | 0.075 |
| `LONG100_UNGATED` | +777.80% | +17.60% | 17.71% | 1.005 | -30.89% | 0.570 | 1.00x | 0.073 |
| `TSMOM_LONG_CASH_VOL15` | +141.30% | +6.79% | 5.23% | 1.284 | -6.99% | 0.972 | 0.77x | 0.042 |
| `TSMOM_LC_EX_CRYPTO_VOL15` | +98.69% | +5.26% | 5.01% | 1.047 | -7.31% | 0.719 | 0.81x | 0.047 |
| `TSMOM_BI_VOL15` | +102.30% | +5.40% | 7.43% | 0.745 | -13.93% | 0.388 | 1.35x | 0.199 |
| `BLEND_60_40_LONG100_LC` | +446.08% | +13.51% | 11.71% | 1.141 | -19.80% | 0.682 | 0.91x | 0.060 |
| `BLEND_60_40_LONG100_LC_EX_CRYPTO` | +405.40% | +12.85% | 11.65% | 1.096 | -19.42% | 0.662 | 0.92x | 0.062 |
| `BLEND_70_30_LONG100_LC` | +518.11% | +14.56% | 13.17% | 1.099 | -22.68% | 0.642 | 0.93x | 0.063 |
| `BLEND_60_40_LIVE_LC` | +35.12% | +2.27% | 3.78% | 0.614 | -7.80% | 0.291 | 0.91x | 0.062 |
| `BLEND_60_40_LONG100_TSMOM_BI` | +410.15% | +12.93% | 12.02% | 1.072 | -20.80% | 0.622 | 1.14x | 0.123 |
| `SPY_BH` | +535.66% | +14.80% | 16.83% | 0.905 | -33.72% | 0.439 | 1.00x | 0.000 |

## 2. Paired Comparisons (`z_week`)
- `BLEND_60_40_LONG100_LC` vs `LIVE_EXACT`: `+5.54 bps/d (z=+4.63)`
- `BLEND_60_40_LONG100_LC` vs `BLEND_60_40_LONG100_TSMOM_BI` (Scheme 2 `K=52`): `+0.19 bps/d (z=+0.79)`
- `BLEND_60_40_LONG100_LC_EX_CRYPTO` vs `LIVE_EXACT`: `+5.31 bps/d (z=+4.46)`
- `BLEND_70_30_LONG100_LC` vs `LIVE_EXACT`: `+5.98 bps/d (z=+4.47)`

## 3. Sub-Periods & 2022 Isolation (Return / Sharpe / MaxDD)

| Arm | `2013-2017` | `2018-2021` | `2022-2026H1` | `2018-2026H1` | `2022 only` |
|---|---|---|---|---|---|
| `LIVE_EXACT` | -2.40% / -0.07 / -14.1% | -9.95% / -0.45 / -14.3% | +3.46% / 0.30 / -3.9% | -6.92% / -0.18 / -16.1% | -0.01% / 0.01 / -2.5% |
| `LONG100_UNGATED` | +136.02% / 1.31 / -14.2% | +76.89% / 0.79 / -30.9% | +107.88% / 0.99 / -22.8% | +268.05% / 0.89 / -30.9% | -6.74% / -0.23 / -18.8% |
| `TSMOM_LONG_CASH_VOL15` | +33.38% / 1.23 / -6.4% | +35.73% / 1.35 / -7.0% | +33.24% / 1.29 / -5.6% | +80.32% / 1.31 / -7.0% | +0.90% / 0.28 / -2.5% |
| `TSMOM_LC_EX_CRYPTO_VOL15` | +19.14% / 0.79 / -7.1% | +26.89% / 1.07 / -7.3% | +31.49% / 1.32 / -5.5% | +66.27% / 1.18 / -7.3% | +2.25% / 0.55 / -3.1% |
| `TSMOM_BI_VOL15` | +36.77% / 0.95 / -7.6% | +12.42% / 0.40 / -13.9% | +29.31% / 0.84 / -11.6% | +47.07% / 0.63 / -13.9% | +5.71% / 0.74 / -6.2% |
| `BLEND_60_40_LONG100_LC` | +89.63% / 1.42 / -9.2% | +61.96% / 0.95 / -19.8% | +76.56% / 1.12 / -16.2% | +185.79% / 1.03 / -19.8% | -3.25% / -0.20 / -11.3% |
| `BLEND_60_40_LONG100_LC_EX_CRYPTO` | +81.22% / 1.32 / -9.3% | +57.69% / 0.90 / -19.4% | +75.69% / 1.12 / -16.2% | +176.81% / 1.01 / -19.4% | -2.73% / -0.16 / -11.3% |
| `BLEND_70_30_LONG100_LC` | +100.53% / 1.39 / -10.4% | +65.94% / 0.90 / -22.7% | +84.26% / 1.08 / -17.9% | +205.69% / 0.99 / -22.7% | -4.07% / -0.21 / -13.0% |
| `BLEND_60_40_LIVE_LC` | +10.84% / 0.55 / -7.8% | +6.37% / 0.37 / -5.8% | +14.65% / 1.10 / -3.5% | +21.75% / 0.65 / -5.8% | +0.37% / 0.16 / -1.7% |
| `BLEND_60_40_LONG100_TSMOM_BI` | +91.89% / 1.43 / -8.4% | +50.05% / 0.78 / -20.8% | +74.75% / 1.09 / -16.9% | +163.58% / 0.93 / -20.8% | -1.27% / -0.05 / -10.1% |
| `SPY_BH` | +101.98% / 1.25 / -13.0% | +89.40% / 0.87 / -33.7% | +64.04% / 0.73 / -24.5% | +212.48% / 0.80 / -33.7% | -18.65% / -0.74 / -24.5% |
