# 108 份洁净加密 YAML 全量深读审计报告（2026-11-27）

- **生成时间（UTC）**：`2026-11-27T14:24:30+00:00`
- **审计范围**：[`triage_summary.json`](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/triage_summary.json) 全部 `108` 份 `novel_clean_crypto` YAML（4 并发 Codex `gpt-6.1-sol` 独立分片深读并校验合并）
- **合规声明**：本报告仅完成 Phase A 规则/公式/数据匹配/查重审计，**零回测收益预览、零 IC 预览、零账本 K 值消耗、零实盘配置或 `fq_us` S2 改动**。

---

## 1. 审计结果分布汇总（108 / 108 全覆盖）

### 1.1 按准入状态（Status）

| 状态 (`status`) | 数量 | 占比 |
|---|---:|---:|
| `executable_fq_crypto` | **6** | 5.6% |
| `executable_crypto_llm` | **0** | 0.0% |
| `executable_both` | **0** | 0.0% |
| `already_tested_round1` | **1** | 0.9% |
| `disqualified_non_ohlcv` | **45** | 41.7% |
| `disqualified_non_strategy` | **15** | 13.9% |
| `disqualified_missing_formula` | **30** | 27.8% |
| `disqualified_duplicate_or_author_negative` | **11** | 10.2% |

### 1.2 按优先级（Priority Tier）与可执行总量

- **可执行候选合计**：`6` / `108`（`executable_fq_crypto`: 6, `executable_crypto_llm`: 0, `executable_both`: 0）
- **优先级统计**：`P1_high` = 1, `P2_medium` = 3, `P3_low` = 2, `N/A` = 102

### 1.3 按机制分类（Mechanism Bucket）

| 机制分类 | 数量 |
|---|---:|
| `cross_market_tradfi` | 5 |
| `dl_rl_blackbox` | 2 |
| `sentiment_rl_q_learning` | 1 |
| `crash_de_risk_tsmom` | 1 |
| `hrp_covariance` | 1 |
| `cross_sectional_mcap_timing` | 1 |
| `author_negative_dsr` | 1 |
| `donchian_trend_incomplete` | 1 |
| `onchain_or_dex` | 1 |
| `stablecoin_reserve_control` | 1 |
| `walk_forward_ema_author_negative` | 1 |
| `llm_codegen_benchmark` | 1 |
| `smpc_double_linear_exposure` | 1 |
| `onchain_gas_execution` | 1 |
| `ethena_basis_protocol` | 1 |
| `prediction_market_liquidation` | 1 |
| `halving_clock_overfit` | 1 |
| `prediction_market_amm_protocol` | 1 |
| `undisclosed_factors_llm` | 1 |
| `volatility_timing_incomplete` | 1 |
| `cross_exchange_stablecoin_arb` | 1 |
| `ml_confluence_missing_specs` | 1 |
| `market_making_latency` | 1 |
| `trend_meta_labeling_rf` | 1 |
| `market_making_quote_defense` | 1 |
| `esg_carbon_portfolio` | 1 |
| `amm_dex_cex_arbitrage` | 1 |
| `network_community_centrality_portfolio` | 1 |
| `defi_lp_hedging_arbitrage` | 1 |
| `cross_market_mcp_spillover` | 1 |
| `liquidity_adjusted_arma_garch` | 1 |
| `tail_ratio_momentum_bellman` | 1 |
| `agentic_ai_rolling_mpt` | 1 |
| `deep_neural_optimal_execution` | 1 |
| `signed_order_flow_ml_long_short` | 1 |
| `dcc_garch_cross_asset_hedging` | 1 |
| `path_signature_clustering` | 1 |
| `foundation_time_series_llm` | 1 |
| `convex_nmf_risk_budget_vol_target` | 1 |
| `transfer_ranking_neural_csm` | 1 |
| `onchain_utxo_pu_valuation` | 1 |
| `enet_technical_trend_cs` | 1 |
| `sma_crossover_5m_vwap_demo` | 1 |
| `cointegration_pairs_maker_rebate` | 1 |
| `consensus_clustering_arima_mpt` | 1 |
| `onchain_pumpfun_bonding_curve` | 1 |
| `power_law_age_kelly_btc` | 1 |
| `var_mdp_optimal_liquidation` | 1 |
| `cross_market_btc_eth_mvo_cvar` | 1 |
| `cross_sectional_ml_quintile` | 1 |
| `debt_settlement_deleveraging_protocol` | 1 |
| `rl_trust_manipulation_gate` | 1 |
| `stablecoin_reserve_liquidity_control` | 1 |
| `drawdown_constrained_vol_cap` | 1 |
| `retail_wealth_allocation_dca` | 1 |
| `macro_fx_vol_timing` | 1 |
| `loss_gain_episode_reversal_sort` | 1 |
| `fuzzy_expert_portfolio_optimization` | 1 |
| `due_diligence_hrp_rebalance` | 1 |
| `synthetic_augmented_min_var` | 1 |
| `alpha_token_ma_ema_lightgbm_council` | 1 |
| `nonprofit_donation_liquidation_treasury` | 1 |
| `amm_multi_token_market_making` | 1 |
| `hft_latency_mdp_limit_repricing` | 1 |
| `onchain_tvl_cross_sectional_sort` | 1 |
| `intraday_illiquidity_adjusted_mv` | 1 |
| `tradfi_crypto_garch_copula_mv` | 1 |
| `pos_staking_continuous_control` | 1 |
| `drawdown_modulation_restart_overlay` | 1 |
| `cointegrated_copula_pairs_stat_arb` | 1 |
| `ml_direction_magnitude_kelly` | 1 |
| `collateral_loop_price_impact_manipulation` | 1 |
| `mnts_foster_hart_portfolio` | 1 |
| `mst_louvain_pca_coin_selection` | 1 |
| `single_asset_ma_crossover` | 1 |
| `telegram_pump_dump_rf_frontrun` | 1 |
| `cross_sectional_reversal_btc_hedge` | 1 |
| `cross_sectional_double_sort_liquidity_momentum` | 1 |
| `ml_mean_variance_regression` | 1 |
| `passive_index_construction` | 1 |
| `cross_exchange_arbitrage_protocol` | 1 |
| `levy_mean_reversion_pairs_mc` | 1 |
| `spot_futures_asymmetric_hedging` | 1 |
| `intraday_1m_gmm_ml_classifier` | 1 |
| `multimodal_llm_news_agent` | 1 |
| `quantum_qubo_index_subset_selection` | 1 |
| `correlation_mst_markowitz_portfolio` | 1 |
| `descriptive_correlation_diversification_study` | 1 |
| `cash_injection_dca_accumulation` | 1 |
| `copula_cointegration_pairs_framework` | 1 |
| `intraday_4h_ml_direction_long_only` | 1 |
| `dtw_rbf_core_satellite_segmentation` | 1 |
| `amm_bonding_curve_mechanism` | 1 |
| `multi_asset_tradfi_crypto_allocation` | 1 |
| `sector_rotation_return_variance_ratio` | 1 |
| `nft_hedonic_pricing_arbitrage` | 1 |
| `multi_asset_tradfi_cvar_allocation` | 1 |
| `multi_asset_crypto_gold_vix_portfolio` | 1 |
| `dynamic_network_community_momentum` | 1 |
| `fx_target_zone_carry_trade` | 1 |
| `tda_persistence_landscape_rfm` | 1 |
| `multi_asset_tradfi_crypto_libro` | 1 |
| `abm_artificial_market_chartist_sim` | 1 |

---

## 2. 存活可执行候选详细清单（Phase B 初筛与 S1 候选池）

