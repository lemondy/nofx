<h1 align="center">Qora</h1>

<p align="center">
  <strong>Self-hosted AI &amp; programmatic quantitative trading platform.</strong><br/>
  <strong>Crypto Perpetuals · US Stocks (bStock &amp; 5×23 TradFi Perps) · HK Equity Perpetuals</strong>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-AGPL--3.0-blue.svg?style=flat" alt="License"></a>
  <img src="https://img.shields.io/badge/Go-1.25.3-00ADD8?style=flat&logo=go" alt="Go">
  <img src="https://img.shields.io/badge/React-18.3%20%2B%20Vite%206-61DAFB?style=flat&logo=react" alt="React">
  <img src="https://img.shields.io/badge/macOS-Qora.app%20(WKWebView)-111111?style=flat&logo=apple" alt="Qora macOS">
  <img src="https://img.shields.io/badge/Quant-NautilusTrader%20%2B%20Qlib-2F6F4E?style=flat" alt="Quant Stack">
</p>

<p align="center">
  <strong>English</strong> ·
  <a href="docs/i18n/zh-CN/README.md">中文</a> ·
  <a href="docs/reviews/README.md">Review &amp; Upgrade Log</a> ·
  <a href="docs/architecture/README.md">Architecture</a> ·
  <a href="docs/research/quant-research-log.html">Quant Research Log</a>
</p>

