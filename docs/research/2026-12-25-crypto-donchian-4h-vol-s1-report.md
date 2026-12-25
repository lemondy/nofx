# `BTC/ETH 4h Donchian 40/20 + Vol-Scale` vs `EMA6_60-Vol20` — S1 Report

- **Generated**: 2026-12-25T15:22:34.531977+00:00
- **Preregistration**: `docs/research/2026-12-25-crypto-donchian-4h-vol-s1-prereg.md` (`SHA-256: 9c38559983e99f1d94b08de6e912e41278816fab70c802b74c296e80b56d6142`)
- **Window**: `2020-01-15..2026-05-28` (overlap vs `EMA6_60-Vol20`: `2021-01-01..2026-05-28`, `holdout 2026-05-29+` **SEALED**)
- **Selected S2 Variant**: **`VOL25`** (`beats_ema_any=False`)

## Primary Verdicts (`fq_crypto K=72–73`)
- **H1 (`K=72`) `BTC_ETH_DON4H_40_20_VOL20`**: **`partial`** — `{'ret_pos': True, 'sr_ge_070': True, 'cost_2x_pos': True, 'early_pos': True, 'late_pos': True, 'val_pos': True, 'dd_ok': True, 'beats_ema_overlap_sr': False}`
- **H2 (`K=73`) `BTC_ETH_DON4H_40_20_VOL25`**: **`partial`** — `{'ret_pos': True, 'sr_ge_070': True, 'cost_2x_pos': True, 'early_pos': True, 'late_pos': True, 'val_pos': True, 'dd_ok': True, 'beats_ema_overlap_sr': False}`

## Head-to-Head Summary (`1×` & `2×`, Real Binance Funding × `3.0`)

| Arm | Full 1× Ret / CAGR / SR / DD | 2× Ret | `overlap 2021–26` / `2023–26` / `val` | Trades / PF / Avg | Gross / Funding |
|---|---|---:|---|---|---|
| `H1 DON4H_VOL20 (K=72)` | +133.73% / +14.26% / +1.076 / -12.50% | +119.50% | +63.3% (+0.78) / +59.5% (+1.13) / +6.0% (+0.56) | 204 / 1.92 / +2.37% | 15.4% / +29175 |
| `H2 DON4H_VOL25 (K=73)` | +180.64% / +17.59% / +1.094 / -15.18% | +159.93% | +78.4% (+0.78) / +76.6% (+1.12) / +7.4% (+0.56) | 204 / 1.89 / +2.36% | 18.9% / +39112 |
| `diag EMA6_60_VOL20_10COIN_EXACT` | +203.63% / +22.81% / +0.921 / -41.16% | - | +203.6% (+0.92) / +27.5% (+0.42) / -0.3% (+0.10) | 545 / 1.48 / -0.98% | 50.8% / +31561 |
| `diag BTC_ETH_DON4H_UNSCALED` | +324.39% / +25.47% / +0.791 / -36.02% | - | +118.6% (+0.58) / +102.6% (+0.83) / +12.9% (+0.54) | 206 / 1.54 / +2.56% | 40.6% / +129653 |
| `diag BTC_ETH_DON4H_DAILY_SYNC` | +107.18% / +12.11% / +0.801 / -18.56% | - | +43.0% (+0.52) / +42.0% (+0.73) / +4.5% (+0.37) | 204 / 1.56 / +1.78% | 18.8% / +35276 |
| `diag BTC_BH_SPOT` | +730.29% / +39.41% / +0.856 / -76.68% | - | +149.6% (+0.58) / +341.0% (+1.16) / -22.3% (-0.36) | 0 / 0.00 / +0.00% | 0.0% / +0 |

## Synergy (`50/50` Blend vs `EMA6_60-Vol20`, `2021-01-01..2026-05-28`)
```json
{
  "VOL20": {
    "corr_ema": 0.167,
    "blend50_ema": {
      "total_return": 1.214962,
      "cagr": 0.158575,
      "sharpe": 1.0458,
      "calmar": 0.8392,
      "max_drawdown": -0.188964,
      "volatility": 0.15178,
      "periods": 1973
    }
  },
  "VOL25": {
    "corr_ema": 0.162,
    "blend50_ema": {
      "total_return": 1.317992,
      "cagr": 0.168366,
      "sharpe": 1.0585,
      "calmar": 0.894,
      "max_drawdown": -0.188328,
      "volatility": 0.15895,
      "periods": 1973
    }
  },
  "UNSCALED": {
    "corr_ema": 0.186,
    "blend50_ema": {
      "total_return": 1.648799,
      "cagr": 0.197575,
      "sharpe": 0.8799,
      "calmar": 0.8413,
      "max_drawdown": -0.234843,
      "volatility": 0.236931,
      "periods": 1973
    }
  }
}
```
