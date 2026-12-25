# Scheme 3: Momentum Quality (FIP) + Continuous Portfolio Vol-Target (S1 Report)

- **Generated**: 2026-12-20T01:14:09.354849+00:00
- **Preregistration**: `docs/research/2026-12-20-fq-us-fip-voltarget-prereg.md` (`SHA-256: f3b7ffc6dada93799c57048c67f258e3cf31b8b84e47c08c8d1e360f858c765f`)
- **Window**: `2013-01-02 .. 2026-06-08` (`3378` trading days, `us_broad` `541` syms, `holdout 2026-06-18+` **SEALED**)
- **Vol-Scale Means**: `{'LONG100_VOL15': 0.8797, 'LONG100_FIP_VOL15': 0.9102, 'LIVE_VOL10': 0.9606}`

## Verdicts
- `LONG100_FIP_TOP50` (`K=55`): **`partial`** — `{'beats_live_all': True, 'sr_inc_003_vs_long100': False, 'cal_inc_003_vs_long100': False, 'inc_any_vs_long100': True, 'placebo_ok': False, 'pos_subperiods': 3, 'subperiod_3_of_3': True}`
- `LONG100_VOL15` (`K=56`): **`partial`** — `{'beats_live_all': True, 'sr_inc_003_vs_long100': False, 'cal_inc_003_vs_long100': False, 'inc_any_vs_long100': True, 'placebo_ok': False, 'pos_subperiods': 3, 'subperiod_3_of_3': True}`
- `LONG100_FIP_VOL15` (`K=57`): **`partial`** — `{'beats_live_all': True, 'sr_inc_003_vs_long100': False, 'cal_inc_003_vs_long100': False, 'inc_any_vs_long100': True, 'placebo_ok': False, 'pos_subperiods': 3, 'subperiod_3_of_3': True}`

## 1. Full 13.4-Year Performance

| Arm | Total Ret | CAGR | Ann Vol | Sharpe | MaxDD | Calmar | Avg Gross | Avg Turn |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `LIVE_EXACT` | -9.16% | -0.71% | 4.59% | -0.133 | -22.40% | -0.032 | 1.00x | 0.075 |
| `LIVE_VOL10` | +1.51% | +0.11% | 7.68% | 0.053 | -26.52% | 0.004 | 0.96x | 0.082 |
| `LONG100_UNGATED` | +777.80% | +17.60% | 17.71% | 1.005 | -30.89% | 0.570 | 1.00x | 0.073 |
| `LONG100_FIP_TOP50` | +578.15% | +15.35% | 16.37% | 0.955 | -29.69% | 0.517 | 1.00x | 0.071 |
| `LONG100_VOL15` | +502.41% | +14.34% | 14.64% | 0.989 | -24.02% | 0.597 | 0.88x | 0.086 |
| `LONG100_FIP_VOL15` | +413.40% | +12.98% | 14.00% | 0.943 | -23.52% | 0.552 | 0.91x | 0.085 |
| `SPY_BH` | +533.59% | +14.77% | 16.83% | 0.903 | -33.72% | 0.438 | 1.00x | 0.000 |

## 2. Paired Comparisons & Matched Placebos (`N=20`)
- `FIP` vs `LIVE_EXACT`: `+6.45 bps/d (z=+3.84)` | vs `LONG100`: `-0.86 bps/d (z=-2.29)` | `random_fip_20` med SR `0.942` (`p=0.3333`)
- `VOL15` vs `LIVE_EXACT`: `+5.99 bps/d (z=+4.15)` | vs `LONG100`: `-1.31 bps/d (z=-2.27)` | `random_volscale_20` med SR `0.983` (`p_sr=0.4762, p_cal=0.2857`)
- `FIP+VOL15` vs `LIVE_EXACT`: `+5.48 bps/d (z=+3.90)` | vs `LONG100`: `-1.82 bps/d (z=-2.79)` | `p_vs_rv=0.7619`
- `LIVE_VOL10` vs `LIVE_EXACT`: `+0.40 bps/d (z=+0.92)`

## 3. Sub-Periods & 2022 Isolation (Return / Sharpe / MaxDD)

| Arm | `2013-2017` | `2018-2021` | `2022-2026H1` | `2018-2026H1` | `2022 only` |
|---|---|---|---|---|---|
| `LIVE_EXACT` | -2.40% / -0.07 / -14.1% | -9.95% / -0.45 / -14.3% | +3.46% / 0.30 / -3.9% | -6.92% / -0.18 / -16.1% | -0.01% / 0.01 / -2.5% |
| `LIVE_VOL10` | -1.89% / -0.04 / -14.8% | -10.76% / -0.28 / -20.0% | +16.34% / 0.44 / -11.8% | +3.46% / 0.09 / -23.5% | +3.10% / 0.37 / -6.2% |
| `LONG100_UNGATED` | +136.02% / 1.31 / -14.2% | +76.89% / 0.79 / -30.9% | +107.88% / 0.99 / -22.8% | +268.05% / 0.89 / -30.9% | -6.74% / -0.23 / -18.8% |
| `LONG100_FIP_TOP50` | +133.66% / 1.36 / -12.6% | +77.57% / 0.82 / -29.7% | +63.39% / 0.77 / -21.3% | +188.28% / 0.79 / -29.7% | -9.99% / -0.44 / -21.3% |
| `LONG100_VOL15` | +115.56% / 1.23 / -13.6% | +50.04% / 0.73 / -24.0% | +84.23% / 0.99 / -15.4% | +176.56% / 0.86 / -24.0% | -7.31% / -0.39 / -15.4% |
| `LONG100_FIP_VOL15` | +115.98% / 1.28 / -12.7% | +49.29% / 0.73 / -23.5% | +58.75% / 0.81 / -15.8% | +136.12% / 0.77 / -23.5% | -9.23% / -0.53 / -15.4% |
| `SPY_BH` | +101.98% / 1.25 / -13.0% | +88.79% / 0.87 / -33.7% | +64.04% / 0.73 / -24.5% | +211.47% / 0.80 / -33.7% | -18.65% / -0.74 / -24.5% |
