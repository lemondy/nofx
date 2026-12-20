# Pre-Registration: Cross-Asset TSMOM + Volatility Targeting & 60/40 All-Weather Blend (S1, 2013–2026H1)

- **Date**: 2026-12-20
- **Track & Planned K**: `fq_us` (current `K = 49` -> planned `K = 50, 51, 52`, `K_increment = 3`)
- **Stage**: S1 Multi-Cycle Offline Screening (`scripts/backtest/nt_engine.py`, NautilusTrader 1.222.0 + QuantStats 0.0.86)
- **Inspiration**: `paperswithbacktest/awesome-systematic-trading` — `time-series-momentum-effect.py` (Moskowitz-Ooi-Pedersen 2012, 12m bi-directional TSMOM + volatility scaling), `asset-class-trend-following.py` (10m/210d SMA long/cash), and `pysystemtrade` (target-volatility risk parity sizing), evaluated directly against our online live baseline `LIVE_EXACT` (`mom_ls_invvol_v1`) and our Scheme 1 winner `LONG100_UNGATED`.

---

## 1. Frozen Universe, Window, Costs & Baseline

- **Cross-Asset Universe (9 orthogonal macro + crypto instruments, `data/factor_mining/cross_asset/`)**:
  - **Equities (2)**: `SPY` (US Large Cap), `EFA` (Intl Developed)
  - **Rates / Bonds (2)**: `IEF` (US 7–10Y Treasury), `TLT` (US 20Y+ Treasury)
  - **Commodities / Real Assets (2)**: `GLD` (Gold), `DBC` (Broad Commodities)
  - **FX (1)**: `UUP` (US Dollar Index)
  - **Crypto (2, enter strictly after 252 trading-day warmup)**: `BTC` (Yahoo `BTC-USD`, `2014-09-17+`), `ETH` (Yahoo `ETH-USD`, `2017-11-09+`)
