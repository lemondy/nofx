# Forensic Outlier Audit: `f_80aea7d6` (`Median`) vs `f_448899ef` (`Mean`)

- **Generated**: 2026-12-20T08:24:53.735726+00:00
- **Val Window**: `2025-06-22 .. 2026-06-18` (`holdout` sealed `>= 2026-06-22`)
- **Stored `zoo.json` `val_ls`**: `f_80aea7d6` = `1.1479876202568564` vs `f_448899ef` = `0.06301613499241193`

## 1. Side-by-Side NautilusTrader Decomposition

| Metric | `f_80aea7d6` (`Median`) | `f_448899ef` (`Mean`) |
|---|---:|---:|
| NT `1×` (5bp/3bp) Ret / SR / DD | +63.64% / +1.61 / -17.9% | -10.96% / -0.13 / -45.5% |
| NT `2×` (10bp/6bp) Ret / SR | +58.44% / +1.51 | -13.33% / -0.21 |
| NT Long-only (0.5x) Ret / SR | +33.14% / +1.05 | +7.72% / +0.43 |
| NT Short-only (0.5x) Ret / SR | +12.31% / +0.48 | -24.08% / -0.29 |
| Frictionless Long / Short / Total | +35.1% / +23.1% / +58.2% | +11.1% / -14.2% / -3.1% |
| Clipped `±50%` / `±30%` daily ret | +35.9% / +34.9% | +22.4% / +31.1% |
| Positive Months | `8/13` | `7/13` |

## 2. Leave-Top-K Winners Out (`f_80aea7d6` in NautilusTrader)

| Subset | Dropped | NT `1×` Ret / SR | NT `2×` Ret / SR |
|---|---|---|---|
| `ex_top_1` | `SIRENUSDT` | +22.35% / +0.83 | +18.62% / +0.72 |
| `ex_top_3` | `AVAAIUSDT, EIGENUSDT, SIRENUSDT` | +12.23% / +0.57 | +8.99% / +0.46 |
| `ex_top_5` | `AVAAIUSDT, BRUSDT, EIGENUSDT, ICPUSDT, SIRENUSDT` | +3.62% / +0.27 | +0.72% / +0.16 |
| `ex_top_10` | `AVAAIUSDT, BRUSDT, EIGENUSDT, FARTCOINUSDT, FETUSDT, ICPUSDT, PENDLEUSDT, PUMPUSDT, SIRENUSDT, ZKUSDT` | -9.14% / -0.37 | -11.45% / -0.49 |

## 3. Top 10 Symbol Contributions (`f_80aea7d6`, frictionless diagnostic)

| Symbol | Total | Long Leg | Short Leg | Days L / S |
|---|---:|---:|---:|---|
| `SIRENUSDT` | +30.95% | +30.95% | +0.00% | 108 / 0 |
| `AVAAIUSDT` | +5.60% | +0.00% | +5.60% | 0 / 45 |
| `EIGENUSDT` | +4.77% | +0.00% | +4.77% | 0 / 256 |
| `BRUSDT` | +4.28% | +4.28% | +0.00% | 62 / 0 |
| `ICPUSDT` | +4.19% | +0.27% | +3.92% | 12 / 67 |
| `ZKUSDT` | +3.86% | +0.00% | +3.86% | 0 / 86 |
| `FARTCOINUSDT` | +2.89% | +0.00% | +2.89% | 0 / 139 |
| `PENDLEUSDT` | +2.82% | +0.00% | +2.82% | 0 / 130 |
| `FETUSDT` | +2.79% | +0.00% | +2.79% | 0 / 147 |
| `PUMPUSDT` | +2.77% | +0.19% | +2.58% | 19 / 133 |

## 4. Top Single-Day Events (`f_80aea7d6`)

| Date | Symbol | Weight | 1d Raw Ret | Portfolio Contrib |
|---|---|---:|---:|---:|
| `2026-04-03` | `SIRENUSDT` | +0.0455 | +268.9% | +12.22% |
| `2026-03-21` | `SIRENUSDT` | +0.0455 | +145.0% | +6.59% |
| `2026-04-15` | `SIRENUSDT` | +0.0417 | +151.5% | +6.31% |
| `2026-03-27` | `SIRENUSDT` | +0.0455 | +107.0% | +4.86% |
| `2026-03-24` | `SIRENUSDT` | +0.0455 | +102.6% | +4.66% |
| `2026-04-29` | `BRUSDT` | +0.0417 | +89.5% | +3.73% |
| `2026-03-01` | `SIRENUSDT` | +0.0455 | +68.3% | +3.10% |
| `2026-03-23` | `BRUSDT` | +0.0455 | +59.5% | +2.70% |

## 5. Monthly Contributions (`f_80aea7d6` vs `f_448899ef`)

| Month | `f_80aea7d6` | `f_448899ef` |
|---|---:|---:|
| `2025-06` | -1.63% | -2.49% |
| `2025-07` | -1.02% | +0.84% |
| `2025-08` | +3.48% | +4.96% |
| `2025-09` | -1.19% | -2.87% |
| `2025-10` | +20.13% | +19.38% |
| `2025-11` | +10.15% | +16.44% |
| `2025-12` | +4.82% | -0.76% |
| `2026-01` | +3.56% | +5.55% |
| `2026-02` | +6.72% | -5.48% |
| `2026-03` | +12.55% | -12.92% |
| `2026-04` | +18.26% | -28.14% |
| `2026-05` | -12.00% | +0.22% |
| `2026-06` | -5.59% | +2.21% |
