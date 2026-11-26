# YAML 全库 S0 盘点、系统对照与加密双线选题报告（2026-11-26）

- **生成时间（UTC）**：`2026-11-26T15:05:39.355696+00:00`
- **扫描脚本**：[`scripts/papers_pipeline/triage_yamls.py`](file:///Users/zhangyun/workspace/nofx/scripts/papers_pipeline/triage_yamls.py)
- **机器汇总 JSON（NAS）**：[`triage_summary.json`](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/triage_summary.json)
- **合规声明**：本阶段严格遵守 `AGENTS.md` 与 `docs/architecture/INCREMENTAL_EVAL_DESIGN_2026-11-03.md`，**零收益计算、零 IC 预览、零 K 值消耗、零实盘配置改动**；所有工作均在预注册提交之前完成。

---

## 1. 四类信息严格边界（按 `AGENTS.md` 外部量化资料研究规范）

1. **作者主张**：论文正文与 YAML `results_reported` 中宣称的策略机制、Sharpe、年化收益、Alpha 或消融结论（均受限原论文数据池、费率假设或截面缺失，不得直接外推为 `nofx` 有效证据）。
2. **已有证据**：本系统 `data/evolution/ledger.jsonl`（截至本轮前共 `49` 行：`fq_crypto` 累计 `K=16`、`fq_us` `K=15`、`crypto_llm` `K=11`、`us_llm` `K=2`、`crypto_carry` `K=1`）、[`researchLog.ts`](file:///Users/zhangyun/workspace/nofx/web/src/constants/researchLog.ts) 与无收益元数据覆盖率核查（`data/factor_mining/crypto` 100 币日线+8h 资金费率至 `2026-11-24`、`data.db` 规范 7 组 `crypto_llm` 交易员至 `2026-11-18T23:00Z` 共 `666` 笔平仓及 NAS `crypto_klines` `1h` `173/173` 全覆盖）。
3. **本系统推断**：根据数据源一致性、可执行频率（日频/1h/3日）、是否与已否决方向（如纯负资金费率排除、10日冷却、`1/σ²` 权重、ML Ridge/RFF、size-tier 分组）冲突，对候选机制可迁移性所作的工程筛选判断。
4. **待验证假设**：最终选定的 ≤3 个候选题（**H1 `K=17`、`H2 K=18`、`H3 K=12`**），必须待冻结预注册 `git commit` 之后，方可通过 `scripts/backtest/nt_engine.py` 与 `scripts/backtest/incremental_filter.py` 检验。

---

## 2. 全库 4,214 份 YAML 盘点与 S0 筛选漏斗

| 维度 | 类别 | 数量 | 说明 |
|---|---|---:|---|
| 总 YAML 数 | `arxiv` / `ssrn` / `curated` | **4214** | `arxiv=3395`, `ssrn=804`, `curated=15` |
| 含显式可执行规则 | `has_explicit_rules=true` | **4214** | 来自全库正文核验 |
| 加密洁净池 | `clean_crypto_ohlcv_funding` | **122** | 涉 `crypto`、非黑盒 DL/RL、无 L2/L3/1m/DeFi/链上/期权/新闻舆情硬阻断 |
| 加密去重后新颖池 | `novel_clean_crypto` | **108** | 排除已知 LTW/Ridge/Alpha101/Spot-Perp Carry/纯文献综述后 |
| 美股洁净备用池（本轮冻结推迟） | `clean_equity_ohlcv_novel` | **1388** | 因 `fq_us` 当前存在 2026-12-01 启动的冻结 S2 配对且 `us_llm` 仅 ~6 笔样本，本轮不触碰 |

### 2.1 分市场与分 Domain 分布

- **市场标签分布（单篇可多标签）**：`us_equity`=1610, `equity_general`=1487, `crypto`=465, `options`=419, `other`=413, `multi_asset`=387, `rate`=320, `futures`=288, `commodities`=265, `fx`=217
- **Domain 分布**：`portfolio`=1562, `timing`=528, `execution`=505, `factor`=462, `risk`=350, `crypto`=250, `microstructure`=231, `llm_trading`=183, `system`=77, `other`=66
- **硬数据/模型阻断命中统计（含交叉计数）**：`blackbox_dl_rl`=1053, `options_or_prediction_mkt`=630, `orderbook_hft_tick`=424, `text_news_social_fundamental`=417, `defi_onchain_amm`=292
- **既有 `nofx` 研究重叠/否定标签命中**：`dup_spot_perp_carry_or_cross_venue`=13, `dup_alpha101_technical`=12, `dup_ltw_size_mom`=3, `dup_neg_literature_postmortem`=3, `dup_ridge_ml`=2, `dup_funding_only_negative_filter`=2

### 2.2 `nofx` 账本基线状态（截至 2026-11-26 S0 前）

- 账本总事件数：`49`；
- `crypto_carry`：已用 S1 `K=1`（下一规划 `K=2`），事件数 `1`，裁决分布 `{'weak': 1}`
- `crypto_llm`：已用 S1 `K=11`（下一规划 `K=12`），事件数 `13`，裁决分布 `{'fewer_trades': 6, 'fail': 4, 'ended_early': 1, 'strong': 1, 'running': 1}`
- `fq_crypto`：已用 S1 `K=16`（下一规划 `K=17`），事件数 `16`，裁决分布 `{'fail': 16}`
- `fq_us`：已用 S1 `K=15`（下一规划 `K=16`），事件数 `17`，裁决分布 `{'fail': 13, 'screen_pass': 2, 'running': 2}`
- `us_llm`：已用 S1 `K=2`（下一规划 `K=3`），事件数 `2`，裁决分布 `{'fail': 2}`

---

## 3. 加密洁净池 Top 25 候选清单与人工深读复核

> 说明：自动化分词筛出洁净池后，仍须人工深读 YAML 的 `data_required`、`signals`、`caveats` 剔除“摘要隐含微秒/订单簿/跨所现货或仅有概念无精确公式”的伪候选，以及已在 `nofx` 验证失败的方向。

| # | YAML | 年份 | Domain | 市场 | S0 评分 | 重叠标记 | 策略名称 |
|---:|---|---:|---|---|---:|---|---|
| 1 | `arxiv/2608.04305.yaml` | 2026 | `crypto` | crypto | 12 | 无 | 自适应有限预算 CVaR 风险感知 Q-learning 策略 (Adaptive CVaR RaQL) ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2608.04305.yaml)) |
| 2 | `ssrn/7115459.yaml` | 2026 | `crypto` | crypto | 12 | 无 | 30日多头/现金时间序列动量与市场回撤减仓 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7115459.yaml)) |
| 3 | `ssrn/7157403.yaml` | 2026 | `crypto` | crypto | 12 | 无 | 加密货币动态资产池的 HRP 变体、CRISP 与嵌套风险配置比较 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7157403.yaml)) |
| 4 | `ssrn/7262479.yaml` | 2026 | `crypto` | crypto | 12 | 无 | CMVEa：Top-20加密货币多头均值方差选币与RBP市场择时 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7262479.yaml)) |
| 5 | `ssrn/7350238.yaml` | 2026 | `factor` | crypto | 12 | 无 | 加密永续合约六因子等权分位数组合及嵌套滚动参数选择 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7350238.yaml)) |
| 6 | `ssrn/7421259.yaml` | 2026 | `portfolio` | multi_asset,crypto,us_equity,equity_general,commodities,rate,fx | 12 | 无 | CESP 集体熵与同步相位驱动的连续防御配置 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7421259.yaml)) |
| 7 | `ssrn/7573918.yaml` | 2026 | `system` | multi_asset,crypto | 12 | 无 | Turtle S2 稳健变体 I：仅做多、MA200 过滤、入场波动缩放、保本止损与部分止盈 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7573918.yaml)) |
| 8 | `ssrn/7655578.yaml` | 2026 | `crypto` | crypto | 12 | 无 | WFCI ZLEMA 与价格趋势过滤的比特币多头/现金轮动 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7655578.yaml)) |
| 9 | `arxiv/2508.09429.yaml` | 2026 | `crypto` | crypto,rate | 11 | 无 | 基于 Hawkes 过程预测与随机 MPC 的稳定币储备资产软阈值动态再平衡策略 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2508.09429.yaml)) |
| 10 | `arxiv/2509.05080.yaml` | 2026 | `system` | equity_general,us_equity,futures,crypto,multi_asset | 11 | 无 | MM-ARC 多模态自适应资金路由与稳健性审计策略池 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2509.05080.yaml)) |
| 11 | `arxiv/2602.10785.yaml` | 2026 | `crypto` | crypto | 11 | 无 | 双层样本外 Walk-Forward 窗口优化 EMA 交叉策略（Double-OOS WF-EMA） ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2602.10785.yaml)) |
| 12 | `arxiv/2602.18481.yaml` | 2026 | `llm_trading` | crypto,us_equity | 11 | 无 | AlphaForgeBench 单资产策略代码生成基准；代表性规则为 RSI 超卖与 EMA 趋势过滤 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2602.18481.yaml)) |
| 13 | `arxiv/2604.00415.yaml` | 2026 | `portfolio` | crypto,us_equity | 11 | 无 | DLP-SMPC (基于随机模型预测控制的双线性策略动态权重优化) ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2604.00415.yaml)) |
| 14 | `arxiv/2604.19956.yaml` | 2026 | `execution` | crypto | 11 | 无 | 按可延迟性与 gas 强度分类的 Ethereum 链上交易错峰执行 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2604.19956.yaml)) |
| 15 | `arxiv/2605.11263.yaml` | 2026 | `crypto` | crypto | 11 | 无 | Ethena 质押-永续基差套利最优随机控制策略 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2605.11263.yaml)) |
| 16 | `arxiv/2608.00631.yaml` | 2026 | `execution` | crypto | 11 | 无 | Axient：基于稳健结算收入下界的最小卖出偿债与现货转换 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2608.00631.yaml)) |
| 17 | `arxiv/2610.36491.yaml` | 2026 | `portfolio` | multi_asset,us_equity,commodities,crypto | 11 | 无 | Simple Risk-Based & Momentum-Markowitz US ETF Portfolios ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2610.36491.yaml)) |
| 18 | `arxiv/2610.39205.yaml` | 2026 | `portfolio` | crypto,us_equity | 11 | 无 | SAE重构收益排序的每日反转多空五分位组合 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2610.39205.yaml)) |
| 19 | `ssrn/6977940.yaml` | 2026 | `crypto` | crypto | 11 | 无 | 减半时钟持币／现金择时与因果幂律偏离多头策略 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/6977940.yaml)) |
| 20 | `ssrn/6978138.yaml` | 2026 | `crypto` | crypto | 11 | 无 | Onix Lazy Pool 自动流动性配置与低成交量分级撤资 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/6978138.yaml)) |
| 21 | `ssrn/7055018.yaml` | 2026 | `timing` | us_equity,crypto | 11 | 无 | QQQ与Bitcoin的Donchian突破优先级轮动 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7055018.yaml)) |
| 22 | `ssrn/7184639.yaml` | 2026 | `crypto` | crypto | 11 | 无 | NeuraQuant：冻结四因子等权合成的加密资产横截面多空组合 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7184639.yaml)) |
| 23 | `ssrn/7226305.yaml` | 2026 | `crypto` | crypto | 11 | 无 | Bitcoin 上行波动率与下行方差比率月度择时 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7226305.yaml)) |
| 24 | `ssrn/7315398.yaml` | 2026 | `crypto` | crypto | 11 | 无 | 稳定币脱锚的 detect–locate–execute 跨交易所负环套利 ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7315398.yaml)) |
| 25 | `ssrn/7338218.yaml` | 2026 | `portfolio` | crypto,equity_general | 11 | 无 | 全球股票组合配置有限 Bitcoin 仓位：参考权重8%，上限10% ([yaml](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7338218.yaml)) |

