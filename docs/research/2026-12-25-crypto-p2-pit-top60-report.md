# `P2_CROWD` / `NEG_TAR_ONLY`: Large-Cap Effect vs Survivorship Bias (PIT Top-60 Report)

- **Generated**: 2026-12-24T16:38:09.798047+00:00
- **Preregistration**: `docs/research/2026-12-25-crypto-p2-pit-top60-prereg.md` (`SHA-256: fc3ed21583a4154e4b3dd66549f353144542487c91f3701e491dbeaec04b53cb`)
- **Window**: `2024-01-01 .. 2026-05-28` | **`holdout 2026-05-29+` SEALED**
- **PIT Composition**: `429` distinct coins (`343` non-core, `4` delisted: `['EOSUSDT', 'FRONTUSDT', 'MATICUSDT', 'RNDRUSDT']`), daily core-100 overlap `57.6%`, daily funding cov `57.6%`
- **Benchmarks**: `BTC +66.38%` | `EW_PIT60 -84.55%`

## Headline Binary Attribution
- **`P2_CROWD`**: **`GENUINE_LARGE_CAP`** — zero-fund `STATIC_CORE60 +58.18%` vs `PIT_TOP60 +68.44%` (retention `1.176`, gap `-10.27 pp`, `RANK61_200 +17.36%`)
- **`NEG_TAR_ONLY`**: **`GENUINE_LARGE_CAP`** — zero-fund `STATIC_CORE60 +76.44%` vs `PIT_TOP60 +82.72%` (retention `1.082`, gap `-6.28 pp`, `RANK61_200 +28.15%`)

## Primary Trial Verdicts (`fq_crypto K=68–70`)
- `P2_CROWD_PIT60_H3` (`K=68`): **`partial`** — `{'all_3_phases_pos_sr': True, 'cost_2x_pos': True, 'ex_top3_pos': False, 'placebo_ok': True, 'alpha_sig': False, 'val_mean_pos': True}`
- `NEG_TAR_PIT60_H3` (`K=69`): **`partial`** — `{'all_3_phases_pos_sr': True, 'cost_2x_pos': True, 'ex_top3_pos': False, 'placebo_ok': True, 'alpha_sig': False, 'val_mean_pos': True}`
- `P2_CROWD_PIT60_PROT` (`K=70`): **`fail`** — `{'all_3_phases_pos_sr': False, 'cost_2x_pos': False, 'ex_top3_pos': False, 'placebo_ok': False, 'alpha_sig': False, 'val_mean_pos': True}`

## 1. 3-Phase Mean Summary — Cached Funding (`1×` & `2×`)

