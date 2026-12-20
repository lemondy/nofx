# Crypto Order-Flow & Trade-Intensity Microstructure S1 Report

- **Generated**: 2026-12-17T16:02:05.839890+00:00
- **Preregistration**: `docs/research/2026-12-17-crypto-microstructure-prereg.md` (`SHA-256: abfaa34a21675bd66633055fc0e9ed201fe80a0304f6e6bddf2346164b2f29b5`)
- **Engine**: NautilusTrader + QuantStats (`scripts/backtest/nt_engine.py`), `SEED = 20261217`, `PLACEBO_DRAWS = 20`

## Summary Table (OOS Validation Window)

| Trial | Subset | +Feats | Base RankIC | Cand RankIC | Base Ret | Cand Ret | Base SR | Cand SR | Cand MaxDD | Paired bps/d (z_w) | Placebo p | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---|
| `h1_micro12` | `micro12` | +12 | +0.0234 | +0.0239 | -16.92% | -10.53% | -1.190 | -0.704 | -17.98% | +2.05 (z=+0.97) | 0.5714 | **partial** |
| `h2_ofi7` | `ofi7` | +7 | +0.0234 | +0.0225 | -16.92% | -6.09% | -1.190 | -0.372 | -12.68% | +3.39 (z=+1.62) | 0.4762 | **partial** |
| `h3_activity5` | `activity5` | +5 | +0.0234 | +0.0239 | -16.92% | -12.12% | -1.190 | -0.837 | -15.20% | +1.55 (z=+1.12) | 0.5714 | **partial** |
