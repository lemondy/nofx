<h1 align="center">Qora</h1>

<p align="center">
  <strong>单用户自托管 AI 与程序化量化交易平台。</strong><br/>
  <strong>加密货币永续 · 美股（bStock 与 5×23 TradFi 永续）· 港股永续映射</strong>
</p>

<p align="center">
  <a href="../../../LICENSE"><img src="https://img.shields.io/badge/License-AGPL--3.0-blue.svg?style=flat" alt="License"></a>
  <img src="https://img.shields.io/badge/Go-1.25.3-00ADD8?style=flat&logo=go" alt="Go">
  <img src="https://img.shields.io/badge/React-18.3%20%2B%20Vite%206-61DAFB?style=flat&logo=react" alt="React">
  <img src="https://img.shields.io/badge/macOS-Qora.app%20(WKWebView)-111111?style=flat&logo=apple" alt="Qora macOS">
  <img src="https://img.shields.io/badge/Quant-NautilusTrader%20%2B%20Qlib-2F6F4E?style=flat" alt="Quant Stack">
</p>

<p align="center">
  <a href="../../../README.md">English</a> ·
  <strong>中文</strong> ·
  <a href="../../reviews/README.md">系统审查与升级日志</a> ·
  <a href="../../architecture/README.zh-CN.md">架构文档</a> ·
  <a href="../../research/quant-research-log.html">量化研究记录</a>
</p>