### 2.1 `fq_crypto` 日频永续候选（适合 Phase B `train` 批量初筛）（6 项）

#### #75 [`arxiv/2305.06961.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2305.06961.yaml) | `P1_high` | `cointegrated_copula_pairs_stat_arb`
- **策略名称**：BTC-Referenced Cointegrated Spread Copula Pairs Trading on Binance Futures
- **数据匹配**：EXACT MATCH: 100% causal from Binance USDT-M perpetual 1h close prices (BTCUSDT + liquid top-20 Binance UM perpetuals available in nofx NAS MariaDB binance_um 1h OHLCV) with 0.04% taker fee realism.
- **核心公式与规则**：Rolling 3-week (504h) formation / 1-week (168h) trading: (1) Eq.(38) no-intercept OLS spread S_t^i = BTCUSDT_t - beta_hat^i * P_t^i; (2) screen stationary spreads at 10% sig via EG (ADF) or KSS (Delta S_t = delta*(S_{t-1})^3 + eps, critical -1.92); (3) Eq.(39) rank passing coins by Kendall's tau with BTCUSDT and pick top 2 (skip week if <2 pass); (4) fit best AIC marginals (Gaussian/Student-t/Cauchy) for PIT U_1,U_2 and best AIC Table V Copula by MLE; (5) Eq.(4) hourly h_{1|2}=dC/du_2, h_{2|1}=dC/du_1: open Long S^1 / Short S^2 (long beta_hat^2 P^2, short beta_hat^1 P^1; BTC cancels) if h_{1|2}<alpha1 and h_{2|1}>1-alpha1 (opposite for h_{1|2}>1-alpha1, h_{2|1}<alpha1; alpha1=0.10); exit both legs when |h_{1|2}-0.5|<alpha2 and |h_{2|1}-0.5|<alpha2 (alpha2=0.10).
- **`nofx` 增量切入点**：fq_crypto orthogonal 1h Binance UM statistical-arbitrage / market-neutral pairs sleeve via nas_klines.py (non-overlapping alpha source uncorrelated with daily h=3 cross-sectional momentum ls_invvol_protected_v1), evaluated on frozen train/val/holdout with explicit +1h execution lag and real Binance perp taker+funding costs.
- **查重核对**：Completely novel vs fq_crypto K=1..18 (never tested cointegration/KSS + Kendall-tau + parametric Copula conditional-probability hourly pairs trading on binance_um).
- **关键局限**：Truncated appendix omits exact 19-coin list (must pre-register top-20 liquid binance_um universe); level-price spread BTCUSDT - beta*P_i lacks guaranteed dollar neutrality across legs; missing cross-week close/rollover rule, repeat-entry rule, funding fee, and +1h execution delay; alpha1=0.10 selected on test window (reported net Sharpe 0.97 EG / 0.93 KSS after 0.04% taker fee).

#### #2 [`ssrn/7115459.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7115459.yaml) | `P2_medium` | `crash_de_risk_tsmom`
- **策略名称**：30日多头/现金时间序列动量与市场回撤减半控制 (TSMOM + Crash De-Risk)
- **数据匹配**：核心策略仅需日频收盘价及简单收益率 r_{i,t-k} (完全匹配 fq_crypto Binance UM 1d OHLCV); 可选外部压力乘数 m_t^{external} 仅作为扩展接口且原文主配置未启用, 可排除. 需注意聚合加密市场指数 I 构造口径与峰值回看窗口 H 原文未明确披露, 实测时须预注册固定使用 Binance UM 活跃永续等权篮子指数 proxy 与历史/滚动峰值.
- **核心公式与规则**：M_{i,t} = sum_{k=1}^{30} ln(1 + r_{i,t-k}), s_{i,t} = 1{M_{i,t} > 0} (L=30d, 滞后排除当日 t, 每 R=3d 调仓); 市场回撤乘数 D_t = I_{t-1}/H_{t-1} - 1, m_t = 0.5 if D_t < -0.15 else 1; 目标权重 w_{i,t} = m_t * s_{i,t} / N_t, w_{cash,t} = 1 - sum_i w_{i,t} (禁止做空, 总多头敞口上限 1.0).
- **`nofx` 增量切入点**：作为 fq_crypto ls_invvol_protected_v1 (h=3) 的市场崩盘回撤暴露缩放覆盖层 (基于预注册 Binance UM 等权永续指数计算 D_t, 当 D_t < -0.15 时将组合总敞口乘以 m_t = 0.5, 严格对齐非重叠 h=3 调仓周期), 或作为独立 30d TSMOM 多头/现金永续子策略对照基准.
- **查重核对**：与 fq_crypto (K=1..18) 及 crypto_llm (K=1..12) 均不重复: K=1..18 已验证 3 日重叠分批 (ssrn/7115197) 失败, 因此接入 fq_crypto 时必须保持非重叠 h=3 调仓而禁止使用重叠分批; 市场指数回撤状态减半控制 m_t = 0.5 与 30d 多头/现金 TSMOM 均未在历史账本检验过.
- **关键局限**：市场指数 I 与峰值窗口 H 未披露须在预注册中明确约定; 减半覆盖层 P8/P9/P10 为全样本结果而非独立样本外; 96 次参数扫描最佳 DSR=0.787 (<0.95) 且 L=30 存在尖锐参数敏感性; 历史多头池含幸存者偏差, 多头/现金逻辑亦有别于市场中性多空基线.

#### #74 [`arxiv/2303.02613.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2303.02613.yaml) | `P2_medium` | `drawdown_modulation_restart_overlay`
- **策略名称**：Data-Driven Drawdown Modulation Policy with High-Water-Mark Restart Mechanism
- **数据匹配**：EXACT MATCH: 100% causal from daily close returns X(k) (or fq_crypto daily strategy equity V(k)) on Binance UM 1d OHLCV; r_f(k) set to 0 or constant USDT carry.
- **核心公式与规则**：d(k) = (V_max(k)-V(k))/V_max(k); M(k) = (d_max - d(k))/(1 - d(k)); u(k) = K(k)*V(k) with K(k) = min(1, alpha*gamma* * M(k)) (no-leverage constraint |u(k)|<=V(k)), where gamma* maximizes E[prod(1 + r_f + gamma*M(k)*(X(k)-r_f))] over Gamma=[-1/(X_max-r_f), 1/(|X_min|+r_f)] calibrated on train split (BTC-USD ref: d_max=0.2, alpha=0.5, gamma*=5.138 or 2.69 w/ 0.1% fee); Restart Eq.(3)-(4): if d(k) + epsilon > d_max (epsilon = d_max/10 = 0.02), reset d(k_0):=0 (HWM reset V_max=V(k_0)) and K(k_0)=alpha*gamma**exp(-k_0/N)*M(k_0).
- **`nofx` 增量切入点**：fq_crypto S1 portfolio-level causal gross-exposure overlay on ls_invvol_protected_v1 h=3 daily equity curve V(k): calibrate [X_min, X_max] and gamma* strictly on frozen train (2022-05-31~2025-05-24) via MC/bootstrap, then apply daily exposure multiplier K(k) in [0,1] (with d_max, epsilon=d_max/10 HWM restart) on val/holdout to compress drawdown without permanent stop-out lock-in.
- **查重核对**：Novel vs fq_crypto K=1..18 (which never tested continuous drawdown-modulation exposure scaling with HWM restart; only tested fixed +/-20% intraday STOP_MARKET, short giveback exit, and squeeze cooldown; crypto_llm only tested DVOL, corr-state-scaler, and 0.8R trim).
- **关键局限**：Overlay only (no cross-sectional alpha); Eq.(4) finite-horizon N in exp(-k_0/N) and post-k_0 continuation rule must be fixed in preregistration; HWM reset relaxes strict global d_max guarantee (BTC 20.18% vs 20% in Table 2); 0.1%-fee BTC experiment re-selected gamma*=2.69; single-window 2020-2022 test.

