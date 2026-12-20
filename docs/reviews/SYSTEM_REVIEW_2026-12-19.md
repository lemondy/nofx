# 系统深度审查报告（2026-12-19）

> **审查日期：** 2026-12-19
> **Git 基线：** `c2093f1a`（`dev`，提交于 `2026-12-08 22:09:32 +0800`，共 `1,854` 次提交，`0` 个 Git Tag）
> **工作区状态：** 含未提交变更（`21` 个已跟踪文件修改，`69` 个未跟踪非 `tmp/` 文件，覆盖 `2026-12-09` 至 `2026-12-19`）
> **审查方式：** 全栈只读并行审查（Go 后端与交易引擎、Python 量化与研究管线、Web/桌面端/部署/CI、文档与演进历史），并核查 `data/data.db`（只读）非敏感运行态与磁盘占用。未修改业务代码、未读取 `.env`/`secrets/`、未触碰实盘或数据库。

---

## 1. 审查结论摘要

本项目已从上游 `NoFxAiOS/nofx`（`v3.0.0`，`2025-10-30`）演进为 **Qora / NOFX 单用户自托管 AI + 程序化量化交易平台**，涵盖加密永续、美股（bStock 与 Binance TradFi 永续 `5×23`）、港股永续映射，以及独立的 Python 研究与因子挖掘管线（`NautilusTrader 1.222.0` + `QuantStats 0.0.86` + `pyqlib 0.9.7` + 只读 NAS MariaDB + S1/S2/S3 增量评估账本）。

> **状态更新（2026-12-20）：** 已累计完成 **30/48 项闭环/缓解（P0 6/7、P1 17/17 全闭环，余 18 项 open/partial）**；详见文末「6. 修复闭环记录」与「7. 修复闭环记录」。

整体工程底座扎实（Go 测试占比高、SSRF/IDOR/Telegram `/confirm` 防护到位、研究预注册与失败保留纪律清晰），初始审查共识别出 **48 项需关注问题（P0×7、P1×17、P2×14、P3×10）**，主要集中在四类风险：

1. **未提交 WIP 与生产夜间管线强耦合**：`run_nightly.sh`、`pipeline_lifecycle.py`、`qlib_kernel.py` 依赖 20 个未跟踪 Python 文件；Go 工作区新增的分级止盈（TP）与敞口预留账本存在若干边界缺陷且默认静默开启。
2. **研究治理与晋级门槛失守**：`pipeline_lifecycle.py` 每晚刷新写入 `S1 pass` 膨胀多重检验 `K`；基于单窗口（`2025–2026H1`）候选特征提前设为了默认值，但 `2026-12-19` 8.5 年同口径对比表明 Qlib `base_180` 显著落后于线上实盘 `mom_ls_invvol_v1`；`hk` 已触发 `BREAKER_KILLED` 仍留在模拟盘。
3. **部署/CI/安全遗留债**：`railway/start.sh` 密钥不持久且 PID 1 失真、`Dockerfile.backend` 明文 HTTP 下载 TA-Lib、`docker-compose.yml` 暴露 `pprof` 与可写 `.env`、`.dockerignore` 缺失敏感路径、`Makefile` 的 `build` 目标被 `build/` 目录屏蔽、CI 仍停留在 Go `1.21`/`1.23` 与 Node `18`。
4. **文档漂移与磁盘膨胀**：根 `README.md` 与 `docs/i18n/zh-CN/README.md` 停留在上游 x402/Claw402 叙事，`CHANGELOG*.md` 冻结在 `2025-10-30`，`docs/reviews/index.json` 缺 3 条历史记录；`data/` 达 **18 GB**（其中 `data/promotion/backups` 占 **14 GB**）。

---

## 2. 当前系统现状快照（2026-12-19）

### 2.1 代码规模与技术栈

