# H3 离线重放报告：单轮反向辩论（TradingAgents-Lite, D 类提示词改动）

- **日期**：2026-12-20
- **交易线 / 账本**：`crypto_llm` **`K = 13`**（`z_K = 2.891`；账本哈希链验签通过：`141` 行 = `136` 历史 + `5` 链式，`record_hash = fd6aee285623908eacf6b66be398902f34753f90cfeba2d323c0c58a48614a0e`）
- **预注册**：[2026-12-20-h3-devils-advocate-prereg.md](file:///Users/zhangyun/workspace/nofx/docs/research/2026-12-20-h3-devils-advocate-prereg.md)（SHA-256: `76bcd6c727ef06bd28723a16a026da5a1b4b8e0fcb104cd18c2382189adc998e`）
- **变体文件**：[h3_devils_advocate_critique.json](file:///Users/zhangyun/workspace/nofx/scripts/backtest/variants/h3_devils_advocate_critique.json)（`variant_hash = 459dd7b3a5980da4066fc63d910a96bbfa5e990d3e9539c52008a8a6e6f8064d`）
- **回测引擎**：`nautilus_trader`（`1.222.0`），`commission = 0.0005`、`slippage = 0.0003`、`limit_fill = through`、`limit_valid_min = 45`、`horizon_h = 72`
- **重放对象**：`C1 限价带宽入场（执行层）-对照`（`00a1dd1f_f6b845ba-f7b2-4b27-8501-fcf6af94f276_glm_d712a9cc-86b9-4c16-b984-329a4380dda1`），窗口 `2026-11-14T00:00:00Z .. 2026-12-19T00:00:00Z`，`seed = 7`
- **实际端点 / 模型**：`f6b845ba-f7b2-4b27-8501-fcf6af94f276_custom@697c675a0e2711c634df669f7180a474287d3259c7669b9ddac4f87fca2507cc`（本地网关 `http://127.0.0.1:3425/v1`，`group/nofx-decision`；原默认 `192.168.50.165:3425` 不可达）
- **样本量披露**：预注册初稿写明 `N=300 / M=100`，因 token 预算控制在跑 `variant`/`noise` 前经确认调整为 **`N=150 / M=75`**（`open` 层总体 `62` 全抽，`w=1.0000`；`other` 层总体 `8298` 抽 `88`，`w=94.2955`）。三组共 **375/375 `ok`**、0 解析失败、补丁命中率 **100.0%**、K 线补抓 **54/54**（`1m`+`5m`，160 次请求，0 失败，0 缺失）。
- **原始结果 JSON**：[2026-12-20-h3-devils-advocate-results.json](file:///Users/zhangyun/workspace/nofx/docs/research/2026-12-20-h3-devils-advocate-results.json)

---

## 1. 最终结论：**`fewer_trades`（不予进入 S2，关闭 H3）**

单轮反向辩论（`TradingAgents-Lite`）在本样本下表现为一个**过度保守的钝性否决器**，而非精准的信号质量过滤器：

| 指标 | 数值 | 预注册门槛 / 说明 |
|---|---|---|
| 官方结论 | **`fewer_trades`** | 开仓率变动超出 `±50%` 守卫（未达 `screen_pass`） |
| 有效配对 / UTC 日 | `150` / `32` 天 | 需 `>= 100` ✅ |
| 补丁命中率 / 解析失败率 / 缺失 K 线 | `100.0%` / `0.0%` / `0` | 需 `>= 80%` / `<= 10%` ✅ |
| 噪声组健康检查 (`n=75, 29d`) | `ΔR = +0.000512`, `SE = 0.000361`, **`z = +1.42`** | 需 `|z| < 2.0` ✅（一致率 `99.82%`） |
| **加权 `ΔR`（主指标）** | **`-0.0140`** (`SE = 0.0105`, `95% CI [-0.0347, +0.0066]`) | **`z = -1.33`**（vs `z_K = 2.891`）❌ |
| 时间二分 `dev` (`n=106, 16d`) | `-0.0258` (`SE = 0.0193`, `z = -1.34`) | 需 `> 0` ❌ |
| 时间二分 `holdout` (`n=44, 16d`) | `+0.000288` (`SE = 0.000302`, `z = +0.95`) | 需 `> 0` ✅（幅度极小） |
| **加权开仓率** | `baseline 2.85%` → `variant 0.37%` (**`-87.0%`**, `ratio = 0.130`) | 需 `[-50%, +50%]` ❌ |
| 加权每笔开仓 `avgR` | `baseline +0.465 R` / `noise +0.556 R` / **`variant -0.167 R`** | 变体反而更差 ❌ |
| 决策一致率（基线/变体） / 方向翻转 | `97.40%` / `0` | 未产生新增或反向交易 |

---

## 2. 机制拆解与随机过滤对照（核心发现）

### A. 分层权重放大效应（为什么加权开仓率骤降 `-87.0%`）
| 分层 | 样本数 / 权重 | `baseline` 开仓 | `variant` 开仓 | 收益之和 (`baseline` → `variant`) | 差值 |
|---|---|---|---|---|---|
| `open` | `62` / `1.0000` | `50` | `31` (`-38.0%`) | `-12.210 R` → `-5.357 R` | `+6.853 R` |
| `other` | `88` / **`94.2955`** | `2` | `0` (`-100.0%`) | `+1.316 R` → `0.000 R` | `-1.316 R` |

- `other` 层仅 2 条边界记录在 `baseline` 下开仓（`rid=38310 ARIAUSDT short +0.653R`、`rid=38992 UNITREEUSDT short +0.663R`），均被 `variant` 否决且 0 新增；因单条权重达 `94.30`，直接拉塌加权开仓率（`-87.0%`）并令加权 `ΔR` 转负（`-0.0140`）。

### B. `open` 层去权细查 + 随机丢弃对照（`n=62, 13` UTC 天）
即便完全剔除 `other` 层那 2 条高权重记录，仅看原始 `open` 层（`w = 1.00`）：
- `open` 层按日聚类：`mean = +0.111 R`, `SE = 0.112 R`, `95% CI [-0.110, +0.331]`, **`z = +0.98`**（仍未达 `1.0`）。
- 变体零新增开仓（`added = 0`），保留 `31` 笔（`baseline sum = -3.880 R` → `variant sum = -5.357 R`，含 `rid=38123` 误杀盈利腿 `ARIAUSDT` 而保留亏损腿 `ZECUSDT -1.032R`），否决 `19` 笔（`14` 亏 `5` 盈，`sum = -8.330 R`，均值 `-0.438 R`；同时误杀两笔最大盈利单 `rid=42986 PIEVERSEUSDT +3.356R` 与 `rid=44004 AINUSDT +2.745R`）。
- **等比例随机过滤对照（20,000 次无放回抽样：从 `baseline` 50 笔开仓中随机丢弃 19 笔）**：
  - 因 `baseline` 自身期望为负（`-0.244 R/笔`），随机少开 19 笔本身就能“避免” **`+4.640 R`** 亏损。
  - 实测 `kept_base_mean - dropped_base_mean = +0.313 R`（单侧置换 **`p = 0.2447`**），**不显著**！
  - 此外，变体避开的两笔大亏单 `rid=44055 XRPUSDT (-1.199R)` 与 `rid=48507 1000PEPEUSDT (-1.131R)` 在纯净的 `noise` 重放中同样被随机丢弃（剔除这两笔噪声重叠后，其余 17 笔均值为 `-0.353 R`）。

---

## 3. 执行命令与复现

```sh
# 三组 LLM 离线重放（baseline 150 + variant 150 + noise 75，均 100% ok）
go run ./cmd/llmreplay --db data/data.db \
  --trader 00a1dd1f_f6b845ba-f7b2-4b27-8501-fcf6af94f276_glm_d712a9cc-86b9-4c16-b984-329a4380dda1 \
  --since 2026-11-14 --until 2026-12-19 --sample 150 --noise-subset 75 --seed 7 \
  --model f6b845ba-f7b2-4b27-8501-fcf6af94f276_custom \
  --variant scripts/backtest/variants/h3_devils_advocate_critique.json \
  --out data/evolution/replay/h3_devils_advocate_150 --arm <baseline|variant|noise> --concurrency 3

# NautilusTrader 配对评分并追加账本
.venv/bin/python -m scripts.backtest replay-score \
  --cache data/backtest_cache --engine nautilus \
  --replay-dir data/evolution/replay/h3_devils_advocate_150 \
  --variant h3-devils-advocate-v1 --track crypto_llm \
  --baseline-version c1_ctrl_live_prompt --change-type D --idea-id h3-devils-advocate-v1 \
  --arms baseline,variant,noise \
  --model f6b845ba-f7b2-4b27-8501-fcf6af94f276_custom@697c675a0e2711c634df669f7180a474287d3259c7669b9ddac4f87fca2507cc \
  --horizon 72 --ledger data/evolution/ledger.jsonl --db data/data.db
```

---

## 4. 局限与后续建议

1. **局限**：`other` 层 `88` 样本相对 `8,298` 总体权重偏高（`94.30:1`），仅 2 笔边界开仓就左右了整体加权均值；且实际样本量从初稿 300/100 缩至 150/75。但即便完全去权仅看 `open` 层，依然存在 `-38%` 减仓、`p=0.2447` 随机过滤不显著、以及 2 笔噪声重合。
2. **结论档位**：**无值得接入的内容（关闭 H3）**。单轮反向辩论未提供超越“单纯少开仓”的增量选股/风控能力，**不接入实盘/模拟盘提示词**。
3. **方法论收获**：若未来再做 D 类 `crypto_llm` 离线重放，建议把 `other` 层抽样扩至 `>= 300–500` 以压低分层权重方差，且评估提示词过滤类改动时**必须**同步对比等比例随机丢弃与 `noise` 重叠笔数。
4. **当前更优主线**：保持 `crypto_llm` 冻结，聚焦美股/跨资产已通过 `S1` 筛选的方向（`LONG100` UI 模拟盘与 `TSMOM_LC` 夜间前向 `S2` 观测）。
