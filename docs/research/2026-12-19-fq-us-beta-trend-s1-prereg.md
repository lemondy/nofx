# Pre-Registration: US Trend-Gated Net-Long Momentum vs Live Baseline `mom_ls_invvol_v1` (S1)

- **Date**: 2026-12-19
- **Track & Planned K**: `fq_us` (current `K = 47` -> planned `K = 48, 49`, `K_increment = 2`)
- **Stage**: S1 Multi-Year Offline Screening (`scripts/backtest/nt_engine.py`, NautilusTrader 1.222.0 + QuantStats 0.0.86)
- **Inspiration**: `paperswithbacktest/awesome-systematic-trading` — `asset-class-trend-following.py` (10-month / 210-day SMA risk-off gate) + 4,843-paper meta-evidence showing market-neutral factors lose most of their edge after stripping equity Beta (median IR = 0.21), confirmed by our `2026-12-19` `fq_us` live-vs-Qlib study (`SPY +212.48% / SR 0.802` vs live `0.5/0.5` `mom_ls_invvol_v1` `+84.47% / SR 0.668` on bStock and `+9.01% / SR 0.154` on S&P 500 broad).

---

## 1. Frozen Live Baseline & Evaluation Windows

- **Live Baseline (`LIVE_EXACT`, per `AGENTS.md` 2026-12-19)**:
  - `因子量化-美股（实盘）` (`03e23a06`): `mom_ls_invvol_v1` (`20`-trading-day rebalance, `close[t-21]/close[t-252]-1`, top/bottom `20%`, `1/vol30`, `long_gross=0.50`, `short_gross=0.50`, `max_name_weight=0.10`, `long_stop_pct=0.20`, `short_stop_pct=0.20`, `drawdown_scale=True`, `rolling_exit=False`, `vol_adaptive_stop=False`).
- **Primary Evaluation Universe (Low-Survivorship Broad S&P 500, Decision Gate Universe)**:
  - Full `us_broad` + tradable panel (`~541` symbols, `93.2%` of active `2025–2026` S&P 500 constituents) — chosen as the **decision gate** so bStock winner-selection bias cannot inflate net-long Beta returns artificially!
- **Parity Universe (Live Tradable bStock, `88` symbols)**:
  - Exact `active_cols` traded by Binance bStock live strategy over `2018-01-02 .. 2026-06-08` (reported alongside for live deployment intuition; survivorship bias applies equally to all arms).
- **Primary Window**: `2018-01-02 .. 2026-06-08` (2,119 trading days, matching `2026-12-19-fq-us-live-vs-qlib-prereg.md`). **`holdout 2026-06-18+` is strictly sealed.**
- **Extended Multi-Cycle Stress Window (Non-K Diagnostic on `us_broad`)**: `2013-01-02 .. 2026-06-08` (13.4 years, starting after full 252d momentum + 210d SMA warmup from `2011-11-04`), covering `2013–2017`, `2018–2021`, and `2022–2026H1`.
- **Execution & Costs**: `scripts/backtest/nt_engine.py`, `next_open` fills, `commission = 0.0005` (5 bps/fill), `slippage = 0.0003` (3 bps/fill), `cash_rate = 0.0` (conservative: sitting in cash during `SPY <= SMA210` earns 0% instead of T-bill yield).

---

## 2. Exact Strategy Arms (1.00x Matched Gross Leverage!)

At each `20`-trading-day rebalance date `d` (signal at close `d`, filled at `next_open`):
- Let `trend_on = (SPY.close[d] > SMA210(SPY.close)[d])` (strictly causal 210-trading-day simple moving average of `SPY` close, matching `asset-class-trend-following.py`).
- Momentum ranking & eligibility are **100% identical** to `LIVE_EXACT` (`fq_us_momentum_study.build_features` / `decision_at`).
- Per-name cap scales proportionally with sleeve gross (`cap = 0.20 * sleeve_gross`, preserving the exact `20%`-of-sleeve concentration limit of live `0.50` / `0.10`).

### Primary Trials (Counted Toward `fq_us K = 48, 49`, vs `LIVE_EXACT`)
- **`H1` (`fq_us K=48`, `LONG100_TREND210`)**:
  - If `trend_on`: `long_gross = 1.00`, `short_gross = 0.00`, `cap = 0.20` (`1.00x` gross, matched to live `1.00x` gross).
  - If not `trend_on`: `{}` (100% cash).
  - Risk overlay: `long_stop_pct = 0.20`, `short_stop_pct = 0.0`, `drawdown_scale = False` (210d trend gate replaces lagging hard-tier DD scale).