| 层 | 事实统计 / 版本 | 关键备注 |
|---|---|---|
| Go 后端 | `go 1.25.3`，`20` 个包，`415` 个源码文件（`138,692` LOC），`486` 个测试文件（`93,770` LOC） | Gin `v1.11.0`、GORM `v1.31.1`、`modernc.org/sqlite` + `mattn/go-sqlite3`（双重 SQLite 驱动）、`go-binance/v2`、`go-hyperliquid`、`go-rod`；**零 Go 代码依赖 TA-Lib**，**零 x402/Claw402 引用** |
| Web 前端 (`web/`) | `react ^18.3.1`、`typescript ^5.8.3`、`vite ^6.0.7`、`tailwindcss ^3.4.17`、`lightweight-charts ^5.2.1`、`recharts ^2.15.2`、`vitest ^4.0.16` | `33` 个测试文件；`zh` / `en` / `id`；UI 品牌已切为 **Qora**；`web/src/constants/researchLog.ts` 含 `104` 条研究记录 |
| macOS 桌面端 | Swift `AppKit + WKWebView`（`desktop/macos/NOFXApp.swift`，903 LOC），产出 `Qora.app`（`ai.qora.desktop`，`arm64`，adhoc 签名） | 独立拉起 `./nofx` 绑定 `127.0.0.1:18080+`、继承系统代理、冲突检测；内部仍保留 `NOFX_*` 前缀 |
| Python 量化管线 | `.venv`（Py 3.12，`nautilus_trader==1.222.0`、`quantstats==0.0.86`、`backtrader==1.9.78.123`）；`.venv-qlib`（Py 3.11，`pyqlib==0.9.7`、`cvxpy==1.9.4`）；`.venv-openbb`（Py 3.12，`openbb==4.7.2`） | `scripts/backtest/` 107 py、`scripts/factor_mining/` 60 py、`scripts/papers_pipeline/` 13 py、`scripts/autoresearch/` 8 py、`scripts/promotion/` 6 py；旧 Backtrader 仅余 4 处 `import` |
| 数据与研究资产 | `data/data.db`（`1.6 GB` + `13 MB` WAL，`47` 张表）；`data/evolution/ledger.jsonl`（`126` 条事件）；`docs/research/`（`183` 项，`63` 份 prereg 文件 / `61` 份带日期） | NAS 只读 MariaDB `192.168.1.36:3307`（库 `nofx`，`crypto_klines` + `us_daily`）；`data/factor_mining/` 16 个子目录软链至 NAS |

### 2.2 线上运行态核查（`data/data.db` 只读，21 个交易员：14 运行 / 7 停止）

| 类别 | 交易所绑定 | 交易员（运行中） | 关键配置 / 目标文件 |
|---|---|---|---|
| **实盘（2）** | `cex` Binance Futures (`testnet=0`) | `因子量化-加密（实盘）`（bal `500`） | `crypto/quant_targets.json` (`ls_invvol_protected_v1`, `h=3`, `allow_live=true`, 止损 20%/20%, `max_positions_per_side=6`) |
| **实盘（2）** | `cex` Binance Futures (`testnet=0`) | `因子量化-美股（实盘）`（bal `494`） | `us/quant_targets.json` (`mom_ls_invvol_v1`, `h=28`, `allow_live=true`, `drawdown_scale=true`, `5×23`, `us_short_mode=paper`) |
| **已核实纯纸面（2）** | `cex` Binance Futures (`testnet=0`，仅拉取行情) | `美股做空模拟-候选`、`美股做空模拟-对照`（各 `1000`） | `us_stock` 均设 `paper_trading: true`（候选 `short_mode=paper`、对照仅做多）；实盘表 `0/0/0`，全走 `stock_paper_*`（已于 2026-12-20 核实关闭误报） |
| **模拟盘（10）** | `paper` | `因子量化-加密（程序化模拟）`、`因子量化-加密-Qlib多因子（模拟）`、`因子量化-加密-EMA6_60-Vol20（模拟）`、`因子量化-美股（程序化模拟）`、`因子量化-美股-波动率缩放（模拟）`、`因子量化-美股-Qlib多因子（模拟）`、`因子量化-港股-Qlib多因子（模拟）`、`港股永续-多空动量（模拟）`（LLM 策略）、`C1 限价带宽入场（执行层）-对照/-候选` | 各绑定对应 `targets_path` / `paper` 账本 |

- **停止中（7）**：`mac-nofx`、`us-stock`、`美股大师`、`因子 ensemble 参考字段-对照/-候选`、`提前减仓 0.8R（1/3）-对照/-候选`。
- **关键表行数**：`entry_assessments` 237,156、`trader_equity_snapshots` 174,676、`decision_records` 61,890、`ai_charges` 40,746、`gate_shadow_blocks` 19,069、`account_income` 15,327、`trader_fills`/`trader_orders` 各 5,511、`telegram_push_records` 834。
- **演化账本 (`ledger.jsonl`, 126 行)**：`fq_us` 49（最新 `K=47`）、`fq_crypto` 49（`K=49`）、`fq_hk` 11（`K=11`）、`crypto_llm` 14（`K=12`）、`us_llm` 2、`crypto_carry` 1；按阶段 `S1`=122、`S2`=4；按结论 `fail`=70、`pass`=20、`partial`=18、`screen_pass`=6、`fewer_trades`=6、`running`=3、`ended_early`=1、`weak`=1、`strong`=1。

### 2.3 磁盘占用热点

| 路径 | 占用 | 说明 |
|---|---:|---|
| `data/`（总计） | `18 GB` | 其中 `data/promotion/backups/` **14 GB**（11 份历史 SQLite 整库备份，未迁至 NAS）；`data/data.db` 1.6 GB；`data/nofx_desktop.log` 368 MB；`data/factor_mining/` 332 MB |
| `.venv*`（3 个） | `1.72 GB` | `.venv-qlib` 782 MB、`.venv` 734 MB、`.venv-openbb` 207 MB |
| `nofx-console.log` | `479 MB` | 自 `2026-11-28` 停滞的控制台日志 |
| `nofx.bak-*` / `nofx.prev` | `~285 MB` | 根目录 4 份历史二进制备份（另 `nofx` 72 MB） |
| `build/` | `171 MB` | 11-29 遗留构建产物（且与 `Makefile` 的 `build` 目标重名） |
| `protectposition` | `29 MB` | **已提交进 Git 的二进制文件** |

