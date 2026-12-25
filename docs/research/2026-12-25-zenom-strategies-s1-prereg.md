# Pre-Registration: `@ZenomTrader` / `@swiftcapeas` / `PhotonTest` Public Strategies S1 Replication (`fq_crypto K=71`, `fq_us K=67–68`)

- **Date**: 2026-12-25
- **Tracks & Planned Ledger `K`**:
  - `fq_crypto`: current `K = 70` -> planned **`K = 71`** (`+1`)
  - `fq_us`: current `K = 66` -> planned **`K = 67, 68`** (`+2`)
  - Total primary trials: **`3`** (`ledger.jsonl` `172` -> `175` rows)
- **Stage**: S1 Offline Screening (`scripts/backtest/nt_engine.py`, NautilusTrader `1.222.0` + QuantStats `0.0.86`)
- **Read-Only Safety Boundary**: Does **not** modify `data/data.db`, live/paper trader configs, or frozen historical scripts.

---

## 1. Source Inventory & Epistemic Transparency

- **Image 1 (`@swiftcapeas`)**: *"I tested 16 strategies shared by Zenom Trader, plus 3 variants. Numbers are profit factor after costs: above 1.00 made money."* Evaluated `2018–22` vs `2023–26` on CFD prices (spread, commission, overnight fees):
  - **Strong enough to trade live (1)**: `IBS, buy trades only (my version)` (US500/Nasdaq daily, PF `1.72` / `1.77`, no stop loss, lost heavily in Feb 2018).
  - **Good enough to release free (10)**: `MACD Mean Reversion` (1.31/1.99), `BTC Donchian` (BTC 4h, 2.00/1.94), `Monday Turnaround` (4 indices+gold daily, 1.57/1.63), `Golden Fourier ATR` (Gold 1h, 1.11/1.40), `Recession Buster` (US500/Nasdaq daily, 1.28/1.39), `Multi Symbol Portfolio` (BTC/gold/USDJPY 4h, 1.62/1.36), `Daily Bias ORB` (Nasdaq 5m, 1.15/1.15), `Monday Turnaround (next-day exit)` (1.61/1.15), `Gold ORB Asia` (Gold 30m, 1.07/1.14), `ORB Flat At Close` (Nasdaq 5m, 1.12/1.06).
  - **Rejected (8)**: `Channel Breakout` (5m), `Opening Range Breakout` (5m, PF 0.98 in 2023–26), `Intraday Gold` (1h), `IBS Daily Mean Reversion` (shorts ate profit), `Equilibrium Candles` (4 FX+gold 4h), `Overnight Drift` (3 US indices 1h), `Mean Reversion FX` (13 FX 1h), `Dual EMA` (15m).
- **Image 2 (`Photon Research / photonresearch.dev`)**: *"14 of 19 made money in both periods after CFD costs"* (`PhotonTest` rebuild, Jan 2018 to 13 Nov 2026, no leverage, CAGR / Sharpe / Per-trade):
  - Benchmark **`Hold Nasdaq as a CFD`**: `2018–22` `+8.0% / SR 0.42`, `2023–26` `+18.9% / SR 0.92` — beating almost every short-term US equity system on both return and Sharpe!
  - Top `2023–26` Sharpe: `Golden Fourier ATR` (`+13.9% / 1.13`), `Multi Symbol Portfolio` (`+6.1% / 1.01`), `Overnight Drift` (`+4.4% / 0.97`), `MACD Mean Reversion` (`+6.9% / 0.88`), `BTC Donchian` (`+23.0% / 0.83`; `2018–22` `+37.5% / 0.94`), `IBS, buys only` (`+6.6% / 0.71`).
