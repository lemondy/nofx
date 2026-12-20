# 系统审查与升级日志（System Review & Upgrade Log）

本文件是 **Qora / NOFX（`lemondy/nofx`）** 的**时间序列系统审查与重大架构升级台账**，按时间倒序记录不同时间点的全栈/模块审查结论、未关闭债务及关键架构升级节点。

> **与仓库内其他三类记录的分工**
>
> | 记录位置 | 记录内容 | 读者 / 消费方 |
> |---|---|---|
> | **本文件 (`docs/reviews/README.md`) + [`index.json`](index.json)** | **系统级审查报告、问题修复闭环、重大架构升级时间线**（`index.json` 由后端 `GET /api/code-reviews` 实时提供给 Web `设置 → 审查历史`） | 开发者 / 运维 / Web UI |
> | [`docs/research/quant-research-log.html`](../research/quant-research-log.html) + `web/src/constants/researchLog.ts` | **量化策略/因子实验记录**（含失败与否定结果，截至 2026-12-19 共 `104` 条） | 量化研究 / Web `研究` 页 |
> | [`CHANGELOG.md`](../../CHANGELOG.md) / [`CHANGELOG.zh-CN.md`](../../CHANGELOG.zh-CN.md) | **上游 `NoFxAiOS/nofx` v1.0.0–v3.0.0 发行记录**（冻结于 `2025-10-30`，本分支采用持续 `dev` 提交、`0` 个 Git Tag） | 历史归档 |

---

## 一、系统审查记录（按时间倒序）