---

## 3. 分层深度问题清单（共 48 项）

### P0 — 严重（安全 / 生产耦合 / 研究失真，7 项）

1. **`railway/start.sh:9-14` 密钥运行时随机生成且不持久**：未设 `RSA_PRIVATE_KEY`/`DATA_ENCRYPTION_KEY` 时每次重启随机生成（且未设 `JWT_SECRET`），重启即永久无法解密库内 API Key。
2. **`docker/Dockerfile.backend:22-34` 明文 HTTP 下载 TA-Lib 0.4.0**：无 TLS、无 SHA-256 校验（且 Go 源码已无 TA-Lib 依赖）。
3. **`docker-compose.yml:12,14` 暴露 `pprof` 与可写 `.env`**：监听 `0.0.0.0:6060` 泄露堆栈/goroutine；`./.env:/app/.env` 读写挂载允许容器篡改宿主机环境文件。
4. **夜间管线与已跟踪模块强依赖 20 个未跟踪 WIP Python 文件**：`run_nightly.sh` 调用 `macro_data`、`ema_cta_targets`、`quant_breaker`、`live_markout_attribution`；`pipeline_lifecycle.py` 导入 `convex_mvo`；`qlib_kernel.py` 导入 `alphapilot_data`、`macro_data`、`microstructure_data`。干净检出或 `git clean` 会直接打挂夜间任务。
5. **`pipeline_lifecycle.py:834-870` 每晚滚动刷新膨胀多重检验 `K`**：`_append_s1_ledger()` 每晚对通过市场写入一条 `stage=S1, verdict=pass` 的 `qlib-{market}-{as_of}` 事件（占 `fq_*` 109 条中的 49 条），扭曲真实假设的 Bonferroni `z_K` 阈值。
6. **单窗口候选特征被提前设为默认值（已被 8.5 年 WF 证伪）**：`qlib_kernel.py` 默认开启 `us: ON/ID=True`、`us: macro=True ('risk4')`、`crypto: LinearModel`，`pipeline_lifecycle.py` 无条件将美股候选切到 `convex_mvo`；但 `risk4` 在 InvVol 对照下退化（`-2.38 bps/d`），且 `2026-12-19` 8.5 年同口径对比中 Qlib `base_180` 显著跑输实盘 `mom_ls_invvol_v1`（`H1` -2.04 bps/d, z=-0.68；`H2` -3.59 bps/d, z=-2.26）。
7. **可变基线输入导致研究不可复现**：`2026-12-12` 两份加密 S1 报告在 10 小时内因 03:00 夜间任务覆盖 `crypto/ensemble.json`（SHA `bc14c9d2` → `a364f943`），同一 `B_cs_ls` 基线 VAL 收益波动 **+37.55 pp**（`-35.40%` → `+2.15%`）。

### P1 — 高危（正确性 / 安全 / 治理 / 失效流程，17 项）