- **Author-Stated Facts vs Inferred Canonical Rules**: Neither image discloses exact private MQL5/Pine parameter thresholds. Accordingly, this study evaluates **canonical textbook definitions** (frozen below, zero grid search) rather than claiming exact code parity.
- **Locally Untestable Strategies (Explicit Data Gap — No Synthetic Data)**:
  - Intraday `5m / 15m / 30m / 1h` Nasdaq / US500 / Gold / FX bars are unavailable locally (`Channel Breakout`, `Opening Range Breakout`, `Daily Bias ORB`, `ORB Flat At Close`, `Gold ORB Asia`, `Golden Fourier ATR`, `Intraday Gold`, `Overnight Drift`, `Dual EMA`, `Equilibrium Candles`, `Mean Reversion FX`, and the USDJPY/Gold 4h legs of `Multi Symbol Portfolio`).
  - `Recession Buster` has no publicly pinned entry/exit formula in the two images and is omitted from primary `K` trials.

---

## 2. Frozen Data, Windows, Execution & Costs

- **Crypto (`4h`, `nt_engine.py`)**:
  - Data: `nas_klines.fetch_crypto_bars(sym, "4h", start="2020-01-01", end="2026-05-28", fmt="dict")` (`BTCUSDT` primary; `ETHUSDT`, `SOLUSDT` non-K transfers).
  - Funding: Binance daily 8h-mean rates from `data/factor_mining/crypto/alt_daily/funding/<SYM>.json`, settled via `CarryConfig(market="crypto", funding_multiplier=3.0)` (exact 3×8h/day settlement).
  - Evaluation window: **`2020-01-15 .. 2026-05-28`** (**`holdout 2026-05-29+` strictly sealed**).
  - Sub-periods: `sub_2020_22` (`2020-01-15..2022-12-31`), `sub_2023_26` (`2023-01-01..2026-05-28`), `val` (`2025-05-04..2026-05-28`).
  - Costs & accounting: `execution="next_open"`, `1×` (`commission=0.0005, slippage=0.0003`), `2×` (`commission=0.0010, slippage=0.0006`), `initial_capital=100_000`, `leverage=1.0`. `4h` equity curves are resampled to daily UTC close before `nt_engine.compute_metrics(..., periods_per_year=365)` for exact apples-to-apples daily-365 parity with `BTC_BH` and all repo crypto studies.
- **US ETFs (`1d`, `nt_engine.py`)**:
  - Data: `nas_klines.fetch_us_daily(sym, start="2018-01-02", end="2026-06-17", fmt="dict")` (`SPY`, `QQQ` primary; `IWM`, `GLD` for non-K `Monday Turnaround`).
  - Evaluation window: **`2018-01-15 .. 2026-06-17`** (**`holdout 2026-06-18+` strictly sealed**).
  - Sub-periods: `sub_2018_22` (`2018-01-15..2022-12-31`), `sub_2023_26` (`2023-01-01..2026-06-17`), `val` (`2025-06-18..2026-06-17`), plus `live_overlap` (`2019-08-05..2026-06-08`) aligned to `因子量化-美股（实盘）` `LIVE_EXACT` (`docs/research/2026-12-24-blend-60-20-20-results.json`).
  - Costs & accounting: `execution="next_open"`, `1×` (`commission=0.0005, slippage=0.0003`), `2×` (`commission=0.0010, slippage=0.0006`), `carry=None` (unlevered long-only ETFs), `initial_capital=100_000`, `leverage=1.0`, `periods_per_year=252`.

---

## 3. Three Frozen Primary Trials (Zero Parameter Search)

1. **`H1` (`fq_crypto K=71`) — `BTC_DONCHIAN_4H_L40_20`**:
   - Long-only (`+1.0` / `0.0`) on `BTCUSDT 4h`, `execution="next_open"`, real funding, no stop loss.
   - Strictly causal at close of bar `t`: enter (`+1.0`) when `close[t] > max(high[t-40 : t-1])` (`high.rolling(40).max().shift(1)`); exit (`0.0`) when `close[t] < min(low[t-20 : t-1])` (`low.rolling(20).min().shift(1)`).
2. **`H2` (`fq_us K=67`) — `US_IBS_BUY_ONLY_SPY_QQQ`**:
   - Long-only equal-weight (`+0.50 SPY`, `+0.50 QQQ`), daily, `execution="next_open"`, no stop loss.
   - `IBS[t] = (close[t] - low[t]) / (high[t] - low[t])` (skip/hold on bars where `high[t] <= low[t]` or NaN).
   - Per symbol independently: enter (`+0.50`) when `IBS[t] < 0.20`; exit (`0.0`) when `IBS[t] > 0.80`.