> **分支说明：** 本仓库（`lemondy/nofx`）衍生自开源项目 [`NoFxAiOS/nofx`](https://github.com/NoFxAiOS/nofx)（AGPL-3.0，上游分叉点 `2026-04-04`），已演进为单用户自托管交易与量化研究平台。Web 界面与 macOS 桌面客户端已启用 **Qora** 品牌，Go 模块、可执行文件名及部分环境变量沿用 `nofx`。
>
> **已下线的上游能力：** 旧版 **x402 / Claw402** USDC 钱包支付与 Go 侧 **TA-Lib** 依赖均已移除；`docs/i18n/{ja,ko,ru,uk,vi}/` 与根目录 `README.ja.md` 仅为上游历史快照。

---

## 核心交易与研究能力

系统包含 **四种运行形态** 以及独立的 **Python 量化研究与因子挖掘管线**：

| 模式 | 核心路径 | 当前状态与说明 |
|:-----|:---------|:---------------|
| **LLM 交易（`ai_trading`）** | `kernel/` → `trader/` | 行情、指标、扫描器证据与风控硬门控预计算后注入提示词，LLM 决策经程序化校验再下单 |
| **程序化因子量化（`factor_quant`）** | `scripts/factor_mining/` → `trader/auto_trader_factor_quant*.go` | 纯程序化目标权重调仓（不经 LLM）；默认强制模拟盘，支持显式 `allow_live=true` 开启币安合约实盘（加密、美股 TradFi `5×23`、港股永续） |
| **美股引擎（`us_stock`）** | `kernel/stockengine/` | Binance bStock / TradFi 永续、`5×23` 交易时段调度、纸面账本与美股做空模拟验证 |
| **网格交易（`grid_trading`）** | `kernel/grid_engine.go` | 结合市场体制识别的网格引擎 |

### 其他关键模块

- **量化研究与回测：** 默认回测引擎 `NautilusTrader 1.222.0` + `QuantStats 0.0.86`（`scripts/backtest/nt_engine.py`），`pyqlib 0.9.7` 因子建模子进程（`scripts/factor_mining/qlib_kernel.py`），只读 NAS MariaDB K 线客户端（`scripts/backtest/nas_klines.py`），夜间自动化（`run_nightly.sh`），论文管线（`scripts/papers_pipeline/`），以及 S1/S2/S3 增量评估与 `data/evolution/ledger.jsonl` 账本。
- **消息与快讯：** Telegram Agent（长轮询、API 白名单与 `/confirm` 变更确认）、**EquationNews**（`provider/eqnnews/`）信号中继及 7 天推送历史。
- **资金对账与可观测性：** `fundsledger`（Modified Dietz 资金归因）、`netmeter`（HTTP/WS 流量统计）、`SystemQualityPage`、`CodeReviewHistoryPage`（`GET /api/code-reviews`）、加密多头席位影子观测。
- **安全边界：** 单用户 JWT + bcrypt + 数据库吊销表、`.env` RSA/AES 存储与传输加密、拨号期 DNS 校验的 SSRF 防护（`security/url_validator.go`）及交易员接口归属校验。
- **macOS 桌面端（`Qora.app`）：** 原生 Swift `AppKit + WKWebView`（`desktop/macos/NOFXApp.swift`），独立拉起 `127.0.0.1:18080+` 后端，继承系统代理并检测重复进程冲突。

---

## 支持市场、交易所与 AI 模型

### 市场
- **加密货币永续合约**（以 Binance 合约为主）
- **美股**（Binance bStock / TradFi 股权永续 `5×23` + SQLite 纸面账本）
- **港股**（Binance 港股永续映射）

### 交易所适配器（代码接入 `12` 类 + `binance_bstock`）
- **CEX：** `binance`、`bybit`、`okx`、`bitget`、`kucoin`、`gate`、`indodax`（*现货骨架，见已知债务*）
- **Perp-DEX：** `hyperliquid`、`aster`、`lighter`
- **美股 / 模拟盘：** `binance_stocks`（`binance_bstock`）、`paper`

### AI 模型提供商（`9` 家内置 + 自定义 OpenAI 兼容端点）
`deepseek` · `openai` · `claude` · `qwen` · `gemini` · `grok` · `kimi` · `minimax` · `glm` · 自定义/局域网端点（*不含 Claw402 / x402*）

---

## 系统架构

```text
  Web 控制台（React 18.3 / Vite 6 / TS 5.8） ◄── Qora.app（macOS WKWebView）
                       │ /api（JWT，经 nginx / Vite / WKWebView 代理）
                       ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │                         Go 后端（go 1.25.3）                           │
  │  api/（Gin）· auth/ · crypto/ · security/（SSRF）· netmeter/ · store/  │
  │  manager/ ──► trader/AutoTrader（ai_trading | grid | us_stock | fq）   │
  │                  ├─ kernel/（LLM 提示词、信号层、stockengine、网格）   │
  │                  ├─ mcp/（9+自定义 AI 提供商）                         │
  │                  ├─ telegram/（Agent + 通知）· provider/eqnnews/       │
  │                  ├─ fundsledger/（Modified Dietz）                     │
  │                  └─ 交易所适配器（12 类已接入 + paper）                │
  └──────────────────────────┬─────────────────────────────────────────────┘
                             │ data/data.db（SQLite WAL，47 张表）
  ┌──────────────────────────▼─────────────────────────────────────────────┐
  │                     Python 量化研究与挖掘管线                          │
  │  .venv        : NautilusTrader 1.222.0 + QuantStats 0.0.86 + LightGBM  │
  │  .venv-qlib   : pyqlib 0.9.7 + CVXPY 1.9.4（Qlib 隔离子进程）          │
  │  .venv-openbb : OpenBB 4.7.2 sidecar（可选，:6900）                    │
  │  数据层       : NAS MariaDB（只读）+ 本地/NAS 软链 factor_mining/      │
  │  研究治理     : 预注册 SHA-256 · evolution/ledger.jsonl · promotion/   │
  └────────────────────────────────────────────────────────────────────────┘
```

---

## 当前系统快照（2026-12-19）

| 指标 | 当前值 |
|:-----|:-------|
| Git 基线 / 提交数 | `c2093f1a`（`dev`，`2026-12-08`，`1,854` 次提交，`0` 个 Tag）+ 12-09~12-19 工作区变更 |
| 最新深度审查 | [**2026-12-19 系统深度审查**](../../reviews/SYSTEM_REVIEW_2026-12-19.md)（共 `48` 项：已闭环/缓解 `30` 项 — `P0 6/7`、`P1 17/17`，余 `18` 项，状态：`partial`） |
| 代码规模 | Go：`20` 包 / `415` 源码（`138.7k` LOC）/ `486` 测试（`93.8k` LOC）；Web：`33` 个测试文件；`scripts/`：`195` 个顶层 `.py` |
| 运行数据库（`data/data.db`） | `1.6 GB`（`47` 张表）；`21` 个交易员（`14` 运行中：`2` 实盘 `factor_quant`、`12` 模拟盘含 `2` 个借 Binance 行情源的 `paper_trading=true` 美股做空模拟；`7` 停止） |
| 研究资产 | 研究日志 `104` 条 · `ledger.jsonl` `126` 行 · 预注册文档 `63` 份（`61` 份带日期） |

> **当前遗留事项（详见 [2026-12-19 审查报告](../../reviews/SYSTEM_REVIEW_2026-12-19.md)）：** 已闭环/缓解 `30/48` 项（`P0 6/7`、**`P1 17/17` 清零**）。`美股做空模拟-对照`/`候选` 已核实为纯纸面（`0/0/0`），`EMA6_60-Vol20` 保留在模拟盘作探索性前向观察。其余需人工确认或专项 PR 处理：`data/promotion/backups/` 14 GB 迁 NAS、移除 Git 跟踪的 `protectposition`（29 MB）、后续加密研究接入 `baseline_pin.py` 及大文件/依赖整理。

---

## 本地开发与启动

**前置依赖：** Go `1.25.3`、Node.js `20+`、Python `3.12` / `3.11`（`uv` 管理 `.venv`、`.venv-qlib`、`.venv-openbb`）。**Go 构建已不再依赖 TA-Lib。**

```bash
# 1. 初始化环境配置（切勿提交 .env）
cp .env.example .env

# 2. 编译 Go 后端（已修复 Makefile .PHONY）
make build   # 或：go build -o nofx

# 3. 启动前后端（如需代理访问交易所请显式传 HTTPS_PROXY）
HTTPS_PROXY=http://127.0.0.1:7890 ./start-web.sh start

# 或单独启动前端开发服务器
cd web && npm install && npm run dev
```

**macOS 桌面端（`Qora.app`）：**

```bash
go build -o nofx && (cd web && npm run build) && ./scripts/build_macos_app.sh
open Qora.app
```

> **关于 Docker / Railway / `install.sh`：** 仓库内既有 `docker-compose.{prod,stable}.yml`、`Dockerfile.railway` 与 `install*.sh` 仍指向旧上游 `NoFxAiOS/nofx`，且镜像未内置 Python 量化管线；如需容器部署，请先参考 [`SYSTEM_REVIEW_2026-12-19.md`](../../reviews/SYSTEM_REVIEW_2026-12-19.md) 中的 P0/P1 部署风险。

---

## 审查、升级日志与文档导航

| 文档 | 说明 |
|:-----|:-----|
| [**系统审查与升级日志（`docs/reviews/README.md`）**](../../reviews/README.md) | **按时间倒序汇总历次审查报告、架构升级时间线与新增记录模板**（机器清单：[`docs/reviews/index.json`](../../reviews/index.json)，供 `GET /api/code-reviews` 读取） |
| [2026-12-19 系统深度审查报告](../../reviews/SYSTEM_REVIEW_2026-12-19.md) | 全栈现状盘点、线上运行态与 P0–P3 分级问题清单 |
| [架构文档（中文）](../../architecture/README.zh-CN.md) / [（EN）](../../architecture/README.md) | 模块实现与设计文档总览 |
| [回测引擎权威规范](../../../scripts/backtest/README.md) | `NautilusTrader` + `QuantStats` 与 NAS MySQL 口径 |
| [量化研究记录](../../research/quant-research-log.html) | 全部 `104` 条策略/因子实验（含失败结果） |
| [FAQ（中文）](../../guides/faq.zh-CN.md) / [（EN）](../../guides/faq.en.md) | 常见问题与排查 |
| [历史更新日志（中文）](../../../CHANGELOG.zh-CN.md) / [（EN）](../../../CHANGELOG.md) | 上游 `v1.0.0–v3.0.0` 归档记录（截至 `2025-10-30`） |
| [文档中心](../../README.md) | 全仓库文档索引 |

---

## 许可证与风险提示

- **许可证：** [AGPL-3.0](../../../LICENSE)（上游来源：[`NoFxAiOS/nofx`](https://github.com/NoFxAiOS/nofx)）。
- **风险提示：** AI 或程序化自动实盘交易具有重大资金亏损风险，仅建议在充分预注册验证和模拟盘观察后再谨慎启用实盘。详见 [DISCLAIMER.md](../../../DISCLAIMER.md) 与 [SECURITY.md](../../../SECURITY.md)。
