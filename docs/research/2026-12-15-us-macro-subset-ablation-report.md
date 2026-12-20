# US Daily High-SNR Macro Subset Ablation S1 Report (2026-12-15)

- **Preregistration**: `docs/research/2026-12-15-us-macro-subset-ablation-prereg.md` (`sha256: 7833f94039fe6a32b96bb3664d8267002ca4c4f8f0a416ce99445796d4a2ad2a`)
- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader + QuantStats, `next_open`, 5 bps commission + 3 bps slippage, `holdout` strictly **SEALED**)
- **Val Window**: `2025-06-12` to `2026-06-03` (`49` rebalances, `h=5`)
- **Elapsed**: `1637.68s`

| Variant | Features | val_neutral / val_tradable IC | Total Ret | Sharpe | MaxDD | Avg Turnover | Paired vs Base | Placebo p | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| `Base` (ON/ID + MVO) | 176 | 0.01868 / 0.04362 | +39.62% | 1.377 | -16.14% | 0.102 | baseline | - | **-** |
| `A1 (rates4: 10Y/2Y Beta + Shock5/20)` | 180 | 0.01431 / 0.03922 | +33.02% | 1.178 | -18.60% | 0.089 | -1.88 bps/d (z=-0.45) | 0.0952 | **fail** |
| `A2 (risk4: VIX Beta/Shock5 + Credit/DXY Beta)` | 180 | 0.01971 / 0.04233 | +52.09% | 1.691 | -14.95% | 0.117 | +3.44 bps/d (z=+1.70) | 0.0476 | **screen_pass** |
| `A3 (core6: 10Y/Shock5 + VIX/Credit/DXY/Oil)` | 182 | 0.01740 / 0.04111 | +48.45% | 1.575 | -15.49% | 0.110 | +2.52 bps/d (z=+0.78) | 0.0476 | **partial** |

## Diagnostic: InvVol Portfolio (No MVO)

- `Base InvVol`: Ret `+45.76%`, Sharpe `1.433`, MaxDD `-15.19%`
- `A1 (rates4: 10Y/2Y Beta + Shock5/20) InvVol`: Ret `+58.36%`, Sharpe `1.685`, MaxDD `-17.19%`, Paired `+3.42 bps/d (z=+0.85)`
- `A2 (risk4: VIX Beta/Shock5 + Credit/DXY Beta) InvVol`: Ret `+37.47%`, Sharpe `1.251`, MaxDD `-15.46%`, Paired `-2.38 bps/d (z=-0.96)`
- `A3 (core6: 10Y/Shock5 + VIX/Credit/DXY/Oil) InvVol`: Ret `+38.23%`, Sharpe `1.250`, MaxDD `-16.54%`, Paired `-2.10 bps/d (z=-0.70)`