3. **`H3` (`fq_us K=68`) — `US_MACD_MR_SPY_QQQ`**:
   - Long-only equal-weight (`+0.50 SPY`, `+0.50 QQQ`), daily, `execution="next_open"`, no stop loss.
   - Standard `MACD(12, 26, 9)` using `ewm(span=..., adjust=False)`: `macd = ema12 - ema26`, `signal = ema9(macd)`.
   - Per symbol independently: enter (`+0.50`) when `macd[t] < 0` AND `macd[t] > signal[t]` AND `macd[t-1] <= signal[t-1]`; exit (`0.0`) when `macd[t] > 0` OR `macd[t] < signal[t]`.

### Explicit Non-K Diagnostics
- **H1**: Donchian plateau `(20/10)`, `(55/20)`, `(100/50)`; `Long-Short 40/20`; cross-asset `ETHUSDT 4h` & `SOLUSDT 4h`; `BTC_BH` & daily `EMA6/60-Vol20` (same window); `20×` duration-matched random-entry placebos (`SEED=20261225`).
- **H2**: `execution="close"` parity test (overnight gap check vs `next_open`); variants `IBS < 0.10 / > 0.80`, `IBS < 0.25 / close > high[t-1]`, and `IBS Long+Short` (`<0.20` long, `>0.80` short); `20×` duration-matched random-entry placebos; Feb 2018 drawdown check.
- **H3**: `execution="close"` parity test; `20×` duration-matched random-entry placebos; `ex_top3_trades_ret` trade concentration check.
- **Monday Turnaround (non-K)**: Equal-weight `0.25` each across `SPY, QQQ, IWM, GLD` daily (`2018-01-15..2026-06-17`), both `close` and `next_open`: enter when `weekday == 0` and `close[Mon] < close[prev_bar]`, comparing (a) exit when `close > high[t-1]` vs (b) next-day exit (`1` trading day hold).
- **Live Baseline & Synergy**: On `2019-08-05..2026-06-08`, compare H2/H3 vs `LIVE_EXACT`, `SPY_BH`, `QQQ_BH`, `BLEND_60_20_20`, report `time_in_market_pct`, `profit_factor`, `win_rate`, `avg_trade_ret`, `corr` vs `SPY`/`QQQ`, and `50/50` blend with `SPY_BH`.

---

## 4. Causality & Four-Risk Check

1. **Future Data**: All rolling channels use `.shift(1)`; indicators use strictly causal closes `<= t`; primary execution is `next_open` (`t+1` open); `close` fills appear solely as non-K parity diagnostics. Holdouts (`crypto 2026-05-29+`, `us 2026-06-18+`) are strictly excluded before indicator computation.
2. **Survivorship Bias**: Major index ETFs (`SPY, QQQ, IWM, GLD`) and `BTCUSDT` carry negligible delisting risk; `ETHUSDT`/`SOLUSDT` are transfer diagnostics only.
3. **Label Overlap**: Evaluated via non-overlapping trade durations, `ex_top3_trades_ret`, and `20×` duration-matched random-entry placebos preserving exact trade count and time-in-market exposure.
4. **Multiple Testing**: Explicitly increments `fq_crypto K = 71` (`+1`) and `fq_us K = 67, 68` (`+2`).

---

## 5. Frozen Decision Rules (`H1–H3`)

- **`screen_pass`** if ALL of:
  1. `1× total_return > 0.0` AND `sharpe >= 0.70`;
  2. `2× total_return > 0.0`;
  3. Early sub-period (`sub_2020_22` for H1 / `sub_2018_22` for H2–H3) `> 0.0` AND `sub_2023_26 > 0.0` AND `val > 0.0`;
  4. `max_drawdown >= -0.35` (Crypto H1) / `>= -0.25` (US H2–H3);
  5. `placebo_p <= 0.10` (`(1 + count(placebo_sr >= real_sr)) / (1 + N)`).
- **`partial`** if `1× total_return > 0.0` AND `sharpe >= 0.40`, failing at least one strict gate.
- **`fail`** otherwise.
