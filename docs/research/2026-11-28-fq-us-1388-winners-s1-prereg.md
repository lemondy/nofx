# 1,388 份洁净美股/股票 YAML 筛选优胜 Top 3 假设 `fq_us` S1 冻结预注册（`K=16, 17, 18`）

- **日期**：`2026-11-28`
- **Track / K 值分配**：`fq_us`（当前账本已记至 `K=15`，本轮严格顺序占号 **`K=16, 17, 18`**）
- **统一回测引擎**：[`scripts/backtest/nt_engine.py`](file:///Users/zhangyun/workspace/nofx/scripts/backtest/nt_engine.py)（`NautilusTrader 1.222.0` + `QuantStats 0.0.86`），`market="us"`，`execution="next_open"`，`commission=0.0010`（单边 10 bps），`slippage=0.0`，`CarryConfig(market="us", us_short_borrow_annual=0.005, us_margin_finance_annual=0.05)`，`periods_per_year=252`
- **冻结数据输入与 SHA-256 校验（`allow_input_drift=False`）**：
  - `D3`（主验证全样本）：`2e621c842446cb82ddb1f6dd8744b333bacd8817f0e6ef4ff39543a8f9fc4814`（S&P 500 `499` 标的，`2011-11-04..2026-11-03`，253 日预热后 `175` 期）
  - `D2`（可部署否决盘）：`5bd711af9dbeef6d2131005aea89a5fc65897e3d47485145bd3868448d3e8042`（`bStock 90` `101` 标的，`2020-11-04..2026-11-03`，253 日预热后 `62` 期）
  - `D1`（GFC 压力参考）：`46ec51b880a7a8cc724c71be3650f19e6d4e1880e3c05fc0710c4bfdef44a256`（`446` 标的，`2005-01-03..2011-06-30`，253 日预热后 `69` 期）
- **零泄露与前置选池依据**：全部候选均由 Phase A 1,388 份 YAML 全量审计（[`2026-11-28-us-1388-yaml-deep-audit.md`](file:///Users/zhangyun/workspace/nofx/docs/research/2026-11-28-us-1388-yaml-deep-audit.md)）及严格锁定在 `1998-01-01..2012-10-31` 的 pre-`D3` 离线筛选（[`fq_us_1388_train_screen.py`](file:///Users/zhangyun/workspace/nofx/scripts/backtest/fq_us_1388_train_screen.py)）选定，预注册提交前未在 `D3` 或 `D2` 上预览任何收益或 IC；此外，针对 `ssrn/7498983` 中 `delta(close, 1)` 相比百分比收益率 `pct_change` 的异常高收益，已通过纯 `-close` 对照组实证确认源于向后拆股复权导致的名义低价泄漏，故予以排除。

---

## 1. 冻结基线与活跃 S2 冠军对照

1. **账本基线 `B_S20`（`mom_ls_invvol_v1 + S20`）**：`close[t-21]/close[t-252]-1`、`close >= $5`、`med20dvol >= $10M`、Top/Bottom `20%` 组内 `_capped_invvol(vol30, 0.5, 0.10)`、每 `20` 交易日调仓、`next_open` 执行、双边 `20%` 保护性止损（`long_stop_pct=0.20, short_stop_pct=0.20`）。
2. **在研 S2 对照组 `VS_S20`（`B_volscale + S20`）**：在 `B_S20` 基础上叠加严格因果 `126d` 扩展中位数 Barroso 波动率缩放 `k_t = clip(median_{>=252d}(sigma_126) / sigma_126, 0, 1)`。全部 3 个候选组除向 `B_S20` 进行主配对检验外，**必须同时报告相对 `VS_S20` 的配对统计量**。

---

## 2. 本轮预注册检验的 3 个正交候选（零参数回改）

### H1 (`fq_us K=16`, Type `E`)：`fq-us-drvol0-vs-v1` —— `DRvol0` 最大分散度凸优化腿内权重叠加 `VS_S20`
- **文献来源**：[`arxiv/2312.09707.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2312.09707.yaml)（Schaible 等价凸规划 Eq.(10)）。
- **Pre-`D3` 筛查证据（`2000-02..2012-10`, 159 期）**：相对 `B_S20` 年化夏普从 `-0.575` 提升至 `-0.178`（累计 `-54.4% -> -20.6%`，MaxDD `-59.3% -> -29.3%`），配对超额 **`+33.4 bps/期`**（`h1=+35.9, h2=+30.9`, **`z=+2.23`**），成交笔数由 `23,706` 降至 `10,302`；相对 `VS_S20` 配对超额 **`+23.9 bps/期`**（`z=+1.91`）。
- **冻结规则（零自由参数）**：保留 `VS_S20` 的 `12-1` 动量选股（Top/Bottom `20%`）、`k_t` 波动率缩放与 `S20` 止损；仅将多空各腿内部 `_capped_invvol` 替换为过去 `252` 日 Ledoit-Wolf 收缩协方差上的 Schaible 最大分散度权重 `y* = argmin_{y>=0} y^T Sigma_t y` s.t. `sum y_i sigma_{i,t} = 1`，归一化至单腿总权重 `0.50` 并投影至单股上限 `<= 0.10`（仅当某腿满足 `>=126` 日共同历史样本不足 `5` 只时退回 `_capped_invvol`）。同步运行未缩放 `DRvol0_B` 作为不耗 `K` 的单因子消融参考。
- **匹配安慰剂对照（`D3` 40 次 / `D2` 100 次）**：在完全相同的每日 `longs`/`shorts` 选股与 `VS_S20` 缩放系数 `k_t` 上，对各腿权重抽样 `Uniform Dirichlet(1,...,1)` 并经完全相同的 `project_simplex_capped(0.50, 0.10)` 投影（检验收益是否真正源于协方差相关结构而非任意分散分布）。

### H2 (`fq_us K=17`, Type `E`)：`fq-us-negbbm-reversal-v1` —— 月度近期日收益符号失衡 `-BBM` 纯 OHLCV 截面信号
- **文献来源**：[`ssrn/7460480.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7460480.yaml)（Binary Bias Measure Eq.(1)-(2), `delta=0.13`）。
- **Pre-`D3` 筛查证据（`2000-02..2012-10`, 159 期）**：在所有缩放不变规则中取得最高累计收益（`-11.3%` vs `B_S20 -54.4%`）、最高 Sharpe（`-0.147` vs `-0.575`）与最低 MaxDD（`-23.9%` vs `-59.3%`），且在扣除 3 倍交易佣金（`$25,845` vs `$8,456`）后仍实现 **`+38.3 bps/期`**（`h1=+36.9, h2=+39.7`, `z=+1.38`）。仅需 `21` 交易日符号特征，在 `D1/D2/D3` 零预热期损失。
- **冻结规则（零自由参数）**：在 `B_S20` 相同的 `close >= $5`、`med20dvol >= $10M` 合格池与 20 日调仓时钟下，将排序信号替换为过去 `21` 个交易日因果指数加权符号和的负值 `-BBM_{i,t} = -sum_{j=1}^{21} tilde_w_j * sign(r_{i,j})`（`w_j = exp(0.13*(j-1))`，至少 `15` 个有效日收益），Top/Bottom `20%` 腿内 `_capped_invvol(vol30, 0.5, 0.10)` + `S20` 止损。同步记录 `negBBM_VS` 与 `Mom_plus_negBBM_VS` 作为不耗 `K` 的扩展消融参考。
- **匹配安慰剂对照（`D3` 40 次 / `D2` 100 次）**：在每个调仓日对全市场合格股随机置换排序分数并按相同 Top/Bottom `20%` + `_capped_invvol` + `S20` 构建组合，精确匹配同流动性池、高换手月频轮动结构与交易成本负担。

### H3 (`fq_us K=18`, Type `C`)：`fq-us-closedloop-volctrl-v1` —— 闭环比例反馈自适应波动率暴露控制
- **文献来源**：[`arxiv/2603.01298.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2603.01298.yaml)（Closed-Loop Adaptive Volatility Control）。
- **Pre-`D3` 筛查证据（`2000-02..2012-10`, 159 期）**：相对 `B_S20` 实现 **`+19.1 bps/期`**（`h1=+18.5, h2=+19.7`, **`z=+2.03`**）；相对开环 `VS_S20`（`K=4` Barroso 波动率缩放）仍实现 **`+9.7 bps/期`**（**`z=+1.66`**），在几乎零额外成交笔数（`23,737` vs `23,711`）下将 Sharpe 从 `-0.519` 改善至 `-0.381`、MaxDD 从 `-51.6%` 改善至 `-43.6%`。
- **冻结规则（零自由参数）**：固定原论文推荐参数 `(h=126, g=55, theta=0.6, kappa in [-1, 1])`，在 `B_S20` 未缩放日度代理收益 `u_t` 上因果递推实现误差 `e_k = ln(sigma_ind_k / sigma_ref_k)`（目标波动率锚定 `VS_S20` 同口径因果扩展中位数 `sigma_ref`，在预热 `< 252d` 时置 `k_t = 1.0`），输出缩放因子 `k_t = clip(exp(kappa_t) * sigma_ref_k / sigma_k, 0.0, 1.0)`，与 `S20` 止损同口径执行。
- **匹配安慰剂对照（`D3` 40 次 / `D2` 100 次）**：在 `>= 252d` 后对真实闭环序列 `{k_t}` 在调仓日之间随机无放回重排（仅打乱闭环反馈时序、严格保留相同总平均敞口与分散度）。

---

## 3. 冻结裁决门槛（运行后禁止修改）

按 `scripts/backtest/incremental_filter.py` `z_threshold(K)`：
- **`K=16` (`DRvol0_VS`)**：`z_threshold = 2.9552`
- **`K=17` (`negBBM_S20`)**：`z_threshold = 2.9738`
- **`K=18` (`ClosedLoop_S20`)**：`z_threshold = 2.9913`

判定逻辑（与 `K=14/15` 保持一致）：
1. **D3 主通过条件**：相对 `B_S20` 配对期收益 **`z_stat >= z_threshold(K)`**、**`half1_delta_bps > 0` 且 `half2_delta_bps > 0`**、且 **`D3` 匹配安慰剂分位 `>= 0.90`**。
2. **D2 可部署否决条件**：`d2_delta_bps >= -20.0` 且 `(d2_mdd_cand - d2_mdd_base) >= -0.10`（回撤不得恶化超 10 个百分点）。
3. **最终裁决档位**：
   - 若通过 (1) 与 (2)，且 `D2` 达显著正贡献或 `D2` 安慰剂分位 `>= 0.90` -> **`strong`**；
   - 若通过 (1) 与 (2) -> **`screen_pass`**；
   - 否则 -> **`fail`**。
4. **S2 接替硬约束**：即使通过上述检验，若相对当前活跃 S2 对照组 `VS_S20` 为显著负超额或劣化 MaxDD，仍不得替代 `VS_S20` 晋级 S2。