#### #83 [`arxiv/1904.00890.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/1904.00890.yaml) | `P2_medium` | `cross_sectional_double_sort_liquidity_momentum`
- **策略名称**：动量与流动性双重排序：低流动性输家、高流动性赢家
- **数据匹配**：100% causal on fq_crypto Binance UM daily OHLCV (close P_i and USD quote_volume V_i). Original CMC 26-week >$1M market-cap screen is naturally subsumed by the 100 Binance UM perp universe with min_listing_days >= 182.
- **核心公式与规则**：C_i(t) = [P_i(t) - P_i(t - T_mom)] / P_i(t - T_mom) (T_mom=14d, Eq.1); I_i(t) = (1/T_illiq) * sum_{tau=t-T_illiq}^{t} |R_i(tau)| / V_i(tau) (T_illiq=14d, Eq.2); cross-sectional 30%/40%/30% sort on C_i(t) (losers/neutral/winners) and I_i(t) (liquid/neutral/illiquid), rebalanced every 14 days (equal-weight within cells; zero-cost spreads UMD = winners - losers within liquidity terciles, IML = illiquid - liquid within momentum terciles).
- **`nofx` 增量切入点**：fq_crypto candidate factor / interaction test on Binance UM 100-perp panel (train 2022-05-31 ~ 2025-05-24): test causal Amihud illiquidity I_i(t) (14d |ret|/quote_volume) conditioning of 14d momentum vs reversal (e.g., UMD within liquid perps vs IML / reversal within illiquid perps, or Amihud-gated momentum/reversal cross-sectional rank factor at h=3 and h=14) as an orthogonal sleeve or signal alongside ls_invvol_protected_v1.
- **查重核对**：Novel vs fq_crypto K=1..18: Amihud illiquidity (|R|/USD_volume) x 14d momentum double-sort / liquidity-conditioned momentum-vs-reversal regime has not been tested in the ledger.
- **关键局限**：No OOS split in paper (strategies selected from same 2015-2019 CMC spot sample); Table 1 spread returns do not match component differences (e.g. 0.71%-0.31%=0.40% vs reported UMD 0.26%; 1.07%-0.31%=0.76% vs reported IML 0.52%); Eq.2 sums t-14..t (15 obs) while dividing by 14; zero market-impact simulation on illiquid spot coins.

#### #13 [`arxiv/2604.00415.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2604.00415.yaml) | `P3_low` | `smpc_double_linear_exposure`
- **策略名称**：DLP-SMPC 双线性策略随机模型预测控制动态仓位优化
- **数据匹配**：100% 匹配 fq_crypto Binance UM 1d OHLCV: 仅需日频收盘价 S(k) 计算单期收益率 X(k) 及滚动 L 日均值与方差; 原文 BTC-USD 与 ETH-USD 六年样本外验证 (2020-2025) 可无外部依赖迁移至本地永续日线 (单边费率 0.1%).
- **核心公式与规则**：初始资金对半分为独立复利的多空子账户 V_L(0)=V_S(0)=V(0)/2; 每日滚动 L 日估计 hat_mu_k, hat_sigma_k^2 (BTC: L=18, H=29, gamma=0.1; ETH: L=15, H=11, gamma=0.1); 在预测正期望约束 E_k[y_{k+H}-y_k] >= 0 与生存上界 0 <= w_i <= w_max = min{1, 1/X_max} 下, 用增广拉格朗日 + L-BFGS-B 优化 H 步均值-方差目标 E_k[y_{k+H}] - gamma*var_k(y_{k+H}) (Eq.10,12-13, Theorem 4.1); 取首步 w_k^* = w_1^star 设名义敞口 pi_L(k)=w_k^* V_L(k), pi_S(k)=-w_k^* V_S(k) (单账户净额执行为 (V_L-V_S)*w_k^*).
- **`nofx` 增量切入点**：作为 fq_crypto 组合级/核心主币日频暴露控制器: (1) 用 H 步 SMPC 约束最优标量 w_k^* in [0, 1] 对 ls_invvol_protected_v1 组合日度资金曲线做动态仓位缩放; 或 (2) 在预注册固定跨币共享参数 (L, H, gamma) 及因果滚动 X_max 边界下, 作为独立日频永续 BTC/ETH 净暴露控制子策略评估.
- **查重核对**：与 fq_crypto (K=1..18) 及 crypto_llm (K=1..12) 均不重复: 现有账本未测试过基于未来 H 步收益矩方程与生存边界约束的 SMPC 最优控制仓位器或双子账户独立复利凸性结构.
- **关键局限**：YAML 摘要简写了 Lemma 3.2 的矩阵 M 与 Theorem 4.1 梯度展开式 (需按条件 i.i.d. 二阶矩公式展开实现) 且未指定 OOS X_max 动态估计算法; 虽然 BTC/ETH 2020-2025 样本外扣费 Sharpe 达 1.27/1.56, MDD 仅 19.45%/11.51%, 但核心盈利高度依赖长牛市中 V_L-V_S 自然净多头漂移 (总收益 130% 远低于 BTC B&H 1129%), 且 (L,H,gamma) 曾在 2018-2019 按单币网格调优, 未计永续资金费率与子账户漂移再平衡换手.

#### #33 [`arxiv/2408.11739.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2408.11739.yaml) | `P3_low` | `network_community_centrality_portfolio`
- **策略名称**：基于相关性与互信息网络社区检测及中心性筛选的多样化等权组合策略
- **数据匹配**：Compatible with fq_crypto 1d close panel for Pearson correlation / co-occurrence + Louvain / Affinity Propagation + Degree / Closeness Centrality variants (MI entropy discretization and PCA top-3 aggregation lack details; CMC market-cap filter replaced by nofx liquid 100-perp pool; T-bill R_f used only for post-hoc Sharpe)
- **核心公式与规则**：r_{i,t} = norm(ln(P_{i,t}/P_{i,t-1})) over trailing 365d; Pearson C_{ij} (or 12-month community co-occurrence Cor~_{ij}); distance D^C_{ij} = sqrt(2*(1 - C_{ij})); build Full Graph (FG) and MST; detect Q communities via Louvain on 1/MST weights or Affinity Propagation on Cor/Cor~; allocate floor(P/Q) assets per community (+1 for largest P mod Q communities, P=20); within communities (or full graph) rank by Degree C_D or Closeness C_C centrality on FG/MST, pick peripheral (min) / med / central (max) subset, equal-weight 1/P, monthly rebalance.
- **`nofx` 增量切入点**：Test in fq_crypto (100-perp daily panel) either (1) as a community-quota diversification filter/cap (Louvain on D^C MST) restricting sector/cluster concentration inside ls_invvol_protected_v1 top/bottom factor quantiles, or (2) as a causal peripheral-minus-central (low vs high MST/FG closeness C_C or degree C_D) cross-sectional risk/alpha candidate or long-sleeve diversification module.
- **查重核对**：Novel vs fq_crypto K=1..18 (never tested correlation-MST Louvain/AP community quotas or peripheral-vs-central network centrality selection). Note crypto_llm rejected corr-state-scaler-v1 (position scaling by aggregate correlation), which differs from cross-sectional network clustering/centrality selection.
- **关键局限**：Long-only equal-weight backtest with zero transaction costs and no MaxDD reported; loses -34.28% to -81.71% in 2021-08 to 2022-07 bear market; CMC microcap survivorship distortion (Asch +20,000%); 120 unadjusted multiple-testing combinations on 11-month overlapping rolling windows; MI discretization and PCA top-3 aggregation unspecified.

