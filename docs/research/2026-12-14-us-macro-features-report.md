# US Macro & Cross-Asset Features (H1) + Regime Scaler (H2) S1 Report (2026-12-14)

- **Preregistration**: `docs/research/2026-12-14-us-macro-features-prereg.md` (`sha256: cb639eb4876a768303d5fac842ccd3e0c27f92fe69d6c423d97403da4afe855a`)
- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader + QuantStats, `next_open`, 5 bps commission + 3 bps slippage, `holdout` strictly **SEALED**)
- **Val Window**: `2025-06-12` to `2026-06-03` (`49` rebalances, `h=5`)
- **Elapsed**: `580.34s`

| Variant | Features | val_neutral / val_tradable IC | Total Ret | Sharpe | MaxDD | Avg Turnover | Paired vs Base | Placebo p | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| `Base` (ON/ID + MVO) | 176 | 0.01867 / 0.04358 | +39.85% | 1.383 | -16.07% | 0.102 | baseline | - | **-** |
| `H1` (+20 Macro + MVO) | 196 | 0.01637 / 0.03638 | +42.66% | 1.407 | -20.26% | 0.116 | +0.93 bps/d (z=+0.15) | 0.0476 | **partial** |
| `H2` (Base + Stress Scaler) | 176 | 0.01867 / 0.04358 | +39.85% | 1.383 | -16.07% | 0.102 | +0.00 bps/d (z=n/a) | 1.0000 | **fail** |

## Diagnostic: InvVol Portfolio (No MVO)

- `Base InvVol`: Ret `+46.15%`, Sharpe `1.442`, MaxDD `-15.39%`
- `H1 InvVol`: Ret `+49.94%`, Sharpe `1.458`, MaxDD `-14.93%`
- `H2 Scaler Stats`: mean=`0.991`, min=`0.866`, max=`1.000`, pct_scaled=`10.2%`
