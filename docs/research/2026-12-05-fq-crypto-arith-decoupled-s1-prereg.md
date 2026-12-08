# fq_crypto 实盘结构优化 S1 离线筛选预注册（2026-12-05）

- **研究线（track）：** `fq_crypto`（阶段：`S1`，变更类型：`E`）
- **账本起始 K / 本轮占用 K：** 既有最新账本为 `K=22`（`fq-crypto-short-h1-boundary-confirm-v1`）；本轮三臂顺序记账为 **`K=23, 24, 25`**
- **Bonferroni 显著性门槛（双侧 α=0.05）：**
  - `K=23`: `z_23 = 3.065383`
  - `K=24`: `z_24 = 3.078088`
  - `K=25`: `z_25 = 3.090232`
- **评估前冻结声明：** 本文档在任何新臂收益、因子筛选结果或组合回测指标计算前冻结写入。跑完后不回改阈值、切分或判定规则；失败臂如实落账 `data/evolution/ledger.jsonl`。`scripts/factor_mining/evaluate.py` 保持绝对只读不动。

---

## 1. 冻结输入与执行基线（S0）

- **冻结源码与矿池指纹：**
  - `scripts/factor_mining/evaluate.py`: `78f7012946777010a3f7a73517bf90225352aea3b5005527843e186bde3a5454`
  - `scripts/factor_mining/expr.py`: `6841170233e1d3bb2d9fe3770d6260ffa9bad486ac7aed732d91f1b409d5df68`
  - `data/factor_mining/crypto/zoo.json`: `1b61f24f0fce0988035b026ae09b3db0bd4ab16c49d212317c1c7ae6ff340901`
  - `data/factor_mining/crypto/ensemble.json`: `7ab24aa34717377f9e7350529d964cb82e2315c0c5f2c6a5aa856da9b423ce81`（当前生效 `h=3` 因子：`['f_065224d7']`）
- **数据面板与切分（零前瞻，严格沿用 `panel.make_splits(h=3)` 隔离带切分）：**
  - 资产池：`data/factor_mining/crypto` 核心面板（`100` 币、`2019-09-08..2026-12-03` 日线 OHLCV 与资金费率）。
  - `train`：`2022-06-08 .. 2025-06-01`（`1090` 天，仅供 `H3` 训练期因果筛选，与 `val` 间留 `h+1` 隔离期，绝不触碰 `val` / `holdout`）
  - `val`：`2025-06-07 .. 2026-06-01`（`360` 天）
  - `holdout`：`2026-06-07 .. 2026-12-03`（`180` 天，与 `val` 间留 `h+1` 隔离期，严格样本外前向验证）
- **回测执行与成本口径（严格统一 `scripts/backtest/nt_engine.py`）：**
  - 引擎：`NautilusTrader 1.222.0` + `QuantStats 0.0.86`（`execution="next_open"`, `initial_capital=100_000.0`, `periods_per_year=365`）
  - 交易成本：单边手续费 `5bp`（`0.0005`）+ 滑点 `3bp`（`0.0003`）；资金费使用 `panels.fields['funding']` 日均结算率按 8h × 3 次计提，缺失日补 `1bp/8h`
  - 风控：双侧固定盘中 `STOP_MARKET ±20%`（`PortfolioRiskOverlay(long_stop_pct=0.20, short_stop_pct=0.20)`，关闭 `vol_adaptive_stop` 与 2026-11-20 消融基线一致），每 3 日整调
- **基线 `B` 定义：**
  - 使用冻结 `ensemble.json` 生效的 `h=3` 因子集在 `panels` 上因果打分 + `quant_targets._rule('crypto')`（前后 20% 五分位，30 日 `1/σ` 逆波加权、单币上限 `0.10`、空头剔除 7 日涨幅前 10% 与上市 `<90d`）+ Go `regime_tilt`（`BTCUSDT` 日线 `EMA20/EMA50` 趋势判定：牛市最多 20 多 / 10 空，熊市最多 20 空 / 10 多且空头采用 `1/σ²`，震荡对称）。
- **S0 实现核对门槛：**
  - 校验基线选股权重与 `quant_targets.build_targets` + `_apply_go_regime_tilt` 逐日精度一致（`<= 1e-6`）；验证 `H3` 选择器绝不读取 `train_end`（`2025-06-01`）之后任何数据。

---

## 2. 三个预登记假设（均只改核心变量，严格配对与安慰剂检验）

