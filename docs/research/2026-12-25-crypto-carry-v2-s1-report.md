# `crypto_carry` v2: Multi-Coin Spot-Perp Carry & CS Funding Carry (S1 Report)

- **Generated**: 2026-12-25T01:12:01.473047+00:00
- **Preregistration**: `docs/research/2026-12-25-crypto-carry-v2-s1-prereg.md` (`SHA-256: edf636b8ff8f3dfb2ddc943aa16003165ec557c48cdca774537f00209a2a8e7b`)
- **Window**: `2022-01-15 .. 2026-05-28` (`holdout 2026-05-29+` **SEALED**)
- **Funding Units**: `alt_daily/funding` mean 8h rate × `funding_multiplier=3.0` (exact 3×8h/day settlement); spot-perp overlap `82` coins
- **Benchmarks**: `BTC_BH +70.86%` | `EW_ALT_BH -58.40%`

## Verdicts (`crypto_carry K=2–4`)
- `CS_FUNDING_CARRY_H3` (`K=2`): **`fail`** — `{'ret_pos': True, 'sr_ge_070': False, 'cost_2x_pos': False, 'val_pos': True, 'dd_ok': False, 'all_3_phases_pos': True, 'ex_top3_pos': False, 'placebo_ok': False}`
- `CS_FUNDING_CARRY_H7` (`K=3`): **`fail`** — `{'ret_pos': False, 'sr_ge_070': False, 'cost_2x_pos': False, 'val_pos': True, 'dd_ok': False, 'all_3_phases_pos': False, 'ex_top3_pos': False, 'placebo_ok': False}`
- `MULTI_SPOT_PERP_CARRY_TOP5` (`K=4`): **`partial`** — `{'ret_pos': True, 'sr_ge_070': True, 'cost_2x_pos': True, 'val_pos': False, 'dd_ok': True}`

## 1. Performance Summary (`1×` & `2×`, Real Binance Funding)

| Arm | 1× Ret / CAGR / SR / DD | 2× Ret | `y2022` / `y2023` / `y2024` / `val` | Funding Recv | Extra |
|---|---|---:|---|---:|---|
| `CS_FUNDING_CARRY_H3` (3/3+) | +15.26% / +3.18% / +0.248 / -47.50% | -8.59% | +22.3% / +0.2% / -19.1% / +28.2% | +55955 | `ex3=-90.4% α=+6.5%(+0.61)` |
| `CS_FUNDING_CARRY_H7` (1/3+) | -5.02% / -1.79% / +0.028 / -49.67% | -19.70% | -4.9% / +2.8% / -17.3% / +22.7% | +42282 | `ex3=-86.9% α=+2.1%(+0.21)` |
| `MULTI_SPOT_PERP_CARRY_TOP5 (12%/3%)` | +13.22% / +2.89% / +3.527 / -0.59% | +11.23% | -0.1% / +3.6% / +9.3% / -0.2% | +14892 | `comm=-1193, basis+slip=-474, fills=489/489, slots=1.96` |
| `diag SPOT_PERP_LOW_THR (5%/0%)` | +13.18% / +2.88% / +2.276 / -2.14% | +8.18% | -0.5% / +2.7% / +10.0% / +0.1% | +18044 | `comm=-2960, basis+slip=-1903, fills=1219/1219, slots=4.94` |

### Pre-Ledger Implementation Bugfix Note (`MULTI_SPOT_PERP_CARRY`)
- Initial `--no-ledger` dry run caught two modeling bugs (not logged to ledger): (1) using same-day `ap_spot_close` (23:59 UTC close) as `spot_open` created a ±24% execution timing gap vs `perp_open` (00:00 UTC); fixed to `spot_open = ap_spot_close.shift(1)` (median `spot_open/perp_open = 1.0005`, 98% within `±34 bps`); (2) running two isolated `50k/50k` `leverage=1.0` accounts let the perp short sleeve hit `-$87k` (`bankrupt=True`) in Nov 2024 with zero collateral transfer from the winning spot sleeve (`fills=487/236`). Fixed by running both legs (`S_<SYM>: +0.5w`, `P_<SYM>: -0.5w`, unlevered gross `<= 1.0`) in one unified cross-collateralized `nt_engine.run_portfolio` account (`leverage=2.0` rounding buffer only, zero borrowed capital, `S_` omitted from `funding_rates`).

## 2. Placebos (`N=20`, `CS_H7` phase `0`)
- Median SR `-0.464` | `p_h3=0.1905`, `p_h7=0.2857`

## 3. Synergy Diagnostics vs `EMA6/60-Vol20` & `BTC_BH`
```json
{
  "CS_FUNDING_CARRY_H7": {
    "corr_btc": -0.112,
    "corr_ema_vol20_diag": -0.077,
    "blend50_ema_diag": {
      "ret": 0.284177,
      "sharpe": 0.4426,
      "dd": -0.184328
    },
    "ema_diag_only": {
      "ret": 0.542237,
      "sharpe": 0.5216,
      "dd": -0.368086
    }
  },
  "MULTI_SPOT_PERP_CARRY_TOP5": {
    "corr_btc": -0.006,
    "corr_ema_vol20_diag": 0.019,
    "blend50_ema_diag": {
      "ret": 0.376122,
      "sharpe": 0.6472,
      "dd": -0.192283
    },
    "ema_diag_only": {
      "ret": 0.542237,
      "sharpe": 0.5219,
      "dd": -0.368086
    }
  },
  "MULTI_SPOT_PERP_LOW_THR": {
    "corr_btc": -0.043,
    "corr_ema_vol20_diag": 0.024,
    "blend50_ema_diag": {
      "ret": 0.375865,
      "sharpe": 0.6462,
      "dd": -0.194255
    },
    "ema_diag_only": {
      "ret": 0.542237,
      "sharpe": 0.5219,
      "dd": -0.368086
    }
  }
}
```
