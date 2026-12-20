# Pre-Registration: US Macro & Cross-Asset Features + Regime Scaler S1 Study (2026-12-14)

> Frozen BEFORE computing any RankIC, backtest return, Sharpe, MaxDD, turnover, or placebo statistic for `H1` and `H2`. Parameters and verdict rules below are immutable once hashed (`PREREG_SHA256`).

## 1. Motivation & Non-Duplication Audit

The current US Qlib production candidate (`C_onid_mvo`, `2026-12-09-p2-us-combined-s1-report.md`) uses `176` equity OHLCV + overnight/intraday features with Ridge `LinearModel` and `Convex MVO` (`screen_pass`, `val_neutral IC = 0.02042`, `val_tradable IC = 0.04516`, `Sharpe = 1.657`, `MaxDD = -15.60%`). It currently has zero awareness of US monetary policy, Treasury yield curve dynamics, labor market conditions, inflation, volatility regime, credit spreads, USD, or commodities.

Because macro series are pure time series (zero cross-sectional variance on any single date `t`), raw broadcast macro columns vanish under `CSZScoreNorm` and `cs_rank_ic`. We therefore test two complementary, strictly causal mechanisms:

1. **`H1` (`qlib-us-macro-features-v1`, `fq_us K=34`, `change_type="A"`)**: Cross-sectional stock × macro sensitivity betas and macro-regime × style interactions (`+20` features on top of `176` baseline features -> `196` features).
2. **`H2` (`qlib-us-macro-regime-scale-v1`, `fq_us K=35`, `change_type="B"`)**: Causal portfolio-level macro stress exposure scaler (`s(t) in [0.5, 1.0]`) applied to the baseline `C_onid_mvo` targets.

Explicitly excluded (never repeated): `LGBModel(mse)`, `DEnsembleModel`, `LambdaRank`, static SEC fundamentals (`0/18`), and unlagged/non-PIT monthly macro releases.

---

## 2. Data Sources & Strict PIT Alignment (`scripts/factor_mining/macro_data.py`)

All 18 series are stored under `data/factor_mining/us/macro/<ID>.json` and mapped onto the US trading calendar strictly backward-only (`searchsorted(..., side="right") - 1`):

- **Market-close daily (Yahoo Chart API, `available_date = obs_date`)**: `DXY` (`DX-Y.NYB`), `HYG`, `LQD`, `WTI` (`CL=F`), `GOLD` (`GC=F`).
- **Daily FRED (`available_date = obs_date + 1 calendar day`)**: `DFF` (Effective Fed Funds Rate), `DGS2` (2Y Treasury), `DGS10` (10Y Treasury), `T10Y2Y` (10Y-2Y Spread), `DFII10` (10Y TIPS Real Yield), `T10YIE` (10Y Breakeven Inflation), `VIXCLS` (CBOE VIX), `BAMLH0A0HYM2` (ICE BofA HY OAS, archived; continuous `credit_proxy = -log(HYG / LQD)` used for full 100% history coverage).
- **Weekly FRED (`available_date = obs_date + 6 calendar days`, after Thursday 08:30 ET release)**: `ICSA` (Initial Jobless Claims).
- **Monthly FRED Employment (`available_date = first day of month M+1 + 9 calendar days`, >= 10th of M+1, strictly after 1st Friday BLS release)**: `UNRATE` (Unemployment Rate), `EMRATIO` (Employment-Population Ratio), `PAYEMS` (Total Nonfarm Payrolls).
- **Monthly FRED Inflation (`available_date = first day of month M+1 + 17 calendar days`, >= 18th of M+1, strictly after mid-month BLS CPI release)**: `CPIAUCSL` (US CPI).

---

## 3. Exact Frozen Feature & Overlay Specifications

Let `z252(x) = clip((x - mean_252(x)) / (std_252(x) + 1e-8), -3.0, 3.0)` (trailing 252 trading days, `min_periods=60`), `ret_i = log(close_i[t] / close_i[t-1])`, and `beta60(ret_i, dx) = clip(cov_60(ret_i, dx) / var_60(dx), -3.0, 3.0)` (`min_periods=30`, masked when `var_60(dx) <= 1e-10`, filled with `0.0`). `ROC20`, `STD20` come from `Alpha158`; `BETA60_MKT` is stock 60d rolling beta to `SPY` log return.

### `H1`: 20 US Macro & Cross-Asset Cross-Sectional Features (`176 -> 196`)

1. **Monetary Policy & Treasury Yield Curve (7)**:
   - `RATE10_BETA60 = beta60(ret_i, diff1(DGS10))`
   - `RATE2_BETA60 = beta60(ret_i, diff1(DGS2))`
   - `RATE10_SHOCK5 = RATE10_BETA60 * diff5(DGS10)`
   - `RATE10_SHOCK20 = RATE10_BETA60 * diff20(DGS10)`
   - `CURVE_MOM20 = z252(T10Y2Y) * ROC20`
   - `POLICY_VOL20 = clip(diff60(DFF), -1.0, 1.0) * STD20`
   - `REAL_RATE_BETA60 = beta60(ret_i, diff1(DFII10))`