### 3.1 重点深读候选淘汰理由摘要（为什么未入选本轮 Top 3）

| YAML | 结论 | 具体淘汰/延后原因 |
|---|---|---|
| [`ssrn/7350238.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7350238.yaml) | 淘汰（归档借鉴） | 主旨为 DSR/PBO 过拟合审计；其 6 个常规单因子在严格协议下 `0/6` 通过 `DSR>=0.95`（作者结论），且其中动量/反转/波动/规模已在 `ltw_crypto_study.py` 与 `fq_crypto` 中检验过。 |
| [`ssrn/7184639.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7184639.yaml) | 淘汰（公式缺失） | 正文仅披露 4 个冻结因子的名字（如 `Recovery_Efficiency_Log_Ratio_Filtered`），未公开实际公式与 AST 表达式，无法复现。 |
| [`ssrn/7594361.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7594361.yaml) | 淘汰（阴性结论） | 18,630 变体技术规则扫描全部未通过 `DSR>=0.95`，与 `nofx` 既有关停的技术规则/Alpha101 研究结论一致。 |
| [`ssrn/7624971.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7624971.yaml) | 淘汰（已验证） | 本质为 LTW(2022) 清算复核，对应方向的 `ltw_crypto_study.py`（`K=15`）已完整在 NautilusTrader 上测毕并失败。 |
| [`ssrn/7514718.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7514718.yaml) / [`ssrn/7520320.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7520320.yaml) | 淘汰（覆盖不足） | 极端负资金费率事件仅覆盖少数头部币（BTC/ETH/SOL），且在 `crypto_llm` 173 币池上本地 funding 数据仅覆盖 `51.3%`（触发 `>5%` 缺失无效门槛），在 `fq_crypto` 已有 K=8 纯负资金费率剔除失败记录。 |
| [`ssrn/6701738.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/6701738.yaml) | 淘汰（作者阴性+VIX外部） | 原文结论已是 Cross-Sectional Alpha Screening 失败，且交互项依赖美股 VIX 跨市场输入。 |
| [`arxiv/2604.26747.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2604.26747.yaml) / [`ssrn/6715480.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/6715480.yaml) | 淘汰（高度重叠） | 核心依赖小市值做空（`Q4` 纯多为负，全部收益来自等权做空小币）+ 缺失 25 因子完整 DSL 表达式，与 `nofx` K=5/K=10–14 小币分层结论重叠。 |
| [`arxiv/2606.00060.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2606.00060.yaml) | 备选延后 | 27 折 Walk-Forward XGBoost + EGARCH 小时择时未能显著击败 BTC 买入持有（`p_Holm=0.89`），但 Eq.(5) 成本阈值滞回概念可作后续 `crypto_llm` 执行参考。 |

