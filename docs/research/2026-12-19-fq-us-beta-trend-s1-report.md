# US Trend-Gated Net-Long Momentum vs Live Baseline `mom_ls_invvol_v1` (S1 Report)

- **Generated**: 2026-12-19T15:00:47.199157+00:00
- **Preregistration**: `docs/research/2026-12-19-fq-us-beta-trend-s1-prereg.md` (`SHA-256: 0da46ed5999a865aeb6620121804a6abd47c3ae402838b460e64c4f53e367174`)
- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader 1.222.0 + QuantStats, `next_open`, 5bp/3bp, `cash_rate=0%`, `holdout 2026-06-18+` **SEALED**)
- **Verdicts (Decision Gate = `us_broad` 2018–2026H1)**:
  - `H1_LONG100_TREND210` (`K=48`): **`partial`** — gates: `{'sr_ok': True, 'cal_ok': True, 'ret_ok': True, 'dd_vs_spy_minus_8pp': False, 'z_ok': True, 'subperiod_both_ok': True, 'timing_placebo_ok': False, 'beats_spy_trend210': True}`
  - `H2_NETLONG_70_30_TREND210` (`K=49`): **`partial`** — gates: `{'sr_ok': True, 'cal_ok': True, 'ret_ok': True, 'dd_vs_spy_minus_8pp': True, 'z_ok': True, 'subperiod_both_ok': True, 'timing_placebo_ok': False, 'beats_spy_trend210': False}`

## 1. Primary Decision Gate: Low-Survivorship S&P 500 Broad (`541` syms, `2018-01-02..2026-06-08`, trend-on `82.1%`)

| Arm | Total Ret | CAGR | Ann Vol | Sharpe | MaxDD | Calmar | Avg Turn |
|---|---:|---:|---:|---:|---:|---:|---:|
| `LIVE_EXACT` | -0.69% | -0.08% | 6.55% | 0.020 | -20.07% | -0.004 | 0.074 |
| `LIVE_NO_DD` | +9.01% | +1.03% | 9.81% | 0.154 | -27.61% | 0.037 | 0.074 |
| `H1_LONG100_TREND210` | +240.65% | +15.65% | 18.30% | 0.887 | -28.69% | 0.546 | 0.072 |
| `H1_LONG100_TREND210_DD` | +130.69% | +10.43% | 14.90% | 0.740 | -19.42% | 0.537 | 0.072 |
| `H2_NETLONG_70_30_TREND210` | +79.24% | +7.17% | 10.79% | 0.696 | -17.08% | 0.420 | 0.077 |
| `LONG100_UNGATED` | +317.52% | +18.48% | 19.58% | 0.965 | -28.99% | 0.637 | 0.072 |
| `MOM_130_30_TREND210` | +258.63% | +16.36% | 21.14% | 0.823 | -31.41% | 0.521 | 0.123 |
| `SPY_TREND210` | +139.52% | +10.92% | 15.13% | 0.761 | -33.71% | 0.324 | 0.048 |
| `SPY_BH` | +212.48% | +14.52% | 19.21% | 0.802 | -33.72% | 0.431 | 0.000 |

- Paired `H1` vs `LIVE_EXACT`: `+6.39 bps/d (z=+2.69)` | vs `SPY_TREND210`: `+1.87 bps/d (z=+1.17)`
- Paired `H2` vs `LIVE_EXACT`: `+2.93 bps/d (z=+2.72)` | vs `SPY_TREND210`: `-1.59 bps/d (z=-0.96)`
- Placebos (`N=20`): random-timing `H1` med SR `0.958` (`p=1.0`), `H2` med SR `0.754` (`p=0.9524`), random-stock `H1` med SR `0.628` (`p=0.0476`)

## 2. Live bStock Parity (`88` syms, `2018-01-02..2026-06-08` — survivor bias disclosed)

