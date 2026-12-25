# Pre-Registration: Tiered Entry-Margin ROE Take-Profit (`100% / 200% @ 3x`) vs Online Live Baselines

- **Date**: 2026-12-20
- **Tracks / Planned Ledger `K`**:
  - `fq_us`: `K = 58, 59, 60` (`TP_BOTH_100_200`, `TP_SHORT_100_200`, `TP_BOTH_200` vs `LIVE_EXACT`)
  - `fq_crypto`: `K = 52, 53, 54` (`TP_BOTH_100_200`, `TP_SHORT_100_200`, `TP_BOTH_200` vs `CRYPTO_LIVE_BASE`)
- **Change Type**: Exit-rule ablation (same entries, identical rebalance targets, identical stops & costs — exit only).
- **Engine**: `scripts/backtest/nt_engine.py` (**NautilusTrader `1.222.0`** + **QuantStats `0.0.86`**), `execution="next_open"`, `commission=0.0005`, `slippage=0.0003`.

---

## 1. Frozen Baselines (Strictly Online Live `data/data.db` Configs)

1. **US Live (`LIVE_EXACT`)**
   - Strategy: `mom_ls_invvol_v1` (`0.50/0.50`, 20-trading-day rebalance, `long_stop_pct=0.20`, `short_stop_pct=0.20`, `drawdown_scale=True`, `leverage=3`, `TP=OFF`).
   - Universe & Window: low-survivorship `us_broad` (`~541` S&P 500 stocks), `2013-01-02 .. 2026-06-08` (`3,378` trading days).
   - **Sealed Holdout**: `2026-06-18+` strictly excluded.
   - Sub-periods: `2013-2017`, `2018-2021`, `2022-2026H1`.
   - Parity requirement: `LIVE_EXACT` must reproduce Scheme 2/3 (`-9.16% / SR -0.133 / DD -22.40%` within rounding).

2. **Crypto Live (`CRYPTO_LIVE_BASE`)**
   - Strategy: `ls_invvol_protected_v1` (frozen `h=3` factor `f_0260be50`, `horizon=3`, `leverage=3`, `long_stop_pct=0.20`, `short_stop_pct=0.20`, `rolling_exit=False`, `quantile=0.20`, `0.50/0.50`, `max_name_weight=0.10`, `short_exclude_ret7_quantile=0.90`, `min_listing_days=90`, real Binance funding via `CarryConfig`, `TP=OFF`).
   - Universe & Windows: `100` Binance USDT-M perpetuals.
     - Primary OOS-style `val`: `2025-05-04 .. 2026-05-28` (`holdout 2026-05-29+` strictly sealed!).
     - Diagnostic pre-val window: `2022-09-01 .. 2025-05-03` (explicitly labeled **train-era in-sample** for `f_0260be50`, exit-behavior diagnostic only).
   - Note: Also report descriptive `CRYPTO_LIVE_CAP6` (`max_positions_per_side=6`, matching live small-account constraint) without consuming extra `K`.

---

## 2. Frozen Take-Profit Arms (Zero Parameter Search)

All arms use **entry-margin ROE** matching `trader/auto_trader_factor_quant_tp.go` (fixed in `992f415fc`):
- Long: `roe = ((mark - entry) / entry) * 3.0`
- Short: `roe = ((entry - mark) / entry) * 3.0`
- Triggered causally at daily `close[t]`, executed via `reduce_only=True` market order at `open[t+1]` with commission (`0.0005`) + slippage (`0.0003`). Protective stop quantity refreshed immediately after a 50% trim. Stage resets only on the next scheduled (non-rolling) rebalance.

| Arm | `tp_half_roe` | `tp_full_roe` | `tp_sides` | Underlying Move @ 3x |
|---|---|---|---|---|
| `BASE_NO_TP` | `0.0` | `0.0` | — | OFF (current `data/data.db`) |
| `TP_BOTH_100_200` | `1.0` | `2.0` | `both` | `33.3%` trim 50%, `66.7%` close 100% |
| `TP_SHORT_100_200` | `1.0` | `2.0` | `short` | Shorts only: `33.3%` / `66.7%` |
| `TP_BOTH_200` | `0.0` | `2.0` | `both` | Only `66.7%` full close |

---

## 3. Metrics, Diagnostics & Frozen Decision Rules

- **Metrics**: `total_return`, `cagr`, `sharpe`, `calmar`, `max_drawdown`, `fills`, `tp_half_count`, `tp_full_count`, paired weekly-clustered `Δbps/d` & `z_w` vs `BASE_NO_TP`, sub-period returns, plus **post-trigger drift forensic** (on every triggered event in `BASE_NO_TP`, measure underlying return from trigger `open[t+1]` to next scheduled rebalance `open`, and fraction that actually round-tripped back to `<= 0%` vs continued winning!).
- **Decision Rules (per track, vs `BASE_NO_TP`)**:
  - `screen_pass`: (`total_return > base` OR (`Δsharpe >= +0.03` AND `max_drawdown` no worse)) AND `z_w >= 1.0` AND `>= 2/3` sub-periods non-negative diff (for US; for Crypto primary `val`, `total_return > base` AND `Δsharpe > 0` AND `z_w >= 1.0`).
  - `partial`: reduces `|max_drawdown|` by `>= 1.0 pp` without degrading Sharpe by more than `0.05`, OR positive point estimate with `|z_w| < 1.0` / mixed regimes.
  - `fail`: worse on return and Sharpe vs `BASE_NO_TP` (or `z_w <= -1.0`).

---

## 4. Known Biases & Scope Boundaries

- Daily `close[t] -> open[t+1]` trigger misses brief intraday touches that revert before the close (more relevant for volatile 3-day crypto coins); explicitly noted as a conservative, zero-lookahead limitation.
- Live `data/data.db` configs are NOT modified by this study. Decisions on re-enabling TP happen only after reviewing the reported numbers.