---

## 4. 本轮最终入选 Top 3 可检验假设（零重复制、100% 数据就绪）

### 优先级 #1 — **H1：`fq_crypto` 单资产自身历史排名替代静态截面标准分（`K=17`, Type `E`）**
- **资料出处**：[`ssrn/7301919.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7301919.yaml)（Dhanya MD 2026, *Every Asset Its Own Benchmark*, PDF p.8 §4.3 & p.10 Table 3，`s^TS_{i,t}`）。
- **机制（作者主张 → 本系统假设）**：当前 `fq_crypto` 使用 `ensemble_scores` 的当日横截面 z-score（本质仍隐含静态“低波动/低规模币长期占优”的截面偏置，且 `f_e09eaaab` / `f_0ce8b2ee` 均含波动与高/低价幅比较）。改为对每个已冻结因子 $k$ 先乘方向 $d_k$ 后，仅依据各币自身严格过去 $w=364$ 天（`min_history=182` 天，不含当日 $t$）的分位排名 $s^{\text{TS}}_{i,t} \in (-1,+1)$ 再等权合成，测度“资产相对自身常态的偏离”是否比全市场横向 Z 分更抗静态拥挤与小币集中度偏差。严格剥离原文依赖 5m/L2 订单流特征及已测过的 `funding penalty`。
- **数据验证（非收益）**：本地 100 币日线+8h 资金费率面板截至 `2026-11-24`，`val` 期满足 $\ge 182$d 历史合资格币中位数 `57/60`（最小 `49`）、`holdout` 期中位数 `60/60`（最小 `57`）。

### 优先级 #2 — **H2：`fq_crypto` 期限匹配 `h=3` 重叠分批调仓（Overlapping Tranches，`K=18`, Type `C`）**
- **资料出处**：[`ssrn/7115197.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7115197.yaml)（Kim & Lim 2026, PDF pp.11–13 §2.3，稳态 $h$ 个重叠批次每日滚动替换到期批次）结合 [`ssrn/7301919.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7301919.yaml) §4.6 换手平滑思想。
- **机制**：零自由参数改动。现行 `fq_crypto` 每 3 天一次性全量调仓（`dates[::3]`），受限于特定 3 天锚点日相位运气，且短反转噪声放大换手。改为每日按现行 `ls_invvol_protected_v1` 规则生成目标权重 $w^*(t)$，实际组合采用最近 3 日因果目标等权均值 $w^{\text{tranche}}(t)=\frac{1}{3}(w^*(t)+w^*(t-1)+w^*(t-2))$ 并在 `t+1` 开盘净额调仓，从而将单次调仓断崖拆分平滑、自然净额对冲短线抖动换手，与 `rolling_exit` 的正贡献线索形成正交验证。
- **数据验证（非收益）**：同上 100% 本地日线+8h 资金费率面板就绪。

### 优先级 #3 — **H3：`crypto_llm` 操纵异常与信号可信度硬门控（`K=12`, Type `B`）**
- **资料出处**：[`ssrn/7270348.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7270348.yaml)（2026, *Trust-Aware Cooperative Multi-Agent Trading*, PDF pp.8–11 Eq.(5)–(7), (12)–(16), (18)）。
- **机制**：现行 Go 内核 [`kernel/volatile_gate.go`](file:///Users/zhangyun/workspace/nofx/kernel/volatile_gate.go) 仅检视短周期价格振幅倍数，未联合衡量“价格标准化突刺 + 成交量瞬时突变”。该论文提出完全因果的标准化异常度 $A_u = |Z_u| + |\Delta V_u|$、Sigmoid 疑似度 $S^{\text{sus}}_u = (1 + e^{-A_u})^{-1}$、因果 EWMA 平滑 $\hat{S}_u$ 与可信度 $R_u = 1 - \hat{S}_u$；由于原文 $\tau_1$ 阈值未披露且稳态 $R_u \le 0.5$，采用严格因果的过去 168 小时 20% 分位阈值（`R_now <= P20(R_{now-168..now-1})`）拦截在极端放量异动（疑似操纵/假突破）时点的 LLM 开仓。
- **盲测覆盖与拦截率（零 PnL 预览）**：`data.db` 规范 7 组 `crypto_llm` 交易员截至 NAS `1h` 数据最新闭市日 `2026-11-18T23:00Z` 共 **`666`** 笔有效止损平仓，NAS MariaDB `crypto_klines` `1h` 覆盖 **`666/666` (`100.0%`, 0 缺失)**，`p(R_now <= P20) = 128/666 = 19.2%`（远低于 `50%` 上限）。

### 风险边界检查（S1 前登记）
- **未来数据**：H1 使用严格早于 $t$ 的 `[t-364, t-1]` 历史分布；H2 仅平均 `[t-2, t-1, t]` 已生成目标并在 `t+1` 开盘执行；H3 严格过滤 `close_time < entry_time_ms` 闭合 1h 柱并用 `[now-168, now-1]` 历史分位。
- **幸存者偏差**：`data/factor_mining/crypto` 100 币池仅含当前幸存主流合约，已有文献（K=15 LTW, `ssrn/7624971`）提示该点，故 S1 仅作筛选，通过仍须前瞻 S2 模拟盘配对。
- **标签重叠**：H1/H2 `h=3` 与 H3 周聚类分别在统计检验中披露周聚类 SE 与匹配安慰剂对照。
- **多重检验**：严格计入 `fq_crypto` `K=17, 18` 与 `crypto_llm` `K=12`。
