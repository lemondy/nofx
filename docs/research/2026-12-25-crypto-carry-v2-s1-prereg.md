# Pre-Registration: `crypto_carry` v2 — Multi-Coin Spot-Perp Carry & Cross-Sectional Funding Carry (S1, 2022–2026H1)

- **Date**: 2026-12-25
- **Track & Planned Ledger `K`**: `crypto_carry` (current `K = 1` -> planned `K = 2, 3, 4`, `K_increment = 3`)
- **Stage**: S1 Offline Screening (`scripts/backtest/nt_engine.py`, NautilusTrader `1.222.0` + QuantStats `0.0.86`)
- **Motivation**: Our prior `crypto_carry K=1` (`crypto-funding-carry-v1`) only tested static BTC/ETH spot-perp carry (verdict `weak`: `3.8%` ann / `7.7%` mark-price-fixed, `2025-11..2026-11 ≈ 0%`). To lift overall portfolio Sharpe toward the `1.7–2.0` tier needed for higher compounded returns, this study tests whether (a) **perp-only cross-sectional funding carry** (long negative-funding, short positive-funding coins) and (b) **dynamic Top-5 multi-coin delta-neutral spot-perp carry** capture higher-Sharpe orthogonal structural carry across `2022–2026H1`.

---

## 1. Frozen Universe, Window, Units & Costs

- **Data Source**: Local `data/factor_mining/crypto/` (`100` Binance USDT-M perps with daily `funding`, `84` overlapping coins with `ap_spot_close`).
- **Exact Funding Unit Verification**:
  - Per `scripts/factor_mining/data_fetch.py:304`, `alt_daily/funding/*.json` stores the **mean 8-hour funding rate** per UTC day (e.g., `0.0001` = `0.01%` per 8h = `0.03%` per day = `10.95%` annualized).
  - Per `scripts/backtest/nt_engine.py:186,254`, `CarryConfig(market="crypto", funding_multiplier=3.0)` applies `rate * (3.0 / 3.0) = rate` at each of the `3` eight-hour slots per UTC day (exact parity!).
  - Accordingly, annualized trailing 7-day funding is **`ann_f7 = mean(funding, 7) * 3.0 * 365.0`** (`= mean(funding, 7) * 1095.0`).
- **Evaluation Window**: **`2022-01-15 .. 2026-05-28`** (`~4.37` years).
  - Sub-periods: `y2022` (`2022-01-15..2022-12-31`), `y2023` (`2023-01-01..2023-12-31`), `y2024` (`2024-01-01..2024-12-31`), `val` (`2025-05-04..2026-05-28`).
  - **`holdout 2026-05-29+` STRICTLY SEALED** and excluded from all series.
- **Execution & Costs (`scripts/backtest/nt_engine.py`)**:
  - `next_open` fills, `1×` (`commission=0.0005, slippage=0.0003`, `16 bps` RT per leg) and `2×` (`commission=0.0010, slippage=0.0006`, `32 bps` RT per leg), `initial_capital=100,000`, `leverage=1.0`, `periods_per_year=365`, `funding_multiplier=3.0`.
  - Idle cash earns `0%`.

---

## 2. Primary Trials (`crypto_carry K = 2, 3, 4`, Zero Parameter Search)

1. **`CS_FUNDING_CARRY_H3` (`K=2`)**:
   - Pure perp-only cross-sectional funding carry on `cp.mask` (`top-60` liquid coins), `h=3`, **all 3 phases `p ∈ {0, 1, 2}`**.
   - Signal (strictly causal at close `t`): `-mean(funding, 7, min_periods=5)`.
   - Portfolio: Long bottom-20% (most negative funding) + Short top-20% (most positive funding), equal-weight `0.50/0.50`, no stops, real funding (`1×` & `2×`).
2. **`CS_FUNDING_CARRY_H7` (`K=3`)**:
   - Identical rule at **`h=7`** (**3 spaced phases `p ∈ {0, 2, 4}`**) to cut turnover while harvesting carry (`1×` & `2×`).
3. **`MULTI_SPOT_PERP_CARRY_TOP5` (`K=4`)**:
   - Delta-neutral dynamic multi-coin spot-long + perp-short carry across the `84` coins with both `ap_spot_close` and `funding`.
   - Weekly rebalance check on `dates[0::7]`, causal trailing 7d annualized funding `ann_f7 = mean(funding, 7, min_periods=5) * 1095.0`.
   - Hysteresis rule: keep already-held coins while `ann_f7 >= 0.03` (`3%` ann); exit if `< 0.03` or missing spot/funding; fill open slots (up to `5` coins max) from highest-`ann_f7` candidates with `ann_f7 >= 0.12` (`12%` ann).
   - Weighting: equal weight `1/5 = 0.20` per active coin within each leg (idle slots stay in 0%-yield cash!).
   - Execution 100% via `nt_engine.run_portfolio` as two matched unlevered legs (`50%` capital in Spot Long sleeve with `open=high=low=close=ap_spot_close` and `carry=None`, `50%` capital in Perp Short sleeve with perp OHLCV and real `CarryConfig`), combining daily equity `0.50 * spot_eq + 0.50 * perp_eq` (exact `1.0x` delta-neutral capital basis, zero custom simulator!).
   - Limitation disclosed: `ap_spot_close` provides daily close only (no intraday spot open/high/low); spot-perp basis PnL is reported transparently alongside pure funding earned!

### Explicit Non-K Diagnostics
1. `MULTI_SPOT_PERP_CARRY_TOP5_LOW_THR`: identical to `K=4` with lower entry `>= 0.05` (`5%`), exit `< 0.00` (`0%`) — sensitivity check only.
2. `20×` matched random-score placebos (`SEED = 20261225`) on `CS_FUNDING_CARRY_H7` (`phase 0`) via reused `PortfolioEngineSession`.
3. Per-coin `ex_top3`, `ex_top5`, pure `funding_paid` vs price/basis PnL split, OLS `alpha_ann (t)` vs `BTC_BH` & `EW_ALT_BH`.
4. **Portfolio Synergy Diagnostic**: daily return correlation and `50/50` blend with `EMA6/EMA60-Vol20` (`K=40`) summary curve / overlap check and `BTC_BH`.

---

## 3. Causality & Four-Risk Check

1. **Future Data**: `mean(funding, 7)` strictly trailing through close `t`; fills at `open[t+1]`; `holdout 2026-05-29+` strictly sealed.
2. **Survivorship Bias**: Core `100` (`84` spot overlap) carries known survivorship bias; explicitly disclosed alongside `ex_top3` / `ex_top5`.
3. **Label Overlap**: Weekly clustered SE (`t_alpha`, `z_week`) + `3`-phase averages on `CS` arms.
4. **Multiple Testing**: Explicitly increments `crypto_carry K = 2, 3, 4` (+3).

---

## 4. Frozen Decision Rules (`K = 2, 3, 4`)

- **`screen_pass`** if ALL of:
  1. `1× total_return > 0.0` AND `sharpe >= 0.70`;
  2. `2× total_return > 0.0`;
  3. `val` (`2025-05-04..2026-05-28`) `total_return > 0.0`;
  4. `max_drawdown >= -0.25`;
  5. Additionally for CS arms (`K=2, 3`): `3/3` phases positive AND `ex_top3_ret_pct > 0.0` AND `placebo_p <= 0.10`.
- **`partial`** if `1× total_return > 0.0` AND `sharpe >= 0.30`, failing at least one strict gate.
- **`fail`** otherwise.

**Safety Boundary**: Read-only S1 research. Live trading configs (`data/data.db`) are **never** modified by this study.
