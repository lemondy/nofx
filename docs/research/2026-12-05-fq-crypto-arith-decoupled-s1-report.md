# fq_crypto 实盘结构优化 S1 离线验证报告（K=23, 24, 25）

- **日期：** `2026-12-05`
- **研究线（track）：** `fq_crypto`（阶段：`S1`，变更类型：`E`）
- **绑定预注册：** [2026-12-05-fq-crypto-arith-decoupled-s1-prereg.md](file:///Users/zhangyun/workspace/nofx/docs/research/2026-12-05-fq-crypto-arith-decoupled-s1-prereg.md)（`PREREG_SHA256 = f0b09e56e432d5069c11f88e0065b49fbf5f5a5371bc14129867c0130af0d2a3`）
- **研究脚本：** [fq_crypto_arith_decoupled_s1_study.py](file:///Users/zhangyun/workspace/nofx/scripts/backtest/fq_crypto_arith_decoupled_s1_study.py)（[test_fq_crypto_arith_decoupled_s1_study.py](file:///Users/zhangyun/workspace/nofx/scripts/backtest/tests/test_fq_crypto_arith_decoupled_s1_study.py)）
- **纯训练期选因器：** [arith_selector.py](file:///Users/zhangyun/workspace/nofx/scripts/factor_mining/arith_selector.py)（[test_arith_selector.py](file:///Users/zhangyun/workspace/nofx/scripts/factor_mining/tests/test_arith_selector.py)）
- **原始结果 JSON：** [2026-12-05-fq-crypto-arith-decoupled-s1.json](file:///Users/zhangyun/workspace/nofx/data/research/2026-12-05-fq-crypto-arith-decoupled-s1.json)（`result_sha256 = 434e55c4b18e9f73374912c33546c90b253edcf969ea01773c5bacd306336b2f`）
- **账本记录：** [ledger.jsonl](file:///Users/zhangyun/workspace/nofx/data/evolution/ledger.jsonl)（`fq_crypto K=23, 24, 25`）
- **回测引擎与执行：** `nautilus_trader 1.222.0` + `QuantStats 0.0.86`（`execution="next_open"`, `initial_capital=100_000.0`, `periods_per_year=365`，单边佣金 `5bp` + 滑点 `3bp`，8h 资金费，双侧固定 `±20%` 止损）
- **不变边界声明：** `scripts/factor_mining/evaluate.py` 全程未改动（冻结 SHA256 `78f7012946777010a3f7a73517bf90225352aea3b5005527843e186bde3a5454`）；`data/data.db` 实盘与模拟盘策略配置未改动。

---

## 1. 执行命令与样本划分

```bash
.venv/bin/python -m scripts.backtest.fq_crypto_arith_decoupled_s1_study --placebo 200 --workers 6 --write-ledger
```

- **总耗时：** `635.1s`（主对照 `B/H1/H2/H3` `9.7s`，安慰剂 `600/600` 次抽样全部完成并成功落账）。
- **冻结数据切分（`100` 币核心面板，保留 `h+1` 隔离带）：**
  - `train`：`2022-06-08 .. 2025-06-01`（`1090` 日，仅供 `H3` 因果算术选因，绝不接触 `val`/`holdout`）
  - `val`：`2025-06-07 .. 2026-06-01`（`360` 日）
  - `holdout`：`2026-06-07 .. 2026-12-03`（`180` 日）
  - `val + holdout` 有效配对日收益：`n_days = 538`（`periods = 539`）。

---

## 2. 组合表现总览（NautilusTrader 1.222.0）

| 组别 | 说明 | val 收益 / SR / MaxDD | holdout 收益 / SR / MaxDD | 合并收益 / CAGR / SR / Sortino / MaxDD / Vol | 佣金 / 资金费 | 成交 / 止损 |
|---|---|---|---|---|---|---|
| **B（基线）** | `f_065224d7` 3日五分位多空 + `regime_tilt` | `-5.12%` / `-0.075` / `-25.79%` | `+2.28%` / `+0.308` / `-12.40%` | `-2.95%` / `-2.01%` / `+0.050` / `+0.070` / `-26.47%` / `25.75%` | `$5,165.31` / `$3,054.85` | `5,474` / `285` |
| **H1（K=23）** | 集中 Top-8/侧 + 熊市空头上限 `≤50%` | `+4.29%` / `+0.301` / `-25.46%` | `-11.62%` / `-0.805` / `-14.40%` | `-7.83%` / `-5.38%` / `-0.107` / `-0.146` / `-25.46%` / `24.23%` | `$5,626.15` / `$3,231.06` | `3,577` / `221` |
| **H2（K=24）** | 多腿解耦（`ADV20≥中位` + `r21` Top-8）+ B 空腿 | `-20.02%` / `-0.546` / `-36.16%` | `-13.41%` / `-0.684` / `-24.15%` | `-30.74%` / `-22.06%` / `-0.594` / `-0.774` / `-41.74%` / `32.80%` | `$6,344.09` / `$1,808.13` | `4,406` / `279` |
| **H3（K=25）** | 纯训练期算术 `NetSharpe/Sortino/CVaR5` 选因 | `-35.87%` / `-2.127` / `-42.89%` | `+3.96%` / `+0.542` / `-8.12%` | `-33.33%` / `-24.05%` / `-1.322` / `-1.748` / `-46.25%` / `19.38%` | `$3,764.96` / `$2,836.93` | `5,438` / `283` |

---

## 3. 预注册配对检验、安慰剂对照与账本结论

判定规则沿用 `ltw._compute_s1_verdict`（周聚类 `z_week`，`N=200` 随机对照分位 `placebo_pct`，要求 `z_week >= 1.0` 且 `val > 0` 且 `holdout > 0` 且 `placebo_pct >= 0.90` 方可通过 `screen_pass`，超过 Bonferroni `z_K` 为 `strong`）。

| 臂 / idea_id | 账本 K | Bonferroni `z_K` | 日均增量 `mean_delta` (`bps/d`) | `val` 增量 (`bps/d`) | `holdout` 增量 (`bps/d`) | `z_week` / `z_stat` / `z_nw3` | 安慰剂均值 / 分位 (`n=200`) | 最终 verdict |
|---|---:|---:|---:|---:|---:|---|---:|---|
| **H1** `fq-crypto-conc-bearcap-v1` | `23` | `3.065383` | `-1.0603` | `+2.4195` | `-8.0394` | `-0.3237` / `-0.3154` / `-0.3155` | `-0.9715 bps/d` / `51.0%` | **`fail`** |
| **H2** `fq-crypto-decoupled-long-r21-v1` | `24` | `3.078088` | `-5.6917` | `-4.2700` | `-8.5432` | `-0.9466` / `-1.1206` / `-1.0241` | `-4.3980 bps/d` / `25.5%` | **`fail`** |
| **H3** `fq-crypto-arith-convexity-selector-v1` | `25` | `3.090232` | `-7.3680` | `-11.2717` | `+0.4614` | `-1.4706` / `-1.5425` / `-1.5642` | `-5.2193 bps/d` / `17.0%` | **`fail`** |

---

## 4. 关键诊断与机制解读

### 4.1 H1（集中 Top-8 + 熊市空头 `≤50%`）
- 在 `val`（`2025-06..2026-06`）阶段确实取得了正增量（`+2.42 bps/d`，累计回报 `+4.29%` vs B `-5.12%`），并大幅减少了全期成交次数（`3,577` vs `5,474`）与止损触发（`221` vs `285`）。
- 但在样本外前向 `holdout`（`2026-06..2026-12`）反转回吐 `-8.04 bps/d`（`-11.62%` vs B `+2.28%`），合并后 `z_week = -0.3237`，仅位于同仓位与同熊市上限随机抽样安慰剂的 `51.0%` 分位（安慰剂均值 `-0.97 bps/d`）。
- **结论定位：** 作为全局策略胜过基线的证据不足（`fail`）；**维持不自动改写 `data/data.db` 实盘默认行为**。已在策略架构层面通过新增可选配置项 `max_positions_per_side` 与 `max_short_gross_pct`（均默认 `0` 关闭）实现工程就绪，仅保留供小资金账户按执行粒度主动配置，并明确标注 S1 未通过增量检验。

### 4.2 H2（大流动性 `r21` 动量多腿解耦）
- 在 `val`（`-4.27 bps/d`）与 `holdout`（`-8.54 bps/d`）两段全面落后于 B，合并净值回撤至 `-30.74%`（MaxDD `-41.74%`，年化波动率由 `25.75%` 升至 `32.80%`），在同流动性大池内仅击败 `25.5%` 随机抽样。
- **核心原因：** 2025-06 至 2026-12 周期内山寨现货/永续截面呈现高频率反转与多头脉冲回落特征，直接追高过去 21 日强势币（`r21`）在 3 日持有窗口承担了明显的反转回撤风险，反而劣于 B 原多头席位（尽管 B 原多头本身偏弱）。

### 4.3 H3（纯训练期算术选因重构）与矿池结构性诊断
- 在 `zoo.json` `h=3` 按 `train.ls_sharpe` 排名的 Top-200 候选池中（共 `200/200` 在严格训练期内均通过 `net_sharpe >= 0.50`、`sortino >= 0.60`、`cvar5 >= -0.12`），经过月度净收益相关 `< 0.50` 去重后，**199 个候选被去重淘汰，最终仅选出 1 只训练期最高 Sortino 因子 `f_a1ba2f99`**（`Mean(WMA(Corr($vwap,Log(($volume+1)),10),90),20)`，训练期 `ann_ret = 43.34%`, `net_sharpe = 1.2657`, `sortino = 1.9704`, `cvar5 = -6.17%`）。
- 然而回查 `f_a1ba2f99` 在 `val` 的独立 IC（已预存在于夜间入库拒收诊断中）发现其属于典型的训练期过拟合候选（`status = candidate`，`val.ic = -0.00036`，`val.ls_sharpe = -2.437`），导致其在 S1 `val` 段大亏 `-35.87%`（`-11.27 bps/d`），仅优于 `17.0%` 的随机单因子对照，远差于保留在当前基线中的 `f_065224d7`。
- **方法论启示：**
  1. 证明了加密 `h=3` 因子池存在极高的跨因子月度收益共线性（Top-200 算术高分因子实质聚集于单一相关性簇）；
  2. 证明在缺乏样本外稳定门控或低多重检验惩罚下，单纯用训练期 `Sortino` 做贪心冠军选择比基线的双阶段门控更容易过拟合；
  3. 验证了本轮先在夜间流程默认开启 **`FM_IC_DEDUP=1` 与非阻断 `FM_DSR_WARN=1`**（记录 DSR 多重检验退化度而保留原有出库稳健性）的审慎路线正确。

---

## 5. 结论归档（按 `AGENTS.md` 六档口径）

- **P0 工程修复与风控（已独立测试验收）：**
  - `fqApplyDrawdownTrim` 5pp 恢复滞回 + 调仓期内 `AppliedDDScale` 单调不递增防连环砍仓 + `DecisionRecord` 审计落库；
  - `MaxPositionsPerSide` / `MaxShortGrossPct` 可选参数及策略编辑器（默认 `0` 关闭）；
  - `FM_IC_DEDUP=1` + 非阻断 `FM_DSR_WARN=1`。
- **S1 量化假设检验结论（K=23..25）：**
  - **`H1 (K=23)`**：实现正确、原问题诊断成立（减少成交与止损次数，`val` 段正增量），但 `holdout` 反转未通过增量筛选 -> **`fail`**；
  - **`H2 (K=24)`**：两段均显著负增量 -> **`fail`**（证伪简单 `r21` 趋势追高替代多腿）；
  - **`H3 (K=25)`**：训练期过拟合单因子并暴露因子池高共线性，未通过增量筛选 -> **`fail`**（不进入 S2，不替换线上因子 `f_065224d7`）。
- **下一步建议：** 维持 `f_065224d7` + 当前基线及已合入的回撤滞回与审计安全修复；后续若继续研究 `fq_crypto` 增量优化，应优先围绕**正交低相关性因子簇挖掘**（利用本次开启的 `FM_IC_DEDUP=1` 与 `FM_DSR_WARN=1` 积累新因子后评估）而非继续切分旧高共线性矿池。
