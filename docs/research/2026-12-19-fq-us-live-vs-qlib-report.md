# US Live Baseline (`mom_ls_invvol_v1`) vs Qlib Multi-Factor (`base_180`) 8.5-Year Head-to-Head Report

- **Generated**: 2026-12-19T03:33:03.479535+00:00
- **Preregistration**: `docs/research/2026-12-19-fq-us-live-vs-qlib-prereg.md` (`SHA-256: 42ed4b17261d8ae344d02708deaa2f9235f9523c3f6df2bdabac0f03aca8bd8e`)
- **Window**: `2018-01-02` -> `2026-06-08` (2119 trading days, `holdout 2026-06-18+` **SEALED**)
- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader 1.222.0 + QuantStats, `next_open`, 5 bps commission + 3 bps slippage)
- **Verdicts**: `H1_QLIB_PAPER_EXACT` = **`fail`** (`2/8` folds+), `H2_QLIB_MATCHED_RISK` = **`fail`** (`2/8` folds+, placebo `p=0.1905`)

## 1. Tradable US Universe (`88` bStock underlyings, SAME universe & costs)
> Note: today's bStock list carries winner/survivorship bias over 2018–2026; it affects both strategies equally. See Section 3 for the low-survivorship S&P 500 broad check.

| Arm | Total Ret | CAGR | Ann Vol | Sharpe | MaxDD | Avg Turn | Paired vs Baseline (z_w) | Role / Verdict |
|---|---:|---:|---:|---:|---:|---:|---|---|
| **`LIVE_EXACT` (`mom_ls_invvol_v1`, DD缩放+20%止损)** | +84.47% | +7.54% | 11.94% | 0.668 | -22.12% | 0.073 | baseline | **LIVE BASELINE** |
| `LIVE_EXACT_UNIV90` (`us_momentum_universe.json`) | +100.13% | +8.58% | 12.46% | 0.723 | -23.13% | 0.069 | — | parity diag |
| `LIVE_NO_DD` (`mom_ls_invvol_v1`, 关DD缩放) | +166.56% | +12.34% | 17.10% | 0.766 | -27.78% | 0.073 | — | pure-signal ref |
| **`H1_QLIB_PAPER_EXACT` (`base_180` MVO, 无L止损/关DD)** | +8.05% | +0.92% | 19.58% | 0.145 | -51.59% | 0.090 | -2.04 (z=-0.68) | **fail** |
| **`H2_QLIB_MATCHED_RISK` (`base_180` MVO, 匹配实盘风控)** | -10.14% | -1.26% | 6.25% | -0.172 | -30.19% | 0.090 | -3.59 (z=-2.26) | **fail** |
| `QLIB_MVO_NO_DD` (`base_180` MVO, 关DD vs `LIVE_NO_DD`) | -10.42% | -1.30% | 19.44% | 0.030 | -59.18% | 0.090 | -4.97 (z=-1.51) | pure-signal diag |
| `QLIB_INVVOL_NO_DD` (`base_180` InvVol, 关DD vs `LIVE_NO_DD`) | -6.22% | -0.76% | 13.91% | 0.015 | -33.21% | 0.676 | -5.12 (z=-1.85) | no-MVO diag |

## 2. Diversification Blend & Market Benchmark (`2018–2026H1`)
- Daily return correlation (`LIVE_NO_DD` vs `QLIB_MVO_NO_DD`): **`+0.1329`**
- `BLEND_50_50_NO_DD`: Ret `+63.97%`, Sharpe `0.495`, MaxDD `-31.53%`
- Daily return correlation (`LIVE_EXACT` vs `H2_QLIB_MATCHED_RISK`): **`+0.1676`**
- `BLEND_50_50_DD_SCALED`: Ret `+30.64%`, Sharpe `0.477`, MaxDD `-21.57%`
- `SPY` Buy & Hold: Ret `+212.48%`, Sharpe `0.802`, MaxDD `-33.72%`

## 3. Low-Survivorship Broad S&P 500 Check (`541` symbols, InvVol vs InvVol)

| Arm | Total Ret | CAGR | Ann Vol | Sharpe | MaxDD | Avg Turn | Paired vs `LIVE_BROAD_NO_DD` |
|---|---:|---:|---:|---:|---:|---:|---|
| `LIVE_BROAD_DD` (`mom_ls_invvol_v1`, DD缩放) | -0.69% | -0.08% | 6.55% | 0.020 | -20.07% | 0.074 | — |
| `LIVE_BROAD_NO_DD` (`mom_ls_invvol_v1`, 关DD缩放) | +9.01% | +1.03% | 9.81% | 0.154 | -27.61% | 0.074 | baseline |
| `QLIB_BROAD_INVVOL_DD` (`base_180` InvVol, DD缩放) | -26.85% | -3.64% | 6.66% | -0.524 | -31.95% | 0.825 | — |
| `QLIB_BROAD_INVVOL_NO_DD` (`base_180` InvVol, 关DD缩放) | -47.10% | -7.28% | 12.59% | -0.537 | -59.83% | 0.825 | -3.28 (z=-1.48) |

## 4. Year-by-Year Fold Breakdown (Tradable Universe)

| Fold | `LIVE_EXACT` (Ret / SR / DD) | `LIVE_NO_DD` (Ret / SR) | `H1_QLIB_PAPER` (Ret / SR / DD) | `H2_QLIB_MATCHED` (Ret / SR / DD) | `H2` vs `LIVE` bps/d |
|---|---|---|---|---|---|
| `2018` | -3.34% / -0.33 / -7.8% | -3.34% / -0.33 | -17.78% / -1.58 / -19.7% | -14.40% / -1.60 / -16.5% | -4.84 (z=-1.29) |
| `2019` | -8.00% / -1.16 / -10.8% | -8.97% / -0.90 | -12.51% / -1.35 / -12.9% | -5.64% / -1.88 / -5.8% | +0.93 (z=+0.29) |
| `2020` | +4.39% / 0.52 / -6.8% | +14.84% / 0.80 | +0.19% / 0.10 / -20.4% | -0.27% / -0.03 / -7.4% | -1.92 (z=-0.50) |
| `2021` | -8.96% / -1.21 / -13.5% | -14.43% / -0.99 | +18.47% / 1.16 / -14.0% | +2.18% / 0.57 / -4.7% | +4.52 (z=+1.62) |
| `2022` | +3.18% / 0.51 / -5.6% | +10.51% / 0.65 | +1.91% / 0.19 / -13.6% | -0.48% / -0.07 / -3.7% | -1.48 (z=-0.45) |
| `2023` | -4.41% / -1.17 / -6.9% | -8.18% / -0.55 | -20.82% / -1.13 / -24.6% | -5.67% / -1.19 / -7.1% | -0.51 (z=-0.21) |
| `2024` | +24.80% / 2.10 / -7.5% | +57.36% / 2.64 | +6.93% / 0.39 / -21.0% | +1.29% / 0.22 / -5.6% | -8.46 (z=-1.74) |
| `2025-2026H1` | +69.43% / 1.76 / -16.6% | +84.02% / 1.91 | +45.49% / 1.17 / -29.6% | +13.91% / 1.19 / -7.5% | -12.02 (z=-1.79) |