- **`H2` (`fq_us K=49`, `NETLONG_70_30_TREND210`)**:
  - If `trend_on`: `long_gross = 0.70` (`cap = 0.14`), `short_gross = 0.30` (`cap = 0.06`) (`1.00x` gross, net `+0.40` beta tilt).
  - If not `trend_on`: `{}` (100% cash).
  - Risk overlay: `long_stop_pct = 0.20`, `short_stop_pct = 0.20`, `drawdown_scale = False`.

### Explicit Non-K Diagnostics (Zero Selection Bias / Honest Context)
1. **`LIVE_NO_DD`**: `0.50/0.50`, `±20%` stops, `drawdown_scale = False`.
2. **`LONG100_TREND210_DD`**: `H1` with `drawdown_scale = True` (checks whether stacking DD-scale hurts recovery).
3. **`LONG100_UNGATED`**: `1.00/0.00` always invested, `long_stop = 0.20`, `drawdown_scale = False` (isolates value of `SMA210` gate vs raw long Beta).
4. **`SPY_TREND210`**: Passive `1.00` `SPY` when `SPY > SMA210`, else cash (isolates whether momentum stock-picking adds value **beyond** simple `SPY + SMA210` timing!).
5. **`SPY_BH`**: Passive `SPY` Buy & Hold.
6. **Random-Timing Placebo (`N = 20`, `SEED = 20261219`)**: Matched exposure-ratio random `trend_on` gate on `LONG100` (proves `SMA210` timing beats random cash sitting) AND matched random long-stock selection inside `trend_on` (tests stock-picking vs market Beta!).
7. **`MOM_130_30_TREND210`** (`1.60x` gross, reported as leverage diagnostic only, NOT a K-counted trial).

---

## 3. Causality & Four-Risk Audit

1. **Future Data**: `SMA210` uses trailing `SPY.close[d-209..d]`; orders fill at `open[d+1]`; zero forward shifts.
2. **Survivorship Bias**: Primary decision gate is **`us_broad` (`~541` S&P 500 stocks)**, NOT bStock 88; residual ~6.8% S&P 500 delisting gap disclosed.
3. **Label Overlap**: Weekly clustered paired excess-return `z_week` on full `2018–2026H1` (~440 independent weeks).
4. **Multiple Testing**: Only `2` primary trials (`K = 48, 49`), zero parameter sweeps (`SMA210` fixed directly from `asset-class-trend-following.py`, `20td` rebalance and `±20%` stops fixed directly from live `mom_ls_invvol_v1`).

---

## 4. Frozen Pass / Fail Decision Rule (`us_broad` Primary `2018–2026H1`)

For each primary trial (`H1`, `H2`) compared against **`LIVE_BROAD_EXACT` (`0.50/0.50 + ±20% + drawdown_scale=True`)**:
- **`screen_pass`** requires ALL of:
  1. `cand.sharpe > LIVE_BROAD_EXACT.sharpe` AND `cand.calmar > LIVE_BROAD_EXACT.calmar`;
  2. `cand.total_return > LIVE_BROAD_EXACT.total_return`;
  3. **Tail protection vs passive Beta**: `abs(cand.max_drawdown) <= abs(SPY_BH.max_drawdown) - 0.08` (at least `8 pp` shallower MaxDD than `SPY Buy & Hold`!);
  4. Paired weekly excess return vs `LIVE_BROAD_EXACT`: `mean_diff_bps > 0` AND `z_week >= 1.65`;
  5. Sub-period consistency: beats `LIVE_BROAD_EXACT` on total return in **both** `2018–2021` AND `2022–2026H1` (and check `2013–2017` in extended diagnostic);
  6. Beats random-timing placebo (`placebo_p <= 0.10`).
- **Critical Honesty Flag (`beats_spy_trend210`)**: We also explicitly record whether `H1`/`H2` beats **`SPY_TREND210`** on Sharpe and Total Return — if `SPY_TREND210` beats both stock-picking arms, the honest conclusion is "use simple index trend timing (`SPY + SMA210`) rather than stock-picking momentum"!
- **`partial`**: Beats `LIVE_BROAD_EXACT` on Sharpe and return with `mean_diff_bps > 0`, but fails one of `dd_vs_spy`, `z_week`, `subperiod`, or `placebo_p`.
- **`fail`**: Does not beat `LIVE_BROAD_EXACT` on Sharpe or paired excess return.

**Safety Boundary**: Read-only S1 research. Formal live trading configs (`data/data.db`) are **never** modified automatically.
