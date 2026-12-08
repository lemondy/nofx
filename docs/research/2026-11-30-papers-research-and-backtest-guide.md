# 从 36,296 份论文到零项上线：nofx 量化回测学习指南

2026-11-30 整理，复盘 11 月 26 日至 28 日的外部论文研究，以及 11 月 29 日的一项内部延伸。**八项外部论文启发的正式 S1，包括一项 LLM 门控和七项程序化因子实验，全部判为 fail，零项落地生产代码。**

先看两条反常线索。一条加密策略击败了 **99.5%** 的匹配随机对照，样本外收益却低于系统基线。另一条美股策略预筛赚了 **71.7%**，直接按复权价挑低价股的对照却赚了 **92.7%**。这篇指南沿着两条线索追问：机制有没有超过合理对照，以及它值得部署到现有系统吗？

## 目录

- [1. 入门：读懂收益、风险和实验对照](#start)
  - [3 分钟量化术语速查](#glossary)
  - [从一笔交易到一条可验证的假设](#method)
- [2. 漏斗：4,214 份策略卡片怎么筛](#corpus)
- [3. 加密实战一：量价突刺与 LLM 开仓](#llm)
  - [可信度门控 / crypto_llm K=12](#credibility)
- [4. 加密实战二：单币自排名与三日叠仓](#crypto-first)
  - [每个币跟自己比 / fq_crypto K=17](#own-rank)
  - [把一次调仓拆成三批 / fq_crypto K=18](#tranches)
- [5. 加密实战三：108 份卡片的训练筛选与终局](#crypto-audit)
  - [十二个变体和十次淘汰](#crypto-train)
  - [主流七币动量与崩盘减半 / fq_crypto K=19](#majors)
  - [一小时 Copula 配对 / fq_crypto K=20](#copula)
- [6. 美股预筛：工程雷区、复权陷阱与 ETF 参考](#us-screen)
  - [1,388 份卡片的六类工程雷区](#us-triage)
  - [必看避坑：为什么复权后的低价比低波更能解释结果](#split-trap)
  - [同一窗口上限，两条完全不同的预筛赛道](#etfs)
- [7. 美股 S1：最大分散度、符号反转、闭环控波](#us-s1)
  - [腿内最大分散度 / fq_us K=16](#diversification)
  - [收益符号失衡反转 / fq_us K=17](#bbm)
  - [闭环波动率控制 / fq_us K=18](#closed-loop)
- [8. 八项裁决、研究纪律与复现索引](#review)
  - [八项正式检验放在一起读](#scorecard)
  - [从外部策略转向内部确认](#side-confirm)
  - [证据定位与离线复现](#reproduce)

<a id="start"></a>

## 1. 入门：读懂收益、风险和实验对照

<a id="glossary"></a>

### 3 分钟量化术语速查

| 术语 | 读图时怎么用 |
|---|---|
| 多空、美元中性 | 多头随价格上涨获利，空头方向相反。两腿名义金额相等时，目标净敞口约为零。真实市场敏感度还会随多空资产的 beta、价格漂移和止损变化。 |
| Alpha、Beta | Beta 是对某个市场因子涨跌的敏感度。本文的“增量”是同日期对系统基线的收益差。正式说“风险调整 Alpha”还要交代控制了哪些风险因子。 |
| Sharpe / 夏普 | 每承受一单位收益波动获得的平均超额收益。先核对频率、无风险利率和扣费口径再比较。 |
| MaxDD / 最大回撤 | 账户净值从已达到的高点向下跌过的最大比例。本文用负号表记，越接近零越浅。 |
| bps / 基点，pp / 百分点 | 1 bps = 0.01 个百分点。“bps/日”和“bps/期”的时间尺度不同，累计收益差常用 pp。 |
| R 倍数 | 单笔净盈亏用初始止损风险作分母。第三章的可信度 $R_t$ 另有定义。 |
| 训练、验证、留出 | 在训练段选机制，冻结后到验证和留出段检验。该次筛选未打开的窗口，可能曾用于此前研究。 |
| 匹配安慰剂 | 保留删单数量、权重形状或持仓时钟，只打乱待验证的信息。分位表示实测超越了多少随机回放。 |
| Bonferroni 强门槛 | 各研究线分别累计尝试次数 $K$。尝试越多，偶然挑出赢家的机会越大，强证据门槛随 $K$ 提升。 |

<a id="method"></a>

### 从一笔交易到一条可验证的假设

设 $w_i$ 是带符号权重，$E_t$ 是累计净值，$r_t$ 与 $r_{f,t}$ 是同周期净收益与无风险收益，$A$ 是每年期数。

$$
\mathrm{Net}=\sum_i w_i,\qquad \mathrm{Gross}=\sum_i |w_i|,\qquad
\mathrm{MaxDD}=\min_t\left(\frac{E_t}{\max_{s\le t}E_s}-1\right).
$$

$$
\mathrm{Sharpe}\approx\sqrt A\,
\frac{\overline{r_t-r_{f,t}}}{\operatorname{sd}(r_t-r_{f,t})}.
$$

净敞口允许多空相抵，总敞口把两头都算进来。回撤分母是截至当时的高点。夏普的分子取均值，分母取标准差。乘 $\sqrt A$ 是常见频率换算，叠仓的收益相关性仍须单独处理。

> **算例**：两腿权重分别为 $+0.50$ 和 $-0.50$，净敞口为零，总敞口为 1。若初始 100,000 美元也是账户高点，之后跌到 80,000 美元，这次峰谷回撤为 $-20\%$。这是公式算术示例。

同日或同期分别记候选与基线的净收益。$s_\Delta$ 是收益差的样本标准差，$N$ 为配对样本数，$M$ 为随机回放数，$\overline{\Delta}^{(m)}$ 是第 $m$ 个随机对照的平均收益差。

$$
\Delta_t=r_{\mathrm{cand},t}-r_{\mathrm{base},t},\qquad
z_{\mathrm{stat}}=\frac{\overline{\Delta}}{s_\Delta/\sqrt N},\qquad
p_{\mathrm{pl}}=\frac{\#\{m:\overline{\Delta}^{(m)}<\overline{\Delta}\}}{M}.
$$

加密程序化实验并列报告周聚类与 Newey–West 诊断，检查连续持仓和自相关。LLM 的 $z$ 用随机删单增量的标准差作分母，估计对象也变成每笔 $R$。图 5 展示各研究离本线门槛的距离。

$$
z_K=\Phi^{-1}\!\left(1-\frac{0.05}{2K}\right).
$$

$\Phi^{-1}$ 是标准正态分位函数。将 0.05 的总双侧错误预算分给 $K$ 项，再给每侧一半。部署寻找正向净增量，负 $z$ 即使绝对值大也无法晋级。加密预注册还允许探索性 `screen_pass`，要求验证和留出增量均正、安慰剂分位至少 90%，以及 $1\le z<z_K$。美股三臂即便要获探索档也须先过 D3 的 $z_K$ 门槛。S1 是离线筛选，后面还有 S2 预注册在线配对和 S3 留出检验。 [增量评估设计](../architecture/INCREMENTAL_EVAL_DESIGN_2026-11-03.md) / [回测说明](../../scripts/backtest/README.md) / [模拟盘晋级规则](paper-promotion.md)

**方法论延伸。** 多重检验高估修正、回测过拟合概率与因子动物园阈值背景，可对照 NAS 方法库原文：[Deflated Sharpe Ratio（Bailey & López de Prado, JPM 2014, PDF p.1）](file:///Volumes/homes/liz/nofx_data/papers/05-%E7%A0%94%E7%A9%B6%E5%8F%AF%E9%9D%A0%E6%80%A7/DeflatedSharpeRatio-2014-Bailey-LopezDePrado.pdf#page=1) / [截面多重检验（Harvey, Liu, Zhu, NBER w20592, PDF p.1）](file:///Volumes/homes/liz/nofx_data/papers/05-%E7%A0%94%E7%A9%B6%E5%8F%AF%E9%9D%A0%E6%80%A7/Harvey-Liu-Zhu-%E6%88%AA%E9%9D%A2%E9%A2%84%E6%9C%9F%E6%94%B6%E7%9B%8A%E5%A4%9A%E9%87%8D%E6%A3%80%E9%AA%8C-2014-NBER-w20592.pdf#page=1) / [回测过拟合概率 PBO（Bailey 等, JCF 2017, PDF p.1）](file:///Volumes/homes/liz/nofx_data/papers/05-%E7%A0%94%E7%A9%B6%E5%8F%AF%E9%9D%A0%E6%80%A7/ProbabilityOfBacktestOverfitting-2017-Bailey-etal.pdf#page=1)；nofx 账本 $z_K$ 裁决口径仍以仓内《增量评估设计》为准。

防泄露先问“这条数据在当时能看到吗”，再问“打开这段结果前，假设、成本、基线和裁决条件已冻结吗”。未来拆股因子、遗漏已退市资产、未来标签跨过样本边界，和同一留出段被反复查看，都会改变结论。

程序化研究用 **[NautilusTrader 1.222.0 / QuantStats 0.0.86 统一引擎](../../scripts/backtest/nt_engine.py)** 模拟下一根开盘成交并汇总风险收益。加密成本口径为单边 5 bps 佣金、3 bps 滑点、8 小时资金费，费率缺失有冻结回退规则。美股是单边 10 bps 佣金、显式零滑点、年化 0.5% 借券和 5% 融资模型。成本是按执行规则入账，实际冲击和借券可得性没有逐笔复原。LLM 门控独立使用已实现的净平仓结果回放。

<a id="corpus"></a>

## 2. 漏斗：4,214 份策略卡片怎么筛

从 36,296 份 PDF 首轮保留 5,507 份，抽出 4,214 份有显式交易规则的 YAML。原始池含 [arXiv q-fin 26,485 篇](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/)（[目录 catalog.csv](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/catalog.csv)）、[SSRN 9,786 篇](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/)（[目录 catalog.csv](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/catalog.csv)）、[人工整理 25 篇](file:///Volumes/homes/liz/nofx_data/papers/README.md)，最终 YAML 分别为 3,395、804、15。策略卡片将输入、计算、开仓、退出与仓位逐项摘录。摘要里的“有效”，不能补齐缺失的公式、数据或动作。

加密洁净初分 122 份，查重与新颖性筛选后 108 份。股票由 1,391 份到 1,388 份。五类硬阻断为黑盒深度学习或强化学习 1,053 次、期权或预测市场 630 次、订单簿或高频逐笔 424 次、文本新闻社交或基本面 417 次、DeFi 链上或 AMM 292 次。一次命中表示当前研究环境存在数据或实现缺口。洁净只表示显式标签初步匹配，深读还要核对每条公式。 [数据包](assets/2026-11-30-papers-guide/research_data_bundle.json) / [S0 盘点](2026-11-26-yaml-corpus-triage.md) / [NAS YAML 总索引](file:///Volumes/homes/liz/nofx_data/papers/yaml/INDEX.md) / [NAS 盘点计数 triage_summary.json](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/triage_summary.json)

![图1：论文库筛选漏斗与五类硬阻断](assets/2026-11-30-papers-guide/fig1_corpus_funnel.png)
> **【图片说明】**：左图横轴为文档数，纵向列出三个阶段和两个并列分支。先看 36,296 到 5,507 到 4,214，再把 108 和 1,388 当作各自的审读池。右图横轴为标签命中数，一份卡片可计入多类。八项正式试验以假设为计数单位，不能和卡片做一对一换算。“99% 以上没进实盘”对应本轮零外部候选落地的结果。

<a id="llm"></a>

## 3. 加密实战一：量价突刺与 LLM 开仓

<a id="credibility"></a>

### 可信度门控 / crypto_llm K=12

**来源标注。** [SSRN 7270348 原文 PDF（第 1 页，含摘要封面共 19 页）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7270348.pdf#page=1) / [特征统计 Eq.(5)–(7)（PDF p.8 / 正文 p.7）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7270348.pdf#page=8) / [异常度 Eq.(12)–(13)（PDF p.9 / 正文 p.8）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7270348.pdf#page=9) / [门控 Eq.(14)–(18)（PDF p.10 / 正文 p.9）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7270348.pdf#page=10) / [伪代码 Alg.2（PDF p.14）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7270348.pdf#page=14) / [Table 1（PDF p.15）与消融 Table 2（PDF p.18）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7270348.pdf#page=15) / [YAML 卡片](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7270348.yaml) / [全文文本](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/ssrn/7270348.txt) / [NAS 回测结果](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-26-crypto-llm-credibility-gate-s1/results.json)

**通俗直觉。** 把价格和成交量看成两个传感器。一旦价格偏离自身常态又放量，报警器提高怀疑度。同一声警报可能来自操纵、新闻或真突破。SSRN 7270348《Trust-Aware Cooperative Multi-Agent Trading with Dynamic Risk Propagation under Market Manipulation》的摘录未披露作者。原文完整模型与最佳基线 Sharpe 为 1.18 与 1.05，回撤深度为 0.16 与 0.20（见 [PDF p.15 Table 1](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7270348.pdf#page=15) 及 [PDF p.18 Table 2](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7270348.pdf#page=18)），币池、测试日期及真实费用口径未明确。

**核心公式。** 原文 [PDF pp.8–10](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7270348.pdf#page=8)（正文 pp.7–9，含封面偏置 1 页）的 Eq.(5)–(7)、(12)–(16)、(18) 定义异常、疑似度、平滑和门控。nofx 取入场前 195 根已闭合小时柱。$C_u,V_u$ 分别为收盘和成交量，$\mu_t,\sigma_t$ 是含当前及前 24 项收益的均值和总体标准差。

$$
r_u=\ln(C_u/C_{u-1}),\quad
\Delta V_u=\frac{V_u-V_{u-1}}{V_{u-1}+10^{-8}},\quad
Z_t=\frac{r_t-\mu_t}{\sigma_t+10^{-8}}.
$$

$$
A_t=|Z_t|+|\Delta V_t|,\quad S_t^{\mathrm{sus}}=\frac{1}{1+\exp(-\min(A_t,50))},\quad
\hat S_t=0.5S_t^{\mathrm{sus}}+0.5\hat S_{t-1},\quad R_t=1-\hat S_t.
$$

$Z_t$ 表示变化有多反常，$\Delta V_t$ 表示量变有多大，绝对值兼顾涨跌。$10^{-8}$ 防除零，50 用于指数限幅。首个 $\hat S$ 取首个疑似度，之后用新旧各半平滑。由于 $A_t\ge0$，$R_t$ 上限为 0.5。原文未给阈值，nofx 冻结采用过去 168 小时的 20% 分位，历史不含最新值。

$$
\mathrm{drop}_t=\mathbf{1}\{R_t\le Q_{0.20}(R_{t-168},\ldots,R_{t-1})\}.
$$

$\mathbf{1}$ 是条件开关，成立即拦截。$Q_{0.20}$ 用每个币的历史计算。

> **算例**：若价格标准分和相对量变化均为零，Sigmoid 为 0.5。若上一小时的平滑疑似度也是 0.5，本小时可信度就等于 0.5。

**如何防泄露测试。** 按入场时间截在 2026-11-18 23:00 UTC。890 笔平仓中有 224 笔缺有效价或止损，余下 666 笔全部有足够的入场前已闭合 K 线。安慰剂在同批交易中随机删同样的 128 笔，共 2,000 次。保留均值减全体均值为增量，按时间前后半诊断。删单回放固定既有交易，无法观察释放容量后可能新增的机会。 [冻结预注册](2026-11-26-crypto-llm-credibility-gate-s1-prereg.md)

**实测与归因。** 全体、保留与拦截单分别为 $+0.0444R$、$+0.0495R$、$+0.0232R$。单笔增量 $+0.0051R$，总 $R$ 少 2.97，随机分位 42.1%，前后半从 $+0.0319R$ 到 $-0.0178R$。实盘有 242 笔，诊断增量 $+0.0774R$、分位 91.2%。六个模拟队列合并 424 笔，被拦单均值 $+0.1401R$，增量 $-0.0277R$、分位 4.15%。自动策略的追涨突破和急跌反转可能正需要这类波动。队列间效果分歧是观测结果，具体原因仍属机制解释。 [S1 报告](2026-11-26-crypto-llm-credibility-gate-s1-report.md) / [NAS 结果](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-26-crypto-llm-credibility-gate-s1/results.json)

![图3：加密 LLM 门控的队列分歧及阈值敏感性](assets/2026-11-30-papers-guide/fig3_llm_credibility_gate.png)
> **【图片说明】**：左图横向分全体、实盘和模拟，纵轴为单笔净盈亏 $R$。蓝绿是保留单，橙色是拦截单，上方为保留相对全体的增量和随机分位。模拟组负责拦下的橙柱为 $+0.1401R$。右图纵轴是赢过随机删单的比例，红虚线为 90% 要求。P15、P20、P25 对应 85.8%、42.1%、38.0%，只有 P20 是冻结主检验。

<a id="crypto-first"></a>

## 4. 加密实战二：单币自排名与三日叠仓

基线 `B_S20` 以两个冻结因子、100 币日线、三日整调、各 0.50 的多空两腿、30 日逆波动权重和双侧 20% 止损运行。决策日为验证 2025-05-29 至 2026-05-23、留出 2026-05-29 至 2026-11-23，配对收益日共 537 天。两臂分别只改标准化或调仓节奏。 [共用预注册](2026-11-26-fq-crypto-yaml-tsrank-tranche-s1-prereg.md) / [NAS 回测结果](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-26-fq-crypto-yaml-s1/results.json)

<a id="own-rank"></a>

### 每个币跟自己比 / fq_crypto K=17

**来源标注。** [SSRN 7301919 原文 PDF（Dhanya MD, 2026, 第 1 页）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7301919.pdf#page=1) / [历史排名与分因子 §4.3–4.4（PDF p.8）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7301919.pdf#page=8) / [实证对比 Table 3（PDF p.10 / 论述 p.9）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7301919.pdf#page=10) / [YAML 卡片](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7301919.yaml) / [全文文本](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/ssrn/7301919.txt) / [永续资金费率机制延伸（arXiv 2506.08573, PDF p.1）](file:///Volumes/homes/liz/nofx_data/papers/06-%E5%8A%A0%E5%AF%86%E5%B8%82%E5%9C%BA/DesigningFundingRates-%E8%B5%84%E9%87%91%E8%B4%B9%E7%8E%87%E8%AE%BE%E8%AE%A1-2025-arXiv-2506.08573.pdf#page=1)

**通俗直觉。** 一只平时走得慢的币突然加速，未必跑得过快币，但可能比它自己平常强很多。Dhanya MD 的 SSRN 7301919《Every Asset Its Own Benchmark: Market-Neutral Alpha in Perpetual Futures》报告 11 个单因子的平均年化 Sharpe 由 1.011 到 1.451（[PDF p.10 Table 3](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7301919.pdf#page=10)）。nofx 借用自排名，沿用自己的冻结日线因子和实际资金费口径。

**核心公式。** $g_{i,t}^{(k)}$ 是币 $i$、当天 $t$、因子 $k$ 方向对齐后的值。取前 364 天有效历史，排除当日。$n$ 是有效数，$L$ 是历史值低于当前值的数量，$E$ 是相等数量（排名构造见 [PDF p.8 §4.3](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7301919.pdf#page=8)）。

$$
r_{i,t}^{(k)}=\frac{L+0.5E+0.5}{n+1},\qquad
s_{i,t}^{\mathrm{TS},(k)}=2(r_{i,t}^{(k)}-0.5).
$$

并列值算半票，边界修正避免分数到达 $\pm1$。历史少于 182 日视为缺失，多个有效因子等权汇总，再按同日分数挑多空。

> **算例**：若今天高于所有 $n$ 个历史值，则 $E=0$、$L=n$，所以 $s=n/(n+1)$，得分略低于 1。

**如何防泄露测试。** 在共同合格币池中，两组各做截面分位排名。每次把候选减基线所得名次扰动在当日随机重新分配，再加回基线名次，跑 200 次同构回测。它保持扰动规模，查信息是否真的选对币。

**实测与归因。** 拼接收益从基线 $-21.17\%$ 到 $-6.46\%$，回撤从 $-40.72\%$ 到 $-24.17\%$。日均差 $+2.84$ bps，前后段 $-1.56$ / $+11.71$，$z=+0.546$。历史门槛排除了部分次新币，资金费从 9,210.77 美元到 2,922.72 美元。全部 200 次匹配随机扰动也赢基线，随机均值 $+5.19$ bps/日，实测仅第 15.5 百分位。现行 ALL4 风控的两组诊断也落后于同口径基线。离开原组合可能普遍改善资金费，证据未能把改善归给自排名顺序。 [S1 报告](2026-11-26-fq-crypto-yaml-s1-report.md)

<a id="tranches"></a>

### 把一次调仓拆成三批 / fq_crypto K=18

**来源标注。** [SSRN 7115197 原文 PDF（Kim & Lim, 2026, 第 1 页，含封面共 42 页）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115197.pdf#page=1) / [重叠分批与成本 §2.3（PDF p.12–13 / 正文 pp.10–11）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115197.pdf#page=13) / [Table 2 预测与净夏普（PDF p.18 / 正文 p.16）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115197.pdf#page=18) / [Table 7 诊断（PDF p.25）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115197.pdf#page=25) / [YAML 卡片](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7115197.yaml) / [全文文本](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/ssrn/7115197.txt)

**通俗直觉。** 每三天一起换全班人，成绩会受第一天运气影响。每天只滚动一个批次，起跑日的偶然性就被摊开。Kyeong Hun Kim 和 Byung Hwa Lim 的 SSRN 7115197《From Predictability to Tradability: Machine-Learning Signals and Trading Frictions in Cryptocurrency Markets》用重叠批次考察交易摩擦，7 日 LSTM 在作者的延迟扣费协议下报告 IC 0.050、净 Sharpe 0.981（见 [PDF p.18 Table 2](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115197.pdf#page=18)）。nofx 只借用分批机制和 SSRN 7301919 的平滑思路。

**核心公式。** $w_i^*(u)$ 是日期 $u$ 的原始目标，$\mathcal T(d)$ 是日期 $d$ 最近三天里的有效批次，$|\mathcal T(d)|$ 是批次数（多批重叠持仓参考 [PDF p.13 §2.3](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115197.pdf#page=13)）。

$$
w_i^{\mathrm{tranche}}(d)=\frac{1}{|\mathcal T(d)|}\sum_{u\in\mathcal T(d)}w_i^*(u),
\qquad u\in\{d-2,d-1,d\}.
$$

同币的目标先净额合并，下一开盘撮合。论文的每批数量在持有期固定、权重可随价格漂移。本地版本是日重算目标，成交笔数和成本需要实际量。

> **算例**：三批对同一币的目标依次为 $+w,0,-w$ 时，净目标 $(w+0-w)/3$ 等于零。

**如何防泄露测试。** 用切分前已知两日预热。200 次安慰剂固定基线三日锚点，在非锚定日重抽合格币，保留多空币数、权重和叠仓时钟，检验新增的中间日信号。

**实测与归因。** 合并 $-26.14\%$，日均差 $-1.19$ bps、$z=-0.468$，随机分位 48.5%。原方案分别错开一天和两天，三相位收益极差 10.60 pp、平均约 $-26.15\%$，几乎复现叠仓成绩。成交由 4,705 到 15,086 笔，止损由 255 到 407 次，名义换手金额由约 1,242 万到 1,326 万美元。指令数增幅远大于金额增幅，单看成交笔数会误读成本。去掉锚点运气未带来净优势。 [S1 报告](2026-11-26-fq-crypto-yaml-s1-report.md)

<a id="crypto-audit"></a>

## 5. 加密实战三：108 份卡片的训练筛选与终局

<a id="crypto-train"></a>

### 十二个变体和十次淘汰

**来源标注。** [108 篇深度审计 JSON（NAS）](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/audit_108/audit_108_merged.json) / [108 份训练预筛结果（NAS）](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-27-crypto-108-train-screen/results.json) / [K=19 至 20 样本外 S1 结果（NAS）](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-27-fq-crypto-108-s1/results.json)

逐篇深读 108 份卡片，6 份可执行，1 份首轮已测，45 份依赖外数，30 份缺关键公式，15 份缺可交易策略，11 份重复或作者报告失效。12 个变体在 2022-05-31 至 2025-05-24 的 1,090 个训练决策日预筛。数据包另列日线和小时执行柱截至 2025-05-25 及当日 23:00 UTC，仍早于样本外决策。同期基线净收益 $-8.12\%$，Sharpe $-0.027$。 [逐篇审计](2026-11-27-crypto-108-yaml-deep-audit.md) / [108 份复盘](2026-11-27-fq-crypto-108-s1-report.md)

| 变体 | 规则与 NAS 原文定位 | 训练净收益 / Sharpe | 当时筛选处置 |
|---|---|---:|---|
| T01 | 100 币回撤减半套在原组合，[SSRN 7115459（PDF p.3 §3.2）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115459.pdf#page=3) / [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7115459.yaml) | -1.13% / +0.023 | 359/364 次减半，近似恒定降仓 |
| T02 | 全池 30 日动量，[SSRN 7115459（PDF p.3）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115459.pdf#page=3) | +35.56% / +0.551 | 同源 T03 收益、Sharpe 和回撤更优 |
| T03 | 主流七币 30 日动量，[SSRN 7115459（PDF p.3）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115459.pdf#page=3) | +57.53% / +0.835 | 晋级 K=19 |
| T04 | 回撤调制与重启，[arXiv 2303.02613（PDF p.4 Eq.(3)–(4)）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2024-01/2303.02613.pdf#page=4) / [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2303.02613.yaml) | 0.00% / 0.000 | 标定得到 $\gamma^*=0$，退化为空仓 |
| T05 | Amihud 非流动性条件混合，[arXiv 1904.00890（PDF p.3 §3 Eq.(1)–(2)）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2019-04/1904.00890.pdf#page=3) / [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/1904.00890.yaml) | -30.42% / -0.523 | 净收益落后 |
| T06 | 流动币赢家减输家，[arXiv 1904.00890（PDF p.4 Tablica 1）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2019-04/1904.00890.pdf#page=4) | -26.66% / -0.220 | 净收益落后 |
| T07 | 非流动币输家组合，[arXiv 1904.00890（PDF p.4 Tablica 1）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2019-04/1904.00890.pdf#page=4) | -64.29% / -1.038 | 本组回撤 -67.98% |
| T08 | BTC/ETH 双线性预测控制，[arXiv 2604.00415（PDF p.2 Eq.(1) / p.4 Alg.2）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2026-08/2604.00415.pdf#page=2) / [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2604.00415.yaml) | -20.99% / -0.722 | 收益与 Sharpe 落后 |
| T09 | 最小生成树社群限额，[arXiv 2408.11739（PDF p.9–10 Eq.(8),(10)）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2025-04/2408.11739.pdf#page=9) / [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2408.11739.yaml) | -21.80% / -0.305 | 风控覆盖层落后 |
| T10 | 最小生成树外围多空，[arXiv 2408.11739（PDF p.10 §3.5）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2025-04/2408.11739.pdf#page=10) | -25.62% / -0.339 | 净收益落后 |
| T11 | 小时 EG 协整加 Copula，[arXiv 2305.06961（PDF p.16–17 §5 Eq.(38)–(39)）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-06/2305.06961.pdf#page=16) / [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2305.06961.yaml) | +51.07% / +0.688 | 晋级 K=20，回撤 -11.47% |
| T12 | 小时 KSS 协整加 Copula，[arXiv 2305.06961（PDF p.16–17 §5）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-06/2305.06961.pdf#page=16) | -44.49% / -0.852 | 118/156 周活跃，18,185 笔成交，费用拖累 |

![图2：加密训练预筛到样本外的衰减与四组随机分布](assets/2026-11-30-papers-guide/fig2_crypto_train_vs_s1_and_placebo.png)
> **【图片说明】**：左图横轴是对同期基线的配对日均差，单位 bps/日，纵向列十二个变体。仅晋级的 T03 和 T11 有橙色样本外菱形，约从 +4.93 到 -2.54，以及从 +4.69 到 -1.58。右图每格为 200 次真实随机回测，横轴为配对日均差，纵轴为每区间随机次数。橙线是实测，蓝虚线是随机均值，灰线为零。K=17、18、19、20 的分位分别为 15.5%、48.5%、99.5%、59.5%。先看橙线处在柱群哪边，再看正负：K=19 虽在随机分布最右，仍输给零线表示的基线。

<a id="majors"></a>

### 主流七币动量与崩盘减半 / fq_crypto K=19

**来源标注。** [SSRN 7115459 原文 PDF（Andreev & Howden, 2026, 第 1 页摘要）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115459.pdf#page=1) / [信号与崩盘减半规则 §3.1–3.4（PDF p.2–3）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115459.pdf#page=3) / [绩效主表（PDF p.4）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115459.pdf#page=4) / [YAML 卡片](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7115459.yaml) / [全文文本](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/ssrn/7115459.txt) / [NAS S1 结果](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-27-fq-crypto-108-s1/results.json)

**通俗直觉。** 有上升趋势才上车，整个市场大跌时即使有币逆势上涨，也只买半张票。Maksim Aleksandrovich Andreev 和 Joseph Howden 的 SSRN 7115459《Risk-Managed Time-Series Momentum in Crypto Majors: Crash-State De-Risking and Drawdown Control》在 365 日训练、90 日测试、单边 25 bps 口径下报告基础规则样本外 Sharpe 1.41，买入持有 0.70（见 [PDF p.1 摘要](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115459.pdf#page=1) 与 [PDF p.4 绩效表](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115459.pdf#page=4)）。减半覆盖层的 1.53 来自约六年全样本，研究目标是管理多头 Beta。

**核心公式。** 用决策收盘 $d$ 的记号（规则参见 [PDF p.3 §3.2–3.4](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115459.pdf#page=3)）。$C_{i,d}$ 为币 $i$ 收盘，$I_d$ 为合格币池等权收益指数，$H_d=\max_{u\le d}I_u$ 为此前峰值，$N_d$ 为可用主流币数。

$$
M_{i,d}=\ln(C_{i,d}/C_{i,d-30}),\quad D_d=I_d/H_d-1,\quad
m_d=\begin{cases}0.5,&D_d<-0.15,\\1,&D_d\ge-0.15,\end{cases}\qquad
w_{i,d}=\frac{m_d}{N_d}\mathbf{1}\{M_{i,d}>0\}.
$$

$M$ 是过去 30 日累计对数涨幅，$D$ 是离市场前高的距离，$m$ 是总预算乘数。零或负动量的币留现金，合格池只含 BTC、ETH、BNB、XRP、ADA、SOL、DOGE，按三日锚点执行。

> **算例**：七币都合格，市场触发减半，只有一只动量为正，该币仓位 $0.5/7\approx7.14\%$，余下留现金。

**如何防泄露测试。** 冻结后打开验证 2025-05-30 至 2026-05-24、留出 2026-05-30 至 2026-11-24。每段分别将各币开关与市场乘数独立循环平移，偏移至少 10 个调仓步，保留单币开启比例和持续性，打乱信号和行情的时间对齐。200 次完整随机回测继续用同样的加密费用和止损规则，实际费用可随交易变化。 [冻结预注册](2026-11-27-fq-crypto-108-winners-s1-prereg.md)

**实测与归因。** 537 个配对收益日里，策略从训练 $+57.53\%$ 到样本外 $-8.37\%$，同期 `B_S20` 为 $+3.45\%$。两段差均负，合并 $-2.54$ bps/日，$z=-0.360$。随机错位均值 $-6.20$ bps/日，规则胜 199/200 条。相对同七币等权、带止损的静态持有 $-62.26\%$，它少亏约 53.9 pp。验证 120/120、留出 60/60 个调仓点全部减半，近似恒定低敞口。相对多头的防御价值有证据，接到多空基线仍是负增量。 [S1 报告](2026-11-27-fq-crypto-108-s1-report.md)

<a id="copula"></a>

### 一小时 Copula 配对 / fq_crypto K=20

**来源标注。** [arXiv 2305.06961 原文 PDF（Tadi & Witzany, 2023, 第 1 页）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-06/2305.06961.pdf#page=1) / [价差与模型拟合 §5 Eq.(38)–(39)（PDF p.16）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-06/2305.06961.pdf#page=16) / [开平仓规则 Table III–IV（PDF p.17）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-06/2305.06961.pdf#page=17) / [净绩效 Table VI（PDF p.22）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-06/2305.06961.pdf#page=22) / [YAML 卡片](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2305.06961.yaml) / [全文文本](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/arxiv/2305.06961.txt) / [NAS S1 结果](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-27-fq-crypto-108-s1/results.json)

**通俗直觉。** 两只币相对比特币的偏离像两把一起摆动的钟。先查是否有共同参照，再看此刻一个偏低、另一个偏高的组合有多异常。Masood Tadi 和 Jiří Witzany 的 arXiv 2305.06961《Copula-Based Trading of Cointegrated Cryptocurrency Pairs》在 2021-01-22 至 2023-01-19 报告 EG 扣费累计 76.2%、年化 Sharpe 0.97（[PDF p.22 Table VI](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-06/2305.06961.pdf#page=22)）。

**核心公式。** $B_h$ 为 BTC 小时价格，$P^i_h$ 为山寨币价格，$\mathcal F$ 是该周开始前的 504 小时形成期（价差与条件分位见 [PDF pp.16–17 Eq.(38)–(39) 与 Table III–IV](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-06/2305.06961.pdf#page=16)）。无截距回归的 $\hat\beta_i$ 将币价换到同尺度，$S_h^i$ 是相对 BTC 的价差。

$$
\hat\beta_i=\frac{\sum_{h\in\mathcal F}B_hP^i_h}{\sum_{h\in\mathcal F}(P^i_h)^2},\quad
S^i_h=B_h-\hat\beta_i P^i_h,\quad S_h^1-S_h^2=\hat\beta_2P^2_h-\hat\beta_1P^1_h.
$$

EG 在残差上做 ADF 平稳性检验，阈值 $-3.04$。通过者按 Kendall $\tau$ 选前二，少于两个就空仓。Kendall $\tau$ 比较两列观测的相对顺序一致程度。$F^1,F^2$ 是各价差拟合的边际分布，$C$ 把它们接成联合分布，由形成期最小 AIC 选择。

$$
u_1=F^1(S^1_h),\quad u_2=F^2(S^2_h),\qquad
h_{1|2}=\frac{\partial C(u_1,u_2)}{\partial u_2},\quad
h_{2|1}=\frac{\partial C(u_1,u_2)}{\partial u_1}.
$$

$u_i$ 是单个价差的分位，$h_{1|2}$ 和 $h_{2|1}$ 是给定另一价差后的条件分位。一低于 0.10、另一高于 0.90 时开两腿，两者均回到 0.5 附近的 0.10 邻域或周末退出。BTC 项代数抵消。设 $\mathrm{pos}$ 是冻结条件指定的方向，$+1$ 表示空第一个币、多第二个币。乘上小时价格将币数比例换算成名义金额，$n_i$ 是第 $i$ 腿的绝对名义比例。

$$
n_i=\lvert\hat\beta_iP_h^i\rvert,\qquad
w_1=-\mathrm{pos}\frac{n_1}{n_1+n_2},\quad
w_2=+\mathrm{pos}\frac{n_2}{n_1+n_2}.
$$

归一后两腿总敞口为 1，名义净额可偏离零。BTC 在式中抵消也并不保证两只山寨币对市场的实际敏感度相同。

> **算例**：$h_{1|2}=0.05$、$h_{2|1}=0.95$ 时触发 $+1$ 方向，两者均回到 0.5 时平仓。

**如何防泄露测试。** 20 个流动合约提前冻结，周内用周前拟合参数，按下一小时开盘成交。主规格无 S20，诊断另测。小时数据把留出截在 2026-11-17，严格与同日基线配对，共 530 日。200 次安慰剂固定 28/77 个活跃周和每小时进出场与权重，只换币对、随机翻方向，检查同样的持仓时钟下配对与方向有无价值。 [冻结预注册](2026-11-27-fq-crypto-108-winners-s1-prereg.md)

**实测与归因。** 训练 $+51.07\%$ / 日频 Sharpe $+0.688$。样本外两段 $-12.30\%$、$+6.36\%$，合并 $-5.75\%$，对齐基线 $+4.87\%$。配对差 $-1.58$ bps/日，$z=-0.200$，分位 59.5%。诊断中加上 S20 后亏损扩至 $-11.21\%$，与腿级止损中断均值回归的机制相符。两候选与基线的日收益低相关，三腿等资金将回撤从 $-21.10\%$ 收窄至 $-12.80\%$，同期收益却由 $+4.87\%$ 到 $-0.54\%$。样本池主要覆盖存续合约，时间切分未消除幸存者偏差。 [S1 报告](2026-11-27-fq-crypto-108-s1-report.md)

<a id="us-screen"></a>

## 6. 美股预筛：工程雷区、复权陷阱与 ETF 参考

<a id="us-triage"></a>

### 1,388 份卡片的六类工程雷区

**来源标注。** [1,388 篇深度审计 JSON（NAS）](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/audit_1388/audit_1388_merged.json) / [Pre-D3 全量预筛结果（NAS）](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-28-us-1388-train-screen/pre_d3_screen_results.json) / [审计总表](2026-11-28-us-1388-yaml-deep-audit.md) / [美股 S1 报告](2026-11-28-fq-us-1388-s1-report.md)

S0.5 确定性规则送审 658 份、初剔 730 份。30 条剔除项抽检平反 1 份（[arXiv 2609.07946 YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2609.07946.yaml)），终表外数自动剔除由 78 减至 77。审计集中暴露了六类问题。

| 工程雷区 | 审计证据 |
|---|---|
| 交易时钟过快 | 220 份依赖日内或微观结构。 |
| 频率或动作不清 | 146 份周期不明或静态。终审另有 121 份缺可交易规则。 |
| 理论缺实证，或公式缺环 | 144 份纯理论，终审另列 209 份缺关键公式。 |
| 市场制度搬不过来 | 142 份依赖非美本土制度。 |
| 数据带不进系统 | 终表 77 份自动外数剔除，深读另列 207 份依赖非 OHLCV。 |
| 执行或验证失真 | Top 22 再核发现前视插值、预热耗尽样本、延迟后毛利覆盖不了成本，以及旧研究重叠。这组风险无独立计数。 |

终审得到 117 份可执行候选，`fq_us` 93 份、两线均可 18 份、`us_llm` 6 份。22 份重点卡片二次核查后，11 份进入 51 组 Pre-D3 测试，个股 28 组、ETF 23 组。输入截止 2012-10-31，个股实测期为 2000-02-11 至 2012-10-02，445 股、159 期。 [审计总表](2026-11-28-us-1388-yaml-deep-audit.md) / [美股 S1 报告](2026-11-28-fq-us-1388-s1-report.md)

<a id="split-trap"></a>

### 必看避坑：为什么复权后的低价比低波更能解释结果

**来源标注。** [SSRN 7498983 原文 PDF（Raghuram Nagireddy, 2026, 第 1 页）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7498983.pdf#page=1) / [DSL 因子表达式 §2.2（PDF p.4）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7498983.pdf#page=4) / [实证结果 Table 2（PDF p.7）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7498983.pdf#page=7) / [YAML 卡片](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7498983.yaml) / [全文文本](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/ssrn/7498983.txt) / [NAS Pre-D3 结果](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-28-us-1388-train-screen/pre_d3_screen_results.json)

**通俗直觉。** 旧价签经过今日换算，便于比较回报。把它当成当年实际见到的价格，则未来拆股会改变过去的“便宜程度”。Raghuram Nagireddy 的 SSRN 7498983《Execution-Aware Alpha Mining: Teaching LLM Factor Agents to Account for Trading Costs》在自设冲击与价差模型下报告平滑低波因子净 Sharpe 0.51（[PDF p.7 Table 2](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7498983.pdf#page=7)）。nofx 预筛把表达式拆开，检查信号在读什么（原表达语法参见 [PDF p.4 §2.2](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7498983.pdf#page=4) 与 [YAML 卡片](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7498983.yaml)）。

**核心公式。** $P_{i,t}$ 为收盘，$\operatorname{sd}_{20}$ 是 20 日样本标准差，$\operatorname{rank}_{\mathrm{XS}}$ 是同日截面百分比排名，$\mathcal L_{240}$ 是最近 240 期线性平滑，近期权重更大。

$$
\begin{aligned}
H3a&=\mathcal L_{240}[\operatorname{rank}_{\mathrm{XS}}(-\operatorname{sd}_{20}(P_{i,t}/P_{i,t-1}-1))],\\
H3b&=\mathcal L_{240}[\operatorname{rank}_{\mathrm{XS}}(-\operatorname{sd}_{20}(P_{i,t}-P_{i,t-1}))],\\
H3e&=\mathcal L_{240}[\operatorname{rank}_{\mathrm{XS}}(-P_{i,t})].
\end{aligned}
$$

窗口内若复权因子为恒定正数 $a_i$，$P'_{i,t}=a_iP_{i,t}$。价格差与其标准差均随 $a_i$ 缩放，百分比涨跌的分子分母同乘后抵消。未来拆股可令较早窗口的价格缩小，将按美元计的波动压低。这个恒等式适用于一致的价格单位变换；跨公司行为日的复权口径、名义价格及可交易股池仍需点时数据核查。

> **算例**：将整个价格窗口乘 $1/2$，差分与其标准差都减半，逐日百分比涨跌保持原值。

**如何防泄露测试。** 采用同一预筛截止、选股框架、下一开盘和美股成本，只替换信号。H3e 去掉波动项，留下名义低价，作为机制对照。这条低波规则在 S1 冻结前淘汰。

**实测与归因。** H3a $-26.2\%$ / Sharpe $-0.101$，H3b $+71.7\%$ / $+0.537$，H3e $+92.7\%$ / $+1.022$，且后者最大回撤 $-7.5\%$。结果与向后拆股复权导致的名义低价偏差一致。只用价格就超过所谓低波因子，试验无法把 H3b 的优势独立归功于低波。遇到绝对价格、成交额或美元门槛，要追问是当时可见的价量，还是事后统一调整过的序列。 [美股 S1 报告](2026-11-28-fq-us-1388-s1-report.md)

<a id="etfs"></a>

### 同一窗口上限，两条完全不同的预筛赛道

**来源标注。** Track 2 ETF 对照所引论文及 NAS 位置：[SPY 共同动量 SSRN 7318318（PDF p.11 §3.1 Eq.(2)）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7318318.pdf#page=11)（[YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7318318.yaml)） / [行业 ETF 复合信号 arXiv 2101.01006（PDF p.8 §2.2 Eq.(7)–(8)）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-01/2101.01006.pdf#page=8)（[YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2101.01006.yaml)） / [股债金 Simple MVO arXiv 2609.07946（PDF p.8 §2.4 Eq.(2)–(3)）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2026-09/2609.07946.pdf#page=8)（[YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2609.07946.yaml)）

Track 1 个股赢家为最大分散、符号反转、闭环控波，预筛全为负收益但相对基线减亏。Track 2 ETF 用各自基线。SPY 买入持有 $+25.7\%$ / Sharpe $+0.191$，[共同动量（SSRN 7318318 PDF p.11）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7318318.pdf#page=11) $+103.1\%$ / $+0.497$。行业 ETF 等权 $+60.3\%$ / $+0.300$，[复合信号多头（arXiv 2101.01006 PDF p.8）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-01/2101.01006.pdf#page=8) $+42.2\%$ / $+0.512$，回撤从 $-54.6\%$ 到 $-8.6\%$。股债金等权 $+108.2\%$ / $+1.064$，[Simple MVO（arXiv 2609.07946 PDF p.8）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2026-09/2609.07946.pdf#page=8) $+105.0\%$ / $+1.164$。起止时间、资产池和敞口不同，比较应在小组内。ETF 未占正式 S1 名额。 [美股 S1 报告](2026-11-28-fq-us-1388-s1-report.md)

![图4：美股拆股复权陷阱与 Pre-D3 个股及 ETF 对照](assets/2026-11-30-papers-guide/fig4_us_split_trap_and_pred3.png)
> **【图片说明】**：左图横轴是累计净收益，条末另列 Sharpe。顺着 H3a 的亏损、H3b 的盈利看到 H3e 更大的盈利，就能看出低价对照为什么重要。右上横轴为个股两条基线和三个入选者的 Sharpe，右下用同刻度比较三组 ETF。先在每个 ETF 小组里看哪一条更靠右，再结合收益和回撤解释。

<a id="us-s1"></a>

## 7. 美股 S1：最大分散度、符号反转、闭环控波

三臂先与账本基线 `B_S20` 比，再看在研 `VS_S20`。基线按 12-1 动量排序，每 20 个交易日调仓，要求股价至少 5 美元、近 20 日中位成交额至少 1,000 万美元。多空各取前后 20%，腿内逆波动限权。`VS_S20` 额外用因果 126 日波动相对历史扩展中位数来缩放。

D3 为标普池主验证（2012-11-07 至 2026-10-09，498 股、175 期）。D2 为 `bStock 90` 可部署否决盘（计分 2021-11-04 至 2026-10-15，62 期）。D1 为金融危机压力参照（计分 2006-01-03 至 2011-06-27，69 期）。窗口用途、资产池和覆盖有别，部分时期重叠。D3 要求每半段配对差为正、随机分位至少 90% 且 $z\ge z_K$。D2 要求对基线平均增量至少 -20 bps/期，最大回撤恶化最多 10 pp。 [冻结预注册](2026-11-28-fq-us-1388-winners-s1-prereg.md) / [数据包](assets/2026-11-30-papers-guide/research_data_bundle.json) / [NAS S1 主报告 JSON](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-28-fq-us-1388-s1/final_s1_report.json) / [NAS 安慰剂检查点](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-28-fq-us-1388-s1/placebo_ckpt.json)

<a id="diversification"></a>

### 腿内最大分散度 / fq_us K=16

**来源标注。** [arXiv 2312.09707 原文 PDF（Cesarone 等, 2023, 第 1 页）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-12/2312.09707.pdf#page=1) / [分散比优化 Eq.(8),(10)（PDF p.9–10 §3）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-12/2312.09707.pdf#page=9) / [波动形式 Eq.(13)（PDF p.11 §3.1）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-12/2312.09707.pdf#page=11) / [YAML 卡片](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2312.09707.yaml) / [全文文本](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/arxiv/2312.09707.txt)

**通俗直觉。** 仓里股票名字再多，若每天都坐同一班车，晚点也会一起发生。Francesco Cesarone、Rosella Giacometti、Manuel L Martino 和 Fabio Tardella 的 arXiv 2312.09707《A return-diversification approach to portfolio selection》用不同风险度量衡量分散度。原文 [PDF pp.9–11 §3 Eq.(8)、(10)、(13)](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-12/2312.09707.pdf#page=9) 针对只做多配置。nofx 分别对多头和空头的腿内权重优化，保留 `VS_S20` 的选股与缩放。

**核心公式。** $x_i$ 是腿内正权重比例，$\sigma_i$ 是个股波动率，$\Sigma$ 是协方差矩阵。分子是各股完全同向时的波动，分母是考虑相关结构后的组合波动。

$$
\mathrm{DR}(x)=\frac{\sum_i x_i\sigma_i}{\sqrt{x^\top\Sigma x}},\qquad
y^*=\arg\min_{y\ge0}y^\top\Sigma_t y
\quad \text{使得}\quad\sum_i y_i\sigma_{i,t}=1,\qquad
x_i=\frac{y_i^*}{\sum_j y_j^*}.
$$

整体倍乘同时改变分子分母，分散比不变。把分子固定成 1，就可最小化分母平方。中间变量 $y$ 归一后投影至腿内总额 0.50、单股上限 0.10。$\Sigma_t$ 用过去 252 日 Ledoit–Wolf 收缩估计，合格历史不足时回退逆波动。

> **算例**：两只波动相等、相关为零的股票等权，组合波动为单股的 $1/\sqrt2$，分散比为 $\sqrt2$。完全同向时分散比为 1。

**如何防泄露测试。** 用过去收益估协方差。安慰剂固定同日多空名单和 `VS_S20` 缩放，腿内从均匀 Dirichlet 抽权重，再施加同样的限额。D3 40 抽、D2 100 抽，查优化器能否超过随机分散。

**实测与归因。** Pre-D3 从 `VS_S20` 的 $-46.1\%$ 到 $-20.6\%$。D3 为 $+5.68\%$ / Sharpe $+0.095$，较 `B_S20` 平均 $+7.66$ bps/期，较 `VS_S20` 为 $-0.55$ bps/期。D3 随机均值 $+7.82$ bps/期，候选第 40 百分位，$z=+0.666$。D2 的 $+153.95\%$、D1 的 $-10.66\%$ 提供特定池和时期的分散线索。D3 主验证未能把益处归给协方差结构，随机降集中也取得类似收益。 [美股 S1 报告](2026-11-28-fq-us-1388-s1-report.md)

<a id="bbm"></a>

### 收益符号失衡反转 / fq_us K=17

**来源标注。** [SSRN 7460480 原文 PDF（Fattinger 等, 第 1 页）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7460480.pdf#page=1) / [BBM 指标定义 Eq.(1)–(2)（PDF p.11 / 正文 p.10 §2.3）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7460480.pdf#page=11) / [十分位主表 Table 1（PDF p.14 / 正文 p.13）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7460480.pdf#page=14) / [YAML 卡片](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7460480.yaml) / [全文文本](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/ssrn/7460480.txt)

**通俗直觉。** 有人觉得一只股“最近总是涨”，数的是红盘次数，没数涨得多不多。Felix Fattinger、Tobin Hanspal、Borys Koval 和 Alina Steshkova 的 SSRN 7460480《Binary Bias and Stock Returns》将这种符号偏差写成 BBM。原文美国股票市值加权十组的底组减顶组在 1963 年 6 月至 2023 年 12 月报告年化超额 12.31%、Sharpe 0.98，未扣费用（[PDF p.14 Table 1](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7460480.pdf#page=14)）。

**核心公式。** $r_{i,j}$ 是股 $i$ 窗口内从旧到新的第 $j$ 个日收益（定义见 [PDF p.11 Eq.(1)–(2)](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7460480.pdf#page=11)）。$\operatorname{sign}$ 只取涨、平、跌对应的 $+1,0,-1$，归一后的 $\tilde w_j$ 更重视近端。信号取负号，买近期涨跌符号较弱的股票。

$$
w_j=\exp(0.13(j-1)),\qquad
\tilde w_j=\frac{w_j}{\sum_{l\ \mathrm{valid}}w_l},\qquad
-\mathrm{BBM}_{i,t}=-\sum_{j\ \mathrm{valid}}\tilde w_j\,\operatorname{sign}(r_{i,j}).
$$

nofx 取最近 21 个交易日、至少 15 个有效收益，替换 12-1 动量。原合格池、逆波动限权、20 日调仓、成本和止损照常回放。

> **算例**：若窗口内每天收益都为正，归一权重之和为 1，故 $-\mathrm{BBM}=-1$。每天上涨多少不改变这个极端打分。

**如何防泄露测试。** 用已知日收益算分。安慰剂每期在同日合格股中随机置换分数，沿用相同调仓时钟和腿权重来匹配高轮动结构，实际佣金仍由每次成交决定。

**实测与归因。** Pre-D3 累计 $-11.3\%$，三名入围者中最高。D3 净收益 $-4.58\%$，较 `B_S20` 平均 $+0.98$ bps/期，下半为 $-3.13$ bps/期。D3 佣金 28,585 美元，基线为 11,407。它赢过所有 D3 随机样本，随机均值却为 $-15.91$ bps/期。D2 实测 $-50.10\%$ / Sharpe $-1.279$ / MaxDD $-52.00\%$，较基线 $-226.99$ bps/期，随机分位 0%。近期高波池的趋势环境与高换手是报告的机制解释，硬否决来自收益和回撤越过 D2 下限。 [美股 S1 报告](2026-11-28-fq-us-1388-s1-report.md)

<a id="closed-loop"></a>

### 闭环波动率控制 / fq_us K=18

**来源标注。** [arXiv 2603.01298 原文 PDF（Devanathan, Boyd 等, 2026, 第 1 页）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2026-04/2603.01298.pdf#page=1) / [控制律与 Algorithm 2（PDF p.5–6 §2.2 Eq.(5)–(7)）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2026-04/2603.01298.pdf#page=6) / [IVV 对照 Table 1（PDF p.9）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2026-04/2603.01298.pdf#page=9) / [YAML 卡片](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2603.01298.yaml) / [全文文本](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/arxiv/2603.01298.txt)

**通俗直觉。** 开环控波看路况发指令，闭环还看前面的指令有没有把车开得太猛。arXiv 2603.01298《Single-Asset Adaptive Leveraged Volatility Control》的作者包括 Nikhil Devanathan、Dylan Rueter、Stephen Boyd、Emmanuel Candès、Trevor Hastie、Mykel J. Kochenderfer、Arpit Apoorv、David Soronow 和 Igor Zamkovsky。论文 IVV 结果的闭环跟踪误差 0.4%，开环 2.3%，设 15% 目标、杠杆上限 1.5、计入 5 bps 价差（[PDF p.9 Table 1](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2026-04/2603.01298.pdf#page=9)）。nofx 用现有组合的代理收益、动态目标及 1 倍缩放上限。

**核心公式。** $k$ 是日序，$u_k$ 是未缩放的代理日收益，$\tilde u_k=w_{k-2}u_k$ 是按本地执行时钟缩放的代理收益。$v_k(x)$ 是做过初始化修正的指数加权二阶矩。$h$ 为半衰期，$\beta$ 为衰减率（闭环调节公式见 [PDF p.6 Eq.(5)–(7) 与 Algorithm 2](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2026-04/2603.01298.pdf#page=6)）。

$$
\beta=\exp(-\ln(2)/h),\qquad
v_k(x)=\frac{1-\beta}{1-\beta^k}\sum_{j=1}^k\beta^{k-j}x_j^2,\qquad
\sigma_k=\sqrt{v_k(u)},\quad\sigma_k^{\mathrm{ind}}=\sqrt{v_k(\tilde u)}.
$$

$$
e_k=\ln(\sigma_k^{\mathrm{ind}}/\sigma_k^{\mathrm{ref}}),\quad
\kappa_k=(1-\theta)\operatorname{clip}(-g e_k,-1,1)+\theta\kappa_{k-1},\quad
w_k=\operatorname{clip}(e^{\kappa_k}\sigma_k^{\mathrm{ref}}/\sigma_k,0,1).
$$

$\sigma_k^{\mathrm{ref}}$ 是 126 日波动的因果扩展中位数，$e_k$ 是当前波动相对目标的对数误差。$g=55$ 扩大反馈，$\theta=0.6$ 保留上期调整的惯性，$h=126$。`clip` 将输出卡在上下限。预热不足取 $w=1$，实现设有正分母下限。论文原指数按上一期权重，本地适配因代理收益及成交流程读取前两期权重。 [实现位置](../../scripts/backtest/fq_us_1388_train_screen.py)

> **算例**：若原风险和目标相同，上轮修正为零，已实现波动又正好达标，则 $e_k=0$、$\kappa_k=0$、$w_k=1$。若已实现波动偏高，$-g e_k$ 会压低仓位。

**如何防泄露测试。** 同一标的、动量、止损和调仓顺序，置换调仓点的真实缩放系数。保留系数分布，破坏大小仓位与行情的时序匹配，分别做 D3 40 抽、D2 100 抽。

**实测与归因。** 对 `VS_S20`，Pre-D3 为 $-36.8\%$ 对 $-46.1\%$，D3 为 $+14.80\%$ 对 $+7.46\%$，D2 为 $+97.49\%$ 对 $+92.61\%$。D3 胜 40/40 个置换，D2 分位 82%。D1 为 $-19.51\%$ 对 $-19.11\%$，D3 回撤 $-17.78\%$ 也略深于 `VS_S20` 的 $-17.06\%$。D3 对账本基线均值 $+11.93$ bps/期，$z=+1.650$，低于 2.9913。反馈时序有进一步研究价值，尚未达到替换当前对照的条件。 [美股 S1 报告](2026-11-28-fq-us-1388-s1-report.md)

<a id="review"></a>

## 8. 八项裁决、研究纪律与复现索引

<a id="scorecard"></a>

### 八项正式检验放在一起读

| 赛道 / K | 冻结假设 | 主比较净增量 | 有符号 $z$ / $z_K$ | 主安慰剂分位 | fail 的关键证据 | 原文 PDF 具体页与卡片 |
|---|---|---:|---:|---:|---|---|
| crypto_llm / 12 | 量价可信度 P20 | +0.0051R / 笔 | +0.180 / 2.8653 | 42.1% | 后段反向，删去正收益交易 | [SSRN 7270348（p.8 Eq.(5) / p.10 Eq.(14)–(18)）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7270348.pdf#page=8) / [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7270348.yaml) |
| fq_crypto / 17 | 单币历史自排名 | +2.84 bps / 日 | +0.546 / 2.9738 | 15.5% | 随机换排名更好，验证段为负 | [SSRN 7301919（p.8 §4.3 / p.10 Table 3）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7301919.pdf#page=8) / [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7301919.yaml) |
| fq_crypto / 18 | 三日叠仓 | -1.19 bps / 日 | -0.468 / 2.9913 | 48.5% | 消去锚点效应后无净增量 | [SSRN 7115197（p.13 §2.3 / p.18 Table 2）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115197.pdf#page=13) / [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7115197.yaml) |
| fq_crypto / 19 | 主流七币动量、减半 | -2.54 bps / 日 | -0.360 / 3.0078 | 99.5% | 赢随机多头、输系统基线，两段均负 | [SSRN 7115459（p.3 §3.2 / p.4 主表）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115459.pdf#page=3) / [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7115459.yaml) |
| fq_crypto / 20 | 小时 EG Copula | -1.58 bps / 日 | -0.200 / 3.0233 | 59.5% | 同时段配对优势衰减 | [arXiv 2305.06961（p.16 Eq.(38) / p.22 Table VI）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-06/2305.06961.pdf#page=16) / [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2305.06961.yaml) |
| fq_us / 16 | 腿内最大分散 | +7.66 bps / 期 | +0.666 / 2.9552 | 40.0% | D3 未胜随机分散 | [arXiv 2312.09707（p.9 Eq.(8) / p.11 Eq.(13)）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-12/2312.09707.pdf#page=9) / [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2312.09707.yaml) |
| fq_us / 17 | 符号失衡反转 | +0.98 bps / 期 | +0.047 / 2.9738 | 100.0% | D3 下半反向，D2 否决 | [SSRN 7460480（p.11 Eq.(1) / p.14 Table 1）](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7460480.pdf#page=11) / [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7460480.yaml) |
| fq_us / 18 | 闭环波控 | +11.93 bps / 期 | +1.650 / 2.9913 | 100.0% | 方向改善但 D3 未过强门槛 | [arXiv 2603.01298（p.6 Alg.2 / p.9 Table 1）](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2026-04/2603.01298.pdf#page=6) / [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2603.01298.yaml) |

![图5：美股多窗口收益、随机对照与八项 S1 统计门槛](assets/2026-11-30-papers-guide/fig5_us_s1_multiregime_and_z_gate.png)
> **【图片说明】**：左上为各窗口累计净收益，左下为 Sharpe，横轴依次为 Pre-D3、D3、D2、D1，线段只连接比较组。橙线 K=17 的 D2 为 -50.10%，绿色 K=18 在前三段收益与 Sharpe 均高于 `VS_S20`。右上每行蓝点为 $|z|$ 的位置，标签保留正负号，红竖线为相应强证据门槛 $z_K$，范围 2.8653 至 3.0233。右下是真实安慰剂的 bps/期直方图，D3 每格 40 抽，D2 每格 100 抽。橙线为实测，蓝虚线为随机均值。先看橙线越过多少随机值，再看右上相对于门槛的位置。

美股各格为累计净收益 / Sharpe，可和左图逐一对照。

| 组合 | Pre-D3 | D3 | D2 | D1 |
|---|---:|---:|---:|---:|
| `B_S20` | -54.36% / -0.575 | -8.55% / -0.035 | +86.87% / +0.723 | -32.53% / -0.745 |
| `VS_S20` | -46.06% / -0.519 | +7.46% / +0.117 | +92.61% / +0.836 | -19.11% / -0.619 |
| K=16 最大分散 | -20.56% / -0.178 | +5.68% / +0.095 | +153.95% / +1.100 | -10.66% / -0.304 |
| K=17 符号反转 | -11.29% / -0.147 | -4.58% / -0.037 | -50.10% / -1.279 | -9.89% / -0.380 |
| K=18 闭环控波 | -36.78% / -0.381 | +14.80% / +0.197 | +97.49% / +0.884 | -19.51% / -0.658 |

读这些结果时可以拆成四道题。第一，**数据当时可见吗**，复权价案例说明点时口径先于统计。第二，**比匹配随机好吗**，自排名和最大分散度回答了这一层。第三，**成本后赢过合适基线吗**，七币动量有多头相对价值，但输给多空基线。第四，**跨时段和部署池还能接受吗**，符号反转的 D2 否决和 LLM 队列反转是直接警报。

证据也要按档位读。实现通过一致性检查支持“实现正确”。多头防御可称“局部复现”，局部历史改善仍需通过正式增量筛选，才值得考虑在线模拟。八项均未达本轮 S1 晋级条件。新手最实用的习惯是把机制、对照、失败条件事先写在同一页，并保存失败和实际尝试次数。12 个加密训练变体、51 个美股预筛组合也是搜索历史，正式账本的八项是另一层计数。

<a id="side-confirm"></a>

### 从外部策略转向内部确认

11 月 29 日另立的内部研究改问系统自己的问题（不来自外部论文）。保留三日因子原有名额和风险预算，仅用一日因子确认边缘席位。备选按同日、同方向、相近 30 日波动一对一匹配，安慰剂匹配替换数量、随机换位。536 个配对收益日中，多头 $+1.31$ bps/日，周聚类 $z=+1.45$，胜 20/20 条路径，判 `screen_pass`。空头 $-0.57$ bps/日，胜 4/20，判 `fail`。多头进入前向影子观测，检查实际发布时间、资金与盘口可成交性。历史复用和小额订单下限仍限制推断。 [11 月 29 日内部研究](2026-11-29-fq-crypto-side-confirm-study.md) / [NAS 冻结输入归档 inputs.tgz](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-29-fq-side-confirm/inputs.tgz) / [NAS 回测结果 results.json](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-29-fq-side-confirm/results.json)

<a id="reproduce"></a>

### 证据定位与离线复现

论文作者、公式与原文数字定位至数据包 `paper_yamls_excerpt`，对应摘录的 `source_loc` 给出原文位置。实验数据由 `paired`、`s1_primary`、`placebo` 和美股原始抽样数组复核，归档报告保存冻结哈希、执行口径和研究处置。本文整理证据并重绘图表。仓内链接与 NAS 链接分别直达本地代码和 NAS 原文档案，独立 HTML 包含正文、公式、图表和说明。 [机器数据及论文摘录](assets/2026-11-30-papers-guide/research_data_bundle.json)

**来源标注。** 下表所有 NAS 直链默认对应挂载目录 `/Volumes/homes/liz/nofx_data`（若本机仅挂载共享 `home`，将链接前缀改为 `/Volumes/home/nofx_data` 即可）；在浏览器或 Orca 中点击带 `#page=N` 的 PDF 链接可直接跳至该公式或结果所在页。

| 论文 / 资料 | 用途与章节点 | NAS 原文 PDF 具体位置 | NAS 卡片 / 全文 |
|---|---|---|---|
| SSRN 7270348《Trust-Aware Cooperative Multi-Agent Trading...》 | 第 3 章 LLM 门控 (`crypto_llm K=12`) | [p.8 Eq.(5)–(7)](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7270348.pdf#page=8) / [p.10 Eq.(14)–(18)](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7270348.pdf#page=10) / [p.15 Table 1](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7270348.pdf#page=15) | [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7270348.yaml) / [全文](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/ssrn/7270348.txt) |
| SSRN 7301919《Every Asset Its Own Benchmark...》 | 第 4 章自排名 (`fq_crypto K=17`) | [p.8 §4.3 排名](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7301919.pdf#page=8) / [p.10 Table 3](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7301919.pdf#page=10) | [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7301919.yaml) / [全文](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/ssrn/7301919.txt) |
| SSRN 7115197《From Predictability to Tradability...》 | 第 4 章三日叠仓 (`fq_crypto K=18`) | [p.13 §2.3 分批](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115197.pdf#page=13) / [p.18 Table 2](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115197.pdf#page=18) | [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7115197.yaml) / [全文](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/ssrn/7115197.txt) |
| SSRN 7115459《Risk-Managed Time-Series Momentum in Crypto Majors...》 | 第 5 章 `T01–T03` 及 `fq_crypto K=19` | [p.1 摘要](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115459.pdf#page=1) / [p.3 §3.2 信号](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115459.pdf#page=3) / [p.4 主表](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7115459.pdf#page=4) | [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7115459.yaml) / [全文](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/ssrn/7115459.txt) |
| arXiv 2305.06961《Copula-Based Trading of Cointegrated Cryptocurrency Pairs》 | 第 5 章 `T11–T12` 及 `fq_crypto K=20` | [p.16 Eq.(38)–(39)](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-06/2305.06961.pdf#page=16) / [p.17 Table III–IV](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-06/2305.06961.pdf#page=17) / [p.22 Table VI](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-06/2305.06961.pdf#page=22) | [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2305.06961.yaml) / [全文](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/arxiv/2305.06961.txt) |
| arXiv 2303.02613《On Data-Driven Drawdown Control with Restart Mechanism...》 | 第 5 章训练变体 `T04` | [p.4 §3.3 Eq.(3)–(4)](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2024-01/2303.02613.pdf#page=4) | [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2303.02613.yaml) / [全文](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/arxiv/2303.02613.txt) |
| arXiv 1904.00890《Momentum and liquidity in cryptocurrencies》 | 第 5 章训练变体 `T05–T07` | [p.3 Eq.(1)–(2)](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2019-04/1904.00890.pdf#page=3) / [p.4 Tablica 1](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2019-04/1904.00890.pdf#page=4) | [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/1904.00890.yaml) / [全文](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/arxiv/1904.00890.txt) |
| arXiv 2604.00415《Dynamic Weight Optimization for Double Linear Policy...》 | 第 5 章训练变体 `T08` | [p.2 Eq.(1)](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2026-08/2604.00415.pdf#page=2) / [p.4 Alg.2](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2026-08/2604.00415.pdf#page=4) | [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2604.00415.yaml) / [全文](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/arxiv/2604.00415.txt) |
| arXiv 2408.11739《Network-based diversification of stock and cryptocurrency...》 | 第 5 章训练变体 `T09–T10` | [p.9–10 Eq.(8),(10)](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2025-04/2408.11739.pdf#page=9) | [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2408.11739.yaml) / [全文](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/arxiv/2408.11739.txt) |
| SSRN 7498983《Execution-Aware Alpha Mining...》 | 第 6 章避坑：拆股复权低价偏差 | [p.4 §2.2 DSL](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7498983.pdf#page=4) / [p.7 Table 2](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7498983.pdf#page=7) | [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7498983.yaml) / [全文](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/ssrn/7498983.txt) |
| SSRN 7318318 / arXiv 2101.01006 / arXiv 2609.07946 | 第 6 章 Track 2 美股 ETF 对照 | [7318318 p.11](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7318318.pdf#page=11) / [2101.01006 p.8](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-01/2101.01006.pdf#page=8) / [2609.07946 p.8](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2026-09/2609.07946.pdf#page=8) | [7318318](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7318318.yaml) / [2101.01006](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2101.01006.yaml) / [2609.07946](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2609.07946.yaml) |
| arXiv 2312.09707《A return-diversification approach to portfolio selection》 | 第 7 章腿内最大分散 (`fq_us K=16`) | [p.9–10 Eq.(8),(10)](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-12/2312.09707.pdf#page=9) / [p.11 Eq.(13)](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2023-12/2312.09707.pdf#page=11) | [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2312.09707.yaml) / [全文](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/arxiv/2312.09707.txt) |
| SSRN 7460480《Binary Bias and Stock Returns》 | 第 7 章符号失衡反转 (`fq_us K=17`) | [p.11 Eq.(1)–(2)](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7460480.pdf#page=11) / [p.14 Table 1](file:///Volumes/homes/liz/nofx_data/papers/ssrn-fen/7460480.pdf#page=14) | [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7460480.yaml) / [全文](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/ssrn/7460480.txt) |
| arXiv 2603.01298《Single-Asset Adaptive Leveraged Volatility Control》 | 第 7 章闭环波动率控制 (`fq_us K=18`) | [p.6 Eq.(5)–(7), Alg.2](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2026-04/2603.01298.pdf#page=6) / [p.9 Table 1](file:///Volumes/homes/liz/nofx_data/papers/q-fin-archive/2026-04/2603.01298.pdf#page=9) | [YAML](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2603.01298.yaml) / [全文](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/fulltext/arxiv/2603.01298.txt) |
| NAS 方法论与加密延伸基础库（4 篇参考） | 第 1、4 章方法与资金费背景 | [DSR](file:///Volumes/homes/liz/nofx_data/papers/05-%E7%A0%94%E7%A9%B6%E5%8F%AF%E9%9D%A0%E6%80%A7/DeflatedSharpeRatio-2014-Bailey-LopezDePrado.pdf#page=1) / [HLZ](file:///Volumes/homes/liz/nofx_data/papers/05-%E7%A0%94%E7%A9%B6%E5%8F%AF%E9%9D%A0%E6%80%A7/Harvey-Liu-Zhu-%E6%88%AA%E9%9D%A2%E9%A2%84%E6%9C%9F%E6%94%B6%E7%9B%8A%E5%A4%9A%E9%87%8D%E6%A3%80%E9%AA%8C-2014-NBER-w20592.pdf#page=1) / [PBO](file:///Volumes/homes/liz/nofx_data/papers/05-%E7%A0%94%E7%A9%B6%E5%8F%AF%E9%9D%A0%E6%80%A7/ProbabilityOfBacktestOverfitting-2017-Bailey-etal.pdf#page=1) / [Funding](file:///Volumes/homes/liz/nofx_data/papers/06-%E5%8A%A0%E5%AF%86%E5%B8%82%E5%9C%BA/DesigningFundingRates-%E8%B5%84%E9%87%91%E8%B4%B9%E7%8E%87%E8%AE%BE%E8%AE%A1-2025-arXiv-2506.08573.pdf#page=1) | [NAS 论文库导览 README](file:///Volumes/homes/liz/nofx_data/papers/README.md) |

| 工作 | 仓内与 NAS 证据 |
|---|---|
| 审读与适配 | [S0 盘点](2026-11-26-yaml-corpus-triage.md) / [加密深读](2026-11-27-crypto-108-yaml-deep-audit.md) / [美股深读](2026-11-28-us-1388-yaml-deep-audit.md) / [NAS audit_108](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/audit_108/audit_108_merged.json) / [NAS audit_1388](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/audit_1388/audit_1388_merged.json) |
| LLM 门控与删单 | [预注册](2026-11-26-crypto-llm-credibility-gate-s1-prereg.md) / [报告](2026-11-26-crypto-llm-credibility-gate-s1-report.md) / [研究入口](../../scripts/backtest/crypto_llm_credibility_gate_study.py) / [NAS 结果](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-26-crypto-llm-credibility-gate-s1/results.json) |
| 加密自排名与叠仓 | [预注册](2026-11-26-fq-crypto-yaml-tsrank-tranche-s1-prereg.md) / [报告](2026-11-26-fq-crypto-yaml-s1-report.md) / [研究入口](../../scripts/backtest/fq_crypto_yaml_s1_study.py) / [NAS 结果](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-26-fq-crypto-yaml-s1/results.json) |
| 加密训练选拔与样本外 | [预注册](2026-11-27-fq-crypto-108-winners-s1-prereg.md) / [报告](2026-11-27-fq-crypto-108-s1-report.md) / [训练入口](../../scripts/backtest/fq_crypto_108_train_screen.py) / [S1 入口](../../scripts/backtest/fq_crypto_108_s1_study.py) / [NAS 训练](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-27-crypto-108-train-screen/results.json) / [NAS S1](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-27-fq-crypto-108-s1/results.json) |
| 美股预筛、三个窗口与成本 | [预注册](2026-11-28-fq-us-1388-winners-s1-prereg.md) / [报告](2026-11-28-fq-us-1388-s1-report.md) / [预筛入口](../../scripts/backtest/fq_us_1388_train_screen.py) / [S1 入口](../../scripts/backtest/fq_us_1388_s1_study.py) / [NAS Pre-D3](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-28-us-1388-train-screen/pre_d3_screen_results.json) / [NAS S1](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-28-fq-us-1388-s1/final_s1_report.json) |
| 实现及系统历史 | [引擎](../../scripts/backtest/nt_engine.py) / [增量统计](../../scripts/backtest/incremental_filter.py) / [系统架构](../architecture/README.zh-CN.md) / [研究记录](quant-research-log.html) |

在仓库根目录用本地依赖重建五张图和 HTML。

~~~sh
.venv/bin/python docs/research/assets/2026-11-30-papers-guide/generate_figures.py
node docs/research/assets/2026-11-30-papers-guide/build_html.mjs
~~~

重跑原始 S1 需要各报告所列的冻结行情、因子工件或只读成交快照。研究入口可以省略写账本开关。今日默认数据会随市场和因子滚动变化，先核对原报告的 SHA-256、截断日与输出目录，再做数值对账。