| 日期 | 报告 | 范围与基线 | 发现统计 | 处理状态 | 关键结论 / 遗留要点 |
|---|---|---|---|---|---|
| **2026-12-19** | [SYSTEM_REVIEW_2026-12-19.md](SYSTEM_REVIEW_2026-12-19.md) | 全栈深度审查 + 两批修复（P0/P1 + P2/P3）、2026-12-20 `P1-16` 核实闭环与 Qora 品牌分阶段切换（基线 `c2093f1a` + WIP） | **48**（P0×7, P1×17, P2×14, P3×10） | 部分（修 30 / 留 18） | 已闭环 **P0 6/7、P1 17/17（清零）** 及 7 项 P2/P3；`美股做空模拟-对照`/`候选` 核实纯纸面（`0/0/0`），`EMA6_60-Vol20` 保留作探索性模拟观察；余磁盘清理（14 GB）、`protectposition`、P0-7 基线锁定接入及专项架构重构 |
| **2026-11-18/19** | [QUANT_SYSTEM_REVIEW_2026-11-18.md](../architecture/QUANT_SYSTEM_REVIEW_2026-11-18.md) | 全链路交叉审查与 TDD 修复（基线 `a3ff9a0c8`） | **23**（P0×2, P1×12, P2/Perf×9） | 已闭环（`fixed`） | 修复 NT 平仓时序/carry、多所挂单清理、OKX/Gate 合约数量、DD 即时减仓、SSRF DNS rebind、DSR 审计等 20 项代码缺陷 + 3 项运维治理（S2 美股隔离、launchd 切回主仓、6.5 GB `.bak-*` 迁 NAS） |
| **2026-11-14** | [QUANT_SYSTEM_REVIEW_2026-11-14.md](../architecture/QUANT_SYSTEM_REVIEW_2026-11-14.md) | 全链路量化系统只读审查修订版（基线 `81e5c698`） | 无紧急 Bug（风险观察项 R1–R3） | 部分/观察 | 无阻塞性 Bug；主要风险为幸存者偏差与 `fq_crypto` alpha 不足；`baselines.json` 未设（*注：该文误读死代码 `store/driver.go` DELETE 模式，实际运行路径为 `store/gorm.go` WAL*） |
| **2026-11-07** | [2026-11-07/fullstack-review-report.md](2026-11-07/fullstack-review-report.md) | 第七轮全链审查：`factor_quant`、美股做空、paper 引擎（基线 `90ab394b`） | **10**（P1×1, P2×3, P3×6） | 部分（修 3 / 留 7） | PR #98–#100 修复 `decision_records` 去重、双边丢腿与峰值快照继承；P2 #4 空头腿凸性保留只观察 |
| **2026-10-28** | [2026-10-28/quant-system-review.md](2026-10-28/quant-system-review.md) | 六路量化系统全面审查与核实（含 `raw/`、`verification/`） | **28**（P0×2, P1×26） | 已修复（PR #36–#47） | 覆盖行情、候选排序、LLM 契约、执行保护、风控、研究闭环 |
| **2026-10-25** | [2026-10-25/fullstack-review-report.md](2026-10-25/fullstack-review-report.md) | 第六轮全链审查：`pubcache`、`fapi v3`、数据层（基线 `c8c59876`） | **7**（P1×1, P2×3, P3×3） | 部分（修 2 / 留 5） | 修复 `pubcache` 传输注入与 `decision_records` 增长；余 5 项 P2/P3 截至 11-07 未动 |
| **2026-10-24** | [2026-10-24/](2026-10-24/)（`crypto`/`us`-candidates + `funds-backend-report.md`） | 候选筛选管线审查（`d51e5fbc`）+ 资金总览后端实现记录 | **19**（加密 12 / 美股 7） | 已修复（PR #13） | 19 项候选筛选问题全修；`funds-backend-report.md` 为实现记录不入 `index.json` |
| **2026-10-20** | [2026-10-20/](2026-10-20/)（`area1..4-report.md`） | 四区域项目审查（`c7045ac4`） | **32**（High×25, Med×7） | 部分（修 31 / 留 1） | PR #2 修复 31 项；遗留 1 项待实盘验证 |
| **2026-10-16** | [2026-10-16/](2026-10-16/)（`A..F-report.md`） | 六区域交易系统审查（`744da725`） | **55** 确认 + 11 待疑 | 部分（无完整闭环账本） | 高 23 / 中 22 / 低 10 |
| **2026-10-08** | [PARAM_ITERATION_REVIEW_2026-10-08.md](../architecture/PARAM_ITERATION_REVIEW_2026-10-08.md) | 自动参数迭代、`NEGATIVE_EDGE` 与影子校准（A–K） | **11** | 部分（修 10 / 留 1） | 保留项 B：AI/人工 PF 混合（用户决定） |
| **2026-10-07** | [NO_ENTRY_DIAGNOSIS_2026-10-07.md](../architecture/NO_ENTRY_DIAGNOSIS_2026-10-07.md) | 线上故障诊断：29/29 限价入场 1–31s 撤单（含 `incident-2026-10-07/`） | 根因诊断 | 已定位 | `pendingDirectionBlocked` 将约 20 根聚合 15m K 线喂入 60 根门槛（`DATA_INSUFFICIENT`） |
| **2026-10-07** | [FULLSTACK_REVIEW_2026-10-07.md](../architecture/FULLSTACK_REVIEW_2026-10-07.md) | 实盘数据驱动审查（`data.db` 327 笔成交 / 6,552 周期） | **14**（P1×3, P2×4, P3×7） | 部分（修 9 / 留 5） | S1 出场重放被证伪否决 |
| **2026-10-06/07** | [CODE_REVIEW_2026-10-06.md](../architecture/CODE_REVIEW_2026-10-06.md)（+ 3 份复核） | 第五轮全局深度审查与三次独立复核 | **11** 确认（P0×1, P2×6, P3×4） | 部分（修 10 / 留 1） | 仅留 P3-2 历史 OI/Funding 回放 |
| **2026-10-05** | [QUANT_REVIEW_2026-10-05.md](../architecture/QUANT_REVIEW_2026-10-05.md) / [FIXES](../architecture/QUANT_FIXES_2026-10-05.md) | 策略、执行、风控与自动演化（F01–F16） | **16**（P1×8, P2×8） | 已修复/缓解 | 空头符号回归已于 10-06 修复 |
| **2026-10-04** | [MODULE_REVIEW_2026-10-04.md](../architecture/MODULE_REVIEW_2026-10-04.md) / [DATA_COMPUTATION](../architecture/DATA_COMPUTATION_2026-10-04.md) | 5 代理对抗模块审查 + 数据口径规范 | **44**（P0×5, P1×9, P2×24, P3×6） | 部分（修 40 / 留 4 P3） | 4 项 P3 经评估保留 |
| **2026-10-03** | [FULLSTACK_REVIEW_2026-10-03.md](../architecture/FULLSTACK_REVIEW_2026-10-03.md) / [FIXES](../architecture/FULLSTACK_FIXES_2026-10-03.md) | 全功能复审（R01–R20） | **20**（P1×12, P2×8） | 已修复/缓解 | 发布锁与进程内锁到位 |
| **2026-10-01** | [FULLSTACK_REVIEW_2026-10-01.md](../architecture/FULLSTACK_REVIEW_2026-10-01.md) | 前后端深度审查（F01–F21） | **21**（P1×13, P2×8） | 部分闭环 | 遗留项并入 10-03 复审 |
| **2026-09-30** | [REVIEW_FIXES_2026-09-30.md](../architecture/REVIEW_FIXES_2026-09-30.md) | 全栈修复（认证、生命周期、精度、store、web、TG） | **16** 模块项 | 已修复 | 无严重度分级 |
| **2026-09-26** | [EXECUTION_REVIEW_2026-09-26.md](../architecture/EXECUTION_REVIEW_2026-09-26.md) | 成交确认、保护单、撤单恢复、归属与风控预留（R1–R11） | **11**（High×10, Med×1） | 部分闭环 | R10 按设计保留 |
| **2026-09-22** | [QUANT_REVIEW_2026-09-22.md](../architecture/QUANT_REVIEW_2026-09-22.md) | 候选、入场价、SL/TP、账户风控与参数迭代 | **30**（P0×1, P1×13, P2×11, P3×5） | 部分闭环 | 遗留项延续到后续多轮修复 |
| **2026-09-13/20** | [CODE_REVIEW_2026-09-13.md](../architecture/CODE_REVIEW_2026-09-13.md) | 提示词数据、风控门控、SL/TP；§10 为第四轮审查（R4-1–29） | 13 + 29 | 部分闭环 | 09-13 修 11/13；09-20 修 16/29 |

