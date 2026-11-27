# Pre-Registration: `fq_crypto` S1 Studies — 108-YAML `train` Winners `C1 TSMOM Majors-7` (`K=19`) & `C6 1h EG Copula Pairs` (`K=20`) (2026-11-27)

- **Date**: `2026-11-27`
- **Track**: `fq_crypto`
- **Prior Ledger State**: `fq_crypto` has `K = 1..18` (all `fail`); next planned `K = 19` (**H1**) and `K = 20` (**H2**).
- **Pre-Registration Status**: **FROZEN BEFORE ANY `val` OR `holdout` RETURN, SHARPE, IC, OR PLACEBO CALCULATION.** Neither candidate parameters nor split boundaries nor statistical gates may be modified after git commit.
- **Git Baseline Commit**: `20c9fb487c8cae65964b0e4867b029a91ee0c3c2`
- **Frozen Factor Artefacts (SHA-256)**:
  - `data/factor_mining/crypto/zoo.json`: `cf6731c0048bc0560323f19ecd6deee88d832001522c25cd9ef23c47d0b020e2`
  - `data/factor_mining/crypto/ensemble.json`: `fa0ba38791ca7b46dbe25ec7dab199ec7879c04f435fb3cdd5afde99c2a17614`
  - Active `h=3` ensemble (`ensemble.json -> horizons["3"]["factor_ids"]`): `['f_25a5a0db', 'f_0ce8b2ee']`, both with `direction = -1`.

---

## 1. Selection Provenance (Zero-Leakage Phase A + Phase B1)

1. **Phase A (`108/108` YAML Deep Audit)**:
   - Audited all `108` novel clean crypto YAML files (`docs/research/2026-11-27-crypto-108-yaml-deep-audit.md`, commit `31fe4084`).
   - Only `6` strategies (`C1..C6`) are genuinely executable on exchanges OHLCV + 8h funding without external on-chain/orderbook/sentiment feeds or missing formulas.
2. **Phase B1 (`12`-Trial Strictly `train`-Only Screen, `2022-05-31 .. 2025-05-24`)**:
   - All `6` executable families (`12` variants) were executed inside `scripts/backtest/fq_crypto_108_train_screen.py` with `daily_panel_max_bar = 2025-05-25`, `1h_max_bar = 2025-05-25 23:00:00+00:00`, and `val_or_holdout_touched = false`.
   - Baseline `B_S20` on `train` (`1,089` return days): `-8.12%`, Sharpe `-0.027`, MaxDD `-26.44%`, `7,217` fills.
   - **Promoted Top-2 Orthogonal Winners** (no other candidate selected to avoid wasting `K`):
     1. **H1 (`K=19`, Type `E`, `fq-crypto-yaml-c1-tsmom30-majors7-v1`)**: `T03_C1_tsmom30_majors7` from [`ssrn/7115459.yaml`](/Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7115459.yaml) (`train`: `+57.53%`, Sharpe `+0.835`, Sortino `+1.192`, MaxDD `-32.74%`, `1,439` fills, `corr = -0.1103`, `z_week = +0.9399`; 50/50 blend `+24.84%`, Sharpe `+0.601`, MaxDD `-22.08%`).
        - *Literature caveats*: Author claims OOS Sharpe `1.41` / MaxDD `-44.6%` (`p.3 §4.2`), but notes crash overlay was lightly fit full-sample, `L=30` has sharp sensitivity (`DSR = 0.787`), and survivorship bias applies. Also explicitly disclosed from `train`: `EW100_cummax` kept `m_t = 0.5` on `359/364 = 98.6%` of `train` rebalance dates (effectively `0.5x` gross budget).
     2. **H2 (`K=20`, Type `E`, `fq-crypto-yaml-c6-copula-1h-eg-v1`)**: `T11_C6_copula_1h_eg` from [`arxiv/2305.06961.yaml`](/Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2305.06961.yaml) (`train`, `26,160` 1h bars: `+51.07%`, daily Sharpe `+0.688` / hourly Sharpe `+0.933`, Sortino `+2.150`, MaxDD `-11.47%`, Calmar `+1.292`, `4,664` fills, `active_weeks = 27/156`, `corr = -0.0187`, `z_week = +0.9438`; 50/50 blend `+22.52%`, Sharpe `+0.509`, MaxDD `-13.74%`).
        - *Literature caveats*: Author reports hourly copula pairs statistical arbitrage over BTC-referenced spreads; key implementation risk is sparse selective activation (`27/156` weeks on `train`) creating cash-vs-losing-baseline optical lift unless tested against a duty-cycle-matched placebo.
   - **Excluded Candidates (Do Not Consume `K`)**:
     - `T01_C1_crash_halving_overlay` (`z_week = +0.1344`; `98.6%` days halved makes it degenerate near-constant `0.5x` scale).
     - `T02_C1_tsmom30_all` (`+35.56%`, Sharpe `+0.551`, strictly dominated by `T03` from the identical paper).
     - `T04..T10`, `T12` (`0.00%` or `-20.99%` to `-64.29%` return and negative `z_week`).