1. **止盈检查收到减仓前的过期账户快照**（`trader/auto_trader_factor_quant.go:445-451`, `auto_trader_factor_quant_risk.go:243-246`）：`fqApplyDrawdownTrimAt` 下单减仓后直接返回旧 `acct` 给 `factorQuantTakeProfitCheckWithAccount`，同一 tick 可能按减仓前数量计算 50%/100% 止盈。
2. **TP 阶段未在 `ErrSubmitUnknown` 时锁定且循环结束后才批量落盘**（`trader/auto_trader_factor_quant_tp.go:233-237,275-280,295-297`）：若首笔 50% 止盈单实为成交但返回未知错误，下轮会再次平 50%（仅余 25%）；循环中途崩溃将丢失已执行阶段。
3. **未提交的分级 TP 默认静默开启且多头永续 ROE 存在数学上限**（`store/strategy_factor_quant.go:121-122`, `trader/auto_trader_factor_quant_tp.go:104-112,175-179`）：`nil` 默认即 100%/200% ROE；按 `qty*mark/lev` 计算保证金时多头 `ROE < lev`，导致 **1× 杠杆下 100%/200% 永不可达、2× 下 200% 不可达**，造成多空严重不对称且悄悄改变既有实盘/模拟盘基线。
4. **`fqExposureLedger` 未初始化现有敞口、下限强抬至 `2.0x` 且过早释放未知订单**（`trader/auto_trader_factor_quant_risk.go:103-115`, `auto_trader_factor_quant_reserve.go:180-198`）：初始 `reservedSum=0`；`max(lev, 2.0)` 抬高 1× 账户预算；`ReleaseUncertainOnSnapshot()` 未经交易所终态对账即清除未知预留。
5. **`GetAccountInfo`/`GetPositions` 存在无保护类型断言与除零**（`trader/auto_trader_decision.go:174-187,246-267`）：任一连接器字段类型异常可触发 panic，`leverage == 0` 产生 `+Inf`/`NaN`。
6. **`crypto/crypto.go` 重放缓存未启用且存储加密缺少 AAD**（`crypto/crypto.go:51-52,287-359,447,468`）：`replay`/`replayMu` 未初始化也未校验（6 分钟窗口开放重放）；`EncryptedString` 未绑定表/列 AAD。
7. **`Makefile` 遗漏 `.PHONY` 目标导致 `make build` 静默跳过**（`Makefile:3,57,69`）：`build`、`build-frontend`、`desktop` 未列入 `.PHONY`，因根目录存在 `build/` 目录，`make build` 与 `make desktop` 误判为已最新。
8. **`.dockerignore` 缺失大体积与遗留产物路径**：*（更正：`.env`、`secrets/`、`data/`、`*.db`、`*.sqlite*` 原先已在第 51–68 行排除）* 原遗漏 `.venv*`、`node_modules/`、`build/`、`Qora.app/`、`nofx.bak-*`、`nofx.prev`、`qora*`、`protectposition`、`config.db*` 及缓存目录（已补齐）。
9. **CI/CD 严重滞后且不拦截失败**：`pr-checks*.yml` 仍固定 Go `1.21` / Node `18`（EOL）；`test.yml` 固定 Go `1.23` 且 `continue-on-error: true`；CI 与 `Makefile` 均未运行前端 lint、Prettier 或 Python `pytest`。
10. **部署配置仍指向旧上游且缺 Python 量化栈**：`docker-compose.{prod,stable}.yml`、`Dockerfile.railway`、`install*.sh` 仍拉取 `NoFxAiOS/nofx`；后端镜像未包含 Python / Qlib / NautilusTrader。
11. **`railway/start.sh:40-57` 使用 `tail -f /dev/null` 作为 PID 1**，`/health` 硬编码 `200 OK`，进程崩溃无法被容器平台感知。
12. **`web/index.html:5-11,27-30` 嵌入上游 Google Tag Manager（`GTM-TM429527`）**，向外部加载跟踪脚本，不适合本地交易终端 / WKWebView。
13. **`web/src/contexts/AuthContext.tsx` 存在 3 处认证边界缺陷**：`JSON.parse(savedUser)` 无异常捕获（`:62,75`）、`logout()` 漏清 `user_id`（`:300-303`）、`returnUrl` 未校验同源/路径（`:117-124,187-191`）。
14. **顾问式审计未阻断生命周期状态**：`quant_breaker_audit.json` 已标记 `hk = BREAKER_KILLED`（`val_neutral_ic=0.01859, nw_t=1.291`），`dsr_audit.md` 全部活跃因子库均为 `OVERFIT_WARNING`（加密 `DSR=0.0001..0.0566`），但 `lifecycle_status.json` 仍标三市场 `s1_passed: true` 并继续更新模拟盘。
15. **加密 holdout 被反复解封 + `annual_return: 0.0` 指标 bug**：`2026-12-12` 三项研究均读取了 `2026-05-30+` holdout；`crypto_multi_engine_weekend_s1_study.py:227` 读取 `"annual_return"` 而非 `nt_engine` 返回的 `"cagr"`，导致两份报告年化收益恒为 `0.0`。
16. **`quant_breaker.py` 夜间未跑对抗测试 + 模拟/交易所绑定待核查**：`audit_nightly_markets()` 仅查 3 项汇总阈值（未跑 docstring 所述的 5 项对抗攻击）；`因子量化-加密-EMA6_60-Vol20（模拟）` 虽 S1 为 `partial` 仍在模拟盘日更运行；`美股做空模拟-候选/-对照` 绑在 `exchanges.type='cex'`（`Binance Futures`, `testnet=0`），需确认是否仅走纸面账本。
17. **Qlib 产物缺失特征元数据且缺缓存时静默回退**：`qlib_kernel.py` / `qlib_worker.py` 未完整落盘微结构、AlphaPilot、ADR、carry+、`macro_subset`、`lambdarank` 开关，加载失败静默返回 `{}` 无告警。

### P2 — 中危（生命周期 / 架构 / 可维护性 / 测试，14 项）