> **Fork notice:** This repository (`lemondy/nofx`) is a heavily evolved single-user self-hosted trading & quant research platform forked from [`NoFxAiOS/nofx`](https://github.com/NoFxAiOS/nofx) (AGPL-3.0, upstream merge-base `2026-04-04`). The Web UI and macOS desktop client are branded **Qora**; internal Go module, CLI binary, and some env prefixes remain `nofx`.
>
> **Deprecated upstream features:** Legacy **x402 / Claw402** USDC wallet payment flows and **TA-Lib** Go dependencies have been removed. Legacy language READMEs under `docs/i18n/{ja,ko,ru,uk,vi}/` and `README.ja.md` are retained as historical upstream snapshots.

---

## Trading & Research Capabilities

The platform runs **four execution modes** alongside a standalone **Python quantitative research pipeline**:

| Mode | Path | Status & Scope |
|:-----|:-----|:---------------|
| **LLM Trading (`ai_trading`)** | `kernel/` → `trader/` | Pre-computed market data, indicators, scanner evidence, and risk gates injected into structured prompts; LLM produces decisions verified programmatically before execution |
| **Programmatic Factor Quant (`factor_quant`)** | `scripts/factor_mining/` → `trader/auto_trader_factor_quant*.go` | Purely programmatic target-weight rebalancing (no LLM). Paper-first by default; supports `allow_live=true` opt-in on Binance Futures (Crypto, US TradFi `5×23`, HK perpetuals) |
| **US Stock Engine (`us_stock`)** | `kernel/stockengine/` | US equities via Binance bStock / TradFi perps (`5×23` session scheduling), paper ledger, and short-paper testing |
| **Grid Trading (`grid_trading`)** | `kernel/grid_engine.go` | Regime-aware grid trading engine |

### Additional Core Features

- **Quantitative Research & Backtesting:** `NautilusTrader 1.222.0` + `QuantStats 0.0.86` default backtest engine (`scripts/backtest/nt_engine.py`), `pyqlib 0.9.7` linear/ranking factor worker (`scripts/factor_mining/qlib_kernel.py`), read-only NAS MariaDB K-line store (`scripts/backtest/nas_klines.py`), nightly automation (`run_nightly.sh`), paper-research pipeline (`scripts/papers_pipeline/`), and strict S1/S2/S3 incremental evaluation (`data/evolution/ledger.jsonl`).
- **News & Notifications:** Telegram Agent (long-polling + allowlisted API tool with `/confirm` nonce for mutations), **EquationNews** (`provider/eqnnews/`) signal relay, and 7-day push history.
- **Portfolio Accounting & Observability:** `fundsledger` (Modified Dietz reconciliation), `netmeter` (HTTP/WS traffic metering), `SystemQualityPage`, `CodeReviewHistoryPage` (`GET /api/code-reviews`), and executable long-seat shadow observation.
- **Security Hardening:** Single-user JWT + bcrypt + DB token revocation, AES-GCM/RSA `.env` encryption, SSRF dial-time validator (`security/url_validator.go`), and IDOR-checked trader routes.
- **macOS Desktop Client (`Qora.app`):** Native Swift AppKit + WKWebView wrapper (`desktop/macos/NOFXApp.swift`) with independent `127.0.0.1:18080+` backend lifecycle, system proxy inheritance, and duplicate-process conflict guard.

---

## Markets, Exchanges & AI Providers

### Markets
- **Crypto Perpetual Futures** (Binance Futures primary)
- **US Equities** (Binance bStock / TradFi equity perpetuals with `5×23` schedule + SQLite paper ledger)
- **Hong Kong Equities** (Binance HK equity perpetual mapping)

### Exchange Adapters (`12` wired types + `binance_bstock`)
- **CEX:** `binance`, `bybit`, `okx`, `bitget`, `kucoin`, `gate`, `indodax` *(spot skeleton — see open debt)*
- **Perp-DEX:** `hyperliquid`, `aster`, `lighter`
- **Equities / Sim:** `binance_stocks` (`binance_bstock`), `paper`

### AI Providers (`9` built-in + custom OpenAI-compatible endpoints)
`deepseek` · `openai` · `claude` · `qwen` · `gemini` · `grok` · `kimi` · `minimax` · `glm` · custom / LAN endpoints *(no Claw402 / x402)*

---

## System Architecture

```text
  Web Dashboard (React 18.3 / Vite 6 / TS 5.8)  ◄──  Qora.app (macOS WKWebView)
                       │ /api (JWT, proxied via nginx / Vite / WKWebView)
                       ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │                         Go Backend (go 1.25.3)                         │
  │  api/ (Gin) · auth/ · crypto/ · security/ (SSRF) · netmeter/ · store/  │
  │  manager/ ──► trader/AutoTrader (ai_trading | grid | us_stock | fq)    │
  │                  ├─ kernel/ (LLM prompts, signals, stockengine, grid)  │
  │                  ├─ mcp/ (9+custom AI providers)                       │
  │                  ├─ telegram/ (Agent + notify) · provider/eqnnews/     │
  │                  ├─ fundsledger/ (Modified Dietz)                      │
  │                  └─ Exchange adapters (12 wired + paper)               │
  └──────────────────────────┬─────────────────────────────────────────────┘
                             │ data/data.db (SQLite WAL, 47 tables)
  ┌──────────────────────────▼─────────────────────────────────────────────┐
  │                  Python Quant Research Pipeline                        │
  │  .venv        : NautilusTrader 1.222.0 + QuantStats 0.0.86 + LightGBM  │
  │  .venv-qlib   : pyqlib 0.9.7 + CVXPY 1.9.4 (Qlib worker subprocess)    │
  │  .venv-openbb : OpenBB 4.7.2 sidecar (optional, :6900)                 │
  │  Data         : NAS MariaDB (read-only) + local/NAS factor_mining/     │
  │  Governance   : Prereg SHA-256 · evolution/ledger.jsonl · promotion/   │
  └────────────────────────────────────────────────────────────────────────┘
```

---

## Current Status Snapshot (2026-12-19)

| Metric | Value |
|:-------|:------|
| Git HEAD / History | `c2093f1a` (`dev`, `2026-12-08`, `1,854` commits, `0` tags) + active Dec 9–19 working tree |
| Latest Deep Review | [**2026-12-19 System Deep Review**](docs/reviews/SYSTEM_REVIEW_2026-12-19.md) (`48` findings: `30` closed/mitigated — `P0 6/7`, `P1 17/17`, `18` open/partial, status: `partial`) |
| Codebase Size | Go: `20` packages / `415` src files (`138.7k` LOC) / `486` test files (`93.8k` LOC); Web: `33` test files; `scripts/`: `195` top-level `.py` files |
| Runtime DB (`data/data.db`) | `1.6 GB` (`47` tables); `21` traders (`14` running: `2` live `factor_quant`, `12` paper incl. `2` `us_stock` `paper_trading=true` on Binance quote feed; `7` stopped) |
| Research Assets | `104` entries in research log · `126` events in `data/evolution/ledger.jsonl` · `63` prereg docs (`61` dated) |

> **Important open items (see [2026-12-19 review](docs/reviews/SYSTEM_REVIEW_2026-12-19.md)):** `30/48` findings are closed/mitigated (`P0 6/7`, **`P1 17/17`**). US-short paper traders are verified pure paper (`0/0/0` live orders), and `EMA6_60-Vol20` remains in paper strictly as exploratory forward observation. Remaining items require explicit user decisions or dedicated PRs: migrating `14 GB` of local SQLite snapshots in `data/promotion/backups/`, untracking `protectposition` (`29 MB`), adopting `baseline_pin.py` in future crypto studies, and large-file/dependency refactors.

---

## Local Development & Running

**Prerequisites:** Go `1.25.3`, Node.js `20+`, Python `3.12` / `3.11` (via `uv` for `.venv`, `.venv-qlib`, `.venv-openbb`). **TA-Lib is no longer required for the Go build.**

```bash
# 1. Configure environment (never commit .env)
cp .env.example .env

# 2. Build Go backend (`make build` now works via .PHONY)
make build   # or: go build -o nofx

# 3. Start backend + frontend via helper script (set HTTPS_PROXY if required for exchanges)
HTTPS_PROXY=http://127.0.0.1:7890 ./start-web.sh start

# Or develop frontend separately
cd web && npm install && npm run dev
```

**macOS Desktop App (`Qora.app`):**

```bash
go build -o nofx && (cd web && npm run build) && ./scripts/build_macos_app.sh
open Qora.app
```

> **Note on Docker / Railway / `install.sh`:** Existing `docker-compose.{prod,stable}.yml`, `Dockerfile.railway`, and `install*.sh` still reference upstream `NoFxAiOS/nofx` and do not bundle the Python quant pipeline. Review the P0/P1 deployment findings in [`SYSTEM_REVIEW_2026-12-19.md`](docs/reviews/SYSTEM_REVIEW_2026-12-19.md) before using container deployment in production.

---

## Reviews, Upgrades & Documentation

| Document | Purpose |
|:---------|:--------|
| [**System Review & Upgrade Log (`docs/reviews/README.md`)**](docs/reviews/README.md) | **Time-series log of every system review, architectural upgrade phase, and template for future records** (machine-readable index: [`docs/reviews/index.json`](docs/reviews/index.json), served at `GET /api/code-reviews`) |
| [2026-12-19 Deep System Review](docs/reviews/SYSTEM_REVIEW_2026-12-19.md) | Full-stack snapshot, live/paper audit, and prioritized P0–P3 findings |
| [Architecture Docs (EN)](docs/architecture/README.md) / [(中文)](docs/architecture/README.zh-CN.md) | Deep-dive module internals & design docs |
| [Backtest Engine Spec](scripts/backtest/README.md) | Canonical `NautilusTrader` + `QuantStats` & NAS MySQL usage |
| [Quant Research Log](docs/research/quant-research-log.html) | All `104` strategy/factor experiments (including failures) |
| [FAQ (EN)](docs/guides/faq.en.md) / [(中文)](docs/guides/faq.zh-CN.md) | Common questions & troubleshooting |
| [Legacy Changelog (EN)](CHANGELOG.md) / [(中文)](CHANGELOG.zh-CN.md) | Frozen upstream `v1.0.0–v3.0.0` history through `2025-10-30` |
| [Documentation Index](docs/README.md) | Complete doc directory |

---

## License & Risk Warning

- **License:** [AGPL-3.0](LICENSE) (upstream origin: [`NoFxAiOS/nofx`](https://github.com/NoFxAiOS/nofx)).
- **Risk Warning:** Automated live trading (LLM or programmatic) carries substantial risk of capital loss. Use paper accounts and strict preregistered evaluation before risking real funds. See [DISCLAIMER.md](DISCLAIMER.md) and [SECURITY.md](SECURITY.md).