---

## 二、架构演进与升级时间线（2025-10 → 2026-12）

| 阶段 | 时间跨度 | 提交量 | 关键升级节点（短 SHA） |
|---|---|---:|---|
| **6. 未提交工作区（WIP）** | `2026-12-09` → `2026-12-19` | `21` 改 / `69` 新 | 分级 ROE 止盈与 `fqExposureLedger` 预留（`auto_trader_factor_quant_{tp,reserve}.go`）、`PositionHistory` 部分平仓展示、NAS IP 切 `192.168.1.36`、Qlib `convex_mvo`/`ON/ID`/`risk4` 默认化、`quant_breaker`、`live_markout_attribution`、12 份 `2026-12-*` 研究（含 `8.5y` 实盘对比） |
| **5. 实盘 Opt-in、Qora 桌面、港股/美股 5×23 与 Qlib 时代** | `2026-11-20` → `2026-12-08` | `54` | `PortfolioRiskOverlay` + `FM_IC_DEDUP`/`FM_DSR_GATE`（`274fb632`）；`factor_quant` `allow_live` 加密/美股实盘 opt-in（`256beb0c`, `31c083b9`）；`papers_pipeline`（`4e0216dc`）；EquationNews Telegram 中继与 7 天历史（`e8d656eb`）；**Qora macOS 桌面应用**与品牌升级（`7813d9a0`, `60c90fd5`）；多头席位影子观测（`4ca8d6ad`..`05f89f0c`）；**美股 `5×23` 适配**（`3c0c9c29`）；**Qlib `0.9.7` 内核 + `apply_live.py`**（`d8fd51fb`）；**港股永续支持**（`0da348ed`）；`provider/eqnnews/`（`7ed428c4`）；Qlib/晋级前端 UI（`0a31ee68`） |
| **4. 程序化量化与研究治理** | `2026-10-31` → `2026-11-19` | `283`（11 月） | `factor_quant` 交易员（`311e20bc`）；`paper` 资金费（`3153ecf8`）；LLM 演化闭环（`5cc1feff`）；S1/S2/S3 增量评估与 `ledger.jsonl`（`d415ae8e`）；美股做空模拟（`9569bf60`）；`fq_us` 动量 S2（`f2ccd213`）；`decision_records` 去重（`71793746`）；审查历史 UI（`234f535d`）；**`NautilusTrader 1.222.0 + QuantStats 0.0.86`** 默认回测引擎（`77ad2a2a`）；NAS MariaDB 只读 client（`a3ff9a0c`）；11-18/19 审查修复（`e25e6ddd`, `35609902`, `1df6252c`, PR #122） |
| **3. 个人交易体系重构与多轮加固** | `2026-09-13` → `2026-10-28` | `144`（9 月）+ `369`（10 月） | 双扫描引擎 `piggy_dash` / `short_scan`、风控硬门控、`entry_assessments`、`SystemQualityPage`（`32668b8f`, `87858e24`）；7 轮深度审查修复；`us_stock` bStock（10-09）；`autoresearch`（`88f48863b`）；Alpha158 Qlib 对齐审计（`dabafe826`）；`fundsledger`（10-24） |
| **2. 上游扩展与 x402 时期** | `2026-01` → `2026-04-04` | `175` | GORM + Postgres（`2d272bb7`）；`decision/` → `kernel/`（`13fda471`）；`ai_grid`（`7e96c5d0`）；Gate（`093d2a32`）/ KuCoin（`23dbbf6b`）；HL xyz（`64935b9d`）；SSRF（`7b9a0740`）；Claw402/TG Agent（`9c5c976d`）；上游分叉点 `80272c0d`（`2026-04-04`） |
| **1. 上游起点与 v1–v3 平台** | `2025-10` → `2025-12` | `877` | 多 AI 竞赛（`5aa50d35`）；SQLite/Web 配置 v3（2025-10-30）；`hook/`（`c1003ca3e`）；`mcp/`（`b60383f22`）；`store/` 与 `.env` 加密（`f4ece051e`）；多所订单同步（`46922f8c`） |

---

## 三、新增记录规范（模板）

每次执行重大审查或架构升级时，按以下 3 步维护：

1. 新建报告 `docs/reviews/YYYY-MM-DD-<topic>.md`（或放入 `docs/reviews/YYYY-MM-DD/` 目录）。
2. 在本文件「一、系统审查记录」顶部插入一行；若涉及重大架构演进，同时在「二、架构演进与升级时间线」登记。
3. 同步向 [`index.json`](index.json) 顶部追加对应 JSON 条目并更新 `updated_at`，确保 Web 端 `设置 → 审查历史`（`GET /api/code-reviews`）立即可见。

```markdown
### YYYY-MM-DD — <审查/升级标题>

- **基线提交 / 工作区：** `<short-sha>`（是否含未提交变更）
- **范围：** Go / Python / Web / Desktop / Infra / Quant Research
- **变更或发现统计：** P0×_, P1×_, P2×_, P3×_
- **状态：** `open` / `partial` / `fixed`（关联 PR / Commit）
- **核心结论：** ...
- **遗留与下一步：** ...
```
