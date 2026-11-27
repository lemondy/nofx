#!/usr/bin/env python3
"""Export and merge a deterministic 108/108 deep YAML audit for clean crypto candidates.

Pure Python stdlib (no PyYAML required). Reads S0 triage metadata and full YAML
texts from NAS, splits into 4 balanced shards of 27 items for parallel auditing,
validates 108/108 shard outputs without zero-return violations, and generates the
Phase A audit report under docs/research/.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
NAS_ROOT = Path("/Volumes/homes/liz/nofx_data")
YAML_ROOT = NAS_ROOT / "papers/yaml"
TRIAGE_JSON = NAS_ROOT / "papers/_pipeline/triage_summary.json"
NAS_AUDIT_DIR = NAS_ROOT / "papers/_pipeline/audit_108"
LOCAL_AUDIT_DIR = REPO_ROOT / "data/research/audit_108"
REPORT_MD = REPO_ROOT / "docs/research/2026-11-27-crypto-108-yaml-deep-audit.md"

SHARD_COUNT = 4
EXPECTED_TOTAL = 108
SHARD_SIZE = EXPECTED_TOTAL // SHARD_COUNT

VALID_STATUSES = {
    "already_tested_round1",
    "disqualified_non_ohlcv",
    "disqualified_non_strategy",
    "disqualified_missing_formula",
    "disqualified_duplicate_or_author_negative",
    "executable_fq_crypto",
    "executable_crypto_llm",
    "executable_both",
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


def _clean_text(value: Any) -> str:
    text = str(value or "").replace("\u00b7", " / ").replace("\r\n", " ").replace("\n", " ").strip()
    return " ".join(text.split())


def _md_cell(value: Any, max_len: int = 0) -> str:
    text = _clean_text(value).replace("|", "\\|")
    if max_len > 0 and len(text) > max_len:
        return text[: max_len - 3].rstrip() + "..."
    return text


def _ensure_nas() -> None:
    if not TRIAGE_JSON.exists():
        raise FileNotFoundError(f"NAS triage summary missing (is /Volumes/homes/liz mounted?): {TRIAGE_JSON}")
    if not YAML_ROOT.is_dir():
        raise FileNotFoundError(f"NAS YAML directory missing: {YAML_ROOT}")


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def export_shards() -> None:
    """Export manifest.json and shard_{1..4}.txt locally and mirror to NAS."""
    _ensure_nas()
    triage = json.loads(TRIAGE_JSON.read_text(encoding="utf-8"))
    novel = [c for c in triage.get("clean_crypto_candidates", []) if not c.get("duplicates")]
    if len(novel) != EXPECTED_TOTAL:
        raise ValueError(f"Expected {EXPECTED_TOTAL} novel clean crypto candidates, got {len(novel)}")

    LOCAL_AUDIT_DIR.mkdir(parents=True, exist_ok=True)
    NAS_AUDIT_DIR.mkdir(parents=True, exist_ok=True)

    manifest: list[dict[str, Any]] = []
    shard_blocks: dict[int, list[str]] = {i: [] for i in range(1, SHARD_COUNT + 1)}

    for zero_idx, item in enumerate(novel):
        idx = zero_idx + 1
        shard_id = (zero_idx // SHARD_SIZE) + 1
        rel_path = str(item["rel_path"])
        yaml_path = YAML_ROOT / rel_path
        if not yaml_path.is_file():
            raise FileNotFoundError(f"Missing YAML file for item {idx}: {yaml_path}")
        raw_yaml = yaml_path.read_text(encoding="utf-8").rstrip()

        manifest.append(
            {
                "idx": idx,
                "shard": shard_id,
                "rel_path": rel_path,
                "title": item.get("title", ""),
                "strategy_name": item.get("strategy_name", ""),
                "domain": item.get("domain", ""),
                "score": item.get("score", 0),
            }
        )
        header = (
            f"=== ITEM {idx}/{EXPECTED_TOTAL} | {rel_path} "
            f"| domain={item.get('domain', '')} | score={item.get('score', 0)} ==="
        )
        shard_blocks[shard_id].append(f"{header}\n{raw_yaml}\n")

    manifest_path = LOCAL_AUDIT_DIR / "manifest.json"
    _write_json(manifest_path, manifest)
    shutil.copy2(manifest_path, NAS_AUDIT_DIR / "manifest.json")

    for shard_id in range(1, SHARD_COUNT + 1):
        blocks = shard_blocks[shard_id]
        if len(blocks) != SHARD_SIZE:
            raise ValueError(f"Shard {shard_id} expected {SHARD_SIZE} items, got {len(blocks)}")
        shard_file = LOCAL_AUDIT_DIR / f"shard_{shard_id}.txt"
        shard_file.write_text("\n".join(blocks) + "\n", encoding="utf-8")
        shutil.copy2(shard_file, NAS_AUDIT_DIR / f"shard_{shard_id}.txt")

    print(f"Exported {len(manifest)} items across {SHARD_COUNT} shards of {SHARD_SIZE} -> {LOCAL_AUDIT_DIR} and {NAS_AUDIT_DIR}")


def _validate_item(raw: Any, expected_rel: str, shard_id: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError(f"Shard {shard_id} item for {expected_rel} is not a JSON object")
    missing_keys = [k for k in REQUIRED_KEYS if k not in raw]
    if missing_keys:
        raise ValueError(f"Shard {shard_id} item {expected_rel} missing keys: {missing_keys}")

    item = dict(raw)
    rel_path = str(item["rel_path"]).strip()
    if rel_path != expected_rel:
        raise ValueError(f"Shard {shard_id} rel_path mismatch: expected {expected_rel}, got {rel_path}")

    status = str(item["status"]).strip()
    if status not in VALID_STATUSES:
        raise ValueError(f"Shard {shard_id} item {rel_path} invalid status: {status!r}")
    item["status"] = status

    priority = str(item["priority_tier"]).strip()
    if priority not in VALID_PRIORITIES:
        raise ValueError(f"Shard {shard_id} item {rel_path} invalid priority_tier: {priority!r}")
    item["priority_tier"] = priority

    for key in ("mechanism_bucket", "strategy_name", "data_match", "novelty_vs_ledger"):
        val = str(item[key]).strip()
        if not val:
            raise ValueError(f"Shard {shard_id} item {rel_path} has empty required string field {key!r}")

    if status.startswith("executable_"):
        for key in ("exact_formula_summary", "nofx_incremental_hook"):
            if not str(item[key]).strip():
                raise ValueError(f"Executable item {rel_path} (shard {shard_id}) requires non-empty {key!r}")
    if status.startswith("disqualified_") and not str(item["rejection_reason"]).strip():
        raise ValueError(f"Disqualified item {rel_path} (shard {shard_id}) requires non-empty 'rejection_reason'")

    return item


def _priority_rank(tier: str) -> int:
    return {"P1_high": 0, "P2_medium": 1, "P3_low": 2, "N/A": 3}.get(tier, 9)


def _render_report(merged: list[dict[str, Any]]) -> str:
    now_utc = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    status_counts = Counter(x["status"] for x in merged)
    prio_counts = Counter(x["priority_tier"] for x in merged)
    bucket_counts = Counter(x["mechanism_bucket"] for x in merged)

    exec_items = [x for x in merged if x["status"].startswith("executable_")]
    exec_sorted = sorted(exec_items, key=lambda x: (x["status"], _priority_rank(x["priority_tier"]), x["idx"]))

    lines: list[str] = [
        "# 108 份洁净加密 YAML 全量深读审计报告（2026-11-27）",
        "",
        f"- **生成时间（UTC）**：`{now_utc}`",
        "- **审计范围**：[`triage_summary.json`](file:///Volumes/homes/liz/nofx_data/papers/_pipeline/triage_summary.json) 全部 `108` 份 `novel_clean_crypto` YAML（4 并发 Codex `gpt-6.1-sol` 独立分片深读并校验合并）",
        "- **合规声明**：本报告仅完成 Phase A 规则/公式/数据匹配/查重审计，**零回测收益预览、零 IC 预览、零账本 K 值消耗、零实盘配置或 `fq_us` S2 改动**。",
        "",
        "---",
        "",
        "## 1. 审计结果分布汇总（108 / 108 全覆盖）",
        "",
        "### 1.1 按准入状态（Status）",
        "",
        "| 状态 (`status`) | 数量 | 占比 |",
        "|---|---:|---:|",
    ]
    for status in (
        "executable_fq_crypto",
        "executable_crypto_llm",
        "executable_both",
        "already_tested_round1",
        "disqualified_non_ohlcv",
        "disqualified_non_strategy",
        "disqualified_missing_formula",
        "disqualified_duplicate_or_author_negative",
    ):
        cnt = status_counts.get(status, 0)
        lines.append(f"| `{status}` | **{cnt}** | {cnt / EXPECTED_TOTAL * 100:.1f}% |")

    lines.extend(
        [
            "",
            "### 1.2 按优先级（Priority Tier）与可执行总量",
            "",
            f"- **可执行候选合计**：`{len(exec_items)}` / `108`（`executable_fq_crypto`: {status_counts['executable_fq_crypto']}, `executable_crypto_llm`: {status_counts['executable_crypto_llm']}, `executable_both`: {status_counts['executable_both']}）",
            "- **优先级统计**："
            + ", ".join(f"`{k}` = {prio_counts.get(k, 0)}" for k in ("P1_high", "P2_medium", "P3_low", "N/A")),
            "",
            "### 1.3 按机制分类（Mechanism Bucket）",
            "",
            "| 机制分类 | 数量 |",
            "|---|---:|",
        ]
    )
    for bucket, cnt in bucket_counts.most_common():
        lines.append(f"| `{_md_cell(bucket)}` | {cnt} |")

    lines.extend(["", "---", "", "## 2. 存活可执行候选详细清单（Phase B 初筛与 S1 候选池）", ""])
    if not exec_sorted:
        lines.append("（无可执行候选通过本轮深读审查。）")
    else:
        for group_status, title in (
            ("executable_fq_crypto", "2.1 `fq_crypto` 日频永续候选（适合 Phase B `train` 批量初筛）"),
            ("executable_crypto_llm", "2.2 `crypto_llm` 小时/执行/过滤候选"),
            ("executable_both", "2.3 双轨适用候选（`fq_crypto` + `crypto_llm`）"),
        ):
            group = [x for x in exec_sorted if x["status"] == group_status]
            lines.append(f"### {title}（{len(group)} 项）")
            lines.append("")
            if not group:
                lines.append("- 无。")
                lines.append("")
                continue
            for item in group:
                yaml_link = f"[`{item['rel_path']}`](file:///Volumes/homes/liz/nofx_data/papers/yaml/{item['rel_path']})"
                lines.extend(
                    [
                        f"#### #{item['idx']} {yaml_link} | `{item['priority_tier']}` | `{_clean_text(item['mechanism_bucket'])}`",
                        f"- **策略名称**：{_clean_text(item['strategy_name'])}",
                        f"- **数据匹配**：{_clean_text(item['data_match'])}",
                        f"- **核心公式与规则**：{_clean_text(item['exact_formula_summary'])}",
                        f"- **`nofx` 增量切入点**：{_clean_text(item['nofx_incremental_hook'])}",
                        f"- **查重核对**：{_clean_text(item['novelty_vs_ledger'])}",
                        f"- **关键局限**：{_clean_text(item.get('caveats_key') or '无')}",
                        "",
                    ]
                )

    lines.extend(
        [
            "---",
            "",
            "## 3. 108 份全量审计台账",
            "",
            "| # | YAML 路径 | 状态 | 优先级 | 机制分类 | 关键理由 / 切入点 |",
            "|---:|---|---|---|---|---|",
        ]
    )
    for item in merged:
        reason = item["nofx_incremental_hook"] if item["status"].startswith("executable_") else item["rejection_reason"]
        if not str(reason).strip():
            reason = item.get("novelty_vs_ledger") or item.get("caveats_key") or ""
        yaml_link = f"[`{item['rel_path']}`](file:///Volumes/homes/liz/nofx_data/papers/yaml/{item['rel_path']})"
        lines.append(
            f"| {item['idx']} | {yaml_link} | `{item['status']}` | `{item['priority_tier']}` "
            f"| `{_md_cell(item['mechanism_bucket'], 36)}` | {_md_cell(reason, 140)} |"
        )

    output = "\n".join(lines) + "\n"
    if "\u00b7" in output:
        raise ValueError("Rendered audit report unexpectedly contains middle dot character")
    return output


def merge_shards() -> None:
    """Validate 4 shard JSON files, write merged ledger JSON, and generate report."""
    manifest_path = LOCAL_AUDIT_DIR / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Manifest not found (run export first): {manifest_path}")
    manifest: list[dict[str, Any]] = json.loads(manifest_path.read_text(encoding="utf-8"))
    if len(manifest) != EXPECTED_TOTAL:
        raise ValueError(f"Manifest expected {EXPECTED_TOTAL} items, got {len(manifest)}")

    merged: list[dict[str, Any]] = []
    seen_rels: set[str] = set()

    for shard_id in range(1, SHARD_COUNT + 1):
        expected_entries = [m for m in manifest if int(m["shard"]) == shard_id]
        shard_json = LOCAL_AUDIT_DIR / f"audit_shard_{shard_id}.json"
        if not shard_json.is_file():
            raise FileNotFoundError(f"Missing worker output for shard {shard_id}: {shard_json}")
        raw_list = json.loads(shard_json.read_text(encoding="utf-8"))
        if not isinstance(raw_list, list):
            raise ValueError(f"Shard {shard_id} output must be a JSON array")
        if len(raw_list) != len(expected_entries):
            raise ValueError(f"Shard {shard_id} expected {len(expected_entries)} items, got {len(raw_list)}")

        by_rel: dict[str, dict[str, Any]] = {}
        for raw in raw_list:
            if not isinstance(raw, dict) or "rel_path" not in raw:
                raise ValueError(f"Shard {shard_id} contains malformed item without 'rel_path'")
            rel = str(raw["rel_path"]).strip()
            if rel in by_rel:
                raise ValueError(f"Shard {shard_id} contains duplicate rel_path: {rel}")
            by_rel[rel] = raw

        expected_rels = [str(m["rel_path"]) for m in expected_entries]
        if set(by_rel) != set(expected_rels):
            missing = sorted(set(expected_rels) - set(by_rel))
            extra = sorted(set(by_rel) - set(expected_rels))
            raise ValueError(f"Shard {shard_id} rel_path set mismatch: missing={missing}, extra={extra}")

        for meta in expected_entries:
            rel = str(meta["rel_path"])
            if rel in seen_rels:
                raise ValueError(f"Cross-shard duplicate rel_path: {rel}")
            seen_rels.add(rel)
            validated = _validate_item(by_rel[rel], rel, shard_id)
            validated["idx"] = meta["idx"]
            validated["shard"] = shard_id
            validated["domain"] = meta.get("domain", "")
            validated["triage_score"] = meta.get("score", 0)
            merged.append(validated)

    if len(merged) != EXPECTED_TOTAL:
        raise ValueError(f"Merged output expected {EXPECTED_TOTAL} items, got {len(merged)}")

    merged.sort(key=lambda x: int(x["idx"]))
    merged_path = LOCAL_AUDIT_DIR / "audit_108_merged.json"
    _write_json(merged_path, merged)

    if NAS_ROOT.exists():
        NAS_AUDIT_DIR.mkdir(parents=True, exist_ok=True)
        for shard_id in range(1, SHARD_COUNT + 1):
            shutil.copy2(LOCAL_AUDIT_DIR / f"audit_shard_{shard_id}.json", NAS_AUDIT_DIR / f"audit_shard_{shard_id}.json")
        shutil.copy2(merged_path, NAS_AUDIT_DIR / "audit_108_merged.json")

    REPORT_MD.parent.mkdir(parents=True, exist_ok=True)
    REPORT_MD.write_text(_render_report(merged), encoding="utf-8")

    counts = Counter(x["status"] for x in merged)
    exec_total = sum(v for k, v in counts.items() if k.startswith("executable_"))
    print(f"Merged 108/108 valid items -> {merged_path} and {REPORT_MD}")
    print(f"Executable total: {exec_total} | Counts: {dict(sorted(counts.items()))}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("export", help="Export 4 shards of 27 YAML items for auditing")
    sub.add_parser("merge", help="Validate, merge 4 audited shard JSONs, and render Markdown report")
    args = parser.parse_args(argv)
    if args.cmd == "export":
        export_shards()
    else:
        merge_shards()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