- **Alignment & Window**:
  - NYSE (`SPY`) trading calendar from `2013-01-02 .. 2026-06-08` (13.4 years, exact match to Scheme 1's extended `us_broad` window).
  - **`holdout 2026-06-18+` is strictly sealed** and excluded from all series.
  - Sub-periods: `2013–2017`, `2018–2021`, `2022–2026H1` (explicitly isolating the 2022 inflation/rates equity+bond bear market).
- **Execution & Costs**: `scripts/backtest/nt_engine.py`, `next_open` fills, `commission = 0.0005` (5 bps/fill), `slippage = 0.0003` (3 bps/fill), `cash_rate = 0.0` (conservative: idle cash earns 0%).
- **Strict Live Baseline (`AGENTS.md`, 2026-12-19)**:
  - **`LIVE_EXACT`** = `因子量化-美股（实盘）` (`mom_ls_invvol_v1` `0.50/0.50`, `±20%` stops, `drawdown_scale=True`) on low-survivorship `us_broad` (`541` S&P 500 stocks) over `2013-01-02 .. 2026-06-08`.

---

## 2. Exact Strategy Arms (Zero Parameter Sweeps)

All cross-asset arms rebalance every `20` trading days (`next_open`), using strictly causal trailing `vol60 = std(ret_1d[d-59..d]) * sqrt(252)` (floored at `0.02` ann vol to avoid bond/USD blow-ups):

### Primary Trials (Counted Toward `fq_us K = 50, 51, 52`)
1. **`TSMOM_BI_VOL15` (`K=50`)** — Classic Bi-Directional 12m Time-Series Momentum + 15% Target Vol:
   - Signal: `s_i = sign(close_i[d] / close_i[d - 252] - 1)` in `{-1, +1}`.
   - Weight: `w_i = clip(s_i * (0.15 / N_elig) / vol60_i, -0.50, +0.50)`.
   - Total gross leverage capped at `2.00x` (if `sum(|w_i|) > 2.0`, scale proportionally to `2.0`).
   - Account `leverage = 2.0`, no per-asset fixed stop (trend flip / monthly rebalance manages exits).
2. **`TSMOM_LONG_CASH_VOL15` (`K=51`)** — Unlevered Long-Only 210d-SMA Cross-Asset Trend:
   - Signal: `s_i = 1` if `close_i[d] > SMA210(close_i)[d]` else `0`.
   - Weight: `w_i = min((0.15 / N_elig) / vol60_i, 0.35)`.
   - Total gross capped at `1.00x` (100% unlevered, zero short borrow/funding).
3. **`BLEND_60_40_LONG100_TSMOM` (`K=52`)** — All-Weather 10-Year Core Portfolio:
   - Daily return blend: `60%` `LONG100_UNGATED` (low-survivorship `us_broad` momentum long-only) + `40%` `TSMOM_BI_VOL15` (orthogonal cross-asset CTA).

### Explicit Non-K Diagnostics
1. **`TSMOM_EX_CRYPTO_VOL15`**: Identical to `TSMOM_BI_VOL15` on the 7 TradFi ETFs only (`SPY, EFA, IEF, TLT, GLD, DBC, UUP`) — proves whether crisis alpha comes from TradFi macro or solely from BTC/ETH.
2. **`TSMOM_BI_VOL15_CAP1X`**: Identical to `TSMOM_BI_VOL15` capped at `1.00x` gross (unlevered parity).
3. **`LONG100_UNGATED`**: `us_broad` 100% long-only momentum (Scheme 1 top arm).
4. **`BLEND_60_40_EX_CRYPTO`**: `60%` `LONG100_UNGATED` + `40%` `TSMOM_EX_CRYPTO_VOL15`.
5. **`BLEND_60_40_LIVE_TSMOM`**: `60%` `LIVE_EXACT` + `40%` `TSMOM_BI_VOL15` (upgrade path keeping live strategy untouched!).
6. **`SPY_BH`**: Passive `SPY` Buy & Hold.
7. **20 Circular Sign-Shift Placebos (`SEED = 20261220`)** for `TSMOM_BI_VOL15` and `TSMOM_LONG_CASH_VOL15`.

---

## 3. Causality & Four-Risk Check

1. **Future Data**: `SMA210`, `252d` return, and `vol60` strictly trailing through close `d`; orders fill at `open[d+1]`; BTC/ETH aligned to NYSE date `d` using UTC day-`d` bar (no future days).
2. **Survivorship Bias**: All 7 TradFi ETFs (`SPY, EFA, IEF, TLT, GLD, DBC, UUP`) existed throughout `2010–2026` (zero index survivorship bias); `BTC`/`ETH` start strictly after `252` trading days of listing (disclosed alongside `TSMOM_EX_CRYPTO_VOL15`).
3. **Label Overlap**: Weekly clustered paired `z_week` over `~700` independent weeks (`2013–2026H1`).
4. **Multiple Testing**: Exactly 3 primary trials (`K = 50, 51, 52`), zero parameter tuning.

---

## 4. Frozen Pass / Fail Decision Rules

- **`TSMOM_BI_VOL15` (`K=50`) & `TSMOM_LONG_CASH_VOL15` (`K=51`)** vs `LIVE_EXACT` (and standalone 10-year viability):
  - **`screen_pass`** if ALL of:
    1. Full 13.4-year `sharpe >= 0.70` AND `sharpe > LIVE_EXACT.sharpe`;
    2. `total_return > LIVE_EXACT.total_return`;
    3. Weekly paired vs `LIVE_EXACT`: `mean_diff_bps > 0` AND `z_week >= 1.65`;
    4. Beats sign-shift placebo (`placebo_p <= 0.10`);
    5. Positive return in at least `2` of `3` sub-periods (`2013–2017`, `2018–2021`, `2022–2026H1`).
  - **`partial`** if `sharpe > LIVE_EXACT.sharpe` and `total_return > LIVE_EXACT.total_return` with `mean_diff_bps > 0`, failing `0.70`, `z_week`, or `placebo_p`.
  - **`fail`** otherwise.
- **`BLEND_60_40_LONG100_TSMOM` (`K=52`)** vs `LIVE_EXACT` (and `LONG100_UNGATED` / `SPY_BH` tail risk):
  - **`screen_pass`** if ALL of:
    1. `sharpe > LIVE_EXACT.sharpe` AND `calmar > LIVE_EXACT.calmar` AND `total_return > LIVE_EXACT.total_return`;
    2. Paired vs `LIVE_EXACT`: `mean_diff_bps > 0` AND `z_week >= 1.65`;
    3. **Tail-risk upgrade**: `abs(max_drawdown) <= abs(SPY_BH.max_drawdown) - 0.08` (at least `8 pp` shallower than `SPY_BH`) AND `calmar > LONG100_UNGATED.calmar` (diversification actually improves risk-adjusted return over pure `LONG100`).
  - **`partial`** if beats `LIVE_EXACT` significantly (`z_week >= 1.65`) and cuts MaxDD vs `SPY_BH` or `LONG100`, but misses one strict gate.
  - **`fail`** otherwise.

**Safety Boundary**: Read-only S1 research. Live trading configs (`data/data.db`) are **never** modified automatically.
