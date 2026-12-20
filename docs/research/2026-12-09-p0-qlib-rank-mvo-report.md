# P0 S1 Study Report: Qlib LambdaRank & Convex Beta-Neutral L1-Turnover MVO (2026-12-09)

- **Preregistration**: `docs/research/2026-12-09-p0-qlib-rank-mvo-prereg.md` (`sha256: caec165f616a7438be1b7360b891d356879a7ec9db2d7cb46962e99c86fe9b53`)
- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader + QuantStats, `next_open`, 5 bps commission + 3 bps slippage, `holdout` strictly **SEALED**)
- **Elapsed**: `763.13s`

| Market | Trial | Baseline IC / Cand IC | Base NT (Ret / SR / DD / Turn) | Cand NT (Ret / SR / DD / Turn) | Paired bps/d (z_week) | Placebo p | Verdict |
|---|---|---|---|---|---|---|---|
| `us` (h=5) | `H1a LambdaRank` | 0.01819 -> 0.00783 | +7.90% / 0.528 / -12.20% / 0.776 | +1.54% / 0.187 / -11.91% / 0.636 | -2.73 (-0.34) | 0.381 | **fail** |
| `us` (h=5) | `H1b Blend` | 0.01819 -> 0.01956 | +7.90% / 0.528 / -12.20% / 0.776 | -15.96% / -0.549 / -28.44% / 0.748 | -9.18 (-1.05) | 0.4762 | **fail** |
| `us` (h=5) | `H2 Convex MVO` | 0.01819 (same) | +7.90% / 0.528 / -12.20% / 0.776 | +25.53% / 0.992 / -17.83% / 0.102 | +6.86 (+0.98) | 0.1905 | **partial** |
| `crypto` (h=3) | `H1a LambdaRank` | 0.02057 -> 0.00169 | -25.70% / -1.851 / -30.01% / 0.073 | -36.04% / -2.578 / -38.28% / 0.066 | -4.11 (-0.87) | 0.9048 | **fail** |
| `crypto` (h=3) | `H1b Blend` | 0.02057 -> 0.01204 | -25.70% / -1.851 / -30.01% / 0.073 | -43.25% / -3.400 / -44.67% / 0.061 | -7.45 (-2.28) | 1.0 | **fail** |
| `crypto` (h=3) | `H2 Convex MVO` | 0.02057 (same) | -25.70% / -1.851 / -30.01% / 0.073 | -46.03% / -2.568 / -49.43% / 0.043 | -8.48 (-1.68) | 0.9048 | **fail** |
| `hk` (h=20) | `H1a LambdaRank` | 0.01431 -> -0.00686 | +5.85% / 0.346 / -34.04% / 0.455 | +34.87% / 2.006 / -9.09% / 0.432 | +8.82 (+0.72) | 0.0952 | **fail** |
| `hk` (h=20) | `H1b Blend` | 0.01431 -> 0.00337 | +5.85% / 0.346 / -34.04% / 0.455 | -19.62% / -0.705 / -40.03% / 0.432 | -11.00 (-1.24) | 0.7143 | **fail** |
| `hk` (h=20) | `H2 Convex MVO` | 0.01431 (same) | +5.85% / 0.346 / -34.04% / 0.455 | +4.89% / 0.311 / -30.07% / 0.393 | -0.31 (-0.05) | 0.3333 | **fail** |
