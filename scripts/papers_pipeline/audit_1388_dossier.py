"""Phase A infrastructure for deterministic S0.5 filtering, sharded auditing, and merging of 1,388 novel equity YAMLs."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path("/Users/zhangyun/workspace/nofx")
NAS_ROOT = Path("/Volumes/homes/liz/nofx_data")
NAS_AUDIT_DIR = NAS_ROOT / "papers/_pipeline/audit_1388"
CARDS_CACHE = NAS_AUDIT_DIR / "clean_1388_cards.json"
LOCAL_AUDIT_DIR = REPO_ROOT / "data/research/audit_1388"
REPORT_MD = REPO_ROOT / "docs/research/2026-11-28-us-1388-yaml-deep-audit.md"

EXPECTED_TOTAL = 1388
SHARD_COUNT = 14

VALID_AUDITOR_STATUSES = {
    "executable_fq_us",
    "executable_us_llm",
    "executable_both",
    "disqualified_already_tested_fq_us",
    "disqualified_non_ohlcv",
    "disqualified_non_strategy",
    "disqualified_missing_formula",
}

S05_AUTO_STATUSES = {
    "auto_intraday_or_micro",
    "auto_ext_fund_macro_alt",
    "auto_theory_no_empirical",
    "auto_unclear_freq_or_static",
    "auto_non_us_only_market",
}

S05_REASONS = {
    "auto_intraday_or_micro": "S0.5确定性初筛剔除: 属于日内/高频/逐笔/微观结构最优执行策略, 不匹配 fq_us 日频 next_open 执行口径.",
    "auto_ext_fund_macro_alt": "S0.5确定性初筛剔除: data_required 明确强依赖财务报表/分析师预测/13F/ESG/新闻文本/期权隐含波动率或宏观序列, 当前 NAS us_daily OHLCV 面板无此输入.",
    "auto_theory_no_empirical": "S0.5确定性初筛剔除: 属于连续时间/HJB/纯理论或合成数据仿真模型, 缺少完整真实股票历史回测与离散日频以上调仓规则.",
    "auto_unclear_freq_or_static": "S0.5确定性初筛剔除: 属于单期静态配置或未明确披露日/周/月频再平衡规则与持有期.",
    "auto_non_us_only_market": "S0.5确定性初筛剔除: 明确限定非美本土市场机制或非美指数成分池(且未归类为美股/通用股票池).",
}

VALID_PRIORITIES = {"P1_high", "P2_medium", "P3_low", "N/A"}

REQUIRED_KEYS = (
    "rel_path",
    "status",
    "mechanism_bucket",
    "strategy_name",
    "data_match",
    "exact_formula_summary",
    "nofx_incremental_hook",
    "rejection_reason",
    "novelty_vs_ledger",
    "priority_tier",
    "caveats_key",
)

_RE_INTRADAY_MICRO = re.compile(
    r"(?:intraday|日内(?!以外)|高频|high[- ]?frequency|"
    r"\b(?:1|5|10|15|30|60)[- ]?(?:min|minute|分钟|sec|second|秒)|"
    r"分钟级|小时级|\b1h\b|hourly|\btick\b|逐笔|limit\s*order|"
    r"market\s*making|做市|optimal\s*execution|最优执行|"
    r"\bVWAP\b|\bTWAP\b|Almgren-Chriss|ASR\s*contract|microstructure)",
    re.IGNORECASE,
)
_RE_THEORY_NO_EMP = re.compile(
    r"(?:continuous[- ]?time|连续时间|HJB|Hamilton-Jacobi|Fokker-Planck|"
    r"Poisson\s*point\s*process|mean[- ]?field\s*game|theoretical\s*only|"
    r"纯理论|无历史回测|未进行.*回测|synthetic\s*data\s*only|纯数值模拟|"
    r"Monte\s*Carlo\s*only|未映射.*真实交易时间|时间单位未映射|"
    r"消费与投资组合|lifetime\s*consumption|截至死亡)",
    re.IGNORECASE,
)
_RE_STATIC_UNSPECIFIED = re.compile(
    r"(?:静态配置|单期配置|未规定持有期|未规定调仓|未指定日、周或月频|未映射.*时间步|未指定实际调仓频率)",
    re.IGNORECASE,
)
_RE_FREQ_DAILY_PLUS = re.compile(
    r"(?:\b1d\b|daily|日频|日线|日度|日收益|每日|交易日|"
    r"weekly|周频|周线|周度|每周|前一周|双周|隔周|\d+\s*周|"
    r"\b(?:5|10|20|21|30|60|63|126|252)[- ]?days?|\d+\s*日|\d+\s*天|"
    r"monthly|月频|月线|月度|每月|月末|月初|"
    r"季度|季频|quarterly|半年度|每年|年度|yearly|annual)",
    re.IGNORECASE,
)
_RE_STRICT_EXT_DATA = re.compile(
    r"(?:I/B/E/S|IBES|SEC\s*10-?[KQ]|EDGAR|balance\s*sheet|income\s*statement|"
    r"cash\s*flow\s*statement|财报|分析师预测|analyst\s*forecast|"
    r"institutional\s*ownership|13F|short\s*interest|insider\s*trading|"
    r"\bESG\b|carbon\s*emission|碳排放|Google\s*Trends|weather|satellite|"
    r"option\s*chain|implied\s*vol|credit\s*spread|\bGDP\b|\bCPI\b|inflation)",
    re.IGNORECASE,
)
_RE_NON_US_LOCAL_MECH = re.compile(r"(?:涨跌停|T\+1|陆股通|北向资金)", re.IGNORECASE)
_RE_US_HINT = re.compile(
    r"(?:us_equity|S&P\s*500|SP500|SPX|SPY|QQQ|IWM|NYSE|NASDAQ|AMEX|Russell|DJIA|Dow\s*Jones|"
    r"美股|美国股票|美国市场|\bUS\s+equit|\bU\.?S\.?\s+(?:stock|equit|market|ETF))",
    re.IGNORECASE,
)
_RE_NON_US_MKT_ONLY = re.compile(
    r"(?:CSI\s*300|CSI\s*500|CSI\s*800|A股|沪深|中证|港股|NIFTY|BSE|NSE|Sensex|"
    r"TOPIX|Nikkei|KOSPI|FTSE|DAX|CAC|ASX|TSX|Bovespa|MOEX|BIST|TWSE|"
    r"Taiwan|India|Indian|China|Chinese|Korea|Japan|Europe|Germany|France|Brazil)",
    re.IGNORECASE,
)
_RE_REAL_BACKTEST = re.compile(
    r"(?:S&P|SP500|NYSE|NASDAQ|Russell|DJIA|CRSP|ETF|"
    r"实证.*(?:19|20)\d{2}|回测.*(?:19|20)\d{2}|"
    r"(?:19|20)\d{2}.*(?:19|20)\d{2}.*(?:股票|stock|ETF|equity|资产))",
    re.IGNORECASE,
)
_STRIP_YAML_KEYS = re.compile(r"^(?:  authors:|  venue:|  pdf_path:|  pages_read:|  rule_locations:|notes:|metadata:)")


def extract_yaml_block(raw_text: str, key: str) -> str:
    """Extract a top-level or nested YAML block by key from raw card text."""
    pat = re.compile(
        rf"^([ \t]*){re.escape(key)}:\s*(.*?)(?=\n(?:\1[A-Za-z_]|[A-Za-z_])|\Z)",
        re.MULTILINE | re.DOTALL,
    )
    match = pat.search(raw_text)
    return match.group(0).strip() if match else ""


def compact_card_yaml(raw_text: str) -> str:
    """Remove bulky bibliographic/notes sections while keeping all trading rules, data, signals, and caveats."""
    kept: list[str] = []
    skip_indent: int | None = None
    for line in raw_text.splitlines():
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if skip_indent is not None:
            if stripped == "" or indent > skip_indent:
                continue
            skip_indent = None
        if _STRIP_YAML_KEYS.match(line):
            skip_indent = indent
            continue
        kept.append(line)
    return "\n".join(kept).strip()


def classify_s05_card(card: dict[str, Any]) -> tuple[str, bool]:
    """Deterministically screen out unmistakable non-US-daily-OHLCV items prior to LLM shard audit."""
    raw = str(card.get("raw_text", ""))
    dreq = extract_yaml_block(raw, "data_required") or str(card.get("data_req_text", ""))
    tf = str(card.get("timeframe", ""))
    univ = str(card.get("universe", ""))
    title = str(card.get("title", ""))
    markets = card.get("markets", [])
    domain = str(card.get("domain", ""))
    entry_txt = str(card.get("entry_text", ""))
    res_txt = str(card.get("results_text", ""))
    cav_txt = str(card.get("caveats_text", ""))

    has_daily = bool(_RE_FREQ_DAILY_PLUS.search(f"{tf} {entry_txt}"))
    us_hint = bool(_RE_US_HINT.search(f"{tf} {univ} {markets} {title} {dreq}"))
    non_us = bool(_RE_NON_US_MKT_ONLY.search(f"{univ} {markets} {title} {dreq}"))
    real_bt = bool(_RE_REAL_BACKTEST.search(f"{tf} {univ} {res_txt}"))

    has_daily_rebal_override = bool(
        re.search(r"(?:日频|日线|\b1d\b|daily\s*rebal|monthly|weekly)", tf, re.IGNORECASE)
    )
    has_daily_exec_override = bool(
        re.search(r"(?:日频|日线|每日收盘|weekly|monthly)", tf, re.IGNORECASE)
    )

    if _RE_INTRADAY_MICRO.search(f"{tf} {title} {dreq}") and not has_daily_rebal_override:
        return "auto_intraday_or_micro", us_hint
    if domain in ("execution", "microstructure") and not has_daily_exec_override:
        return "auto_intraday_or_micro", us_hint
    if _RE_STRICT_EXT_DATA.search(dreq) and not re.search(
        r"(?:可选|扩展|alternative|OHLCV[- ]?only|仅需日线|仅需收盘价)", dreq, re.IGNORECASE
    ):
        return "auto_ext_fund_macro_alt", us_hint
    if _RE_STATIC_UNSPECIFIED.search(tf):
        return "auto_unclear_freq_or_static", us_hint
    if _RE_THEORY_NO_EMP.search(f"{tf} {cav_txt} {res_txt}") and not real_bt:
        return "auto_theory_no_empirical", us_hint
    if not has_daily:
        return "auto_unclear_freq_or_static", us_hint
    if (_RE_NON_US_LOCAL_MECH.search(raw) or non_us) and not us_hint and "us_equity" not in markets:
        return "auto_non_us_only_market", us_hint
    return "deep_audit_candidates", us_hint


def _clean_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("\u00b7", " - ")).strip()


def _md_cell(value: Any, max_len: int = 160) -> str:
    txt = _clean_text(value).replace("|", "/")
    if len(txt) > max_len:
        return txt[: max_len - 3] + "..."
    return txt


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_clean_1388_cards(*, refresh_cache: bool = False) -> list[dict[str, Any]]:
    """Load cached 1,388 clean_equity_ohlcv_novel cards from NAS, or parse them from YAML_ROOT."""
    if not refresh_cache and CARDS_CACHE.is_file():
        cards = json.loads(CARDS_CACHE.read_text(encoding="utf-8"))
        if len(cards) == EXPECTED_TOTAL:
            return cards

    sys.path.insert(0, str(REPO_ROOT / "scripts/papers_pipeline"))
    import triage_yamls as ty  # noqa: PLC0415

    cards = []
    for path in sorted(ty.YAML_ROOT.rglob("*.yaml")):
        card = ty.parse_yaml_card(path)
        cls = ty.classify_card(card)
        if cls["bucket"] == "clean_equity_ohlcv_transferable" and not cls["duplicates"]:
            item = dict(card)
            item["triage_score"] = cls["score"]
            item["has_formula"] = cls["has_formula"]
            item["has_sharpe"] = cls["has_sharpe"]
            item["has_cost"] = cls["has_cost"]
            item["rule_locations"] = cls["rule_locations"]
            cards.append(item)

    if len(cards) != EXPECTED_TOTAL:
        raise ValueError(f"Expected {EXPECTED_TOTAL} clean_equity_ohlcv_novel cards, got {len(cards)}")

    if NAS_ROOT.exists():
        NAS_AUDIT_DIR.mkdir(parents=True, exist_ok=True)
        _write_json(CARDS_CACHE, cards)
    return cards


def build_manifest_and_shards(cards: list[dict[str, Any]], out_dir: Path = LOCAL_AUDIT_DIR) -> dict[str, Any]:
    """Run S0.5 triage, deal deep_audit_candidates round-robin across SHARD_COUNT shards, and write files."""
    if len(cards) != EXPECTED_TOTAL:
        raise ValueError(f"Expected {EXPECTED_TOTAL} cards, got {len(cards)}")

    deep_rows: list[tuple[dict[str, Any], bool]] = []
    auto_rows: list[tuple[dict[str, Any], str, bool]] = []

    for card in cards:
        bucket, us_hint = classify_s05_card(card)
        if bucket == "deep_audit_candidates":
            deep_rows.append((card, us_hint))
        else:
            auto_rows.append((card, bucket, us_hint))

    deep_rows.sort(key=lambda pair: (not pair[1], -int(pair[0]["triage_score"]), pair[0]["rel_path"]))
    auto_rows.sort(key=lambda tup: (tup[1], not tup[2], -int(tup[0]["triage_score"]), tup[0]["rel_path"]))

    shard_items: dict[int, list[dict[str, Any]]] = {s: [] for s in range(1, SHARD_COUNT + 1)}
    manifest: list[dict[str, Any]] = []

    for idx0, (card, us_hint) in enumerate(deep_rows):
        idx = idx0 + 1
        shard_id = (idx0 % SHARD_COUNT) + 1
        entry = {
            "idx": idx,
            "s05_bucket": "deep_audit_candidates",
            "shard": shard_id,
            "us_hint": us_hint,
            "rel_path": card["rel_path"],
            "title": card["title"],
            "strategy_name": card["strategy_name"],
            "domain": card["domain"],
            "markets": card.get("markets", []),
            "score": int(card["triage_score"]),
            "rejection_reason": "",
        }
        manifest.append(entry)
        shard_items[shard_id].append({"entry": entry, "card": card})

    base_idx = len(deep_rows)
    for offset, (card, bucket, us_hint) in enumerate(auto_rows, 1):
        manifest.append(
            {
                "idx": base_idx + offset,
                "s05_bucket": bucket,
                "shard": 0,
                "us_hint": us_hint,
                "rel_path": card["rel_path"],
                "title": card["title"],
                "strategy_name": card["strategy_name"],
                "domain": card["domain"],
                "markets": card.get("markets", []),
                "score": int(card["triage_score"]),
                "rejection_reason": S05_REASONS[bucket],
            }
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    _write_json(out_dir / "manifest_1388.json", manifest)

    for shard_id in range(1, SHARD_COUNT + 1):
        blocks: list[str] = []
        rows = shard_items[shard_id]
        for pos, row in enumerate(rows, 1):
            entry = row["entry"]
            card = row["card"]
            header = (
                f"=== ITEM {pos}/{len(rows)} (GLOBAL #{entry['idx']}/{EXPECTED_TOTAL}) "
                f"| {entry['rel_path']} | domain={entry['domain']} | us_hint={entry['us_hint']} | score={entry['score']} ==="
            )
            blocks.append(f"{header}\n{compact_card_yaml(card['raw_text'])}\n")
        (out_dir / f"shard_{shard_id}.txt").write_text("\n".join(blocks), encoding="utf-8")

    # Deterministic 30-item spotcheck of US-hinted auto-excluded cards for zero-false-negative verification
    spot_candidates = [
        (card, bucket)
        for card, bucket, us_hint in auto_rows
        if us_hint and bucket in ("auto_ext_fund_macro_alt", "auto_unclear_freq_or_static", "auto_theory_no_empirical")
    ]
    step = max(1, len(spot_candidates) // 30)
    spot_sample = spot_candidates[::step][:30]
    spot_blocks = []
    for i, (card, bucket) in enumerate(spot_sample, 1):
        spot_blocks.append(
            f"=== SPOTCHECK {i}/{len(spot_sample)} | s05_bucket={bucket} | {card['rel_path']} | score={card['triage_score']} ===\n"
            f"{compact_card_yaml(card['raw_text'])}\n"
        )
    (out_dir / "spotcheck_excluded.txt").write_text("\n".join(spot_blocks), encoding="utf-8")

    summary = {
        "total": len(manifest),
        "deep_audit_candidates": len(deep_rows),
        "deep_us_hint": sum(1 for _, u in deep_rows if u),
        "shard_sizes": {s: len(shard_items[s]) for s in range(1, SHARD_COUNT + 1)},
        "s05_counts": dict(Counter(m["s05_bucket"] for m in manifest)),
        "spotcheck_count": len(spot_sample),
    }
    _write_json(out_dir / "export_summary.json", summary)
    return summary


def export_shards(*, refresh_cache: bool = False) -> dict[str, Any]:
    """Export S0.5 manifest, 14 audit shards, and spot-check file locally and to NAS."""
    cards = load_clean_1388_cards(refresh_cache=refresh_cache)
    summary = build_manifest_and_shards(cards, out_dir=LOCAL_AUDIT_DIR)
    if NAS_ROOT.exists():
        NAS_AUDIT_DIR.mkdir(parents=True, exist_ok=True)
        for name in ("manifest_1388.json", "export_summary.json", "spotcheck_excluded.txt"):
            shutil.copy2(LOCAL_AUDIT_DIR / name, NAS_AUDIT_DIR / name)
        for shard_id in range(1, SHARD_COUNT + 1):
            shutil.copy2(LOCAL_AUDIT_DIR / f"shard_{shard_id}.txt", NAS_AUDIT_DIR / f"shard_{shard_id}.txt")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


def validate_audited_item(raw: Any, expected_rel: str, shard_id: int) -> dict[str, Any]:
    """Validate one audited JSON item strictly matches required schema and semantics."""
    if not isinstance(raw, dict):
        raise ValueError(f"Shard {shard_id} item {expected_rel} is not a JSON object")
    missing = [k for k in REQUIRED_KEYS if k not in raw]
    if missing:
        raise ValueError(f"Shard {shard_id} item {expected_rel} missing keys: {missing}")

    item = dict(raw)
    rel_path = str(item["rel_path"]).strip()
    if rel_path != expected_rel:
        raise ValueError(f"Shard {shard_id} rel_path mismatch: got {rel_path!r}, expected {expected_rel!r}")

    status = str(item["status"]).strip()
    if status not in VALID_AUDITOR_STATUSES:
        raise ValueError(f"Shard {shard_id} item {rel_path} invalid status {status!r}")
    item["status"] = status

    priority = str(item["priority_tier"]).strip()
    if priority not in VALID_PRIORITIES:
        raise ValueError(f"Shard {shard_id} item {rel_path} invalid priority_tier {priority!r}")
    if status.startswith("executable_") and priority == "N/A":
        raise ValueError(f"Executable item {rel_path} (shard {shard_id}) must use P1_high/P2_medium/P3_low")
    if status.startswith("disqualified_") and priority != "N/A":
        raise ValueError(f"Disqualified item {rel_path} (shard {shard_id}) must use priority_tier='N/A'")
    item["priority_tier"] = priority

    for key in ("mechanism_bucket", "strategy_name", "data_match", "novelty_vs_ledger"):
        val = _clean_text(item[key])
        if not val:
            raise ValueError(f"Shard {shard_id} item {rel_path} has empty required string field {key!r}")
        item[key] = val

    for text_key in ("exact_formula_summary", "nofx_incremental_hook", "rejection_reason", "caveats_key"):
        item[text_key] = _clean_text(item.get(text_key, ""))

    if status.startswith("executable_"):
        for key in ("exact_formula_summary", "nofx_incremental_hook"):
            if not item[key]:
                raise ValueError(f"Executable item {rel_path} (shard {shard_id}) requires non-empty {key!r}")
    if status.startswith("disqualified_") and not item["rejection_reason"]:
        raise ValueError(f"Disqualified item {rel_path} (shard {shard_id}) requires non-empty 'rejection_reason'")

    return item


def validate_shard_file(shard_id: int, audit_dir: Path = LOCAL_AUDIT_DIR) -> list[dict[str, Any]]:
    """Validate one completed shard JSON output against manifest_1388.json."""
    if shard_id < 1 or shard_id > SHARD_COUNT:
        raise ValueError(f"shard_id must be in 1..{SHARD_COUNT}, got {shard_id}")
    manifest_path = audit_dir / "manifest_1388.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Manifest not found: {manifest_path}")
    manifest: list[dict[str, Any]] = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected_entries = [m for m in manifest if int(m["shard"]) == shard_id]

    shard_json = audit_dir / f"audit_shard_{shard_id}.json"
    if not shard_json.is_file():
        raise FileNotFoundError(f"Shard JSON not found: {shard_json}")
    raw_list = json.loads(shard_json.read_text(encoding="utf-8"))
    if not isinstance(raw_list, list):
        raise ValueError(f"Shard {shard_id} JSON must be a list")
    if len(raw_list) != len(expected_entries):
        raise ValueError(f"Shard {shard_id} expected {len(expected_entries)} items, got {len(raw_list)}")

    by_rel: dict[str, dict[str, Any]] = {}
    for raw in raw_list:
        if not isinstance(raw, dict) or "rel_path" not in raw:
            raise ValueError(f"Shard {shard_id} item missing 'rel_path'")
        rel = str(raw["rel_path"]).strip()
        if rel in by_rel:
            raise ValueError(f"Shard {shard_id} duplicate rel_path: {rel}")
        by_rel[rel] = raw

    expected_rels = [str(m["rel_path"]) for m in expected_entries]
    if set(by_rel) != set(expected_rels):
        missing = sorted(set(expected_rels) - set(by_rel))
        extra = sorted(set(by_rel) - set(expected_rels))
        raise ValueError(f"Shard {shard_id} rel_path mismatch: missing={missing[:5]}, extra={extra[:5]}")

    validated: list[dict[str, Any]] = []
    for meta in expected_entries:
        rel = str(meta["rel_path"])
        item = validate_audited_item(by_rel[rel], rel, shard_id)
        item["idx"] = int(meta["idx"])
        item["shard"] = shard_id
        item["s05_bucket"] = meta["s05_bucket"]
        item["us_hint"] = bool(meta["us_hint"])
        item["domain"] = meta.get("domain", "")
        item["triage_score"] = int(meta.get("score", 0))
        validated.append(item)
    return validated


def _priority_rank(tier: str) -> int:
    return {"P1_high": 0, "P2_medium": 1, "P3_low": 2, "N/A": 3}.get(tier, 9)


def render_report(merged: list[dict[str, Any]]) -> str:
    """Render clean Markdown Phase A audit report covering all 1,388 YAMLs (zero middle dots)."""
    now_utc = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    status_counts = Counter(x["status"] for x in merged)
    s05_counts = Counter(x["s05_bucket"] for x in merged)
    prio_counts = Counter(x["priority_tier"] for x in merged)
    exec_items = [x for x in merged if str(x["status"]).startswith("executable_")]
    exec_sorted = sorted(exec_items, key=lambda x: (_priority_rank(x["priority_tier"]), x["status"], x["idx"]))
    bucket_counts = Counter(x["mechanism_bucket"] for x in exec_items)

    deep_total = s05_counts.get("deep_audit_candidates", 0)
    lines: list[str] = [
        "# 1,388 份洁净美股/通用股票 YAML 全量 S0.5 过滤与深读审计报告（2026-11-28）",
        "",
        f"- **生成时间（UTC）**：`{now_utc}`",
        f"- **审计范围**：[`triage_yamls.py`](file://{REPO_ROOT}/scripts/papers_pipeline/triage_yamls.py) 全库 `4,214` 份 YAML 经 S0 去重去阻断后的全部 `{EXPECTED_TOTAL}` 份 `clean_equity_ohlcv_novel`。",
        f"- **两段漏斗**：先经 [`audit_1388_dossier.py`](file://{REPO_ROOT}/scripts/papers_pipeline/audit_1388_dossier.py) 确定性 S0.5 规则剔除高确信非日频/缺外部基本面/纯连续时间理论/本土限价非美市场项（并抽检 30 条美股标注淘汰项确保零假阴性），再对其余 **`{deep_total}`** 份日频+候选切分为 `{SHARD_COUNT}` 份独立分片逐条核对公式、数据源与 `fq_us` (`K=1..15`) / `us_llm` (`K=1..2`) 历史台账重叠。",
        "- **零泄露与隔离声明**：本阶段严格零收益预览、零 IC 计算、零 `D3`/`D2` 触碰、零账本 `K` 值消耗、零活跃 `fq_us` S2（`B_base` vs `B_volscale`）与实盘/模拟盘配置修改。",
        "",
        "---",
        "",
        f"## 1. 全量覆盖分布汇总（{len(merged)} / {EXPECTED_TOTAL}）",
        "",
        "### 1.1 S0.5 确定性分流漏斗",
        "",
        "| 分流类别 (`s05_bucket`) | 数量 | 占比 | 处理方式 |",
        "|---|---:|---:|---|",
        f"| `deep_audit_candidates` | **{deep_total}** | {deep_total / EXPECTED_TOTAL * 100:.1f}% | 切分 {SHARD_COUNT} 份并发逐条深读审计 |",
    ]
    for s05_k in (
        "auto_intraday_or_micro",
        "auto_unclear_freq_or_static",
        "auto_theory_no_empirical",
        "auto_non_us_only_market",
        "auto_ext_fund_macro_alt",
    ):
        cnt = s05_counts.get(s05_k, 0)
        lines.append(f"| `{s05_k}` | {cnt} | {cnt / EXPECTED_TOTAL * 100:.1f}% | S0.5 规则登记淘汰原因 |")
    rescued_cnt = sum(v for k, v in s05_counts.items() if k.endswith("_rescued"))
    if rescued_cnt:
        lines.append(f"| `s05_spotcheck_rescued` | **{rescued_cnt}** | {rescued_cnt / EXPECTED_TOTAL * 100:.1f}% | 抽检平反重入深读准入 |")

    lines.extend(
        [
            "",
            "### 1.2 全量终审状态分布",
            "",
            "| 终审状态 (`status`) | 数量 | 占比 |",
            "|---|---:|---:|",
        ]
    )
    for st, cnt in status_counts.most_common():
        lines.append(f"| `{st}` | **{cnt}** | {cnt / EXPECTED_TOTAL * 100:.1f}% |")

    lines.extend(
        [
            "",
            f"- **存活可执行美股/股票候选合计**：**`{len(exec_items)}`** / `{EXPECTED_TOTAL}`（`P1_high={prio_counts['P1_high']}`, `P2_medium={prio_counts['P2_medium']}`, `P3_low={prio_counts['P3_low']}`）",
            "",
            "### 1.3 存活候选机制分布",
            "",
            "| 机制分类 (`mechanism_bucket`) | 数量 |",
            "|---|---:|",
        ]
    )
    for bucket, cnt in bucket_counts.most_common():
        lines.append(f"| `{_md_cell(bucket, 60)}` | {cnt} |")

    lines.extend(["", "---", "", "## 2. 存活可执行候选详细清单（Phase B1 `train` 初筛输入池）", ""])
    if not exec_sorted:
        lines.append("（无候选通过本轮深读准入。）")
    else:
        for item in exec_sorted:
            yaml_link = f"[`{item['rel_path']}`](file:///Volumes/homes/liz/nofx_data/papers/yaml/{item['rel_path']})"
            lines.extend(
                [
                    f"### #{item['idx']} {yaml_link} | `{item['status']}` | `{item['priority_tier']}` | `{_clean_text(item['mechanism_bucket'])}`",
                    f"- **策略名称**：{_clean_text(item['strategy_name'])}",
                    f"- **数据匹配**：{_clean_text(item['data_match'])}",
                    f"- **核心公式与规则**：{_clean_text(item['exact_formula_summary'])}",
                    f"- **`nofx` 增量切入点**：{_clean_text(item['nofx_incremental_hook'])}",
                    f"- **与 `fq_us`/`us_llm` 台账核对**：{_clean_text(item['novelty_vs_ledger'])}",
                    f"- **关键局限**：{_clean_text(item.get('caveats_key') or '无')}",
                    "",
                ]
            )

    lines.extend(
        [
            "---",
            "",
            "## 3. 1,388 份全量台账索引",
            "",
            "| # | YAML 路径 | S0.5 类别 | 终审状态 | 优先级 | 机制分类 | 关键理由 / 切入点 |",
            "|---:|---|---|---|---|---|---|",
        ]
    )
    for item in merged:
        reason = item["nofx_incremental_hook"] if str(item["status"]).startswith("executable_") else item["rejection_reason"]
        yaml_link = f"[`{item['rel_path']}`](file:///Volumes/homes/liz/nofx_data/papers/yaml/{item['rel_path']})"
        lines.append(
            f"| {item['idx']} | {yaml_link} | `{item['s05_bucket']}` | `{item['status']}` | `{item['priority_tier']}` "
            f"| `{_md_cell(item['mechanism_bucket'], 32)}` | {_md_cell(reason, 120)} |"
        )

    output = "\n".join(lines) + "\n"
    if "\u00b7" in output:
        raise ValueError("Rendered audit report unexpectedly contains middle dot character")
    return output


def merge_shards(audit_dir: Path = LOCAL_AUDIT_DIR, report_path: Path = REPORT_MD) -> list[dict[str, Any]]:
    """Validate all 14 deep-audit shard JSONs, combine with S0.5 auto-exclusions, verify 1,388/1,388, and render report."""
    manifest_path = audit_dir / "manifest_1388.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Manifest not found: {manifest_path}")
    manifest: list[dict[str, Any]] = json.loads(manifest_path.read_text(encoding="utf-8"))
    if len(manifest) != EXPECTED_TOTAL:
        raise ValueError(f"Manifest expected {EXPECTED_TOTAL} items, got {len(manifest)}")

    merged_by_rel: dict[str, dict[str, Any]] = {}
    seen_rels: set[str] = set()

    for shard_id in range(1, SHARD_COUNT + 1):
        for item in validate_shard_file(shard_id, audit_dir=audit_dir):
            if item["rel_path"] in seen_rels:
                raise ValueError(f"Duplicate rel_path across shards: {item['rel_path']}")
            seen_rels.add(item["rel_path"])
            merged_by_rel[item["rel_path"]] = item

    rescues_by_rel: dict[str, dict[str, Any]] = {}
    rescues_path = audit_dir / "audit_rescues.json"
    if rescues_path.is_file():
        raw_rescues = json.loads(rescues_path.read_text(encoding="utf-8"))
        if not isinstance(raw_rescues, list):
            raise ValueError(f"Rescues file must be a JSON list: {rescues_path}")
        for raw_r in raw_rescues:
            if not isinstance(raw_r, dict) or "rel_path" not in raw_r:
                raise ValueError("Rescue item missing 'rel_path'")
            r_rel = str(raw_r["rel_path"]).strip()
            if r_rel in rescues_by_rel:
                raise ValueError(f"Duplicate rescue rel_path: {r_rel}")
            rescues_by_rel[r_rel] = raw_r

    for meta in manifest:
        if int(meta["shard"]) != 0:
            continue
        rel = str(meta["rel_path"])
        if rel in seen_rels:
            raise ValueError(f"Duplicate rel_path between deep and S0.5 auto: {rel}")
        seen_rels.add(rel)
        bucket = str(meta["s05_bucket"])
        if bucket not in S05_AUTO_STATUSES:
            raise ValueError(f"Unknown S0.5 auto bucket {bucket!r} for {rel}")
        if rel in rescues_by_rel:
            item = validate_audited_item(rescues_by_rel[rel], rel, 0)
            item["idx"] = int(meta["idx"])
            item["shard"] = 0
            item["s05_bucket"] = f"{bucket}_rescued"
            item["us_hint"] = bool(meta["us_hint"])
            item["domain"] = meta.get("domain", "")
            item["triage_score"] = int(meta.get("score", 0))
            merged_by_rel[rel] = item
        else:
            merged_by_rel[rel] = {
                "rel_path": rel,
                "status": f"s05_{bucket}",
                "mechanism_bucket": bucket,
                "strategy_name": _clean_text(meta.get("strategy_name") or meta.get("title") or rel),
                "data_match": "未进入深读分片 (S0.5确定性初筛排除).",
                "exact_formula_summary": "",
                "nofx_incremental_hook": "",
                "rejection_reason": _clean_text(meta["rejection_reason"]),
                "novelty_vs_ledger": "S0.5初筛淘汰.",
                "priority_tier": "N/A",
                "caveats_key": "",
                "idx": int(meta["idx"]),
                "shard": 0,
                "s05_bucket": bucket,
                "us_hint": bool(meta["us_hint"]),
                "domain": meta.get("domain", ""),
                "triage_score": int(meta.get("score", 0)),
            }

    unknown_rescues = set(rescues_by_rel) - set(merged_by_rel)
    if unknown_rescues:
        raise ValueError(f"Rescue rel_paths not in S0.5 auto exclusions: {sorted(unknown_rescues)}")

    merged = list(merged_by_rel.values())
    if len(merged) != EXPECTED_TOTAL:
        raise ValueError(f"Merged output expected {EXPECTED_TOTAL} items, got {len(merged)}")

    merged.sort(key=lambda x: int(x["idx"]))
    merged_path = audit_dir / "audit_1388_merged.json"
    exec_path = audit_dir / "audit_1388_executable.json"
    exec_items = [x for x in merged if str(x["status"]).startswith("executable_")]
    exec_items.sort(key=lambda x: (_priority_rank(x["priority_tier"]), x["status"], int(x["idx"])))
    _write_json(merged_path, merged)
    _write_json(exec_path, exec_items)

    if NAS_ROOT.exists() and audit_dir == LOCAL_AUDIT_DIR:
        NAS_AUDIT_DIR.mkdir(parents=True, exist_ok=True)
        for shard_id in range(1, SHARD_COUNT + 1):
            shutil.copy2(audit_dir / f"audit_shard_{shard_id}.json", NAS_AUDIT_DIR / f"audit_shard_{shard_id}.json")
        for opt_name in ("audit_rescues.json", "spotcheck_excluded_review.json"):
            opt_path = audit_dir / opt_name
            if opt_path.is_file():
                shutil.copy2(opt_path, NAS_AUDIT_DIR / opt_name)
        shutil.copy2(merged_path, NAS_AUDIT_DIR / "audit_1388_merged.json")
        shutil.copy2(exec_path, NAS_AUDIT_DIR / "audit_1388_executable.json")

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(render_report(merged), encoding="utf-8")

    counts = Counter(x["status"] for x in merged)
    print(f"Merged {len(merged)}/{EXPECTED_TOTAL} items -> {merged_path} and {report_path}")
    print(f"Executable total: {len(exec_items)} | Status counts: {dict(sorted(counts.items()))}")
    return merged


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_exp = sub.add_parser("export", help="Run S0.5 classification and export 14 deep-audit shards")
    p_exp.add_argument("--refresh-cache", action="store_true", help="Re-scan NAS YAML_ROOT instead of using cache")
    p_val = sub.add_parser("validate-shard", help="Validate one completed audit_shard_<k>.json")
    p_val.add_argument("shard_id", type=int, help=f"Shard index 1..{SHARD_COUNT}")
    sub.add_parser("merge", help="Validate all 14 shards, merge with S0.5 auto-exclusions, and render report")

    args = parser.parse_args(argv)
    if args.cmd == "export":
        export_shards(refresh_cache=args.refresh_cache)
    elif args.cmd == "validate-shard":
        validated = validate_shard_file(args.shard_id)
        exec_cnt = sum(1 for x in validated if x["status"].startswith("executable_"))
        print(f"Shard {args.shard_id} VALID: {len(validated)} items ({exec_cnt} executable)")
    else:
        merge_shards()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
