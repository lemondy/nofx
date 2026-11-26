#!/usr/bin/env python3
"""Deterministic S0 Triage of all 4,214 generated YAML strategy cards against nofx.

Pure Python stdlib (no PyYAML required). Performs metadata-only & rule-text triage
without computing any backtest returns, IC, or reading trader PnL/R.

Outputs:
  - /Volumes/homes/liz/nofx_data/papers/_pipeline/triage_summary.json
  - docs/research/2026-11-26-yaml-corpus-triage.md (when generated or updated)

Usage:
  python3 scripts/papers_pipeline/triage_yamls.py
  python3 scripts/papers_pipeline/triage_yamls.py --verify
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
YAML_ROOT = Path("/Volumes/homes/liz/nofx_data/papers/yaml")
PIPE_DIR = Path("/Volumes/homes/liz/nofx_data/papers/_pipeline")
SUMMARY_JSON = PIPE_DIR / "triage_summary.json"
TRIAGE_DOC = REPO_ROOT / "docs/research/2026-11-26-yaml-corpus-triage.md"
LEDGER_PATH = REPO_ROOT / "data/evolution/ledger.jsonl"

# Hard blockers vs local nofx crypto datasets (daily/1h/4h OHLCV + funding + premium)
HARD_BLOCKER_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "orderbook_hft_tick",
        re.compile(
            r"LOBSTER|Level\s*[23]|L2/L3|order\s*book|orderbook|millisecond|sub-second|100\s*ms|"
            r"\b1s\b|1-sec|tick-by-tick|\btick\b|5-?min|1-?min|5分钟|1分钟",
            re.I,
        ),
    ),
    (
        "defi_onchain_amm",
        re.compile(
            r"Uniswap|CFMM|CPMM|\bAMM\b|\bDEX\b|DeFi|liquidity pool|\bMEV\b|mempool|on-chain|onchain|Glassnode|Nansen",
            re.I,
        ),
    ),
    (
        "options_or_prediction_mkt",
        re.compile(r"Deribit|option|期权|implied vol|Polymarket|Kalshi|0DTE", re.I),
    ),
    (
        "text_news_social_fundamental",
        re.compile(
            r"Twitter|Reddit|StockTwits|Wikipedia|news|headline|sentiment|10-K|filing|earnings|Compustat|CRSP",
            re.I,
        ),
    ),
    (
        "blackbox_dl_rl",
        re.compile(
            r"LSTM|Transformer|PPO|DQN|DDPG|SAC|\bA2C\b|TD3|reinforcement learning|deep learning|"
            r"neural network|CNN|\bGRU\b|\bGNN\b|\bGAT\b|Diffusion|\bVAE\b|\bGAN\b|FinBERT|\bMLP\b",
            re.I,
        ),
    ),
]

# Already closed / failed or covered directions in nofx (per AGENTS.md & ledger)
DUPLICATE_DIRECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("dup_ltw_size_mom", re.compile(r"Liu,?\s*Tsyvinski,?\s*(and|&)?\s*Wu|CSMB|CMOM|MAXDPRC|PRCVOL", re.I)),
    ("dup_alpha101_technical", re.compile(r"Alpha101|Alpha158|18,630 Pre-Registered|An Empty Region of Technical", re.I)),
    ("dup_ridge_ml", re.compile(r"Ridge Quintile|Ridge\s*合成", re.I)),
    ("dup_spot_perp_carry_or_cross_venue", re.compile(r"Hyperliquid|现货—永续|永续合约—现货|Funding-Rate Arbitrage", re.I)),
    ("dup_funding_only_negative_filter", re.compile(r"极端负资金费率|Funding-carry.*分位|资金费率向下跳变均值回归", re.I)),
    ("dup_neg_literature_postmortem", re.compile(r"Failure of Cross-Sectional Alpha Screening|Failure of|没有独立回测|文献综述", re.I)),
]


def parse_scalar(raw: str) -> str:
    s = raw.strip()
    if not s or s in ("null", "~"):
        return ""
    if s.startswith('"') and s.endswith('"'):
        try:
            v = json.loads(s)
            return "" if v is None else str(v)
        except Exception:
            return s[1:-1]
    if s.startswith("'") and s.endswith("'"):
        return s[1:-1].replace("''", "'")
    return s


def parse_list(raw: str) -> list[str]:
    s = raw.strip()
    if not s or s == "[]":
        return []
    if s.startswith("[") and s.endswith("]"):
        try:
            arr = json.loads(s)
            if isinstance(arr, list):
                return [str(x).strip() for x in arr if str(x).strip()]
        except Exception:
            pass
        inner = s[1:-1]
        return [parse_scalar(x) for x in inner.split(",") if parse_scalar(x)]
    val = parse_scalar(s)
    return [val] if val else []


def parse_yaml_card(path: Path) -> dict[str, Any]:
    """Lightweight deterministic parser for CONTRACT §2 YAML files (no PyYAML)."""
    text = path.read_text(encoding="utf-8", errors="replace")
    sections: dict[str, list[str]] = {}
    cur_sec = ""
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith(" "):
            m = re.match(r"^([a-zA-Z0-9_]+):\s*(.*)$", line)
            if m:
                cur_sec = m.group(1)
                sections.setdefault(cur_sec, [])
                if m.group(2).strip():
                    sections[cur_sec].append(m.group(2).strip())
            continue
        if cur_sec:
            sections.setdefault(cur_sec, []).append(line)

    def extract_kv(sec_name: str) -> dict[str, str]:
        out: dict[str, str] = {}
        for ln in sections.get(sec_name, []):
            m = re.match(r"^  ([a-zA-Z0-9_]+):\s*(.*)$", ln)
            if m:
                out[m.group(1)] = m.group(2).strip()
        return out

    meta = extract_kv("meta")
    cls = extract_kv("classification")
    strat = extract_kv("strategy")

    signals_text = "\n".join(sections.get("signals", []))
    data_req_text = "\n".join(sections.get("data_required", []))
    entry_text = "\n".join(sections.get("entry_rules", []))
    exit_text = "\n".join(sections.get("exit_rules", []))
    risk_text = "\n".join(sections.get("risk_rules", []))
    results_text = "\n".join(sections.get("results_reported", []))
    caveats_text = "\n".join(sections.get("caveats", []))
    notes_text = "\n".join(sections.get("extraction_notes", []))

    return {
        "rel_path": str(path.relative_to(YAML_ROOT)),
        "source": parse_scalar(meta.get("source", "")),
        "id": parse_scalar(meta.get("id", "")),
        "title": parse_scalar(meta.get("title", "")),
        "year": parse_scalar(meta.get("year", "")),
        "pdf_path": parse_scalar(meta.get("pdf_path", "")),
        "pages_read": parse_scalar(meta.get("pages_read", "")),
        "domain": parse_scalar(cls.get("domain", "other")) or "other",
        "has_explicit_rules": parse_scalar(cls.get("has_explicit_rules", "")).lower() == "true",
        "rule_locations": parse_list(cls.get("rule_locations", "[]")),
        "strategy_name": parse_scalar(strat.get("name", "")),
        "markets": parse_list(strat.get("markets", "[]")),
        "timeframe": parse_scalar(strat.get("timeframe", "")),
        "universe": parse_scalar(strat.get("universe", "")),
        "position_sizing": parse_scalar(strat.get("position_sizing", "")),
        "data_req_text": data_req_text,
        "signals_text": signals_text,
        "entry_text": entry_text,
        "exit_text": exit_text,
        "risk_text": risk_text,
        "results_text": results_text,
        "caveats_text": caveats_text,
        "notes_text": notes_text,
        "raw_text": text,
    }


def load_ledger_summary() -> dict[str, Any]:
    if not LEDGER_PATH.exists():
        return {"rows": 0, "tracks": {}}
    rows = [json.loads(line) for line in LEDGER_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    tracks: dict[str, dict[str, Any]] = {}
    for r in rows:
        tr = r.get("track", "unknown")
        entry = tracks.setdefault(tr, {"events": 0, "k_count": 0, "verdicts": Counter()})
        entry["events"] += 1
        if r.get("stage") == "S1" and r.get("verdict") != "invalid":
            entry["k_count"] += 1
        entry["verdicts"][r.get("verdict", "unknown")] += 1
    for entry in tracks.values():
        entry["verdicts"] = dict(entry["verdicts"])
    return {"rows": len(rows), "tracks": tracks}


def classify_card(card: dict[str, Any]) -> dict[str, Any]:
    markets = set(card["markets"])
    domain = card["domain"]
    is_crypto = ("crypto" in markets) or (domain == "crypto")
    is_us = ("us_equity" in markets) or ("equity_general" in markets)

    # Evaluate blockers against data_required + core signals/rules text
    check_text = "\n".join(
        [
            card["title"],
            card["strategy_name"],
            card["timeframe"],
            card["universe"],
            card["data_req_text"],
            card["signals_text"],
            card["entry_text"],
            card["exit_text"],
            card["caveats_text"],
        ]
    )

    blockers = [name for name, pat in HARD_BLOCKER_PATTERNS if pat.search(check_text)]
    dups = [name for name, pat in DUPLICATE_DIRECTION_PATTERNS if pat.search(check_text)]
    has_formula = bool(re.search(r'formula:\s*"[^"]{15,}"', card["signals_text"]))
    has_sharpe = bool(re.search(r"Sharpe|夏普|Calmar|Sortino|CAGR", card["results_text"], re.I))
    has_cost = bool(re.search(r"cost|fee|bps|基点|手续费|滑点|funding|资金费率", card["results_text"] + card["risk_text"], re.I))

    if not card["has_explicit_rules"]:
        bucket = "no_explicit_rules"
    elif is_crypto and not blockers:
        bucket = "clean_crypto_ohlcv_funding"
    elif is_crypto:
        bucket = "crypto_blocked"
    elif is_us and not blockers:
        bucket = "clean_equity_ohlcv_transferable"
    else:
        bucket = "other_market_or_blocked"

    # Recommend target nofx track
    if is_crypto:
        if domain == "llm_trading" or re.search(r"过滤|filter|veto|gate|可信度|manipulat|limit|execution|入场", check_text, re.I):
            rec_track = "crypto_llm_or_exec"
        else:
            rec_track = "fq_crypto"
    elif is_us:
        rec_track = "fq_us_deferred_s2_frozen" if domain != "llm_trading" else "us_llm_insufficient_n"
    else:
        rec_track = "out_of_scope"

    score = 0
    if bucket == "clean_crypto_ohlcv_funding":
        score += 5
    elif bucket == "clean_equity_ohlcv_transferable":
        score += 2
    if has_formula:
        score += 2
    if has_sharpe:
        score += 1
    if has_cost:
        score += 1
    if not dups:
        score += 2
    if card["year"].isdigit() and int(card["year"]) >= 2025:
        score += 1

    return {
        "rel_path": card["rel_path"],
        "source": card["source"],
        "id": card["id"],
        "year": card["year"],
        "domain": domain,
        "markets": card["markets"],
        "strategy_name": card["strategy_name"],
        "title": card["title"],
        "has_explicit_rules": card["has_explicit_rules"],
        "bucket": bucket,
        "blockers": blockers,
        "duplicates": dups,
        "rec_track": rec_track,
        "has_formula": has_formula,
        "has_sharpe": has_sharpe,
        "has_cost": has_cost,
        "score": score,
        "rule_locations": card["rule_locations"],
        "pdf_path": card["pdf_path"],
        "pages_read": card["pages_read"],
    }


def run_triage() -> dict[str, Any]:
    yaml_files = sorted(YAML_ROOT.rglob("*.yaml"))
    classified: list[dict[str, Any]] = []
    source_counts: Counter[str] = Counter()
    domain_counts: Counter[str] = Counter()
    market_counts: Counter[str] = Counter()
    bucket_counts: Counter[str] = Counter()
    blocker_counts: Counter[str] = Counter()
    dup_counts: Counter[str] = Counter()
    explicit_count = 0

    for path in yaml_files:
        card = parse_yaml_card(path)
        item = classify_card(card)
        classified.append(item)
        source_counts[item["source"] or "unknown"] += 1
        domain_counts[item["domain"]] += 1
        for m in item["markets"]:
            market_counts[m] += 1
        bucket_counts[item["bucket"]] += 1
        for b in item["blockers"]:
            blocker_counts[b] += 1
        for d in item["duplicates"]:
            dup_counts[d] += 1
        if item["has_explicit_rules"]:
            explicit_count += 1

    clean_crypto = [c for c in classified if c["bucket"] == "clean_crypto_ohlcv_funding"]
    clean_crypto.sort(
        key=lambda x: (
            -x["score"],
            -(int(x["year"]) if str(x["year"]).isdigit() else 0),
            x["rel_path"],
        )
    )
    novel_clean_crypto = [c for c in clean_crypto if not c["duplicates"]]

    clean_equity = [c for c in classified if c["bucket"] == "clean_equity_ohlcv_transferable" and not c["duplicates"]]
    clean_equity.sort(
        key=lambda x: (
            -x["score"],
            -(int(x["year"]) if str(x["year"]).isdigit() else 0),
            x["rel_path"],
        )
    )

    summary = {
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "yaml_root": str(YAML_ROOT),
        "total_yamls": len(yaml_files),
        "explicit_rules_count": explicit_count,
        "by_source": dict(source_counts),
        "by_domain": dict(domain_counts.most_common()),
        "by_market": dict(market_counts.most_common()),
        "by_bucket": dict(bucket_counts),
        "blocker_hits_all_explicit": dict(blocker_counts.most_common()),
        "duplicate_hits": dict(dup_counts.most_common()),
        "clean_crypto_ohlcv_funding_count": len(clean_crypto),
        "novel_clean_crypto_count": len(novel_clean_crypto),
        "clean_equity_ohlcv_novel_count": len(clean_equity),
        "ledger_snapshot": load_ledger_summary(),
        "clean_crypto_candidates": clean_crypto,
        "top30_novel_equity_deferred": clean_equity[:30],
    }
    return summary


def format_triage_markdown(summary: dict[str, Any]) -> str:
    by_src = summary["by_source"]
    by_bkt = summary["by_bucket"]
    by_mkt = summary["by_market"]
    by_dom = summary["by_domain"]
    blk = summary["blocker_hits_all_explicit"]
    dups = summary["duplicate_hits"]
    ledger = summary["ledger_snapshot"]
    clean_crypto = summary["clean_crypto_candidates"]

    top_rows = []
    for i, c in enumerate(clean_crypto[:25], 1):
        mkts = ",".join(c["markets"])
        dup_s = ",".join(c["duplicates"]) if c["duplicates"] else "无"
        yaml_abs = f"{summary['yaml_root']}/{c['rel_path']}"
        top_rows.append(
            f"| {i} | `{c['rel_path']}` | {c['year'] or '—'} | `{c['domain']}` | {mkts} | "
            f"{c['score']} | {dup_s} | {c['strategy_name']} ([yaml](file://{yaml_abs})) |"
        )

    lines = [
        "# YAML 全库 S0 盘点、系统对照与加密双线选题报告（2026-11-26）",
        "",
        f"- **生成时间（UTC）**：`{summary['generated_at_utc']}`",
        f"- **扫描脚本**：[`scripts/papers_pipeline/triage_yamls.py`](file://{REPO_ROOT}/scripts/papers_pipeline/triage_yamls.py)",
        f"- **机器汇总 JSON（NAS）**：[`triage_summary.json`](file://{SUMMARY_JSON})",
        "- **合规声明**：本阶段严格遵守 `AGENTS.md` 与 `docs/architecture/INCREMENTAL_EVAL_DESIGN_2026-11-03.md`，**零收益计算、零 IC 预览、零 K 值消耗、零实盘配置改动**；所有工作均在预注册提交之前完成。",
        "",
        "---",
        "",
        "## 1. 四类信息严格边界（按 `AGENTS.md` 外部量化资料研究规范）",
        "",
        "1. **作者主张**：论文正文与 YAML `results_reported` 中宣称的策略机制、Sharpe、年化收益、Alpha 或消融结论（均受限原论文数据池、费率假设或截面缺失，不得直接外推为 `nofx` 有效证据）。",
        "2. **已有证据**：本系统 `data/evolution/ledger.jsonl`（截至本轮前共 `49` 行：`fq_crypto` 累计 `K=16`、`fq_us` `K=15`、`crypto_llm` `K=11`、`us_llm` `K=2`、`crypto_carry` `K=1`）、[`researchLog.ts`](file:///Users/zhangyun/workspace/nofx/web/src/constants/researchLog.ts) 与无收益元数据覆盖率核查（`data/factor_mining/crypto` 100 币日线+8h 资金费率至 `2026-11-24`、`data.db` 规范 7 组 `crypto_llm` 交易员至 `2026-11-18T23:00Z` 共 `666` 笔平仓及 NAS `crypto_klines` `1h` `173/173` 全覆盖）。",
        "3. **本系统推断**：根据数据源一致性、可执行频率（日频/1h/3日）、是否与已否决方向（如纯负资金费率排除、10日冷却、`1/σ²` 权重、ML Ridge/RFF、size-tier 分组）冲突，对候选机制可迁移性所作的工程筛选判断。",
        "4. **待验证假设**：最终选定的 ≤3 个候选题（**H1 `K=17`、`H2 K=18`、`H3 K=12`**），必须待冻结预注册 `git commit` 之后，方可通过 `scripts/backtest/nt_engine.py` 与 `scripts/backtest/incremental_filter.py` 检验。",
        "",
        "---",
        "",
        "## 2. 全库 4,214 份 YAML 盘点与 S0 筛选漏斗",
        "",
        "| 维度 | 类别 | 数量 | 说明 |",
        "|---|---|---:|---|",
        f"| 总 YAML 数 | `arxiv` / `ssrn` / `curated` | **{summary['total_yamls']}** | `arxiv={by_src.get('arxiv', 0)}`, `ssrn={by_src.get('ssrn', 0)}`, `curated={by_src.get('curated', 0)}` |",
        f"| 含显式可执行规则 | `has_explicit_rules=true` | **{summary['explicit_rules_count']}** | 来自全库正文核验 |",
        f"| 加密洁净池 | `clean_crypto_ohlcv_funding` | **{summary['clean_crypto_ohlcv_funding_count']}** | 涉 `crypto`、非黑盒 DL/RL、无 L2/L3/1m/DeFi/链上/期权/新闻舆情硬阻断 |",
        f"| 加密去重后新颖池 | `novel_clean_crypto` | **{summary['novel_clean_crypto_count']}** | 排除已知 LTW/Ridge/Alpha101/Spot-Perp Carry/纯文献综述后 |",
        f"| 美股洁净备用池（本轮冻结推迟） | `clean_equity_ohlcv_novel` | **{summary['clean_equity_ohlcv_novel_count']}** | 因 `fq_us` 当前存在 2026-12-01 启动的冻结 S2 配对且 `us_llm` 仅 ~6 笔样本，本轮不触碰 |",
        "",
        "### 2.1 分市场与分 Domain 分布",
        "",
        "- **市场标签分布（单篇可多标签）**："
        + ", ".join(f"`{k}`={v}" for k, v in list(by_mkt.items())[:12]),
        "- **Domain 分布**："
        + ", ".join(f"`{k}`={v}" for k, v in by_dom.items()),
        "- **硬数据/模型阻断命中统计（含交叉计数）**："
        + ", ".join(f"`{k}`={v}" for k, v in blk.items()),
        "- **既有 `nofx` 研究重叠/否定标签命中**："
        + ", ".join(f"`{k}`={v}" for k, v in dups.items()),
        "",
        "### 2.2 `nofx` 账本基线状态（截至 2026-11-26 S0 前）",
        "",
        f"- 账本总事件数：`{ledger['rows']}`；",
        *[
            f"- `{tr}`：已用 S1 `K={info['k_count']}`（下一规划 `K={info['k_count'] + 1}`），事件数 `{info['events']}`，裁决分布 `{info['verdicts']}`"
            for tr, info in sorted(ledger["tracks"].items())
        ],
        "",
        "---",
        "",
        "## 3. 加密洁净池 Top 25 候选清单与人工深读复核",
        "",
        "> 说明：自动化分词筛出洁净池后，仍须人工深读 YAML 的 `data_required`、`signals`、`caveats` 剔除“摘要隐含微秒/订单簿/跨所现货或仅有概念无精确公式”的伪候选，以及已在 `nofx` 验证失败的方向。",
        "",
        "| # | YAML | 年份 | Domain | 市场 | S0 评分 | 重叠标记 | 策略名称 |",
        "|---:|---|---:|---|---|---:|---|---|",
        *top_rows,
        "",
        "### 3.1 重点深读候选淘汰理由摘要（为什么未入选本轮 Top 3）",
        "",
        "| YAML | 结论 | 具体淘汰/延后原因 |",
        "|---|---|---|",
        "| [`ssrn/7350238.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7350238.yaml) | 淘汰（归档借鉴） | 主旨为 DSR/PBO 过拟合审计；其 6 个常规单因子在严格协议下 `0/6` 通过 `DSR>=0.95`（作者结论），且其中动量/反转/波动/规模已在 `ltw_crypto_study.py` 与 `fq_crypto` 中检验过。 |",
        "| [`ssrn/7184639.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7184639.yaml) | 淘汰（公式缺失） | 正文仅披露 4 个冻结因子的名字（如 `Recovery_Efficiency_Log_Ratio_Filtered`），未公开实际公式与 AST 表达式，无法复现。 |",
        "| [`ssrn/7594361.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7594361.yaml) | 淘汰（阴性结论） | 18,630 变体技术规则扫描全部未通过 `DSR>=0.95`，与 `nofx` 既有关停的技术规则/Alpha101 研究结论一致。 |",
        "| [`ssrn/7624971.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7624971.yaml) | 淘汰（已验证） | 本质为 LTW(2022) 清算复核，对应方向的 `ltw_crypto_study.py`（`K=15`）已完整在 NautilusTrader 上测毕并失败。 |",
        "| [`ssrn/7514718.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7514718.yaml) / [`ssrn/7520320.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7520320.yaml) | 淘汰（覆盖不足） | 极端负资金费率事件仅覆盖少数头部币（BTC/ETH/SOL），且在 `crypto_llm` 173 币池上本地 funding 数据仅覆盖 `51.3%`（触发 `>5%` 缺失无效门槛），在 `fq_crypto` 已有 K=8 纯负资金费率剔除失败记录。 |",
        "| [`ssrn/6701738.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/6701738.yaml) | 淘汰（作者阴性+VIX外部） | 原文结论已是 Cross-Sectional Alpha Screening 失败，且交互项依赖美股 VIX 跨市场输入。 |",
        "| [`arxiv/2604.26747.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2604.26747.yaml) / [`ssrn/6715480.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/6715480.yaml) | 淘汰（高度重叠） | 核心依赖小市值做空（`Q4` 纯多为负，全部收益来自等权做空小币）+ 缺失 25 因子完整 DSL 表达式，与 `nofx` K=5/K=10–14 小币分层结论重叠。 |",
        "| [`arxiv/2606.00060.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/arxiv/2606.00060.yaml) | 备选延后 | 27 折 Walk-Forward XGBoost + EGARCH 小时择时未能显著击败 BTC 买入持有（`p_Holm=0.89`），但 Eq.(5) 成本阈值滞回概念可作后续 `crypto_llm` 执行参考。 |",
        "",
        "---",
        "",
        "## 4. 本轮最终入选 Top 3 可检验假设（零重复制、100% 数据就绪）",
        "",
        "### 优先级 #1 — **H1：`fq_crypto` 单资产自身历史排名替代静态截面标准分（`K=17`, Type `E`）**",
        "- **资料出处**：[`ssrn/7301919.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7301919.yaml)（Dhanya MD 2026, *Every Asset Its Own Benchmark*, PDF p.8 §4.3 & p.10 Table 3，`s^TS_{i,t}`）。",
        r"- **机制（作者主张 → 本系统假设）**：当前 `fq_crypto` 使用 `ensemble_scores` 的当日横截面 z-score（本质仍隐含静态“低波动/低规模币长期占优”的截面偏置，且 `f_e09eaaab` / `f_0ce8b2ee` 均含波动与高/低价幅比较）。改为对每个已冻结因子 $k$ 先乘方向 $d_k$ 后，仅依据各币自身严格过去 $w=364$ 天（`min_history=182` 天，不含当日 $t$）的分位排名 $s^{\text{TS}}_{i,t} \in (-1,+1)$ 再等权合成，测度“资产相对自身常态的偏离”是否比全市场横向 Z 分更抗静态拥挤与小币集中度偏差。严格剥离原文依赖 5m/L2 订单流特征及已测过的 `funding penalty`。",
        "- **数据验证（非收益）**：本地 100 币日线+8h 资金费率面板截至 `2026-11-24`，`val` 期满足 $\\ge 182$d 历史合资格币中位数 `57/60`（最小 `49`）、`holdout` 期中位数 `60/60`（最小 `57`）。",
        "",
        "### 优先级 #2 — **H2：`fq_crypto` 期限匹配 `h=3` 重叠分批调仓（Overlapping Tranches，`K=18`, Type `C`）**",
        "- **资料出处**：[`ssrn/7115197.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7115197.yaml)（Kim & Lim 2026, PDF pp.11–13 §2.3，稳态 $h$ 个重叠批次每日滚动替换到期批次）结合 [`ssrn/7301919.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7301919.yaml) §4.6 换手平滑思想。",
        r"- **机制**：零自由参数改动。现行 `fq_crypto` 每 3 天一次性全量调仓（`dates[::3]`），受限于特定 3 天锚点日相位运气，且短反转噪声放大换手。改为每日按现行 `ls_invvol_protected_v1` 规则生成目标权重 $w^*(t)$，实际组合采用最近 3 日因果目标等权均值 $w^{\text{tranche}}(t)=\frac{1}{3}(w^*(t)+w^*(t-1)+w^*(t-2))$ 并在 `t+1` 开盘净额调仓，从而将单次调仓断崖拆分平滑、自然净额对冲短线抖动换手，与 `rolling_exit` 的正贡献线索形成正交验证。",
        "- **数据验证（非收益）**：同上 100% 本地日线+8h 资金费率面板就绪。",
        "",
        "### 优先级 #3 — **H3：`crypto_llm` 操纵异常与信号可信度硬门控（`K=12`, Type `B`）**",
        "- **资料出处**：[`ssrn/7270348.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7270348.yaml)（2026, *Trust-Aware Cooperative Multi-Agent Trading*, PDF pp.8–11 Eq.(5)–(7), (12)–(16), (18)）。",
        "- **机制**：现行 Go 内核 [`kernel/volatile_gate.go`](file:///Users/zhangyun/workspace/nofx/kernel/volatile_gate.go) 仅检视短周期价格振幅倍数，未联合衡量“价格标准化突刺 + 成交量瞬时突变”。该论文提出完全因果的标准化异常度 $A_u = |Z_u| + |\\Delta V_u|$、Sigmoid 疑似度 $S^{\\text{sus}}_u = (1 + e^{-A_u})^{-1}$、因果 EWMA 平滑 $\\hat{S}_u$ 与可信度 $R_u = 1 - \\hat{S}_u$；由于原文 $\\tau_1$ 阈值未披露且稳态 $R_u \\le 0.5$，采用严格因果的过去 168 小时 20% 分位阈值（`R_now <= P20(R_{now-168..now-1})`）拦截在极端放量异动（疑似操纵/假突破）时点的 LLM 开仓。",
        "- **盲测覆盖与拦截率（零 PnL 预览）**：`data.db` 规范 7 组 `crypto_llm` 交易员截至 NAS `1h` 数据最新闭市日 `2026-11-18T23:00Z` 共 **`666`** 笔有效止损平仓，NAS MariaDB `crypto_klines` `1h` 覆盖 **`666/666` (`100.0%`, 0 缺失)**，`p(R_now <= P20) = 128/666 = 19.2%`（远低于 `50%` 上限）。",
        "",
        "### 风险边界检查（S1 前登记）",
        "- **未来数据**：H1 使用严格早于 $t$ 的 `[t-364, t-1]` 历史分布；H2 仅平均 `[t-2, t-1, t]` 已生成目标并在 `t+1` 开盘执行；H3 严格过滤 `close_time < entry_time_ms` 闭合 1h 柱并用 `[now-168, now-1]` 历史分位。",
        "- **幸存者偏差**：`data/factor_mining/crypto` 100 币池仅含当前幸存主流合约，已有文献（K=15 LTW, `ssrn/7624971`）提示该点，故 S1 仅作筛选，通过仍须前瞻 S2 模拟盘配对。",
        "- **标签重叠**：H1/H2 `h=3` 与 H3 周聚类分别在统计检验中披露周聚类 SE 与匹配安慰剂对照。",
        "- **多重检验**：严格计入 `fq_crypto` `K=17, 18` 与 `crypto_llm` `K=12`。",
    ]
    return "\n".join(lines) + "\n"


def verify_outputs(summary: dict[str, Any]) -> None:
    if summary["total_yamls"] != 4214:
        raise AssertionError(f"Expected total_yamls=4214, got {summary['total_yamls']}")
    if summary["clean_crypto_ohlcv_funding_count"] < 80:
        raise AssertionError(
            f"Expected clean_crypto_ohlcv_funding >= 80, got {summary['clean_crypto_ohlcv_funding_count']}"
        )
    if not SUMMARY_JSON.is_file() or SUMMARY_JSON.stat().st_size == 0:
        raise AssertionError(f"Missing or empty {SUMMARY_JSON}")
    if not TRIAGE_DOC.is_file() or TRIAGE_DOC.stat().st_size == 0:
        raise AssertionError(f"Missing or empty {TRIAGE_DOC}")


def main() -> None:
    ap = argparse.ArgumentParser(description="S0 Triage of 4,214 YAML strategy cards.")
    ap.add_argument("--verify", action="store_true", help="Write/refresh outputs if missing and verify invariants.")
    ap.add_argument("--dry-run", action="store_true", help="Compute stats only without writing files.")
    args = ap.parse_args()

    summary = run_triage()
    if not args.dry_run:
        PIPE_DIR.mkdir(parents=True, exist_ok=True)
        SUMMARY_JSON.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        TRIAGE_DOC.parent.mkdir(parents=True, exist_ok=True)
        TRIAGE_DOC.write_text(format_triage_markdown(summary), encoding="utf-8")
    if args.verify:
        verify_outputs(summary)
    print(
        f"total_yamls={summary['total_yamls']} "
        f"explicit_rules={summary['explicit_rules_count']} "
        f"clean_crypto_ohlcv_funding={summary['clean_crypto_ohlcv_funding_count']} "
        f"novel_clean_crypto={summary['novel_clean_crypto_count']} "
        f"clean_equity_novel={summary['clean_equity_ohlcv_novel_count']}"
    )


if __name__ == "__main__":
    main()
