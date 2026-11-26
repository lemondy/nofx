# `crypto_llm` S1 研究报告：操纵异常与信号可信度硬门控（H3, `K=12`, Type `B`）

- **日期**：2026-11-26
- **赛道**：`crypto_llm`（`K=12`，Change Type `B`）
- **候选 ID**：`crypto-llm-yaml-credibility-gate-v1`
- **来源 YAML**：[`ssrn/7270348.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7270348.yaml)（PDF pp.8–11 Eq.(5)–(7), (12)–(16), (18)）
- **预注册文档**：[`docs/research/2026-11-26-crypto-llm-credibility-gate-s1-prereg.md`](file:///Users/zhangyun/workspace/nofx/docs/research/2026-11-26-crypto-llm-credibility-gate-s1-prereg.md)
- **冻结 SHA-256**：`351e7be7ecc978c5e760b1636c96c0d5f36423bc084ae876641dc09f9782c0ab`
- **研究脚本与测试**：[`scripts/backtest/crypto_llm_credibility_gate_study.py`](file:///Users/zhangyun/workspace/nofx/scripts/backtest/crypto_llm_credibility_gate_study.py) · [`test_crypto_llm_credibility_gate_study.py`](file:///Users/zhangyun/workspace/nofx/scripts/backtest/tests/test_crypto_llm_credibility_gate_study.py)（23 项合成单测全绿）
- **复现命令**：
  ```bash
  PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m scripts.backtest.crypto_llm_credibility_gate_study \
    --placebo-n 2000 --write-ledger \
    --out /Volumes/homes/liz/nofx_data/backtest_runs/2026-11-26-crypto-llm-credibility-gate-s1/results.json
  ```
- **账本状态**：已通过 `evolution_ledger.append_event` 写入 [`data/evolution/ledger.jsonl`](file:///Users/zhangyun/workspace/nofx/data/evolution/ledger.jsonl) 第 50 行（`track=crypto_llm, K=12, verdict=fail`）。仅跑一次，参数未改。

---

## 一、主检验结论（`K=12`）

**S1 结论：`fail`（证据否定，不落地交易内核代码，不进 S2 模拟配对）。**

| 指标 | 实测数值 | 预注册门槛 | 是否达标 |
|---|---:|---:|---|
| 有效平仓交易 `n`（截至 `2026-11-18T23:00Z`） | `666`（预导出 `890`，剔除缺有效止损/价 `224`） | ≥ 100 | ✓ |
| 掩码覆盖缺失率 `mask_coverage_error` | **`0.0000`**（666/666 NAS 1h 全部严格覆盖） | ≤ 0.05 | ✓ |
| 拦截笔数 / 拦截率 `p` | `128 / 666`（`19.22%`，保留 `80.78%`） | `(0, 0.50]` | ✓ |
| 全量 / 保留 / 被拦截均值 | `+0.0444R` / `+0.0495R` / **`+0.0232R`** | 被拦截 < 0 更佳 | ✗（被截组仍正收益） |
| 被拦截组 95% 周聚类 CI（10 周） | `[-0.1651R, +0.2114R]` | 上界 < 全量均值 | ✗ |
| 单笔均值增量 `delta`（`kept - all`） | `+0.0051R`（SE `0.0282R`） | > 0 | 微正（总 R 减少 `-2.97R`） |
| 2,000 次匹配随机安慰剂 `z` | **`+0.180`** | ≥ 1.0（强门槛 `z_12 = 2.865`） | ✗ |
| 安慰剂击败分位 `placebo_pct` | **`42.1%`**（劣于随机删单中位数） | ≥ 90% | ✗ |
| 前半 / 后半时间段 `dev_delta` / `holdout_delta` | `+0.0319R` / **`-0.0178R`** | 双向 > 0 | ✗（后半段反转为负） |
| **最终档位 `verdict`** | **`fail`** | — | **诚实落账淘汰** |

---

## 二、描述性诊断（非-K，用于机理归因）

| 分组维度 | 样本 `n` | 拦截 `p` | `all_avg_r` | `dropped_avg_r` | `delta` | `z` | `placebo_pct` | `dev / holdout` |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `mac-nofx` 实盘队列 | `242` | `24.38%` | `+0.1265R` | `-0.1135R` | `+0.0774R` | `+0.933` | `91.2%` | `+0.145 / +0.012` |
| `pooled_6_paper` 自动模拟队列 | `424` | `16.27%` | `-0.0024R` | **`+0.1401R`** | **`-0.0277R`** | **`-1.774`** | **`4.15%`** | **`-0.035 / -0.019`** |
| 多头 `long` | `217` | `26.27%` | `-0.0386R` | `-0.0402R` | `+0.0005R` | `+0.017` | `51.6%` | `+0.075 / -0.070` |
| 空头 `short` | `449` | `15.81%` | `+0.0846R` | `+0.0740R` | `+0.0020R` | `+0.056` | `32.5%` | `-0.004 / +0.008` |
| 阈值收紧 `P15`（非 K 敏感性） | `666` | `14.86%` | `+0.0444R` | `-0.0716R` | `+0.0203R` | `+0.859` | `85.8%` | `+0.040 / +0.001` |
| 阈值放宽 `P25`（非 K 敏感性） | `666` | `23.57%` | `+0.0444R` | `+0.0352R` | `+0.0029R` | `+0.088` | `38.0%` | `+0.044 / -0.032` |

### 机制解释与关键发现

1. **实盘与纯自动模拟盘发生严重方向分化**：在 `mac-nofx` 上拦截极端低可信度（放量价格异动）K 线曾体现出小幅保护倾向（`dropped_avg_r = -0.1135R`, `z = +0.933`, `placebo = 91.2%`），但在 6 个纯自动 `crypto_llm` 模拟盘上（`n=424`），被 H3 拦截的 `69` 笔交易恰恰取得 `+0.1401R` 的正向收益，导致拦截后均值大幅恶化（`delta = -0.0277R`, `z = -1.774`, 仅击败 `4.15%` 随机抽样，净损失 `-9.66R`）。
2. **交易微观结构原因**：`nofx` 的 `crypto_llm` 自动策略包含顺势突破与急跌反转捕获逻辑，往往依赖 1 小时级别显著放量与标准化收益突刺作为动量启动/高潮信号；一刀切地将其当作“市场操纵”屏蔽，误杀了自动队列中最具盈亏比的一批扩张波动入场。
3. **与既有 `gate_shadow_blocks` 邻近度（描述性）**：在入场前 1 小时窗口内匹配到的 107 条影子拦截记录中，H3 拦截交易占 30 笔，`LONG_VOLATILE` / `VOLAT` 命中均为 0，说明 H3 的 `A_t = |Z_t| + |\Delta V_t|` 确实捕捉了与现有 `volatile_gate` 不同的维度，但该维度在现行 LLM 提示词决策体系下不具备正增量价值。

---

## 三、交付与合规结论

- **严禁代码落地**：依据本轮用户确认与 `AGENTS.md` 准则，H3 判 `fail`，**不**在 `store/strategy.go` 或 `kernel/` 中新增 `ManipulationCredibilityGate` 开关，**不**创建 S2 模拟配对，**不**修改正式配置或线上数据库。
- **成果归档**：完整 666 笔评估 JSON 已存放在 NAS [`results.json`](file:///Volumes/homes/liz/nofx_data/backtest_runs/2026-11-26-crypto-llm-credibility-gate-s1/results.json)；待 `fq_crypto` H1+H2 回测完成后一并同步写入 `web/src/constants/researchLog.ts` 与 `docs/research/quant-research-log.html`。
