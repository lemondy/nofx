# Pre-Registration: `BTC/ETH 4h Donchian 40/20 + Vol-Scale` vs `EMA6_60-Vol20` (`fq_crypto K=72–73`)

- **Date**: 2026-12-25
- **Track & Planned Ledger `K`**: `fq_crypto` (current `K = 71` -> planned **`K = 72, 73`**, `+2`; `ledger.jsonl` `175` -> `177` rows)
- **Stage**: S1 Offline Screening (`scripts/backtest/nt_engine.py`, NautilusTrader `1.222.0` + QuantStats `0.0.86`)
- **Motivation**: Prior S1 (`fq_crypto K=71`, `BTC_DONCHIAN_4H_L40_20`) earned `+532.17% / SR +0.967 / PF 1.894` after real Binance funding, beating `BTC_BH_SPOT` Sharpe (`+0.856`) with 31pp lower drawdown (`-45.86%` vs `-76.68%`), while missing the `-35%` drawdown gate. This study freezes a single-source-of-truth 2-asset (`BTCUSDT` + `ETHUSDT`) volatility-targeted `4h` Donchian `40/20` rule and compares **`Vol20` (`K=72`)** and **`Vol25` (`K=73`)** head-to-head against the exact live paper competitor **`EMA6_60-Vol20` (10-coin daily)** before wiring the winner into Qora as an S2 paper trader.

---

## 1. Frozen Single-Source-of-Truth Rule (`BTCUSDT`, `ETHUSDT`, Long-Only, `4h`)

- **Universe & Base Slot Weight**: `BTCUSDT` and `ETHUSDT` (`4h` Binance USDT-M perpetuals), equal slot budget `0.50` each (long-only: `0.0` or `+0.50`, total gross `<= 1.0`).
- **Signal (strictly causal at close of `4h` bar `t`)**:
  - `upper[t] = max(high[t-40 : t-1])` (`high.rolling(40, min_periods=40).max().shift(1)`)
  - `lower[t] = min(low[t-20 : t-1])` (`low.rolling(20, min_periods=20).min().shift(1)`)
  - Enter (`state = 1`) when flat and `close[t] > upper[t]`; exit (`state = 0`) when long and `close[t] < lower[t]`.
- **Per-Asset Volatility Targeting (`180` bars = `30d`)**:
  - `ann_vol[t] = std(ret_4h, 180, min_periods=120, ddof=1) * sqrt(2190)`
  - `vol_scale[t] = clip(vol_target_ann / ann_vol[t], 0.25, 1.0)`
  - `weight[s, t] = round(0.50 * state[s, t] * vol_scale[s, t], 6)`
- **Anti-Churn Rebalance Lock (mirroring `ema_cta_targets.py`)**:
  - Recompute & lock weights **only** on: (a) initial valid bar, (b) any symbol Donchian state flip (`0->1` or `1->0`), or (c) every **`42` bars (`7` days)**. Between triggers, held target weights remain locked.

---

## 2. Frozen Data, Windows, Execution & Costs

- **Crypto `4h` Data**: `nas_klines.fetch_crypto_bars(sym, "4h", start="2020-01-01", end="2026-05-28", fmt="dict")` (`BTCUSDT`, `ETHUSDT`).
- **Funding**: Real Binance daily 8h-mean rates from `data/factor_mining/crypto/alt_daily/funding/<SYM>.json`, settled via `CarryConfig(market="crypto", funding_multiplier=3.0)`.
- **Evaluation Window**: **`2020-01-15 .. 2026-05-28`** (**`holdout 2026-05-29+` strictly sealed**).
  - Sub-periods: `sub_2020_22` (`2020-01-15..2022-12-31`), `sub_2023_26` (`2023-01-01..2026-05-28`), `val` (`2025-05-04..2026-05-28`), plus exact head-to-head overlap with `EMA6_60-Vol20`: **`overlap_2021_26` (`2021-01-01..2026-05-28`)**.
- **Execution & Costs (`nt_engine.py`)**: `next_open` fills, `1×` (`comm=0.0005, slip=0.0003`) & `2×` (`comm=0.0010, slip=0.0006`), `initial_capital=100_000`, `leverage=1.0`. All `4h` equity curves are resampled to daily UTC close before `nt_engine.compute_metrics(..., periods_per_year=365)` for exact parity with `EMA6_60-Vol20` (`1d`) and `BTC_BH_SPOT`.

---

## 3. Primary Trials (`fq_crypto K = 72, 73`, Zero Grid Search)

1. **`H1` (`fq_crypto K=72`) — `BTC_ETH_DON4H_40_20_VOL20`**: `vol_target_ann = 0.20`.
2. **`H2` (`fq_crypto K=73`) — `BTC_ETH_DON4H_40_20_VOL25`**: `vol_target_ann = 0.25`.

### Non-K Benchmarks & Diagnostics
- **`EMA6_60_VOL20_10COIN_EXACT`**: Exact 10-coin `ema_cta_targets.compute_cta_vol20_state` rule run in `nt_engine` (`1d`, real funding, `1×`) over `2021-01-01 .. 2026-05-28` (`PARITY_ANCHOR`), plus daily return correlation and `50/50` blend with `H1`/`H2`.
- **`BTC_ETH_DON4H_UNSCALED`**: Identical `50/50` `BTC/ETH 4h Donchian 40/20` without vol scaling (`scale = 1.0`).
- **`BTC_ETH_DON4H_DAILY_SYNC`**: `Vol25` `4h` Donchian state sampled once per UTC day (`00:00 UTC`) to quantify `4h` intraday vs `1d` cadence.
- **`BTC_BH_SPOT`**: Unlevered spot BTC buy-and-hold (`carry=None`).

---

## 4. Causality & Four-Risk Check

1. **Future Data**: All channels use `.shift(1)`, realized volatility strictly trailing `<= t`, fills at next `4h` bar open (`next_open`), holdout `2026-05-29+` strictly stripped before feature computation.
2. **Survivorship Bias**: Major liquid pairs `BTCUSDT` and `ETHUSDT` only; `EMA6_60-Vol20` uses its existing frozen 10 majors.
3. **Label Overlap**: Reported across disjoint sub-periods (`2020–22`, `2023–26`, `val`) and matched `overlap_2021_26` vs `EMA6_60-Vol20`.
4. **Multiple Testing**: Explicitly increments `fq_crypto K = 72, 73` (`+2`).

---

## 5. Frozen Decision Gates & S2 Variant Selection

- **`screen_pass`** if ALL of:
  1. `1× total_return > 0.0` AND `sharpe >= 0.70`;
  2. `2× total_return > 0.0`;
  3. `sub_2020_22 > 0.0` AND `sub_2023_26 > 0.0` AND `val > 0.0`;
  4. `max_drawdown >= -0.35`;
  5. `overlap_2021_26_sharpe > ema6_60_vol20_sharpe`.
- **`partial`** if `1× total_return > 0.0` AND `sharpe >= 0.50`, failing at least one strict gate.
- **`fail`** otherwise.
- **Frozen S2 Paper-Trader Variant Selection**: Between `Vol20` (`K=72`) and `Vol25` (`K=73`), select the higher full-window Sharpe among variants with `max_drawdown >= -0.35`; if within `0.02` Sharpe, prefer `Vol25` for higher capital efficiency; if neither meets `-0.35`, select `Vol20` for lower drawdown.
- **Stop-and-Replan Guard**: If neither `Vol20` nor `Vol25` beats `EMA6_60_VOL20_10COIN_EXACT` on `overlap_2021_26` Sharpe or either finishes negative / bankrupt, pause before creating a paper trader and report back.