| Arm | Total Ret | CAGR | Ann Vol | Sharpe | MaxDD | Calmar | Avg Turn |
|---|---:|---:|---:|---:|---:|---:|---:|
| `LIVE_EXACT` | +84.47% | +7.54% | 11.94% | 0.668 | -22.12% | 0.341 | 0.073 |
| `LIVE_NO_DD` | +166.56% | +12.34% | 17.10% | 0.766 | -27.78% | 0.444 | 0.073 |
| `H1_LONG100_TREND210` | +2564.49% | +47.62% | 35.30% | 1.282 | -39.20% | 1.215 | 0.068 |
| `H1_LONG100_TREND210_DD` | +572.51% | +25.37% | 23.94% | 1.065 | -25.50% | 0.995 | 0.068 |
| `H2_NETLONG_70_30_TREND210` | +597.27% | +25.91% | 22.11% | 1.153 | -27.71% | 0.935 | 0.073 |
| `LONG100_UNGATED` | +3386.48% | +52.40% | 36.52% | 1.338 | -39.89% | 1.314 | 0.067 |
| `MOM_130_30_TREND210` | +3353.60% | +52.23% | 42.16% | 1.210 | -50.82% | 1.028 | 0.116 |
| `SPY_TREND210` | +139.52% | +10.92% | 15.13% | 0.761 | -33.71% | 0.324 | 0.048 |
| `SPY_BH` | +212.48% | +14.52% | 19.21% | 0.802 | -33.72% | 0.431 | 0.000 |

## 3. Extended 13.4-Year Multi-Cycle Stress Test (`us_broad`, `2013-01-02..2026-06-08`, trend-on `85.2%`)

| Arm | Total Ret | CAGR | Ann Vol | Sharpe | MaxDD | Calmar | Avg Turn |
|---|---:|---:|---:|---:|---:|---:|---:|
| `LIVE_EXACT` | -8.68% | -0.67% | 4.59% | -0.124 | -22.40% | -0.030 | 0.075 |
| `LIVE_NO_DD` | -1.68% | -0.13% | 8.40% | 0.027 | -31.21% | -0.004 | 0.075 |
| `H1_LONG100_TREND210` | +666.66% | +16.38% | 16.79% | 0.988 | -28.59% | 0.573 | 0.072 |
| `H1_LONG100_TREND210_DD` | +278.68% | +10.43% | 13.57% | 0.799 | -20.56% | 0.507 | 0.072 |
| `H2_NETLONG_70_30_TREND210` | +138.34% | +6.68% | 9.66% | 0.718 | -15.22% | 0.439 | 0.076 |
| `LONG100_UNGATED` | +805.66% | +17.84% | 17.73% | 1.015 | -30.89% | 0.577 | 0.073 |
| `MOM_130_30_TREND210` | +666.57% | +16.38% | 19.28% | 0.884 | -29.03% | 0.564 | 0.121 |
| `SPY_TREND210` | +371.39% | +12.24% | 12.10% | 1.016 | -23.30% | 0.525 | 0.042 |
| `SPY_BH` | +535.66% | +14.80% | 16.83% | 0.905 | -33.72% | 0.439 | 0.000 |

### Extended Sub-Periods (`us_broad`: Return / Sharpe / MaxDD)

| Arm | `2013-2017` | `2018-2021` | `2022-2026H1` |
|---|---|---|---|
| `LIVE_EXACT` | -2.40% / -0.07 / -14.1% | -9.95% / -0.45 / -14.3% | +3.46% / 0.30 / -3.9% |
| `H1_LONG100_TREND210` | +131.88% / 1.29 / -14.8% | +57.83% / 0.70 / -28.6% | +100.74% / 0.98 / -22.9% |
| `H2_NETLONG_70_30_TREND210` | +38.77% / 0.92 / -8.2% | +11.70% / 0.30 / -15.2% | +50.22% / 0.95 / -12.4% |
| `LONG100_UNGATED` | +136.02% / 1.31 / -14.2% | +76.89% / 0.79 / -30.9% | +107.88% / 0.99 / -22.8% |
| `SPY_TREND210` | +88.71% / 1.26 / -11.9% | +68.25% / 1.04 / -18.5% | +44.40% / 0.74 / -23.3% |
| `SPY_BH` | +101.98% / 1.25 / -13.0% | +89.40% / 0.87 / -33.7% | +64.04% / 0.73 / -24.5% |
