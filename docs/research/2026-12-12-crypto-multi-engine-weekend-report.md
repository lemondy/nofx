# Crypto Multi-Engine & Weekend 38h S1 Study Report (2026-12-12)

- **Preregistration**: `docs/research/2026-12-12-crypto-multi-engine-weekend-s1-prereg.md` (`sha256: ca768f782fc34c194bc7c68bb2bd33bdacebc700c81c2e36563fc4ae8a83d537`)
- **Engine**: `scripts/backtest/nt_engine.py` (`NautilusTrader 1.222.0` + QuantStats, `1d` + `1h`, `next_open`, 5bp+3bp+Carry)
- **Elapsed**: `32.58s`

## Primary Pre-Registered Trials (`fq_crypto K=33..35`)

| Portfolio | VAL (Ret / SR / Calmar / MaxDD) | HOLDOUT (Ret / SR / Calmar / MaxDD) | Paired VAL bps/d (z) | Paired HO bps/d (z) | Placebo p | Verdict |
|---|---|---|---|---|---|---|
| `B_cs_ls` (Baseline) | -35.40% / -2.082 / -0.854 / -42.02% | +2.91% / 0.380 / 0.385 / -16.38% | baseline | baseline | - | - |
| `H1 50% Base + 50% EMA6/60` | -10.30% / -0.261 / -0.413 / -25.34% | +21.99% / 1.759 / 5.403 / -9.78% | +9.62 (+1.43) | +10.16 (+1.11) | 0.0476 | **partial** |
| `H2 50% Base + 50% Weekend38h` | -23.13% / -1.722 / -0.845 / -27.76% | +18.30% / 2.063 / 9.518 / -4.53% | +4.58 (+0.95) | +7.89 (+1.21) | 0.619 | **partial** |
| `H3 3-Engine Fusion` | -10.81% / -0.445 / -0.526 / -20.88% | +24.57% / 2.348 / 9.280 / -6.45% | +9.02 (+1.40) | +11.05 (+1.35) | 0.0952 | **partial** |

## Standalone Sub-Engines & Weekend Attribution Diagnostics (Non-K)

- **D2 Standalone `EMA6/EMA60` Bi-Dir CTA**: VAL `+16.52% / SR 0.562 / DD -31.73%`, HOLDOUT `+41.13% / SR 1.911 / DD -13.77%`
- **D3 Standalone `Weekend 38h (1h)` MR**: VAL `-10.52% / SR -0.408 / DD -25.44%` (`fills=503`), HOLDOUT `+34.91% / SR 3.029 / DD -6.61%` (`fills=218`)
- **D1 `B_cs_ls` Weekday vs Weekend**: VAL={'weekday_mon_fri': {'n_days': 255, 'mean_bps': -9.78, 'cum_return': -0.2333, 'sharpe_ann': -1.4, 'win_rate': 0.4471}, 'weekend_sat_sun': {'n_days': 104, 'mean_bps': -16.05, 'cum_return': -0.1574, 'sharpe_ann': -1.838, 'win_rate': 0.4231}} | HO={'weekday_mon_fri': {'n_days': 122, 'mean_bps': 12.25, 'cum_return': 0.1497, 'sharpe_ann': 1.546, 'win_rate': 0.5574}, 'weekend_sat_sun': {'n_days': 49, 'mean_bps': -22.16, 'cum_return': -0.1049, 'sharpe_ann': -2.412, 'win_rate': 0.3878}}
- **VAL Daily Return Correlations**: `{'B_cs_ls': {'B_cs_ls': 1.0, 'CTA_EMA6_60': 0.0977, 'Weekend38h': -0.0052}, 'CTA_EMA6_60': {'B_cs_ls': 0.0977, 'CTA_EMA6_60': 1.0, 'Weekend38h': 0.1191}, 'Weekend38h': {'B_cs_ls': -0.0052, 'CTA_EMA6_60': 0.1191, 'Weekend38h': 1.0}}`
