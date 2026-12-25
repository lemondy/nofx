# Pre-Registration: Unlevered 60/40 All-Weather Core — `LONG100` + `TSMOM_LONG_CASH_VOL15` (S1, 2013–2026H1)

- **Date**: 2026-12-20
- **Track & Planned K**: `fq_us` (current `K = 52` -> planned `K = 53, 54`, `K_increment = 2`)
- **Stage**: S1 Multi-Cycle Offline Screening (`scripts/backtest/nt_engine.py`, NautilusTrader 1.222.0 + QuantStats 0.0.86)
- **Motivation (Strict Separation from Frozen Scheme 2)**: Scheme 2 (`2026-12-20-cross-asset-tsmom-voltarget-prereg.md`, `SHA-256: 5a16c873...`) remains **100% frozen and untouched**. In Scheme 2, `TSMOM_LONG_CASH_VOL15` (`K=51`, unlevered `0.77x` gross, zero shorting, `avg_turn=0.042`) achieved `SR 1.284 / MaxDD -6.99% / Calmar 0.972`. This separate preregistration formally tests whether pairing `LONG100_UNGATED` with the **unlevered, zero-short** `TSMOM_LONG_CASH_VOL15` improves risk-adjusted compounding over both `LIVE_EXACT` and Scheme 2's `K=52` winner (`BLEND_60_40_LONG100_TSMOM`, which used `2.0x`-capped bi-directional `TSMOM_BI_VOL15`).

---

## 1. Frozen Universe, Window, Costs & Baselines

- **US Equity Sleeve (`us_broad`)**: `541` low-survivorship S&P 500 stocks (`2013-01-02 .. 2026-06-08`, `3,378` NYSE trading days, `169` 20td rebalances).
- **Cross-Asset Sleeve (`data/factor_mining/cross_asset/`)**:
  - **9-asset full**: `SPY, EFA, IEF, TLT, GLD, DBC, UUP` + `BTC, ETH` (entering strictly after `252` trading days).
  - **7-asset TradFi-only ablation**: `SPY, EFA, IEF, TLT, GLD, DBC, UUP` (zero crypto).
- **Holdout**: `2026-06-18+` strictly sealed and excluded.
- **Execution & Costs**: `scripts/backtest/nt_engine.py`, `next_open`, `commission = 0.0005` (5 bps/fill), `slippage = 0.0003` (3 bps/fill), `cash_rate = 0.0`.
- **Mandatory Live Baseline (`AGENTS.md`, 2026-12-19)**: `LIVE_EXACT` (`mom_ls_invvol_v1` `0.50/0.50`, `±20%` stops, `drawdown_scale=True`, `us_broad`).
- **Secondary Reference Benchmarks**: `LONG100_UNGATED`, `SPY_BH`, and Scheme 2's `K=52` winner `BLEND_60_40_LONG100_TSMOM_BI`.

---

## 2. Exact Strategy Arms (Zero Parameter Sweeps)

- `TSMOM_LONG_CASH_VOL15` (9 assets): every 20 trading days, `s_i = 1` if `close_i[d] > SMA210(close_i)[d]` else `0`, `w_i = min((0.15 / N_elig) / max(vol60_i, 0.02), 0.35)`, gross capped at `1.00x`, `leverage = 1.0`.
- `TSMOM_LC_EX_CRYPTO_VOL15` (7 TradFi ETFs): identical rule restricted to 7 ETFs (`leverage = 1.0`).

### Primary Trials (`fq_us K = 53, 54`)
1. **`BLEND_60_40_LONG100_LC` (`K=53`)**: Daily-rebalanced `60% LONG100_UNGATED + 40% TSMOM_LONG_CASH_VOL15` (`unlevered`, zero shorting across both sleeves!).
2. **`BLEND_60_40_LONG100_LC_EX_CRYPTO` (`K=54`)**: Daily-rebalanced `60% LONG100_UNGATED + 40% TSMOM_LC_EX_CRYPTO_VOL15` (`unlevered`, zero shorting, zero crypto!).

### Explicit Non-K Diagnostics
1. `BLEND_70_30_LONG100_LC` (`70% LONG100 + 30% TSMOM_LC`)
2. `BLEND_60_40_LIVE_LC` (`60% LIVE_EXACT + 40% TSMOM_LC`)
3. `BLEND_60_40_LONG100_TSMOM_BI` (direct comparison to Scheme 2 `K=52`)
4. `TSMOM_LC_EX_CRYPTO_VOL15`, `TSMOM_LONG_CASH_VOL15`, `TSMOM_BI_VOL15`, `LONG100_UNGATED`, `LIVE_EXACT`, `SPY_BH`
5. Sub-window `2018-01-02 .. 2026-06-08` and `2022 only` isolation.

---

## 3. Causality & Four-Risk Check

1. **Future Data**: All signals (`12-1m`, `SMA210`, `vol60`) strictly causal through `close[d]`; orders fill `next_open[d+1]`.
2. **Survivorship Bias**: `us_broad` low-survivorship S&P 500 + zero-survivorship 7 TradFi ETFs (`EX_CRYPTO` isolates crypto listing bias).
3. **Label Overlap**: Weekly clustered `z_week` across `~700` independent weeks (`2013–2026H1`).
4. **Multiple Testing**: Explicitly increments `fq_us K = 53, 54` (+2); discloses that `TSMOM_LONG_CASH_VOL15` was observed in Scheme 2 (`K=51`), so **confirmation still requires sealed holdout S3 or forward paper S2!**

---

## 4. Frozen Pass / Fail Decision Rules

For each primary trial (`K=53`, `K=54`):
- **`screen_pass`** if ALL of:
  1. `sharpe > 1.05` AND `sharpe > LIVE_EXACT.sharpe` AND `total_return > LIVE_EXACT.total_return` AND `calmar > LIVE_EXACT.calmar`;
  2. Weekly paired vs `LIVE_EXACT`: `mean_diff_bps > 0` AND `z_week >= 1.65`;
  3. **Tail-risk gate**: `abs(max_drawdown) <= abs(SPY_BH.max_drawdown) - 0.10` (`>= 10 pp` shallower than `SPY_BH`);
  4. **Diversification value**: `calmar > LONG100_UNGATED.calmar`;
  5. Positive return in **`3/3`** sub-periods (`2013–2017`, `2018–2021`, `2022–2026H1`).
- **`partial`** if beats `LIVE_EXACT` (`z_week >= 1.65`) and cuts `MaxDD` vs both `SPY_BH` and `LONG100_UNGATED`, missing one strict gate.
- **`fail`** otherwise.

**Safety Boundary**: Read-only S1 research. Live trading configs untouched.