1. **优雅停机不完整**（`main.go:114,174,186,193,220-226`）：`vergex` 用 `context.Background()`、`telegram.Start` 无停机 ctx、`openbb` 无 stop hook、未等待 `eqnnews` 退出即关闭 DB。
2. **API/中间件细节债**（`api/server.go:79,508,563`, `api/route_registry.go:19`）：通配 CORS `*`、`/api/health` 的 `"time"` 恒 `null`、循环内 `defer resp.Body.Close()`、`routeRegistry` 非线程安全。
3. **Telegram 环境与多用户假设**（`telegram/bot.go:46-52,83`）：忽略 `TELEGRAM_BOT_TOKEN` 环境变量；固定取 `users[0]`。
4. **Auth 会话加固缺口**（`auth/auth.go:15,18-21,64`, `config/config.go:73-81`）：可变全局 `JWTSecret`、内存黑名单重启丢失、缺省生成临时随机密钥。
5. **未提交 Go 差异细节**：`fqStockBroker` 误含 `binance.ErrSubmitUnknown` 判断；`GetPartialCloses` 匹配所有 `OPEN` 减仓且不含资金费、`handler_order.go` 吞掉 `pcErr`；TP 仅校验美股窗口缺港股时段门控；`reserve.go` 有 3 处仅测试调用的死方法且 chaos 测试未端到端驱动 `fqRunRebalance`。
6. **大文件膨胀**：Go 侧 13 个文件超 1,100 LOC（`kernel/signal_layer.go` 3,704、`trader/auto_trader_risk.go` 3,287）；前端 5 个页面/编辑器超 1,280 LOC（`ReviewPage` 1,970、`DataPage` 1,851）。
7. **依赖冗余与双驱动**：`gomonkey/v2` 位于主 `require`；同时引入 `modernc.org/sqlite` 与 `mattn/go-sqlite3`；间接拉入 `solana-go`、`mongo-driver`、`elastic/apm`。
8. **桌面端打包硬编码与安全**：`NOFXApp.swift:718-738` 用 `pgrep -x nofx` 可能误杀同名进程；`developerExtrasEnabled=true` 常开；`build_macos_app.sh` 硬编码工作区绝对路径、仅编译 `arm64` 且吞掉 `codesign` 失败。
9. **前端路由混用与静态资源缓存**：`App.tsx` 重复监听 `popstate` 且 `:645` 存在不可达分支；`nginx/nginx.conf` 对非哈希 `/icons/*` 设 `1y immutable`、硬编码 `Connection 'upgrade'` 且缺安全响应头；`start-web.sh` 未绑定 `127.0.0.1`、`dev` 未透传前端端口。
10. **演化账本字段漂移**：126 条事件混用 `prereg`/`prereg_path`、`prereg_hash`/`prereg_sha256`、`z_K`/`z_k`、`timestamp`/`recorded_at`、`delta`/`mean_delta` 等键名。
11. **研究脚本膨胀与测试缺口**：9 个未提交 S1 研究脚本与 DB 写入脚本 `create_ema_cta_paper.py` 无单测；`scripts/papers_pipeline/`（13 个）仅 1 个测试；2 个 `test_fq_us_1388_*.py` 误放根目录导致 `unittest discover` 跳过；大量重复模板。
12. **硬编码绝对路径与脆弱部署脚本**：`/Users/zhangyun/workspace/nofx` 硬编码在 `run_nightly.sh`、`data_fetch.py:38`、`quant_breaker.py:439` 等 7+ 文件；`run_nightly.sh` 日志超 2 MB 直接清空且吞掉退出码；`deploy.sh` 同步 `backtest/` 缺 `--delete`。
13. **Python 多环境版本偏移**：`.venv`（Py 3.12, NumPy 2.5.4, SciPy 1.18.1）vs `.venv-qlib`（Py 3.11, NumPy 2.2.6, SciPy 1.17.1）；`cvxpy` 仅装在 `.venv-qlib`，使 `convex_mvo.py` 随解释器切换求解器。
14. **2026-11-19 遗留架构债仍未关**：`indodax` 可被选为 AI 合约策略、`SetTrustedProxies(nil)` 全站共享限流桶、`LoadUserTradersFromStore` 高频阻塞鉴权请求、`decision_records` 无自动清理、JWT 存 `localStorage`、`baselines.json` 未做首次 `baseline set`。

### P3 — 低危（漂移 / 清理 / 卫生，10 项）