---

## 2. Frozen Dataset, Splits, Engine & Cost Parity

- **Local Daily Panel (`panel.load_panels("crypto", tier="all")`)**:
  - `start = 2019-09-08`, `end = 2026-11-25`, `days = 2636`, `symbols = 100`.
  - Exact `panel.make_splits(p.mask.index, h=3, windows=p.windows)` (`max_decision = end - 1d = 2026-11-24`):
    - `val`: `2025-05-30` .. `2026-05-24` (`360` decision dates / `359` daily returns).
    - `holdout` (H1 `1d` & `B_S20` full): `2026-05-30` .. `2026-11-24` (`179` decision dates / `178` daily returns; total `537` paired daily returns).
- **NAS MariaDB `binance_um` `1h` Frames (`TOP20_PRETRAIN_1H`, 20 pre-train top-volume symbols)**:
  - Fixed symbol universe selected strictly prior to `train` (`2022-01-01 .. 2022-04-30`): `BTCUSDT, ETHUSDT, SOLUSDT, NEARUSDT, 1000SHIBUSDT, ADAUSDT, AVAXUSDT, XRPUSDT, DOGEUSDT, SANDUSDT, BNBUSDT, DOTUSDT, ZILUSDT, LINKUSDT, ETCUSDT, LTCUSDT, FILUSDT, CRVUSDT, AAVEUSDT, OGNUSDT`.
  - Window fetched: `2025-05-01 00:00:00+00:00` .. `2026-11-18 23:00:00+00:00` (`13,608` hourly bars per symbol, providing >= 21d formation warmup prior to `2025-05-30` and >= 24h post-settlement open bars after `2026-11-17`).
  - **H2 (`1h`) Splits**:
    - `val`: `2025-05-30` .. `2026-05-24` (`360` days / `8,640` hours / `359` UTC end-of-day daily returns).
    - `holdout`: `2026-05-30` .. `2026-11-17` (`172` days / `4,128` hours / `171` UTC end-of-day daily returns, capped 1 day before `2026-11-18 23:00` so `23:00` close targets fill at next hour's `next_open`; total `530` daily returns paired strictly on identical dates `[r_base_val.loc[r_h2_val.index], r_base_ho.loc[r_h2_ho.index]]`).
  - Both `val` and `holdout` initialize independently with `$100,000.00` inside `nt_engine.py`.
- **Mandatory Unified Execution Engine**:
  - `scripts/backtest/nt_engine.py` (**NautilusTrader 1.222.0** + **QuantStats 0.0.86**).
  - `market = "crypto"`, `execution = "next_open"`, `initial_capital = 100_000.0`, `commission = 0.0005` (5 bp/side), `slippage = 0.0003` (3 bp/side), `periods_per_year = 365` (daily summary metrics), `rf = 0.0`.
  - `carry = CarryConfig(market="crypto", funding_rates=panels.fields["funding"], default_funding_rate=0.0001, funding_multiplier=3.0)` (exact 8h perpetual funding settlements).
  - Daily strategies (`B_S20`, `H1`) use `bar_interval = "1d"` with `PortfolioRiskOverlay(long_stop_pct=0.20, short_stop_pct=0.20)`.
  - Hourly strategy (`H2`) uses `PortfolioEngineSession(..., bar_interval="1h")` with `risk_overlay = None` (verbatim Phase B1 implementation).

---

## 3. Exact Mathematical Definitions (Zero Post-Commit Tuning)

### Baseline `B_S20` (`ls_invvol_protected_v1_s20`)
- Frozen `h=3` signals via `ensemble.ensemble_scores(factors_h3, panels_obj)` (`['f_25a5a0db', 'f_0ce8b2ee']`, cross-sectional z-score with `direction = -1`, equal-weighted mean).
- Every 3 calendar days (`dates[::3]`, phase 0), call `quant_targets.build_targets("crypto", snap, panels_obj, now=d + dt.timedelta(days=1))` (`ls_invvol_protected_v1`: top/bottom 20%, short exclusions `ret7 >= P90` & `<90d` listing, `1/vol30` water-fill capped at `0.10`, `0.50` long / `0.50` short gross).
- Fixed ±20% native `STOP_MARKET` stops.

### Candidate H1 (`fq-crypto-yaml-c1-tsmom30-majors7-v1`, Planned `K = 19`, Type `E`)
Verbatim from `fq_crypto_108_train_screen.py` (`compute_c1_market_multiplier` + `build_c1_tsmom_targets`):
1. Restricted to `MAJORS7 = {'BTCUSDT', 'ETHUSDT', 'BNBUSDT', 'XRPUSDT', 'ADAUSDT', 'SOLUSDT', 'DOGEUSDT'}`.
2. Trailing equal-weight crypto basket cumulative return index `idx_t` over all valid masked coins in `panels_obj`; trailing drawdown `dd_t = idx_t / idx_t.cummax() - 1.0`; causal crash-state multiplier `m_t = 0.5` if `dd_t < -0.15` else `1.0` (computed strictly on `<= d`).
3. On each `d in dates[::3]`, compute trailing 30-day cumulative log return `mom_{i,d} = ln(close_{i,d} / close_{i,d-30})`.
4. Over masked finite symbols in `MAJORS7` (`N_d` active majors), assign long-only target `w_{i,d} = round(m_d / N_d, 6)` iff `mom_{i,d} > 0.0` (inactive coins remain in cash, no shorting).
5. Execute `next_open` with ±20% native `STOP_MARKET` stops (`bar_interval = "1d"`).
6. **Note on 50/50 Linear Capital Blend**: Since `0.5 * r_base + 0.5 * r_H1 - r_base = 0.5 * (r_H1 - r_base)`, `z_stat`, `z_week`, `z_nw3`, split delta signs, and `placebo_pct` of a `50/50` daily capital blend vs `B_S20` are mathematically identical to standalone `r_H1 - r_base`. Both standalone and `50/50` blend portfolio metrics (`total_return`, `sharpe`, `max_drawdown`) are reported verbatim.

### Candidate H2 (`fq-crypto-yaml-c6-copula-1h-eg-v1`, Planned `K = 20`, Type `E`)
Verbatim from `fq_crypto_108_train_screen.py` (`build_c6_1h_targets(..., method="eg")`):
1. On `TOP20_PRETRAIN_1H` hourly close matrix, advance weekly checkpoints `w_start` every `trading_hours = 168` hours inside each split.
2. **Formation (`504` hours strictly `< w_start`)**: For each of the 19 non-BTC altcoins `P`, fit no-intercept OLS `beta = (BTC . P) / (P . P)` (`beta > 0`), form spread `S = BTC - beta * P`, and test stationarity with Engle-Granger ADF `p <= 4` BIC-selected lags (`t_eg < -3.04`). Rank passing alts descending by Kendall `tau(BTC, P)`.
3. If fewer than 2 alts pass in a week, stay flat (`0.0`) for all 168 hours of that week. Otherwise pick Top-2 alts `(s1, s2)` creating `S1 - S2` ( cancelling `BTCUSDT` leg), fit Student-t or skewed marginals and select minimum-AIC bivariate copula family across Gaussian, Student-t, Clayton, Gumbel, Frank (with 90/180/270 rotations).
4. **Trading (`168` hours `>= w_start`, flat on last bar of week)**: Compute causal `h12(u1_t, u2_t)` and `h21(u2_t, u1_t)` with thresholds `alpha1 = 0.10`, `alpha2 = 0.10`: enter `pos = +1` (`h12 < 0.10 and h21 > 0.90`) or `pos = -1` (`h12 > 0.90 and h21 < 0.10`); exit to flat when `|h12 - 0.5| < 0.10 and |h21 - 0.5| < 0.10` or at final bar of week. Weight proportionally to `n1 = |b1 * p1_t|`, `n2 = |b2 * p2_t|` normalized to unit gross (`w_s1 = -pos * n1 / (n1 + n2)`, `w_s2 = +pos * n2 / (n1 + n2)`).
5. Run inside `PortfolioEngineSession(..., bar_interval="1h", risk_overlay=None)`, resample end-of-day UTC equity `resample("1D").last()`, compute daily simple returns, and pair strictly on identical UTC dates against `B_S20`. Report both standalone (daily & hourly Sharpe) and `50/50` capital blend summary metrics.

---

## 4. Matching Random Placebos & Pre-Registered Decision Gate

### 4.1 Matched Random Placebos (`n = 200` full `nt_engine.py` backtests per arm)
- **H1 Placebo (`SEED_H1 = 2026112701`, `n = 200`)**:
  - Within each split (`val`: `R = 120` rebalance dates; `holdout`: `R = 60` rebalance dates), take the exact precomputed binary timing columns `S[r, sym] = 1{mom30 > 0}` for `MAJORS7` and the market crash multiplier vector `m[r]`.
  - For each draw, draw independent circular shift offsets `tau ~ Uniform{min_shift, ..., R - min_shift - 1}` (where `min_shift = min(10, max(1, R // 4))`, guaranteeing `>= 10` rebalance steps / `30` calendar days separation on both `val` `R=120` and `holdout` `R=60`) for each of the 7 majors and for `m`.
  - Reconstruct `w_i = round(m_shifted[r] / N_active(r), 6)` iff `S_shifted[r, i] == 1` across `N_active(r)` masked symbols, and run full `nt_engine.py` (`bar_interval="1d"`, `±20%` `STOP_MARKET`). Preserves exact per-coin long duty cycle, net long crypto exposure profile, holding persistence, turnover, and costs while breaking TSMOM timing alignment.
- **H2 Placebo (`SEED_H2 = 2026112702`, `n = 200`)**:
  - Within each split, segment H2's exact hourly target table by its `168`-hour trading weeks. Leave every inactive week (`0/168` nonzero hours) identically `0.0`.
  - For every active week `w` (where H2 selected pair `(s1, s2)` and held nonzero positions), sample a distinct replacement pair `(r1, r2)` uniformly without replacement from the 19 non-BTC altcoins in `TOP20_PRETRAIN_1H` and an independent sign flip `flip_w in {-1.0, +1.0}`, mapping H2's exact hourly weights `(w_s1(t), w_s2(t))` -> `(flip_w * w_s1(t), flip_w * w_s2(t))` onto `(r1, r2)` inside week `w`.
  - Run full `nt_engine.py` (`bar_interval="1h"`, `risk_overlay=None`), resample daily EOD equity, and pair against `B_S20` on the exact aligned dates. Preserves exact active-week duty cycle (neutralizing cash-vs-losing-baseline bias), exact entry/exit clocks, holding durations, gross exposure, and turnover while destroying EG cointegration pair selection and copula timing.

### 4.2 Decision Rules (Pre-Registered, Applied Independently to H1 `K=19` and H2 `K=20`)
- Bonferroni strong significance thresholds:
  - `K = 19` (**H1**): `z_19 = Phi^{-1}(1 - 0.05 / 38) = 3.0078`
  - `K = 20` (**H2**): `z_20 = Phi^{-1}(1 - 0.05 / 40) = 3.0233`
- Primary paired series: concatenated daily simple return differences `Delta_t = r_cand,t - r_base,t` across `val` (`359` days) + `holdout` (`178` days for H1; `171` days for H2, paired strictly on the `530` matching `B_S20` dates), yielding `z_stat = mean(Delta) / (sd(Delta, ddof=1) / sqrt(N))`, `val_delta`, `ho_delta`, and `placebo_pct = frac(placebo_mean_delta < cand_mean_delta)`.
- Also compute and disclose weekly-clustered `z_week` (`incremental_filter.weekly_statistics`) and Newey-West 3-lag `z_nw3`.
- **Execution Gate Safeguards (`requires_replan = True`)**:
  1. Split-metric divergence: `z_stat >= 1.0` while `z_week < 1.0`; OR
  2. Standalone viability guard: verdict in `("screen_pass", "strong")` while standalone combined `total_return <= 0.0`.
- **Verdict Assignment** (`ltw._compute_s1_verdict`, `MIN_PLACEBO_DRAWS = 200`):
  1. `invalid` if data/backtest failed, targets identically equal `B_S20`, or (for H2) `total_active_weeks == 0` across both splits (`counts_toward_k = False`);
  2. `fail` if `z_stat < 1.0` OR `val_delta <= 0.0` OR `ho_delta <= 0.0`;
  3. `fewer_trades` if `val_delta > 0`, `ho_delta > 0`, `z_stat >= 1.0`, AND `placebo_pct < 0.90`;
  4. `strong` if `val_delta > 0`, `ho_delta > 0`, `placebo_pct >= 0.90`, AND `z_stat >= z_K`;
  5. `screen_pass` if `val_delta > 0`, `ho_delta > 0`, `placebo_pct >= 0.90`, AND `1.0 <= z_stat < z_K`.

---

## 5. Companion Non-K Descriptive Diagnostics (Do Not Count Toward K)

1. **`D1` Netted `50/50` Portfolio vs `B_S20` & `ALL4_minus_vol_adaptive`**: Run exact netted daily target weights `0.5 * w_base + 0.5 * w_H1` inside `nt_engine.py`, alongside standalone `ALL4_minus_vol_adaptive`.
2. **`D2` H1 Crash-Multiplier Sensitivity & Majors-7 Buy-and-Hold**: Evaluate `H1` under `BTC_cummax` crash multiplier, unscaled `m_t = 1.0`, and static equal-weight `MAJORS7` buy-and-hold (`±20%` stop vs unstopped).
3. **`D3` H2 Risk Overlay & Symbol Attribution**: Evaluate `H2` with `±20%` `STOP_MARKET`, per-split `active_weeks` and symbol distribution, and `50/50` capital blend against `ALL4_live_paper` / `ALL4_minus_vol_adaptive`.
4. **`D4` 3-Sleeve Equal-Capital Blend (`1/3 B_S20 + 1/3 H1 + 1/3 H2`) & Correlations**: Evaluated on the `530` common dates with pairwise daily return correlations.

---

## 6. Known Biases & Governance

- **Survivorship Bias**: Both the local 100-coin panel and `TOP20_PRETRAIN_1H` reflect surviving Binance USDT perpetuals (mitigated on `TOP20` only via pre-2022-05 volume freeze, not delisted-coin inclusion); any S1 pass must pass prospective S2 paper pairing before promotion.
- **Data-Snooping Control**: Phase B1 strictly isolated `train` (`<= 2025-05-24`); this document commits exact parameters and hashes prior to executing on `val`/`holdout`.
- **Production Integrity**: Live/paper trader configs, `data/data.db`, `data/promotion/pairs.json`, `fq_us` S2 pairs, `scripts/factor_mining/evaluate.py`, and unrelated working-tree files stay untouched. Ledger events (`K=19`, `K=20`) append strictly via `evolution_ledger.append_event` and are recorded honestly in `web/src/constants/researchLog.ts` and `docs/research/quant-research-log.html`.