### 假设 H1（`K=23`，`idea_id = fq-crypto-conc-bearcap-v1`，E 类）— 集中持仓 + 熊市空头上限
- **改善机制：** 实盘 500 USDT 环境下 20–27 币分散导致 `BTCUSDT/ETHUSDT` 频繁被 `MIN_NOTIONAL` 踢出且微调失效；同时熊市 `regime_tilt` 将空头从 50% 放大至 63%–67%，集中暴露于高波山寨逼空尾险。在完全复用 `B` 因子排序、波动率过滤与牛市 2:1 多头倾斜的前提下：(1) 熊市空头上限限制为 `≤ 50%`（转为 50% 空 / 50% 多对称）；(2) 每侧只保留因子排名前 `MaxPositionsPerSide = 8` 只并等比例重归一该侧总预算。
- **安慰剂对照（`N = 200`）：** 同日同侧从 `B` 的有效候选集内按相同留存数量随机抽 8 只重归一，且在熊市同设 `50%` 空头上限，检验因子排名截尾集中本身（而非仅仅降低仓位数与熊市去空）是否具有增量。

### 假设 H2（`K=24`，`idea_id = fq-crypto-decoupled-long-r21-v1`，E 类）— 多空解耦（大流动性 21 日趋势多头 + 原保护空头）
- **改善机制：** 现有 `h=3` 反转/低波因子在多头侧长期跑输甚至亏损（2026-11-29 隔离测试中独立多腿两段合计 `-21.79%`）。完全保留 `B` 每日**空头腿精确权重与每日多头总预算 `longGross`**，仅将多头选币解耦为：近 20 日成交额（`ADV20`）不低于截面中位数、且上市 `≥ 90d` 币池中 21 日价格动量（`close[t]/close[t-21] - 1`）最高的前 8 只，按 `1/σ30` 配权。
- **安慰剂对照（`N = 200`）：** 保留完全相同的 `B` 空头腿与 `longGross`，在同日相同大流动性合格多头候选池中随机等概率抽取相同数量币种并按 `1/σ30` 配权。

### 假设 H3（`K=25`，`idea_id = fq-crypto-arith-convexity-selector-v1`，E 类）— 纯训练期算术净夏普 + 尾部凸性惩罚准入重构
- **改善机制：** 在**不改冻结 `evaluate.py`**的前提下，利用 `scripts/factor_mining/arith_selector.py` 对 `zoo.json` `h=3` 所有已通过训练期 RankIC 门槛的因子（一视同仁包含 `accepted` 与 `candidate`，仅排序前 `pool_limit=200` 的 `train.ls_sharpe`，**严格只切片 `t <= 2025-06-01` 训练期**）重算扣费+资金费后算术净收益，筛选满足：`train_net_sharpe >= 0.50`、`train_sortino >= 0.60`、`train_cvar5 >= -0.12`，按 `train_sortino` 降序并以训练期月度净收益相关 `< 0.50` 去重取最多 8 只等权合成，替换 `B` 的 `ensemble.json` 因子集，其余组合规则与 `B` 完全一致。（若训练期筛得 0 个通过，则诚实记 `H3 = fail` 并记账。）
- **安慰剂对照（`N = 200`）：** 从同一个 `h=3` 训练期候选池中随机等概率抽取与 `H3` 入选因子数相同的因子集合等权合成（若入选为 0 个则不跑无效安慰剂、直接锁定 `fail`）。

---

## 3. 主指标、统计检验与判定规则（跑完前冻结）

- **主检验统计量：** 每臂与基线 `B` 在 `val`（`2025-06-07..2026-06-01`）+ `holdout`（`2026-06-07..2026-12-03`）拼接的每日净收益率差 `Δ_t = r_{cand,t} - r_{B,t}`，按自然周（`ISO year-week`）聚类计算标准误 `SE_week` 与统计量 `z = mean(Δ) / SE_week`。
- **判定门槛：**
  - **`strong`**：`z >= z_K` 且 `mean(Δ_val) > 0` 且 `mean(Δ_holdout) > 0` 且 `placebo_pct >= 0.90`（`N=200`）；
  - **`screen_pass`**：`z >= 1.0` 且 `mean(Δ_val) > 0` 且 `mean(Δ_holdout) > 0` 且 `placebo_pct >= 0.90`；
  - **`fewer_trades`**：`z >= 1.0` 且 `mean(Δ_val) > 0` 且 `mean(Δ_holdout) > 0` 且 `placebo_pct < 0.90`；
  - **`fail`**：其余情况（包括 `z < 1.0`、`val` 或 `holdout` 任一段为负、或训练期无合格因子）。
- **已知偏差与限制声明：**
  - 核心 100 币历史面板包含现存头部与近两年活跃币，存在一定币种生命周期偏差，但 `B` 与 `H1/H2/H3` 共享完全同一份 `panels`、`carry`、`NautilusTrader` 撮合与起止日期，增量配对公平。
  - 若三臂全部或部分未通过，均如实记入 `data/evolution/ledger.jsonl` 与研究日志，绝不将失败候选推入线上实盘规则。