1. **Git 内跟踪 29 MB 二进制 `protectposition`**；根目录遗留 `nofx-console.log`（479 MB）、4 份 `nofx.bak-*` / `nofx.prev`（~285 MB）、无引用的 `config.json`/`config.db`/`data/config.db`、`build/`（171 MB）及未提交 `tmp/`。
2. **`data/promotion/backups/` 堆积 14 GB**（11 份 SQLite 整库冷备，按 `AGENTS.md` 约定应迁至 NAS）。
3. **遥测密钥硬编码**（`telemetry/experience.go:14-15`，默认 `EXPERIENCE_IMPROVEMENT=false` 未启用）。
4. **未提交 `PositionHistory.tsx:705-795` 细节**：硬编码双语三元文案、假设 `USDT` 计价、`pc.fee.toFixed(4)` 缺空值保护。
5. **前端依赖与 Lint 卫生**：`web/package.json` 含 3 个零引用依赖（`@radix-ui/react-slot`、`date-fns`、`qrcode.react`）；`eslint.config.js` 禁用多项关键规则，`npm run lint` 仍传旧 `--ext` 参数；`branding.ts:12` base64 地址与注释不符。
6. **文档历史错误与死链**（本轮已修复主 README、`docs/i18n/zh-CN/README.md`、`docs/README.md` 许可证、`CHANGELOG*.md` 说明及 `docs/reviews/README.md` / `index.json` 索引）：另余 `docs/research/paper-promotion.md`、`scripts/backtest/README.md` 部分 Backtrader 旧述、`docs/research/quant-research-log.html` 最早 22 条缺 `data-id`、`ENCRYPTION_README.md`、`STRATEGY_MODULE*.md`、`X402_STREAMING_PAYMENT.md`、`README.ja.md` 待按需归档/更新。
7. **冗余代码与小缺陷**：`qlib_kernel.py:982-983` 冗余手续费/滑点三元表达式；`wallet/usdc.go` 吞错并忽略 `SetString` 返回；`crypto/crypto.go:412` 全局单例未同步；`api/server.go:242` 与 `auto_trader_decision.go:327` 交易所枚举不全。
8. **`docs/i18n/zh-CN` 以外多语言 README**（`ja`/`ko`/`ru`/`uk`/`vi`）与 `install.sh`（缺 `chmod 600 .env`、未定义 `${CYAN}`、提示顺序矛盾）仍为上游旧模板。
9. **NAS 耦合与明文 MySQL**：16 个 `data/factor_mining/` 子目录软链 NAS（掉盘即失败）；`nas_klines.py` 使用局域网明文 TCP `mysql_native_password`。
10. **FactorQuantConfigEditor.tsx:36-37 文案过期**：仍称美股仅支持模拟盘且无已验证因子，与实盘配置和 UI 开关不一致。

---

## 4. 2026-12-09 ~ 2026-12-19 量化研究摘要（12 项未提交报告）

| 日期 | 研究 | 核心结果（相对基线） | 结论 | 当前系统状态 |
|---|---|---|---|---|
| 12-09 | `p0-qlib-rank-mvo` | 仅美股 H2 Convex MVO 改善（+7.90%→+25.53%, SR 0.528→0.992, z=+0.98）；其余 8 项 fail | 1 `partial` / 8 `fail` | **已默认接入**美股候选构建 |
| 12-09 | `p1-orthogonal-features` | 美股 ON/ID +7.90%→+41.82%（z=+1.52）；加密 carry+ +0.71 bps/d；港股均 fail | 2 `partial` / 2 `fail` | **已默认开启** `us: ON/ID=True` |
| 12-09 | `p2-us-combined-s1` | 美股 ON/ID + Convex MVO：+7.90%→+50.74%, SR 0.528→1.657, 换手 0.776→0.111 | `screen_pass` | 仅模拟盘候选 |
| 12-12 | `crypto-ema6-60-cta` | 双向 EMA6/60 CTA + Vol20（**holdout 未封存**，`annual_return` 恒 0 bug） | 2 `partial` | **已接夜间与模拟盘** |
| 12-12 | `crypto-weekend-gate` | 周末减仓/空仓证伪（-2.63/-3.90 bps/d） | 2 `fail` | 否决 |
| 12-12 | `crypto-multi-engine-weekend` | 多引擎 + 周末 38h 回归（**holdout 未封存**） | 3 `partial` | 未接入 |
| 12-14 | `us-macro-features` | +20 宏观特征 IC 下滑；压力缩放无变动 | 1 `partial` / 1 `fail` | 被 12-15 取代 |
| 12-15 | `us-macro-subset-ablation` | `risk4` MVO +39.62%→+52.09%（SR 1.377→1.691），**但 InvVol 退化 -2.38 bps/d** | `risk4` `screen_pass` | **已默认开启** `us: risk4` |
| 12-17 | `crypto-microstructure` | `ofi7` 减亏（-16.92%→-6.09%, p=0.476） | 3 `partial` | 默认关闭 |
| 12-18 | `alphapilot-orthogonal-s1` | 美股 `sue4` +79.70%→+92.89%（发现 36/526 幸存者偏差缺口）；加密为负 | 美股 `partial` / 加密 `fail` | 默认关闭 |
| 12-18 | `us-sue4-walkforward` | 8 折 2018–2026H1 滚动：`base_180` +11.21% vs `sue4_184` +7.20%（-0.17 bps/d, 2/8+） | `fail` | 否决 |
| 12-19 | `fq-us-live-vs-qlib` | **8.5 年同口径对比线上实盘**：`mom_ls_invvol_v1` **+84.47% / SR 0.668 / DD -22.12%** vs Qlib `base_180` +8.05% / SR 0.145 / DD -51.59%（H2 -3.59 bps/d, z=-2.26） | 2 `fail` | **实盘维持 `mom_ls_invvol_v1`** |

---

## 5. 推荐整改优先级