2. **Labor Market & Inflation Regime (5)**:
   - `UNEMP_MOM20 = z252(diff63(UNRATE)) * ROC20`
   - `PAYROLL_VOL20 = z252(diff252(log(PAYEMS))) * STD20`
   - `EMRATIO_BETA_INTER = z252(diff63(EMRATIO)) * BETA60_MKT`
   - `CLAIMS_MOM20 = z252(diff20(log(ICSA))) * ROC20`
   - `CPI_DUR_INTER = z252(diff252(log(CPIAUCSL))) * RATE10_BETA60`
3. **Volatility & Credit Conditions (4)**:
   - `VIX_BETA60 = beta60(ret_i, diff1(log(VIXCLS)))`
   - `VIX_SHOCK5 = VIX_BETA60 * diff5(log(VIXCLS))`
   - `CREDIT_BETA60 = beta60(ret_i, diff1(credit_proxy))` where `credit_proxy = -log(HYG / LQD)`
   - `CREDIT_VOL20 = z252(credit_proxy) * STD20`
4. **USD & Commodities Exposure (4)**:
   - `DXY_BETA60 = beta60(ret_i, diff1(log(DXY)))`
   - `DXY_SHOCK20 = DXY_BETA60 * diff20(log(DXY))`
   - `OIL_BETA60 = beta60(ret_i, diff1(log(WTI)))`
   - `GOLD_BETA60 = beta60(ret_i, diff1(log(GOLD)))`

### `H2`: Causal Macro Stress Regime Risk Scaler (Overlay on `C_onid_mvo`)

On each rebalance date `t`, compute the 4-component causal macro stress composite:
- `s_vix = max(0, z252(VIXCLS))`
- `s_credit = max(0, z252(credit_proxy))`
- `s_unemp = max(0, z252(diff63(UNRATE)))`
- `s_curve = max(0, z252(-T10Y2Y))`
- `stress(t) = mean(s_vix, s_credit, s_unemp, s_curve)`
- `scale(t) = clip(1.0 - 0.25 * max(0.0, stress(t) - 0.5), 0.5, 1.0)`

Multiply every target weight of `C_onid_mvo` on date `t` by `scale(t)`.

---

## 4. Splits, Engine, Controls & Verdict Rules

- **Baseline**: Exact `C_onid_mvo` (`LinearModel` + `Alpha158 + Overnight/Intraday = 176f` + `Convex MVO`) on `us h=5 broad_to_tradable`. Also report `InvVol` diagnostic.
- **Splits**: Strictly `panel.make_splits` `val` window (`holdout` strictly **SEALED**).
- **Engine & Costs**: Exclusively `scripts/backtest/nt_engine.py` (`NautilusTrader 1.222.0 + QuantStats 0.0.86`, `execution="next_open"`, `5 bps` commission + `3 bps` slippage).
- **Random Control**: `N = 20` matched cross-sectional random score placebos (`SEED = 20261214`) for `H1`; `N = 20` matched random-date permutation scalers (same `scale(t)` distribution permuted across rebalance dates) for `H2`.
- **Pre-Registered Verdict Rules**:
  - **`H1` (`screen_pass`)**:
    - `val_neutral RankIC > baseline val_neutral RankIC` AND `val_neutral RankIC > 0` AND `val_tradable RankIC > 0`;
    - NautilusTrader paired daily excess `Δ(H1 - baseline) > 0` with `z_week >= 1.65`;
    - `net_sharpe(H1) > net_sharpe(baseline)` and `abs(max_drawdown(H1)) <= 0.25`;
    - `placebo_p <= 0.10`.
  - **`H2` (`screen_pass`)**:
    - `net_sharpe(H2) > net_sharpe(baseline)` AND (`abs(max_drawdown(H2)) < abs(max_drawdown(baseline))` OR `Δ(H2 - baseline) > 0` with `z_week >= 1.65`);
    - `placebo_p <= 0.10` (beats random-date scaling permutation on Sharpe).
  - **`partial`**: Improves primary metric (`Δ > 0` and `net_sharpe > baseline`, or for `H1` `val_neutral IC > baseline` and `Δ > 0`) but fails `z_week >= 1.65` or `placebo_p <= 0.10`.
  - **`fail`**: Otherwise.

All trials (including failures) will be recorded in `docs/research/2026-12-14-us-macro-features-report.md`, `data/evolution/ledger.jsonl`, `web/src/constants/researchLog.ts`, and `docs/research/quant-research-log.html`. Formal live trading configs remain untouched.
