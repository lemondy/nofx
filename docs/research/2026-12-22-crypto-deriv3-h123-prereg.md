# Pre-Registration: Zero-OHLCV 3-Dimension Crypto Derivatives Strategy (H1 → H2 → H3)

- **Date**: 2026-12-22
- **Track & Planned Ledger `K`**: `fq_crypto` (current `max K = 54`):
  - **H1 (`K = 55, 56, 57`)**: Zero-OHLCV pure 3-dim daily/3-day strategy on core `100` universe (`2023-11-01 .. 2026-05-28`, plus exact `val` `2025-05-04 .. 2026-05-28` vs online live baseline `ls_invvol_protected_v1`).
  - **H2 (`K = 58, 59`)**: Intraday `4h` & `24h`-smoothed pure 3-dim strategy on core `100` universe (`2024-01-01 .. 2026-05-28`, exact break-even bps & net `10bp`/`16bp` RT cost audit).
  - **H3 (`K = 60, 61`)**: Wide survivorship-checked universe (all Binance USDT-M perps overlapping `oi/1h/crypto` parquets, excluding quarterly delivery `_*` and `*SETTLED`, `2024-01-01 .. 2026-05-28`): Full Wide Pool vs Core `100` vs Tail (`rank 101+`).
- **Engine**: `scripts/backtest/nt_engine.py` (**NautilusTrader `1.222.0`** + **QuantStats `0.0.86`**), `execution="next_open"`, real Binance funding carry (`CarryConfig`), `1×` (`commission=0.0005, slippage=0.0003` => `16 bps` RT) and `2×` (`commission=0.0010, slippage=0.0006` => `32 bps` RT) stress.
- **Sealed Holdout**: **`2026-05-29+` strictly excluded** across H1, H2, and H3.
- **No Live Changes**: `data/data.db` untouched; zero paid AlphaPilot compute credits spent.

---

## 1. Exact Zero-OHLCV 3-Dimension Signal Definition (Zero Tuning)

Inputs strictly causal at bar close `t` (zero price/OHLCV returns inside the signal; only `volume` denominator for taker buy ratio, and `vol30` solely inside optional `InvVol` sizing arm):

1. **Pillar 1 — Order Flow (`P1_TBR`)**: `tbr = clip(taker_buy_volume / volume, 0, 1)`. Smoothed ratio `mean(tbr, W) - 0.5` (long aggressive taker buying, short aggressive selling).
2. **Pillar 2 — Crowding Contrarian (`P2_CROWD`)**: `-0.5 * cs_z(log(account_ratio)) - 0.5 * cs_z(log(top_account_ratio))` (fade crowded retail AND top-account long counts).
3. **Pillar 3 — Smart-Money vs Retail Divergence (`P3_DIV`)**: `cs_z(log(top_position_ratio) - log(account_ratio))` (long where whale dollar positions exceed retail headcount).

**Composite Score (equal-weight cross-sectional z-score, winsorized `[-3, +3]`)**:
```
score = (cs_z(P1_TBR) + cs_z(P2_CROWD) + cs_z(P3_DIV)) / 3
```
Missing individual pillar uses mean of available pillars only if `>= 2` of 3 pillars are finite; otherwise excluded.

---

## 2. Frozen Arms & Benchmarks