| Arm | Phases+ | 1× Ret / SR / DD | 2× Ret | `ex3` / `ex5` | `val` | `α_ann (t)` | `fund_paid` | Core / NonCore PnL |
|---|---:|---|---:|---|---|---|---:|---|
| `STATIC_CORE60_P2` | 3/3 | +70.05% / +1.054 / -25.04% | +48.21% | +16.1% / -5.4% | +10.49% | +22.2% (+1.32) | -10702 | +59352 / +0 |
| `P2_CROWD_PIT60` | 3/3 | +75.23% / +0.698 / -30.00% | +51.57% | -28.4% / -63.6% | +72.28% | +44.3% (+1.46) | -4276 | +34560 / +36399 |
| `P2_CROWD_PIT60_PROT` | 1/3 | +5.26% / +0.102 / -34.84% | -10.41% | -61.4% / -79.0% | +15.03% | +12.1% (+0.45) | -3824 | +43904 / -42469 |
| `PIT_TOP30_P2` | 3/3 | +168.41% / +0.900 / -48.56% | +127.66% | +6.2% / -51.1% | +95.59% | +80.8% (+1.64) | -9597 | +99044 / +59773 |
| `PIT_TOP100_P2` | 3/3 | +118.58% / +1.125 / -26.33% | +90.54% | +22.4% / -5.6% | +65.96% | +43.7% (+1.89) | -3248 | +54666 / +60669 |
| `PIT_RANK61_200_P2` | 2/3 | +18.48% / +0.385 / -32.99% | +2.39% | -7.3% / -17.4% | -4.14% | +2.5% (+0.17) | -1023 | +12087 / +5375 |
| `STATIC_CORE60_TAR` | 3/3 | +90.73% / +1.296 / -25.45% | +66.40% | +31.0% / +8.3% | +13.45% | +26.5% (+1.59) | -12545 | +78183 / +0 |
| `NEG_TAR_PIT60` | 3/3 | +90.82% / +0.754 / -32.43% | +65.91% | -15.8% / -53.2% | +97.17% | +49.5% (+1.63) | -4772 | +47894 / +38151 |
| `PIT_TOP30_TAR` | 3/3 | +108.74% / +0.743 / -53.49% | +77.63% | -32.1% / -82.9% | +63.12% | +73.4% (+1.50) | -9505 | +81967 / +17269 |
| `PIT_TOP100_TAR` | 3/3 | +121.68% / +1.122 / -28.88% | +93.71% | +26.7% / -2.4% | +82.27% | +45.7% (+1.89) | -3387 | +54199 / +64095 |
| `PIT_RANK61_200_TAR` | 3/3 | +29.46% / +0.517 / -30.59% | +11.16% | +4.4% / -5.8% | +2.80% | +6.4% (+0.39) | -1036 | +12130 / +16299 |
| `NEG_AR_PIT60` | 3/3 | +69.44% / +0.697 / -32.41% | +46.15% | -33.8% / -67.1% | +74.83% | +42.1% (+1.40) | -3734 | +26769 / +38941 |

## 2. Strict Zero-Funding Parity (`3`-Phase Mean, Removes Funding Coverage Bias)

| Arm | Phases+ | Zero-Fund Ret / SR / DD | `y2024` | `mid` | `val` | `ex3` |
|---|---:|---|---:|---:|---:|---:|
| `STATIC_CORE60_P2` | 3/3 | +58.18% / +0.925 / -25.47% | +33.2% | +11.2% | +5.1% | +16.1% |
| `P2_CROWD_PIT60` | 3/3 | +68.44% / +0.658 / -30.59% | -8.8% | +8.9% | +68.6% | -28.0% |
| `PIT_TOP30_P2` | 3/3 | +150.55% / +0.856 / -49.05% | -1.0% | +29.6% | +87.0% | +4.0% |
| `PIT_TOP100_P2` | 3/3 | +113.01% / +1.093 / -26.70% | +16.3% | +10.7% | +63.6% | +21.9% |
| `PIT_RANK61_200_P2` | 2/3 | +17.36% / +0.369 / -33.29% | +8.1% | +12.7% | -4.5% | -7.3% |
| `STATIC_CORE60_TAR` | 3/3 | +76.44% / +1.154 / -25.92% | +44.3% | +13.2% | +7.4% | +31.3% |
| `NEG_TAR_PIT60` | 3/3 | +82.72% / +0.712 / -33.94% | -10.3% | +4.1% | +92.8% | -15.8% |
| `PIT_TOP30_TAR` | 3/3 | +93.67% / +0.695 / -54.01% | -1.1% | +23.0% | +55.5% | -31.9% |
| `PIT_TOP100_TAR` | 3/3 | +115.70% / +1.089 / -29.24% | +11.3% | +6.7% | +79.5% | +26.1% |
| `PIT_RANK61_200_TAR` | 3/3 | +28.15% / +0.501 / -30.96% | +6.9% | +16.3% | +2.3% | +4.3% |
| `NEG_AR_PIT60` | 3/3 | +63.58% / +0.662 / -33.26% | -14.8% | +11.1% | +71.5% | -33.2% |

## 3. Placebos (`N=20`, `PIT_TOP60` Funded `h=3`)
- Median SR `-0.725`, max `+0.825` | `p_p2_pit60=0.0952`, `p_neg_tar_pit60=0.0952`, `p_p2_pit60_prot=0.1429`
