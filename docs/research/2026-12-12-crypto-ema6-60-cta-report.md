# Standalone Crypto Bi-Directional EMA6/EMA60 CTA S1 Report (2026-12-12)

- **Preregistration**: `docs/research/2026-12-12-crypto-ema6-60-cta-s1-prereg.md` (`sha256: e8fbb96f75749e989c9a5bdef04f14acaadfcc1a5aac44a7ed84868f0920f785`)
- **Engine**: `scripts/backtest/nt_engine.py` (`NautilusTrader 1.222.0` + QuantStats, `1d`, `next_open`, 5bp+3bp+Carry)
- **Elapsed**: `200.8s`

## Primary Splits (`PRE_VAL 2021-01..2025-05`, `VAL 2025-05..2026-05`, `HOLDOUT 2026-05..2026-12`)

| Strategy | PRE_VAL 4.4y (Ret / SR / DD) | VAL 1y (Ret / SR / DD) | HOLDOUT 6m (Ret / SR / DD) | Placebo p (`PRE` / `VAL`) | 50/50 Blend (`PRE` / `VAL` SR) | Verdict |
|---|---|---|---|---|---|---|
| `B_cs_ls` (Live Baseline) | -8.67% / 0.048 / -53.31% | +2.15% / 0.208 / -15.69% | -21.36% / -1.923 / -21.36% | - | - | baseline |
| `EW10_BH` (Majors B&H) | +1018.64% / 1.095 / -74.40% | -50.27% / -0.810 / -68.58% | -29.04% / -0.920 / -49.20% | - | - | comparator |
| `H1 EMA6/60 CTA (1.0x)` | +290.47% / 0.806 / -69.75% | +16.52% / 0.562 / -31.73% | +65.24% / 2.230 / -13.77% | 0.1429 / 0.1905 | 0.732 / 0.562 | **partial** |
| `H2 EMA6/60 Vol20` | +171.28% / 0.994 / -38.70% | +3.33% / 0.260 / -17.32% | +38.05% / 2.276 / -12.75% | 0.0476 / 0.2857 | 0.688 / 0.306 | **partial** |

## Continuous 2021–2026 Yearly Stability Breakdown

- **Full 2021–2026 H1 CTA**: `{'total_return': 6.169157, 'annual_return': 0.0, 'sharpe': 0.8529, 'calmar': 0.5638, 'max_drawdown': -0.697465, 'fills': 6917, 'commission': 37871.73, 'funding_paid': 171400.12, 'turnover': 0.1041}`
- **H1 Yearly**: `{'2021': {'total_return': 4.483418, 'annual_return': 0.0, 'sharpe': 2.3186, 'calmar': 8.3979, 'max_drawdown': -0.536936, 'n_days': 365}, '2022': {'total_return': -0.168968, 'annual_return': 0.0, 'sharpe': 0.0395, 'calmar': -0.2967, 'max_drawdown': -0.569568, 'n_days': 365}, '2023': {'total_return': -0.020593, 'annual_return': 0.0, 'sharpe': 0.1339, 'calmar': -0.058, 'max_drawdown': -0.355269, 'n_days': 365}, '2024': {'total_return': 0.004966, 'annual_return': 0.0, 'sharpe': 0.2519, 'calmar': 0.0103, 'max_drawdown': -0.47861, 'n_days': 366}, '2025': {'total_return': -0.049079, 'annual_return': 0.0, 'sharpe': 0.1845, 'calmar': -0.1262, 'max_drawdown': -0.388996, 'n_days': 365}, '2026': {'total_return': 0.680894, 'annual_return': 0.0, 'sharpe': 1.3988, 'calmar': 4.1143, 'max_drawdown': -0.179333, 'n_days': 343}}`
- **Full 2021–2026 H2 Vol20**: `{'total_return': 2.780933, 'annual_return': 0.0, 'sharpe': 1.0036, 'calmar': 0.6485, 'max_drawdown': -0.386987, 'fills': 6918, 'commission': 12517.45, 'funding_paid': 30332.06, 'turnover': 0.0712}`
- **H2 Yearly**: `{'2021': {'total_return': 1.325101, 'annual_return': 0.0, 'sharpe': 2.7541, 'calmar': 9.7238, 'max_drawdown': -0.136829, 'n_days': 365}, '2022': {'total_return': -0.051208, 'annual_return': 0.0, 'sharpe': -0.102, 'calmar': -0.1828, 'max_drawdown': -0.280188, 'n_days': 365}, '2023': {'total_return': 0.051014, 'annual_return': 0.0, 'sharpe': 0.3347, 'calmar': 0.2539, 'max_drawdown': -0.20096, 'n_days': 365}, '2024': {'total_return': 0.240185, 'annual_return': 0.0, 'sharpe': 0.9747, 'calmar': 1.0518, 'max_drawdown': -0.227672, 'n_days': 366}, '2025': {'total_return': -0.038767, 'annual_return': 0.0, 'sharpe': -0.0411, 'calmar': -0.2188, 'max_drawdown': -0.177198, 'n_days': 365}, '2026': {'total_return': 0.367927, 'annual_return': 0.0, 'sharpe': 1.5365, 'calmar': 3.2371, 'max_drawdown': -0.122238, 'n_days': 343}}`
- **EW10 Yearly**: `{'2021': {'total_return': 9.020671, 'annual_return': 0.0, 'sharpe': 2.6468, 'calmar': 14.0425, 'max_drawdown': -0.646914, 'n_days': 365}, '2022': {'total_return': -0.625529, 'annual_return': 0.0, 'sharpe': -0.9985, 'calmar': -0.972, 'max_drawdown': -0.643556, 'n_days': 365}, '2023': {'total_return': 1.249782, 'annual_return': 0.0, 'sharpe': 1.7747, 'calmar': 3.4149, 'max_drawdown': -0.365978, 'n_days': 365}, '2024': {'total_return': 0.704935, 'annual_return': 0.0, 'sharpe': 1.1629, 'calmar': 1.5366, 'max_drawdown': -0.457143, 'n_days': 366}, '2025': {'total_return': -0.525595, 'annual_return': 0.0, 'sharpe': -0.628, 'calmar': -0.8472, 'max_drawdown': -0.620381, 'n_days': 365}, '2026': {'total_return': -0.497144, 'annual_return': 0.0, 'sharpe': -1.1275, 'calmar': -0.8678, 'max_drawdown': -0.597857, 'n_days': 343}}`
