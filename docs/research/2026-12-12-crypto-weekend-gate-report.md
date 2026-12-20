# Crypto Weekend De-Risking / Flat Gate S1 Study Report (2026-12-12)

- **Preregistration**: `docs/research/2026-12-12-crypto-weekend-gate-s1-prereg.md` (`sha256: d13ab35dedd9b7b7a9e59cf83c8ac20e152bb13adb1728a485f8280d7bb8f279`)
- **Engine**: `scripts/backtest/nt_engine.py` (`NautilusTrader 1.222.0` + QuantStats, `1d`, `next_open`, 5bp+3bp+Carry)
- **Factors (`h=3`)**: `['f_25a5a0db', 'f_1f2a9b89']` | **Elapsed**: `166.96s`

## Primary Trials (`fq_crypto`, Change Type `C`)

| Portfolio | PRE_VAL 2022–2025 (Ret / SR / DD) | VAL 2025–2026 (Ret / SR / DD) | HOLDOUT 2026 (Ret / SR / DD) | Paired PRE / VAL / HO bps/d (z) | Placebo p (20x 2d/wk) | Verdict |
|---|---|---|---|---|---|---|
| `B_cs_ls` (Baseline) | -18.27% / -0.198 / -38.81% | +2.15% / 0.208 / -15.69% | -21.36% / -1.923 / -21.36% | baseline | - | - |
| `B_static_5_7` (VAL Diag) | - | +2.61% / 0.242 / -11.11% | - | VAL -0.22 (-0.15) | diag | diag |
| `H1 Weekend Flat 0%` | -37.57% / -0.726 / -45.64% | -10.65% / -0.484 / -18.73% | -13.67% / -1.282 / -14.54% | -2.63 (-1.84) / -3.90 (-1.18) / +4.69 (+1.11) | 0.619 (med SR -0.3608) | **fail** |
| `H2 Weekend Half 50%` | -32.19% / -0.534 / -42.23% | -4.66% / -0.134 / -16.14% | -20.28% / -1.994 / -20.28% | -1.80 (-1.99) / -2.05 (-1.04) / +0.59 (+0.29) | 0.7619 (med SR 0.0054) | **fail** |

## Weekday vs Weekend Attribution (`B_cs_ls`) & 6 Shifted 2-Day Windows

- **PRE_VAL Attribution**: `{'weekday_mon_fri': {'n_days': 778, 'mean_bps': -4.05, 'cum_return': -0.3104, 'sharpe_ann': -0.545, 'win_rate': 0.5051}, 'weekend_sat_sun': {'n_days': 311, 'mean_bps': 5.97, 'cum_return': 0.1853, 'sharpe_ann': 0.605, 'win_rate': 0.5531}}`
- **VAL Attribution**: `{'weekday_mon_fri': {'n_days': 255, 'mean_bps': 0.87, 'cum_return': 0.0032, 'sharpe_ann': 0.115, 'win_rate': 0.5529}, 'weekend_sat_sun': {'n_days': 104, 'mean_bps': 2.34, 'cum_return': 0.0182, 'sharpe_ann': 0.218, 'win_rate': 0.5769}}`
- **HOLDOUT Attribution**: `{'weekday_mon_fri': {'n_days': 138, 'mean_bps': -8.65, 'cum_return': -0.1217, 'sharpe_ann': -1.135, 'win_rate': 0.471}, 'weekend_sat_sun': {'n_days': 55, 'mean_bps': -19.57, 'cum_return': -0.1046, 'sharpe_ann': -1.995, 'win_rate': 0.5273}}`
- **All 6 Shifted 2-Day Windows (`VAL`)**: `[{'window': 'shift_6_0', 'flat_ret': -0.077418, 'flat_sr': -0.3214, 'half_ret': 0.023643, 'half_sr': 0.2182}, {'window': 'shift_0_1', 'flat_ret': -0.087786, 'flat_sr': -0.38, 'half_ret': -0.036958, 'half_sr': -0.0801}, {'window': 'shift_1_2', 'flat_ret': -0.014951, 'flat_sr': 0.0165, 'half_ret': 0.014492, 'half_sr': 0.1745}, {'window': 'shift_2_3', 'flat_ret': -0.056632, 'flat_sr': -0.2369, 'half_ret': -0.033782, 'half_sr': -0.0801}, {'window': 'shift_3_4', 'flat_ret': -0.110625, 'flat_sr': -0.6143, 'half_ret': -0.068487, 'half_sr': -0.2926}, {'window': 'shift_4_5', 'flat_ret': 0.031577, 'flat_sr': 0.2703, 'half_ret': 0.01964, 'half_sr': 0.199}]`
