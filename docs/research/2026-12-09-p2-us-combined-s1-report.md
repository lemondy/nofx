# US Qlib Overnight/Intraday + Convex MVO Combined S1 Report (2026-12-09)

- **Preregistration**: `docs/research/2026-12-09-p2-us-combined-s1-prereg.md` (`sha256: 9e1667f512f0549b0495eb8499b36d690b75a36d07712f75fae775c37246704e`)
- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader + QuantStats, `holdout` strictly **SEALED**)
- **Elapsed**: `602.31s`

| Variant | Features | val_neutral / val_tradable IC | Total Ret | Sharpe | MaxDD | Avg Turnover | Paired vs Prod (z_week) | Placebo p | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| `B_prod_us` (Alpha158 + InvVol) | 158 | 0.01819 / 0.03667 | +7.90% | 0.528 | -12.20% | 0.776 | baseline | - | - |
| `Diag_onid_invvol` (ON/ID + InvVol) | 176 | 0.02042 / 0.04516 | +41.82% | 1.163 | -15.85% | 0.740 | diag | - | - |
| `C_onid_mvo` (ON/ID + Convex MVO) | 176 | 0.02042 / 0.04516 | +50.74% | 1.657 | -15.60% | 0.111 | +14.24 (+1.72) | 0.0476 | **screen_pass** |