1. **立即处理（编译与实盘前）**：
   - 修复未提交 Go 分级 TP 与 `fqExposureLedger` 的 4 项 P1 问题（刷新减仓后 `acct`、显式开关默认关闭并确认多头 ROE 口径、`ErrSubmitUnknown` 阶段保护与即时落盘、现有敞口入账与终态对账释放）。
   - 核查 `美股做空模拟-对照`（`short_mode=None`）为何绑定在 `Binance Futures (testnet=0)`。
   - 清理或提交依赖的 20 个未跟踪 Python WIP 文件，避免夜间任务断链；停止 `_append_s1_ledger()` 对 `K` 的每日膨胀；复核是否撤回尚未经长周期证实的 Qlib 默认特征开关。
2. **短期加固（1 周内）**：
   - 修复 `Makefile` `.PHONY`、补充 `.dockerignore`、移除 `web/index.html` 的 GTM、修正 `railway/start.sh` / `Dockerfile.backend` / `docker-compose.yml`（若仍保留 Docker/Railway 部署路径）。
   - 将 `data/promotion/backups/`（14 GB）迁至 NAS，清理 `nofx-console.log` 与多余 `nofx.bak-*`，决定是否从 Git 历史/工作树移除 `protectposition`（29 MB）。
   - 修复 `crypto_multi_engine_weekend_s1_study.py:227` 的 `cagr` 字段名与 `AuthContext.tsx` 3 处边界 bug。
3. **中期治理（持续演进）**：
   - 对齐 GitHub Actions Go/Node 版本并接入 lint + pytest；执行 `baselines.json` 首次基线登记；接入 `quant_breaker` 阻断门控；统一 `ledger.jsonl` schema 并拆分超大 Go/TSX 文件。
   - 每次重大审查与架构升级同步登记至 [系统审查与升级日志](README.md) 与 [index.json](index.json)。

---

## 6. 修复闭环记录（2026-12-19 第一批：P0/P1 + 阶段性 Qora 品牌替换）

经用户确认三项关键决策（安全分阶段 `nofx` → `Qora` 更名、分级 TP 默认关闭并改用开仓保证金 ROE、Qlib 单窗口默认特征回退为 opt-in），本轮共完成 **22 项修复/缓解（余 26 项 open）**：

| 分类 | 已闭环 / 缓解 | 仍开放 / 后续动作 |
|---|---|---|
| **P0（6/7）** | P0-1（`railway/start.sh` 强制持久化密钥）、P0-2（`Dockerfile.backend` 移除明文 TA-Lib、锁 `alpine:3.21`、非 root `qora`）、P0-3（`docker-compose.yml` 去 `6060`、`.env:ro`、绑 `127.0.0.1`）、P0-4（`qlib_kernel.py`/`pipeline_lifecycle.py` 懒加载 + `run_nightly.sh` `[ -f ]` 守卫与日志轮转）、P0-5（`FM_RECORD_S1_LEDGER` 默认关闭不再膨胀 `K`）、P0-6（`crypto: ensemble`、`us: ON/ID=False`、`us: macro=False`、美股 `convex_mvo` 改 opt-in） | **P0-7**：未来加密研究需锁定不可变基线快照 SHA；20 个未跟踪 WIP 文件保留在工作区待人工提交/归档 |
| **P1（17/17）** | P1-1~P1-15、P1-17 同前；**P1-16（2026-12-20 核实闭环）**：`quant_breaker.py` docstring 与 `QORA_DATA_DIR`/`NOFX_DATA_DIR` 已修复；经只读核查 `data/data.db`，`美股做空模拟-对照`/`候选` 均锁定 `stock_config.paper_trading=true`（`trader_orders`/`fills`/`positions` 均为 `0/0/0`，实际全走 `stock_paper_*`，排除实盘误报）；用户确认保留模拟盘 `因子量化-加密-EMA6_60-Vol20（模拟）` 作为探索性前向观察（明确不视作已过 S1 `screen_pass` 的正式 S2 候选） | 无（历史 `2026-12-12` 加密 JSON 报告按冻结原则未重跑） |
| **顺带修复（P3）** | `FactorQuantConfigEditor.tsx` 过期文案、`branding.ts` Qora 化、`install.sh` 补 `CYAN` 与 `chmod 600 .env`、`install-stable.sh` 补 `chmod 600 .env`、`qlib_kernel.py` 冗余手续费/滑点三元清理、`AGENTS.md` / 主 README 确立 Qora 身份 | P2×14 与其余 P3 留待后续迭代（含 `data/promotion/backups` 14 GB 迁 NAS、`protectposition` Git 移除、`crypto/context.go` 重复 replay 清理、`test_quant_targets.py` 旧断言 3 条同步、CI `npm run lint` 启用等） |

**验证汇总：**
- Go：`go test -v ./store ./crypto` PASS；`go test -v ./trader -run "FactorQuant|FQ|TP|Decision|Replay|Crypto|GetAccountInfoAndPositions"` PASS；`go build -o /tmp/qora_verify_build .` PASS（未覆盖运行中 `./nofx`）。
- Python：`pytest` `factor_mining` 6 文件 **33 passed**（含真实 `pyqlib` E2E）；`backtest` 2 文件 **10 passed**；`bash -n run_nightly.sh` 及临时目录烟测 PASS（注：`test_quant_targets.py` 有 3 条历史断言因早期 WIP 扩展脚本步骤数而失败，未改动）。
- Web / Infra：`AuthContext.test.tsx` **4 passed**；`npm run build`（`tsc && vite build`）PASS；`sh -n railway/start.sh`、`bash -n install.sh install-stable.sh`、`make -n build build-frontend desktop` PASS。
- 实盘保护：未重启/覆盖运行中进程，未修改 `data/data.db`、`data/evolution/ledger.jsonl` 或 `.env`。

