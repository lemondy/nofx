# `P2_CROWD` Crypto Crowding-Contrarian — 3-Phase Robustness Report (`fq_crypto K=62–64`)

- **Generated**: 2026-12-24T13:52:09.940365+00:00
- **Preregistration**: `docs/research/2026-12-24-crypto-p2-crowd-s1-prereg.md` (`SHA-256: 308b3cf5e96a0d5c169cd742bdf1df75b493b953fe29ea9737cfb7cfb2834438`)
- **Window**: Full `2023-11-01 .. 2026-05-28` | `val` `2025-05-04 .. 2026-05-28` | **`holdout 2026-05-29+` SEALED**
- **Benchmarks**: Full `BTC +107.67%` / `EW_ALT +8.14%` | `val` `BTC -21.90%` / `EW_ALT -23.24%`
- **Selection-Bias Note**: Separated as non-K diagnostic in `848a5cec...`; confirmation requires forward S2 shadow or one-shot sealed holdout.

## Verdicts (`fq_crypto K=62–64`)
- `P2_CROWD_H3_BARE` (`K=62`): **`screen_pass`** — `{'all_3_phases_pos_sr': True, 'cost_2x_pos': True, 'ex_top3_pos': True, 'placebo_ok': True, 'beats_live_mean_bps': True, 'val_mean_pos': True}`
- `P2_CROWD_H7_BARE` (`K=63`): **`screen_pass`** — `{'all_3_phases_pos_sr': True, 'cost_2x_pos': True, 'ex_top3_pos': True, 'placebo_ok': True, 'beats_live_mean_bps': True, 'val_mean_pos': True}`
- `P2_CROWD_H3_PROT` (`K=64`): **`screen_pass`** — `{'all_3_phases_pos_sr': True, 'cost_2x_pos': True, 'ex_top3_pos': True, 'placebo_ok': True, 'beats_live_mean_bps': True, 'val_mean_pos': True}`

## 1. 3-Phase Mean Summary (`1×` & `2×` Cost, Real Funding)

| Arm | Phases+ | 1× Mean Ret / SR / DD | 2× Mean Ret | `ex_top3` / `ex_top5` | `val` (iso) | `α_ann (t)` / `β_EW` |
|---|---:|---|---:|---|---|---|
| `CRYPTO_LIVE_BASE` | 0/3 | -22.14% / -0.396 / -28.49% | - | -44.5% / -56.8% | -5.08% (-3.20%) | -6.2% (-0.50) / -0.07 |
| `P2_CROWD_H3_BARE` | 3/3 | +74.25% / +1.030 / -25.04% | +50.71% | +18.9% / -2.5% | +10.69% (+9.32%) | +26.0% (+1.65) / -0.06 |
| `P2_CROWD_H7_BARE` | 3/3 | +64.92% / +0.844 / -40.24% | +51.86% | +13.8% / -5.4% | +23.92% (+24.15%) | +26.1% (+1.50) / -0.05 |
| `P2_CROWD_H3_PROT` | 3/3 | +58.36% / +1.009 / -15.00% | +34.01% | +8.8% / -8.7% | +7.89% (+9.19%) | +21.4% (+1.88) / -0.12 |
| `NEG_AR_ONLY` | 3/3 | +57.34% / +0.880 / -22.70% | +36.04% | +9.3% / -8.7% | +8.09% (+7.54%) | +21.8% (+1.43) / -0.05 |
| `NEG_TAR_ONLY` | 3/3 | +94.85% / +1.248 / -25.80% | +68.73% | +33.9% / +11.5% | +13.46% (+12.42%) | +30.3% (+1.94) / -0.07 |
| `P2_CROWD_H3_PROT_CAP6` | 3/3 | +30.66% / +0.577 / -22.08% | +8.95% | -24.5% / -43.4% | -5.41% (-4.63%) | +14.3% (+1.16) / -0.12 |

## 2. Per-Phase Breakdown & Sub-Periods