### 2.2 `crypto_llm` 小时/执行/过滤候选（0 项）

- 无。

### 2.3 双轨适用候选（`fq_crypto` + `crypto_llm`）（0 项）

- 无。

---

## 3. 108 份全量审计台账

| # | YAML 路径 | 状态 | 优先级 | 机制分类 | 关键理由 / 切入点 |
|---:|---|---|---|---|---|
| 1 | [`arxiv/2608.04305.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2608.04305.yaml) | `disqualified_non_ohlcv` | `N/A` | `sentiment_rl_q_learning` | 双项淘汰: (1) data_required 强制依赖非 OHLCV 外部情绪数据源 Crypto Fear and Greed Index (Alternative.me), 不满足 Binance UM 1h/4h/1d OHLCV+funding 因果条件; (2)... |
| 2 | [`ssrn/7115459.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7115459.yaml) | `executable_fq_crypto` | `P2_medium` | `crash_de_risk_tsmom` | 作为 fq_crypto ls_invvol_protected_v1 (h=3) 的市场崩盘回撤暴露缩放覆盖层 (基于预注册 Binance UM 等权永续指数计算 D_t, 当 D_t < -0.15 时将组合总敞口乘以 m_t = 0.5, 严格对齐非重叠 h=3 调... |
| 3 | [`ssrn/7157403.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7157403.yaml) | `disqualified_duplicate_or_author_negative` | `N/A` | `hrp_covariance` | 作者自身多重检验与后段样本外均给出否定结果: (1) 主比较相对 HRP 的联合 SPA p_consistent=0.51, 547 配置联合 SPA p_consistent=0.906, 计入约 574 次搜索后全部策略 DSR < 0.95 (最高 MVP 仅 0.... |
| 4 | [`ssrn/7262479.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7262479.yaml) | `disqualified_non_ohlcv` | `N/A` | `cross_sectional_mcap_timing` | 依赖非 OHLCV 市值数据且核心参数公式不完备: (1) 策略选池, 截面收益预测与 CMKT 指数均强制需要 CoinMarketCap 历史市值 MktCap; (2) 正文未披露风险厌恶系数 gamma, 4 个 RBP 截断分位数, 完整 adjusted-fit... |
| 5 | [`ssrn/7350238.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7350238.yaml) | `disqualified_duplicate_or_author_negative` | `N/A` | `author_negative_dsr` | 作者自身主检验证伪全部因子: 在嵌套 4 折 purged CV 滚动样本外并计入真实费用与市场冲击后, 0/6 因子满足作者预设存活标准 (DSR > 0.95 且 PBO < 0.5): Momentum OOS Sharpe -1.71, ST Reversal -6... |
| 6 | [`ssrn/7421259.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7421259.yaml) | `disqualified_non_ohlcv` | `N/A` | `cross_market_tradfi` | 强制依赖 TradFi 股票, 债券, 黄金, 商品与美元 ETF 数据进行风险/防御双篮子切换, 违背纯加密 OHLCV 约束; 且同一样本下 CESP (Sharpe 0.899, MDD -35.33%) 表现仍落后于静态 60/40 基准 (Sharpe 0.930... |
| 7 | [`ssrn/7573918.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7573918.yaml) | `disqualified_missing_formula` | `N/A` | `donchian_trend_incomplete` | 关键复现公式缺失且加密实证未能胜出简单基准: (1) Champion I 依赖的入场波动缩放因子 m_t = clip(0.15/sigma_hat_t, 0.2, 2.5) 未披露 realized volatility 回看期与精确序列定义, 且 N_t 初始化, 逐... |
| 8 | [`ssrn/7655578.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7655578.yaml) | `disqualified_non_ohlcv` | `N/A` | `onchain_or_dex` | 双项淘汰: (1) 全部核心因子 F1-F4 为非 OHLCV 的 Bitcoin 链上 UTXO 与地址聚类数据; (2) 因子预变换, 窗口 W, 缩尾界限 kappa, 权重 w_k, 极性 s_k, ZLEMA 长度 l 及宏观均线周期均保密未披露, 无法离线复现. |
| 9 | [`arxiv/2508.09429.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2508.09429.yaml) | `disqualified_non_strategy` | `N/A` | `stablecoin_reserve_control` | 属于法币锚定稳定币发行方资产负债表 (现金 vs <=90 天美债) 流动性准备金控制机制 (明确列入非策略排除清单), 非二级市场交易策略; 同时依赖非 OHLCV 铸造/赎回流与美债利率且仅做纯蒙特卡洛合成仿真. |
| 10 | [`arxiv/2509.05080.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2509.05080.yaml) | `disqualified_missing_formula` | `N/A` | `dl_rl_blackbox` | 属于黑盒多模态大模型/RL 资金路由系统且核心交易公式未披露: (1) 信号由 Qwen3-VL-8B QLoRA 编码与强化学习路由器生成; (2) 趋势/反转/突破/敞口控制 4 类专家的具体布尔规则表达式与数值参数由 BO 在未公开语法中搜索产生, 正文未给出可独立编... |
| 11 | [`arxiv/2602.10785.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2602.10785.yaml) | `disqualified_duplicate_or_author_negative` | `N/A` | `walk_forward_ema_author_negative` | 作者自身统计检验与样本外对比均呈负面结论: (1) 21 个月未见期 (2019-11 至 2021-08) 内, 全部 3 个单币 WF-EMA 策略 (BTC/ETH/BNB) 在年化收益与 Sharpe 上均跑输买入持有 (BTC Sharpe 1.1064 vs 1... |
| 12 | [`arxiv/2602.18481.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2602.18481.yaml) | `disqualified_non_strategy` | `N/A` | `llm_codegen_benchmark` | 属于大模型端到端策略代码生成评测基准套件 (明确列入非策略排除清单), 而非经过检验的独立量化交易规则; 所抽 RSI/EMA 仅作 Benchmark 难度示例, 既缺失完整平仓/仓位/风控公式也无该示例单独绩效数据. |
| 13 | [`arxiv/2604.00415.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2604.00415.yaml) | `executable_fq_crypto` | `P3_low` | `smpc_double_linear_exposure` | 作为 fq_crypto 组合级/核心主币日频暴露控制器: (1) 用 H 步 SMPC 约束最优标量 w_k^* in [0, 1] 对 ls_invvol_protected_v1 组合日度资金曲线做动态仓位缩放; 或 (2) 在预注册固定跨币共享参数 (L, H, g... |
| 14 | [`arxiv/2604.19956.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2604.19956.yaml) | `disqualified_non_ohlcv` | `N/A` | `onchain_gas_execution` | 必需不可用的 Ethereum 链上 gas 与区块奖励数据, 且实质为企业链上交易提交时刻调度而非中心化永续合约交易策略; 另有 g_bar 定义缺失, Eq.(6) 残余成本经济解释方向相反及 20-23h 窗口唯一性与 Table 2 矛盾. |
| 15 | [`arxiv/2605.11263.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2605.11263.yaml) | `disqualified_non_strategy` | `N/A` | `ethena_basis_protocol` | 属于 Ethena 协议级 stETH 质押与永续空头 Delta 中性头寸控制 (明确列入非策略排除清单), 同时需要非 OHLCV 现货/质押收益且全文仅基于手工参数开展 Mathematica 蒙特卡洛仿真, 无真实历史数据实证. |
| 16 | [`arxiv/2608.00631.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2608.00631.yaml) | `disqualified_non_strategy` | `N/A` | `prediction_market_liquidation` | 属于杠杆预测/事件市场清算与债务结算协议机制 (明确列入非策略排除清单), 不包含任何资产方向预测或截面交易 Alpha 信号; 且依赖实时订单簿快照与保证金金库状态. |
| 17 | [`arxiv/2610.36491.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2610.36491.yaml) | `disqualified_non_ohlcv` | `N/A` | `cross_market_tradfi` | 强制依赖 TradFi 美股/美债/黄金 ETF 与 FRED 联邦基金利率数据, 不符合纯加密永续 OHLCV 约束; 且文中唯一预测性探索 Ridge 回归在全部正则化参数 lambda 下样本外 R^2 均小于 0 (作者自证无效). |
| 18 | [`arxiv/2610.39205.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2610.39205.yaml) | `disqualified_missing_formula` | `N/A` | `dl_rl_blackbox` | 黑盒神经网络与实验/定义多重淘汰: (1) 交易信号完全来自 Adam 训练的 SAE 潜变量重构, 跨种子因子身份不稳定, 且严格确认 K=128 的训练/验证切分细节, 分位边界处理与最小方差 overlay 约束均未完整披露; (2) 使用 t 日收盘生成信号并假定同... |
| 19 | [`ssrn/6977940.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/6977940.yaml) | `disqualified_duplicate_or_author_negative` | `N/A` | `halving_clock_overfit` | 未通过多重检验与作者自身负面实证淘汰: (1) 36 格 IC 检验 0/36 通过 Benjamini-Hochberg 校正, rotation-null 检验 p=0.21, 持续性信号 HAC 经验拒绝率高达 0.17-0.33 (名义 0.05); (2) 逐日幂... |
| 20 | [`ssrn/6978138.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/6978138.yaml) | `disqualified_non_strategy` | `N/A` | `prediction_market_amm_protocol` | 属于链上预测市场 AMM 流动池与 Pari-mutuel 结算机制设计协议 (明确列入非策略排除清单), 正文不包含任何预测市场方向或资产交易 Alpha 策略; 且依赖链上预测市场专有状态并仅有教学算例 (无历史实盘回测). |
| 21 | [`ssrn/7055018.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7055018.yaml) | `disqualified_non_ohlcv` | `N/A` | `cross_market_tradfi` | 强制依赖 TradFi 美股 ETF (QQQ) 价格触发与切换持仓, 不符合纯加密永续 OHLCV 运行要求; 且未明确信号滞后与成交时点 (存在同日收盘前视偏差风险), 未扣除任何佣金/价差/滑点或报告换手率, 7 年 16 组配置亦无样本外检验. |
| 22 | [`ssrn/7184639.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7184639.yaml) | `disqualified_missing_formula` | `N/A` | `undisclosed_factors_llm` | 四个核心成分因子完全未披露公式与 AST 定义 (仅列因子名称), 且同时缺失异常值截断阈值, 组内资金权重, 8 资产分位取整规则, 成本费率与 Fitness 计算公式, 无法离线复现. |
| 23 | [`ssrn/7226305.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7226305.yaml) | `disqualified_missing_formula` | `N/A` | `volatility_timing_incomplete` | 核心复现公式参数缺失且跨币样本外失败: (1) 决定实际仓位与 200% 杠杆饱和频率的比例缩放常数 c, UV/DV 完整估计式以及样本起止日期均未披露, 原文明确无法仅凭本文精确复现; (2) 在 87 币后半样本外比较中, 主策略在全部 4/4 分组的平均 Sharp... |
| 24 | [`ssrn/7315398.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7315398.yaml) | `disqualified_non_ohlcv` | `N/A` | `cross_exchange_stablecoin_arb` | 强制依赖跨交易所 L1 盘口 bid/ask 报价, 逐笔签名流与链上现货充提转账 (非 OHLCV 且跨所套利不在支持范围内); 且全文仅为 2023-03 21 天单一脱锚事件的机会检测统计, 缺少真实资金净值/Sharpe 回测, 仓位规模/止损规则及 10-60 分... |
| 25 | [`ssrn/7338218.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7338218.yaml) | `disqualified_non_ohlcv` | `N/A` | `cross_market_tradfi` | 强制依赖全球股票 ETF (EUNL.DE) 与欧元 FX 数据作为配置底仓, 属于 TradFi 跨市场静态配置研究; 且不含任何收益预测或择时信号, 61 个高度重叠 5 年窗口全部为样本内事后优化, 零样本外检验, 零调仓规则与零交易成本模型. |
| 26 | [`ssrn/7442857.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7442857.yaml) | `disqualified_missing_formula` | `N/A` | `ml_confluence_missing_specs` | 核心模型与基础交易闭环规则严重缺失: (1) 主方案 AI-Confluence (Sharpe 1.81) 完全未披露 XGBoost 预测目标, 预测期限, 最终超参数, 如何修正买卖信号以及 PCA/聚类拟合范围, 无法确定性编码复现; (2) 即便只看普通三指标共振... |
| 27 | [`ssrn/7483059.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7483059.yaml) | `disqualified_non_ohlcv` | `N/A` | `cross_market_tradfi` | 强制依赖 TradFi 黄金 (占组合 80% 权重) 与 S&P 500 数据, 不符合纯加密永续 OHLCV 条件; 且该组合仅作为 Sortino 统计推断教学案例, 无任何交易预测或择时信号, 相对 SP500-TR 的 Sortino 差异在 5% 水平亦不显著... |
| 28 | [`ssrn/7587478.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7587478.yaml) | `disqualified_non_strategy` | `N/A` | `market_making_latency` | Auto-disqualified as non-strategy (Avellaneda-Stoikov LOB market making explicitly excluded by Phase A rules). Additionally requires tick... |
| 29 | [`ssrn/7593298.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7593298.yaml) | `disqualified_non_ohlcv` | `N/A` | `trend_meta_labeling_rf` | Auto-disqualified as non-OHLCV: Table 6's 20-feature runtime model requires TradFi feeds (S&P 500, FRED EFFR) and sentiment data (Crypto... |
| 30 | [`ssrn/7612478.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7612478.yaml) | `disqualified_non_strategy` | `N/A` | `market_making_quote_defense` | Auto-disqualified as non-strategy (Avellaneda-Stoikov LOB market making quote defense). Also requires L2/L3 LOB order attribution unavail... |
| 31 | [`ssrn/7686771.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7686771.yaml) | `disqualified_non_ohlcv` | `N/A` | `esg_carbon_portfolio` | Auto-disqualified as non-OHLCV: requires TradFi cross-market assets (Gold, SPX, US Sector ETFs, TB3MS) and static ESG carbon emission foo... |
| 32 | [`arxiv/2406.12417.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2406.12417.yaml) | `disqualified_non_ohlcv` | `N/A` | `amm_dex_cex_arbitrage` | Auto-disqualified as non-OHLCV: requires on-chain constant-product AMM pool reserves (xA, xB) and DEX-CEX cross-venue arbitrage feeds exp... |
| 33 | [`arxiv/2408.11739.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2408.11739.yaml) | `executable_fq_crypto` | `P3_low` | `network_community_centrality_port...` | Test in fq_crypto (100-perp daily panel) either (1) as a community-quota diversification filter/cap (Louvain on D^C MST) restricting sect... |
| 34 | [`arxiv/2502.06028.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2502.06028.yaml) | `disqualified_non_ohlcv` | `N/A` | `defi_lp_hedging_arbitrage` | Auto-disqualified as non-OHLCV: requires on-chain Perpetual Demand Lending Pool (GLP/JLP) reserves, LP fee curves, share market prices, a... |
| 35 | [`arxiv/2503.01148.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2503.01148.yaml) | `disqualified_non_ohlcv` | `N/A` | `cross_market_mcp_spillover` | Auto-disqualified as non-OHLCV: requires runtime TradFi ETFs (IRBO, ROBT) and S&P bond/clean-energy indices (SPGB, SPGTCED) unavailable i... |
| 36 | [`arxiv/2503.08693.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2503.08693.yaml) | `disqualified_non_ohlcv` | `N/A` | `liquidity_adjusted_arma_garch` | Auto-disqualified as non-OHLCV: intraday liquidity adjustment explicitly requires 1-minute price and dollar-volume bars (T=1440/day for c... |
| 37 | [`arxiv/2505.24250.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2505.24250.yaml) | `disqualified_missing_formula` | `N/A` | `tail_ratio_momentum_bellman` | Disqualified for missing/contradictory specifications and negative/overfit empirical performance: YAML omits Winners/Losers quantile cuto... |
| 38 | [`arxiv/2507.20468.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2507.20468.yaml) | `disqualified_missing_formula` | `N/A` | `agentic_ai_rolling_mpt` | Disqualified for missing implementation specifications and broken empirical integrity: YAML omits risk-free rate R_f, internal rolling_po... |
| 39 | [`arxiv/2509.25211.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2509.25211.yaml) | `disqualified_missing_formula` | `N/A` | `deep_neural_optimal_execution` | Disqualified as opaque deep-learning architecture missing essential specs (VSN/TKAN/attention/FusedMLP layer widths, B-spline grid hyperp... |
| 40 | [`ssrn/7055779.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7055779.yaml) | `disqualified_non_ohlcv` | `N/A` | `signed_order_flow_ml_long_short` | Auto-disqualified as non-OHLCV: Binance UM OHLCV lacks aggressor buyer/seller-initiated trade splits across 11 fiat currencies (CryptoCom... |
| 41 | [`ssrn/7602106.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7602106.yaml) | `disqualified_non_ohlcv` | `N/A` | `dcc_garch_cross_asset_hedging` | Auto-disqualified as non-OHLCV: requires TradFi equity (USSP), Gold, and crude oil (WTI/Brent) feeds at runtime unavailable in nofx crypt... |
| 42 | [`arxiv/2410.23297.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2410.23297.yaml) | `disqualified_missing_formula` | `N/A` | `path_signature_clustering` | Disqualified for missing essential algorithmic specifications needed for deterministic coding: YAML omits signature truncation depth k, e... |
| 43 | [`arxiv/2412.09880.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2412.09880.yaml) | `disqualified_missing_formula` | `N/A` | `foundation_time_series_llm` | Disqualified as opaque 200M-parameter neural foundation-model pipeline (TimesFM fine-tuned external weights) lacking an explicit closed-f... |
| 44 | [`arxiv/2204.02757.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2204.02757.yaml) | `disqualified_duplicate_or_author_negative` | `N/A` | `convex_nmf_risk_budget_vol_target` | Disqualified by authors' own negative/insignificant empirical results on the crypto-containing dataset and multi-asset TradFi dependencie... |
| 45 | [`arxiv/2208.09968.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2208.09968.yaml) | `disqualified_missing_formula` | `N/A` | `transfer_ranking_neural_csm` | Disqualified as deep neural transfer-ranking model (Fused Encoder Networks) with opaque learned signals, missing encoder architecture/lay... |
| 46 | [`arxiv/2308.00013.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2308.00013.yaml) | `disqualified_non_ohlcv` | `N/A` | `onchain_utxo_pu_valuation` | Auto-disqualified as non-OHLCV: on-chain UTXO/STXO lifespan and Price-to-Utility (PU) ratio are explicitly excluded from nofx Binance UM... |
| 47 | [`ssrn/4601972.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/4601972.yaml) | `disqualified_missing_formula` | `N/A` | `enet_technical_trend_cs` | Disqualified for missing critical formulas/implementation specs and non-OHLCV market-cap dependency: Appendix A is absent from provided t... |
| 48 | [`arxiv/2206.14932.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2206.14932.yaml) | `disqualified_duplicate_or_author_negative` | `N/A` | `sma_crossover_5m_vwap_demo` | Disqualified by negative/underperforming results and unavailable 5m data: 5m VWAP requires unavailable 5m bars and records negative perfo... |
| 49 | [`arxiv/2109.10662.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2109.10662.yaml) | `disqualified_non_ohlcv` | `N/A` | `cointegration_pairs_maker_rebate` | Auto-disqualified as non-OHLCV: execution and profitability depend heavily on 1-minute bars, BBO quoted depth, tick market trades, and Bi... |
| 50 | [`arxiv/2505.24831.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2505.24831.yaml) | `disqualified_missing_formula` | `N/A` | `consensus_clustering_arima_mpt` | Disqualified for missing essential implementation definitions and non-deterministic selection: YAML explicitly flags that expected return... |
| 51 | [`arxiv/2602.14860.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2602.14860.yaml) | `disqualified_non_ohlcv` | `N/A` | `onchain_pumpfun_bonding_curve` | Auto-disqualified as non-OHLCV: requires Solana Pump.fun on-chain bonding-curve swap events, wallet/creator history, and contract-call bo... |
| 52 | [`arxiv/2609.22612.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2609.22612.yaml) | `disqualified_missing_formula` | `N/A` | `power_law_age_kelly_btc` | Disqualified for missing causal calibration and operational execution rules: parameters (alpha=5.185, gamma_4=0.5240, ln sigma_0^2=1.9414... |
| 53 | [`arxiv/2610.24439.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2610.24439.yaml) | `disqualified_missing_formula` | `N/A` | `var_mdp_optimal_liquidation` | Disqualified for missing real-market calibration rules and non-OHLCV impact parameters: YAML uses literature constants for volatility and... |
| 54 | [`ssrn/7148240.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7148240.yaml) | `disqualified_non_ohlcv` | `N/A` | `cross_market_btc_eth_mvo_cvar` | Auto-disqualified as non-OHLCV: requires TradFi equity, sovereign bond, REIT, and gold futures feeds unavailable in Binance UM OHLCV. Als... |
| 55 | [`ssrn/7170625.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7170625.yaml) | `disqualified_non_ohlcv` | `N/A` | `cross_sectional_ml_quintile` | Requires external hourly US/UK electricity price feeds and market size unavailable in nofx Binance UM OHLCV + funding; also missing elect... |
| 56 | [`ssrn/7216080.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7216080.yaml) | `disqualified_non_strategy` | `N/A` | `debt_settlement_deleveraging_prot...` | Non-strategy DeFi/prediction-market debt settlement and deleveraging finality protocol with no directional alpha or trade entry signal; a... |
| 57 | [`ssrn/7270348.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7270348.yaml) | `already_tested_round1` | `N/A` | `rl_trust_manipulation_gate` | Already tested in Round 1 (crypto_llm H3 manipulation credibility P20 gate) and failed; additionally relies on opaque RL agents and undis... |
| 58 | [`ssrn/7282663.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7282663.yaml) | `disqualified_non_strategy` | `N/A` | `stablecoin_reserve_liquidity_control` | Non-strategy stablecoin issuer reserve and redemption-queue control architecture with no secondary-market trading signal; also requires o... |
| 59 | [`ssrn/7353078.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7353078.yaml) | `disqualified_missing_formula` | `N/A` | `drawdown_constrained_vol_cap` | Missing self-contained formula: Eq.(23) quantile function G_alpha relies on inverting Eq.(13) via Appendix B Eq.(26)-(27) spectral coeffi... |
| 60 | [`ssrn/7378278.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7378278.yaml) | `disqualified_missing_formula` | `N/A` | `retail_wealth_allocation_dca` | Missing quantitative trading rules and backtest: DCA frequency, tranche amounts, preset adjustment dates, and 'strong rally' trim thresho... |
| 61 | [`ssrn/7412002.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7412002.yaml) | `disqualified_non_ohlcv` | `N/A` | `macro_fx_vol_timing` | Requires TradFi developed-market spot FX feeds (10 currency pairs) and US Treasury bill yields at runtime, which are unavailable in nofx... |
| 62 | [`ssrn/7422544.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7422544.yaml) | `disqualified_duplicate_or_author_negative` | `N/A` | `loss_gain_episode_reversal_sort` | Author's own controlled regressions demonstrate null predictive power: once standard momentum, volatility, volume, and market-cap control... |
| 63 | [`ssrn/7424938.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7424938.yaml) | `disqualified_non_ohlcv` | `N/A` | `fuzzy_expert_portfolio_optimization` | Requires subjective human expert trapezoidal fuzzy return forecasts A_i and reliability scores B_i unavailable in nofx OHLCV data; additi... |
| 64 | [`ssrn/7495740.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7495740.yaml) | `disqualified_non_ohlcv` | `N/A` | `due_diligence_hrp_rebalance` | Requires off-chain legal, financial, counterparty solvency, RWA valuation, and personal investor eligibility feeds unavailable in nofx Bi... |
| 65 | [`ssrn/7514638.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7514638.yaml) | `disqualified_missing_formula` | `N/A` | `synthetic_augmented_min_var` | Missing executable tradable mapping and model specifications: recursive weights w* sit over non-tradable simulated synthetic return paths... |
| 66 | [`ssrn/7690438.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7690438.yaml) | `disqualified_non_ohlcv` | `N/A` | `alpha_token_ma_ema_lightgbm_council` | Relies heavily on non-OHLCV Binance Alpha and on-chain/sentiment feeds (MC, FDV/MC, GoPlus security, pool liquidity, Ankr holder growth,... |
| 67 | [`ssrn/7691863.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7691863.yaml) | `disqualified_non_ohlcv` | `N/A` | `nonprofit_donation_liquidation_tr...` | Requires donation-wallet arrival streams and nonprofit platform/donor governance inputs unavailable in Binance UM OHLCV (and addresses tr... |
| 68 | [`arxiv/2309.00632.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2309.00632.yaml) | `disqualified_non_ohlcv` | `N/A` | `amm_multi_token_market_making` | Requires DEX/AMM pool reserves, LP deposit balances, and swap order flow unavailable in nofx Binance UM OHLCV; also a passive AMM quoting... |
| 69 | [`arxiv/2504.00846.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2504.00846.yaml) | `disqualified_non_ohlcv` | `N/A` | `hft_latency_mdp_limit_repricing` | Requires L1 top-of-book tick quotes, bid-ask spread ticks, sub-second execution intervals, and gateway latency telemetry unavailable in n... |
| 70 | [`arxiv/2506.03287.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2506.03287.yaml) | `disqualified_non_ohlcv` | `N/A` | `onchain_tvl_cross_sectional_sort` | Requires on-chain TVL (auto-disqualified non-OHLCV data) and historical Market Cap; additionally the author's own empirical results prove... |
| 71 | [`arxiv/2306.15807.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2306.15807.yaml) | `disqualified_non_ohlcv` | `N/A` | `intraday_illiquidity_adjusted_mv` | Requires tick trade data / 1-minute bars (1,440/day) unavailable in nofx 1h/4h/1d OHLCV; additionally, under wash-trade volume treatment... |
| 72 | [`arxiv/2401.00507.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2401.00507.yaml) | `disqualified_non_ohlcv` | `N/A` | `tradfi_crypto_garch_copula_mv` | Requires TradFi cross-market equity, Treasury ETF, and commodity feeds unavailable in nofx Binance UM OHLCV; also suffers from severe in-... |
| 73 | [`arxiv/2207.12581.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2207.12581.yaml) | `disqualified_non_strategy` | `N/A` | `pos_staking_continuous_control` | Non-strategy PoS staking protocol theoretical control paper requiring on-chain staking supply N(t), issuance N'(t), participant count K,... |
| 74 | [`arxiv/2303.02613.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2303.02613.yaml) | `executable_fq_crypto` | `P2_medium` | `drawdown_modulation_restart_overlay` | fq_crypto S1 portfolio-level causal gross-exposure overlay on ls_invvol_protected_v1 h=3 daily equity curve V(k): calibrate [X_min, X_max... |
| 75 | [`arxiv/2305.06961.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2305.06961.yaml) | `executable_fq_crypto` | `P1_high` | `cointegrated_copula_pairs_stat_arb` | fq_crypto orthogonal 1h Binance UM statistical-arbitrage / market-neutral pairs sleeve via nas_klines.py (non-overlapping alpha source un... |
| 76 | [`arxiv/2311.09148.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2311.09148.yaml) | `disqualified_missing_formula` | `N/A` | `ml_direction_magnitude_kelly` | Missing critical formulas and contains a mathematical error in its core sizing equation: the paper writes f* = p/a - q/b instead of p/b -... |
| 77 | [`arxiv/2209.05360.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2209.05360.yaml) | `disqualified_non_ohlcv` | `N/A` | `collateral_loop_price_impact_mani...` | Requires DeFi collateralized lending pool mechanics (alpha = 1-haircut) and uncalibrated permanent price-impact manipulation regimes (f(A... |
| 78 | [`arxiv/2010.08900.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2010.08900.yaml) | `disqualified_missing_formula` | `N/A` | `mnts_foster_hart_portfolio` | Mathematically underspecified for deterministic implementation: Eq.(3) ratio rho(w)/(w^T mu) is degree-0 homogeneous (scale-invariant) wi... |
| 79 | [`arxiv/2108.09763.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2108.09763.yaml) | `disqualified_missing_formula` | `N/A` | `mst_louvain_pca_coin_selection` | Incomplete trading specification with zero backtest: omits portfolio weights/position sizing, holding horizon, rebalance schedule, exit r... |
| 80 | [`arxiv/2009.12155.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2009.12155.yaml) | `disqualified_duplicate_or_author_negative` | `N/A` | `single_asset_ma_crossover` | Author negative walk-forward result plus hindsight overfitting and missing execution rules: in the primary annual walk-forward test on re... |
| 81 | [`arxiv/1811.10109.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/1811.10109.yaml) | `disqualified_non_ohlcv` | `N/A` | `telegram_pump_dump_rf_frontrun` | Requires Telegram pump-and-dump channel pre-announcements, static CoinMarketCap market caps, and exchange withdrawal metadata on liquidat... |
| 82 | [`arxiv/1903.06033.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/1903.06033.yaml) | `disqualified_duplicate_or_author_negative` | `N/A` | `cross_sectional_reversal_btc_hedge` | Author Table 2 reports strongly negative unadjusted returns and Sharpe across all liquid top-100 market-cap tiers matching Binance UM per... |
| 83 | [`arxiv/1904.00890.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/1904.00890.yaml) | `executable_fq_crypto` | `P2_medium` | `cross_sectional_double_sort_liqui...` | fq_crypto candidate factor / interaction test on Binance UM 100-perp panel (train 2022-05-31 ~ 2025-05-24): test causal Amihud illiquidit... |
| 84 | [`arxiv/1804.01764.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/1804.01764.yaml) | `disqualified_duplicate_or_author_negative` | `N/A` | `ml_mean_variance_regression` | Author's own Table 4 crypto out-of-sample evaluation (C-200) reports that all four ML estimators (Ridge SR 0.31, Lasso SR 0.32, PCR SR 0.... |
| 85 | [`arxiv/1804.06711.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/1804.06711.yaml) | `disqualified_non_strategy` | `N/A` | `passive_index_construction` | Explicitly auto-disqualified passive index benchmark (CCI30): passive sqrt-market-cap-weighted long-only 30-coin index rather than an act... |
| 86 | [`arxiv/1808.03482.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/1808.03482.yaml) | `disqualified_non_ohlcv` | `N/A` | `cross_exchange_arbitrage_protocol` | Requires unavailable non-OHLCV feeds: bilateral L2 orderbook ticks, Exeum DApp virtual market quotes (EXM), on-chain swap rates, and cros... |
| 87 | [`arxiv/2309.05512.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2309.05512.yaml) | `disqualified_missing_formula` | `N/A` | `levy_mean_reversion_pairs_mc` | Pure synthetic Monte Carlo simulation paper using assumed fixed parameters with zero empirical validation on real prices; lacks self-cont... |
| 88 | [`arxiv/2407.19932.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2407.19932.yaml) | `disqualified_non_ohlcv` | `N/A` | `spot_futures_asymmetric_hedging` | Requires simultaneous spot BTC (S_t) and dated futures (F_t) feeds unavailable in Binance UM perpetual-only OHLCV, and models inventory s... |
| 89 | [`arxiv/2409.03762.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2409.03762.yaml) | `disqualified_non_ohlcv` | `N/A` | `intraday_1m_gmm_ml_classifier` | Auto-disqualified: depends on 1-minute (1m) OHLC bars unavailable in Binance UM 1h/4h/1d database (and cross-market Nasdaq data); additio... |
| 90 | [`curated/FinAgent-2024-arXiv-2402.18485.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/curated/FinAgent-2024-arXiv-2402.18485.yaml) | `disqualified_non_ohlcv` | `N/A` | `multimodal_llm_news_agent` | Requires unavailable external text/news feeds (FMP daily news, Seeking Alpha analyst guidance) and chart-vision multimodal inference (GPT... |
| 91 | [`arxiv/2301.01836.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2301.01836.yaml) | `disqualified_non_strategy` | `N/A` | `quantum_qubo_index_subset_selection` | Passive index-tracking representative-subset QUBO optimization and quantum-annealing solver benchmark rather than an active trading or ri... |
| 92 | [`arxiv/2304.02362.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2304.02362.yaml) | `disqualified_missing_formula` | `N/A` | `correlation_mst_markowitz_portfolio` | Cannot be deterministically coded from the paper: omits target return mu0, expected return estimator m, short-selling/weight bounds, and... |
| 93 | [`arxiv/2304.08902.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2304.08902.yaml) | `disqualified_non_strategy` | `N/A` | `descriptive_correlation_diversifi...` | Descriptive random-sampling correlation-eigenvalue study rather than an executable trading or risk strategy: specifies uniform random sub... |
| 94 | [`arxiv/2308.05200.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2308.05200.yaml) | `disqualified_non_strategy` | `N/A` | `cash_injection_dca_accumulation` | Passive single-asset external-cash-injection Dollar-Cost Averaging (DCA) accumulation schedule rather than a fixed-capital perpetual trad... |
| 95 | [`arxiv/2312.02081.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2312.02081.yaml) | `disqualified_missing_formula` | `N/A` | `copula_cointegration_pairs_framework` | Methodological proposal only with zero empirical backtests (results_reported is empty) and missing essential executable rules: omits devi... |
| 96 | [`arxiv/2105.06827.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2105.06827.yaml) | `disqualified_missing_formula` | `N/A` | `intraday_4h_ml_direction_long_only` | All reported performance tables correspond to the 19-field enhanced feature set whose 14 technical indicator definitions, formulas, and p... |
| 97 | [`arxiv/2105.12336.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2105.12336.yaml) | `disqualified_missing_formula` | `N/A` | `dtw_rbf_core_satellite_segmentation` | Market-segmentation study rather than an executable strategy: omits portfolio weights, core-vs-satellite split, tracking-error formula/ca... |
| 98 | [`arxiv/2111.08115.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2111.08115.yaml) | `disqualified_non_strategy` | `N/A` | `amm_bonding_curve_mechanism` | Automated Market Maker (AMM) swap/LP bonding-curve mechanism design rather than an alpha, timing, or risk trading strategy; operates on D... |
| 99 | [`arxiv/2111.11022.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2111.11022.yaml) | `disqualified_non_ohlcv` | `N/A` | `multi_asset_tradfi_crypto_allocation` | Requires 6 non-crypto TradFi equity, commodity, energy, and REIT feeds at runtime unavailable in Binance UM perpetual OHLCV; additionally... |
| 100 | [`arxiv/2112.15321.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2112.15321.yaml) | `disqualified_missing_formula` | `N/A` | `sector_rotation_return_variance_r...` | Primary backtest (Algorithm 1-2, Table 2) suffers a fatal look-ahead accounting error — ranking on window [t-S, t] and summing the identi... |
| 101 | [`arxiv/2202.08966.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2202.08966.yaml) | `disqualified_non_ohlcv` | `N/A` | `nft_hedonic_pricing_arbitrage` | Auto-disqualified: operates exclusively on Ethereum NFTs, trait rarity metadata, and OpenSea listings/sales (unavailable non-OHLCV domain... |
| 102 | [`arxiv/2205.00335.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2205.00335.yaml) | `disqualified_non_ohlcv` | `N/A` | `multi_asset_tradfi_cvar_allocation` | Requires 6 MSCI international equity indices, US 1-month T-bills, and US CPI at runtime (unavailable non-OHLCV TradFi feeds); also omits... |
| 103 | [`arxiv/2211.08919.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2211.08919.yaml) | `disqualified_non_ohlcv` | `N/A` | `multi_asset_crypto_gold_vix_portf...` | Requires TradFi Gold and VIX INDEX feeds at runtime (auto-disqualified non-OHLCV), and treats the non-tradable spot VIX index as a direct... |
| 104 | [`arxiv/2108.11921.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2108.11921.yaml) | `disqualified_missing_formula` | `N/A` | `dynamic_network_community_momentum` | Missing seven critical hyperparameters and supplementary appendix definitions needed for deterministic reproduction: adaptive Lasso penal... |
| 105 | [`arxiv/1911.01272.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/1911.01272.yaml) | `disqualified_non_ohlcv` | `N/A` | `fx_target_zone_carry_trade` | Requires unavailable TradFi FX target-zone exchange-rate bands and sovereign cash-bond interest rates (crypto Libra application is purely... |
| 106 | [`arxiv/2009.03362.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2009.03362.yaml) | `disqualified_missing_formula` | `N/A` | `tda_persistence_landscape_rfm` | Missing essential hyperparameters and contains contradictory/unnormalized formulas: omits time-delay embedding dimension d, RFM lookback... |
| 107 | [`arxiv/2009.04461.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2009.04461.yaml) | `disqualified_non_ohlcv` | `N/A` | `multi_asset_tradfi_crypto_libro` | Requires 16 TradFi cross-market feeds (equities, Gold, commodities, REITs, FX, 10Y sovereign bonds) unavailable in Binance UM OHLCV with... |
| 108 | [`arxiv/1406.6496.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/1406.6496.yaml) | `disqualified_duplicate_or_author_negative` | `N/A` | `abm_artificial_market_chartist_sim` | Authors explicitly conclude in §V.C that Chartist trend traders do not outperform Random Traders (total wealth ratio fluctuates around in... |