---

## 7. 修复闭环记录（2026-12-19 第二批：P2/P3 与文档/测试收敛）

本批新增 **7 项闭环**，叠加 2026-12-20 核实闭环 `P1-16`（累计 **30/48 fixed，P1 17/17 清零，余 18 项 open/partial**）及多项局部加固：

| 模块 | 本批已修复 | 验证结果 / 说明 |
|---|---|---|
| **Go 后端** | `P2-1`（`main.go` 接通 `vergex`/`telegram.StartWithContext`/`eqnnews` 优雅停机与等待）、`P2-2`（`/api/health` RFC3339 `time`、`getPublicIPFromAPI` 逐次关 body、`routeRegistry` 加锁去重、`CORS_ALLOWED_ORIGINS` 白名单 opt-in、交易所 schema 补齐）、`P2-3`（`TELEGRAM_BOT_TOKEN` 回退）、`P2-4`（`auth` `jwtConfigMu` + `IsTokenBlacklisted` `RLock`）、`P2-5`（`partial_closes_error` 透出）、`P2-14`（`NewAutoTrader` 拒 `indodax`、`buildAccountContext` 安全断言）、`P3-7`（`crypto/context.go` 去掉重复 replay、`globalCryptoServiceMu`、`wallet/usdc.go` 校验/复用客户端/错误传播） | `go test ./api` PASS；`go test -race ./auth ./crypto ./wallet ./telegram ./provider/vergex ./provider/eqnnews` PASS；`go test ./trader -run "FactorQuant|FQ|TP|Decision|AccountContext|Indodax"` PASS；`go build -o /tmp/qora_verify_batch2 .` PASS（已删临时二进制） |
| **Python 量化与文档** | `P0-7` 基础工具（新增 `scripts/backtest/baseline_pin.py` + 4/4 单测）、`P2-11`（2 个误放根测试移入 `scripts/backtest/tests/`）、`P2-12`（`data_fetch.py` / `deploy.sh` 支持 `QORA_*` / `NOFX_*`）、修复 `test_quant_targets.py` 3 条历史断言、`.env.example` 去重复 `DB_TYPE`、更新 `scripts/backtest/README.md` 与 `docs/research/paper-promotion.md` | 4 个测试文件 **55 passed**（余 3 条因沙盒禁止访问 `/Volumes/homes/liz/nofx_data` NAS 软链报 `PermissionError`，非逻辑失败）；`sh -n scripts/factor_mining/deploy.sh` PASS |
| **Web / Nginx / 脚本 / 归档文档** | `P2-9`（`App.tsx` 去重复 `popstate` 与不可达 `data` 分支、`nginx/nginx.conf` 补 `$connection_upgrade` 映射/拆分 `/assets/` 与图标缓存/安全响应头/`client_max_body_size`、`start-web.sh` 默绑 `127.0.0.1` + `dev` 传端口 + Qora 文案、`vite.config.ts` 代理可配置）、`P3-4`（`PositionHistory.tsx` `pc.fee` 空值保护 + 多计价后缀正则）、`P3-5`（`web/package.json` 去掉 ESLint 9 `--ext`）、`P3-6`（补齐 `quant-research-log.html` 22 条 `data-id`、修 `docs/README.md` 2 处死链、为 `ENCRYPTION_README.md`/`STRATEGY_MODULE*.md`/`X402_STREAMING_PAYMENT.md` 增归档声明）、`P3-10`（同步 `FactorQuantConfigEditor.test.tsx` 断言）、`build_macos_app.sh` `codesign` 失败告警 | `web` `npm run build` PASS；**34/34 测试文件、320/320 用例全绿**；`bash -n start-web.sh scripts/build_macos_app.sh` PASS |

**仍需人工决策 / 后续专项迭代（不擅自改动实盘或删除数据）：**
1. **磁盘与仓库清理（P3-1 / P3-2）**：`data/promotion/backups/`（14 GB）迁 NAS、`nofx-console.log`（479 MB）与旧 `nofx.bak-*`（~285 MB）、`build/`（171 MB）清理、Git 跟踪的 `protectposition`（29 MB）移除。
2. **专项架构治理**：`P0-7` 在未来加密研究接入 `baseline_pin.py`；`baselines.json` 首次 `baseline set`；`ledger.jsonl` schema 统一；大文件拆分与 `gomonkey`/双 SQLite 驱动整理；`web/package.json` 3 个零引用依赖（联网环境下清理并同步 lockfile）与 ESLint 规则收紧。