| Arm | Phase | Full Ret / SR / DD | 2× Ret | `early` | `mid` | `val` | `ex_top3` |
|---|---:|---|---:|---:|---:|---:|---:|
| `CRYPTO_LIVE_BASE` | p=0 | -23.15% / -0.387 / -24.65% | - | -9.1% | -12.5% | -3.7% | -45.5% |
| `CRYPTO_LIVE_BASE` | p=1 | -32.99% / -0.683 / -33.62% | - | -25.9% | +0.9% | -11.1% | -53.0% |
| `CRYPTO_LIVE_BASE` | p=2 | -10.28% / -0.117 / -27.19% | - | -9.0% | -1.7% | -0.5% | -35.0% |
| `P2_CROWD_H3_BARE` | p=0 | +55.84% / +0.868 / -30.97% | +34.70% | +16.5% | +16.4% | +12.8% | +10.5% |
| `P2_CROWD_H3_BARE` | p=1 | +101.78% / +1.285 / -20.12% | +74.51% | +62.6% | +9.8% | +10.7% | +32.2% |
| `P2_CROWD_H3_BARE` | p=2 | +65.13% / +0.939 / -24.02% | +42.91% | +35.6% | +10.1% | +8.6% | +13.9% |
| `P2_CROWD_H7_BARE` | p=0 | +36.48% / +0.576 / -40.54% | +25.51% | -0.1% | +11.8% | +20.9% | -8.7% |
| `P2_CROWD_H7_BARE` | p=2 | +102.91% / +1.160 / -39.29% | +86.79% | +33.0% | +18.5% | +26.5% | +42.9% |
| `P2_CROWD_H7_BARE` | p=4 | +55.37% / +0.795 / -40.88% | +43.26% | +14.0% | +7.1% | +24.3% | +7.1% |
| `P2_CROWD_H3_PROT` | p=0 | +41.66% / +0.782 / -16.20% | +20.25% | +32.2% | +6.4% | -0.7% | -5.6% |
| `P2_CROWD_H3_PROT` | p=1 | +65.06% / +1.090 / -14.83% | +40.02% | +37.6% | +2.2% | +15.3% | +17.2% |
| `P2_CROWD_H3_PROT` | p=2 | +68.36% / +1.154 / -13.97% | +41.75% | +39.1% | +9.5% | +9.0% | +14.7% |
| `NEG_AR_ONLY` | p=0 | +52.38% / +0.848 / -25.50% | +31.83% | +20.4% | +11.8% | +12.6% | +11.0% |
| `NEG_AR_ONLY` | p=1 | +82.92% / +1.151 / -20.00% | +58.46% | +57.2% | +2.6% | +11.7% | +21.7% |
| `NEG_AR_ONLY` | p=2 | +36.72% / +0.642 / -22.59% | +17.84% | +24.9% | +7.8% | +0.1% | -4.9% |
| `NEG_TAR_ONLY` | p=0 | +83.12% / +1.139 / -27.96% | +58.69% | +32.9% | +15.7% | +16.7% | +30.0% |
| `NEG_TAR_ONLY` | p=1 | +106.78% / +1.344 / -23.82% | +78.87% | +81.4% | +13.3% | -1.2% | +42.5% |
| `NEG_TAR_ONLY` | p=2 | +94.64% / +1.259 / -25.60% | +68.63% | +34.4% | +13.7% | +24.8% | +29.2% |
| `P2_CROWD_H3_PROT_CAP6` | p=0 | +18.67% / +0.408 / -25.11% | -0.96% | +16.9% | +7.9% | -8.0% | -34.6% |
| `P2_CROWD_H3_PROT_CAP6` | p=1 | +23.19% / +0.485 / -21.43% | +3.26% | +9.6% | +16.5% | -5.4% | -29.3% |
| `P2_CROWD_H3_PROT_CAP6` | p=2 | +50.12% / +0.838 / -19.71% | +24.55% | +29.7% | +16.6% | -2.8% | -9.7% |

## 3. Placebos (`N=20`) & Paired vs 3-Phase Live Baseline
- Placebos: `h=3` median SR `-0.847` (`p_h3_bare=0.0476`, `p_h3_prot=0.0476`); `h=7` median SR `-0.234` (`p_h7_bare=0.0952`)
- `P2_CROWD_H3_BARE` vs `CRYPTO_LIVE_BASE`: `+8.78 bps/d (z=+1.73)`
- `P2_CROWD_H7_BARE` vs `CRYPTO_LIVE_BASE`: `+8.36 bps/d (z=+1.46)`
- `P2_CROWD_H3_PROT` vs `CRYPTO_LIVE_BASE`: `+7.57 bps/d (z=+1.82)`
