# P1 S1 Study Report: Orthogonal Non-OHLCV & Microstructure Features (2026-12-09)

- **Preregistration**: `docs/research/2026-12-09-p1-orthogonal-features-prereg.md` (`sha256: 659102fe3ecc45f3dd335beba8578954e61c271ad841cbd054cc1b859d3b75bd`)
- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader + QuantStats, `next_open`, 5 bps commission + 3 bps slippage, `holdout` strictly **SEALED**)
- **Elapsed**: `887.47s`

| Market | Trial (Features) | Base -> Cand val_neutral IC (val_tradable IC) | Base NT (Ret / SR / DD) | Cand NT (Ret / SR / DD) | Paired bps/d (z_week) | Placebo p | Verdict |
|---|---|---|---|---|---|---|---|
| `us` (h=5) | `qlib-us-overnight-intraday-v1` (158->176) | 0.01819 -> 0.02042 (0.03667 -> 0.04516) | +7.90% / 0.528 / -12.20% | +41.82% / 1.163 / -15.85% | +12.48 (+1.52) | 0.0476 | **partial** |
| `hk` (h=20) | `qlib-hk-overnight-intraday-v1` (158->176) | 0.01431 -> 0.01379 (-0.09301 -> -0.10005) | +5.85% / 0.346 / -34.04% | -24.39% / -0.733 / -48.21% | -12.81 (-1.08) | 0.6667 | **fail** |
| `hk` (h=20) | `qlib-hk-adr-leadlag-v1` (158->166) | 0.01431 -> 0.01203 (-0.09301 -> -0.0766) | +5.85% / 0.346 / -34.04% | -28.99% / -0.935 / -50.22% | -15.33 (-1.43) | 0.8095 | **fail** |
| `crypto` (h=3) | `qlib-crypto-carry-basis-v1` (164->174) | 0.02057 -> 0.02298 (0.01033 -> 0.01302) | -25.70% / -1.851 / -30.01% | -23.81% / -1.664 / -31.06% | +0.71 (+0.46) | 0.4286 | **partial** |