### H1 — Daily / `h=3` Pure 3-Dim (`100` coins, `2023-11-01 .. 2026-05-28`, `W=3d`)
- **Live Baseline (`CRYPTO_LIVE_BASE`)**: Frozen `ls_invvol_protected_v1` (`f_0260be50`, `h=3`, `±20%` stops, real funding, `2025-05-04 .. 2026-05-28` exact `val` comparison).
- **Diagnostics (non-K)**: Equal-weight Altcoin Buy&Hold (`EW_ALT_BH`), BTC Buy&Hold (`BTC_BH`), single pillars `P1_TBR`, `P2_CROWD`, `P3_DIV`, `P2+P3` (positioning-only).
- **`H1_DERIV3_PROT` (`K=55`)**: `ls_invvol_protected_v1` sizing (`top/bottom 20%`, `0.50/0.50`, `1/σ_30`, `max_name=0.10`, `short_exclude_ret7_q90`, `min_listing_days=90`, `±20%` stops, `h=3`).
- **`H1_DERIV3_BARE` (`K=56`)**: Bare naked prototype (`top/bottom 20%` equal-weight `0.50/0.50`, NO stops, NO `short_exclude`, NO vol sizing, `h=3`).
- **`H1_DERIV3_CAP6` (`K=57`)**: `H1_DERIV3_PROT` with live small-account constraint `max_positions_per_side=6`.
- **Anti-fooling checks**: 20× matched random-score placebos (`SEED=20261222`), `2×` cost (`10bp/6bp`), OLS Beta regression vs `BTC_BH` & `EW_ALT_BH` (annualized alpha + Newey/weekly t-stat), `ex_top_3` leave-top-3-coins-out PnL attribution!

### H2 — `4h` Intraday Order-Flow & Positioning (`100` coins, `2024-01-01 .. 2026-05-28`)
- `4h` bars from NAS MySQL `crypto_klines` joined strictly at each bar close with `oi/1h/crypto` parquet (`hour in {03, 07, 11, 15, 19, 23}` UTC — last snapshot inside the closed `4h` bar).
- **`H2_DERIV3_4H` (`K=58`)**: `W=1` bar (`4h`), rebalance every `4h`, bare `top/bottom 20%` equal-weight `0.50/0.50`. Reports **gross return, turnover, break-even RT bps**, and net NT at `5bp+3bp` (`16 bps` RT) & `0bp+0bp` gross.
- **`H2_DERIV3_24H` (`K=59`)**: `W=6` bars (`24h`), rebalance every `6` bars (`24h` at `00:00 UTC` next open), bare `top/bottom 20%` equal-weight `0.50/0.50`.
- **Placebo**: 20× matched random-score placebos on `H2_DERIV3_24H`.

### H3 — Wide Universe (`~500` Binance USDT-M Perps, `2024-01-01 .. 2026-05-28`, `W=3d, h=3`)
- All `binance_um` `1d` perps overlapping `oi/1h/crypto` parquets (excluding `_*` delivery futures and `*SETTLED` aliases, preserving genuinely delisted perps if present in both sources).
- **`H3_DERIV3_WIDE` (`K=60`)**: Bare `top/bottom 20%` equal-weight `0.50/0.50` across all eligible wide-pool coins (`>= 20` coins active).
- **`H3_DERIV3_TAIL` (`K=61`)**: Tail-only (`rank 101+` by trailing 30d dollar volume, excluding our core `100` universe) bare `top/bottom 20%` — isolates whether alpha comes from un-tradable micro/small-cap altcoins!
- Reports exact `EW_ALT_BH` benchmark return, `delisted_count`, `alpha_ann` vs `BTC_BH` & `EW_ALT_BH`, `2×` cost, and `ex_top_3` concentration!

---

## 3. Frozen Decision Rules (Per Track Hypothesis)

- **`screen_pass`**: Net `1×` `total_return > 0` AND `sharpe > 0` AND beats matched live baseline (`z_w >= 1.65`) AND placebo `p <= 0.10` AND `2×` cost `total_return > 0` AND `ex_top_3` still positive (for H1/H3; H2 additionally requires `break_even_rt_bps >= 16.0`).
- **`partial`**: Net `1×` beats baseline (`mean_diff_bps > 0`) OR positive alpha `t >= 1.5` after Beta neutralization, without meeting all `screen_pass` bars (e.g., fails `2×` cost, fails placebo, negative absolute return, or concentrated in top-3 coins / tail pool).
- **`fail`**: Net `1×` `total_return <= 0` and fails to beat baseline (or `break_even_rt_bps < 16.0` on H2, or beta-adjusted alpha `<= 0`).
