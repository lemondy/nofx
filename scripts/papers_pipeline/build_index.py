#!/usr/bin/env python3
"""Build /Volumes/homes/liz/nofx_data/papers/yaml/INDEX.md without PyYAML.

Usage: python3 scripts/papers_pipeline/build_index.py
"""

from __future__ import annotations

import csv
import glob
import json
import os
import re
import time
from collections import Counter, defaultdict

PAPERS = "/Volumes/homes/liz/nofx_data/papers"
PIPE = os.path.join(PAPERS, "_pipeline")
YAML_DIR = os.path.join(PAPERS, "yaml")
OUT_MD = os.path.join(YAML_DIR, "INDEX.md")

STD_REJECT_TAGS = {
    "not_quant",
    "theory_no_rules",
    "econometrics",
    "anomaly_no_rule",
    "macro_commentary",
    "survey_no_rules",
    "other",
}


def safe_id(pid: str) -> str:
    return pid.replace("/", "__")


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


def parse_yaml_summary(path: str, inv_row: dict, scr_row: dict) -> dict:
    """Extract meta/classification/strategy fields from a CONTRACT §2 YAML file."""
    info = {
        "source": inv_row.get("source", ""),
        "id": inv_row.get("id", ""),
        "title": inv_row.get("title", ""),
        "year": inv_row.get("year", ""),
        "domain": scr_row.get("domain", "other") or "other",
        "strategy_name": "",
        "markets": [],
        "timeframe": "",
        "rel_path": f"./{inv_row['source']}/{safe_id(inv_row['id'])}.yaml",
    }
    section = ""
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            stripped = line.rstrip("\n")
            if not stripped.strip() or stripped.lstrip().startswith("#"):
                continue
            if not stripped.startswith(" "):
                m_top = re.match(r"^([a-zA-Z0-9_]+):", stripped)
                if m_top:
                    section = m_top.group(1)
                continue
            if section in ("meta", "classification", "strategy") and stripped.startswith("  ") and not stripped.startswith("    "):
                m_kv = re.match(r"^  ([a-zA-Z0-9_]+):\s*(.*)$", stripped)
                if not m_kv:
                    continue
                k, raw_v = m_kv.group(1), m_kv.group(2)
                if section == "meta":
                    if k == "title":
                        val = parse_scalar(raw_v)
                        if val:
                            info["title"] = val
                    elif k == "year":
                        val = parse_scalar(raw_v)
                        if val.isdigit():
                            info["year"] = val
                elif section == "classification":
                    if k == "domain":
                        val = parse_scalar(raw_v)
                        if val:
                            info["domain"] = val
                elif section == "strategy":
                    if k == "name":
                        info["strategy_name"] = parse_scalar(raw_v)
                    elif k == "markets":
                        info["markets"] = parse_list(raw_v)
                    elif k == "timeframe":
                        info["timeframe"] = parse_scalar(raw_v)
    return info


def md_cell(text: object, limit: int = 120) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    s = s.replace("|", "\\|")
    if limit > 0 and len(s) > limit:
        s = s[: limit - 1].rstrip() + "…"
    return s or "-"


def main() -> None:
    inv = list(csv.DictReader(open(os.path.join(PIPE, "inventory.csv"), newline="", encoding="utf-8")))
    inv_key = {(r["source"], r["id"]): r for r in inv}

    scr = {}
    for fp in sorted(glob.glob(os.path.join(PIPE, "screening_results", "*.jsonl"))):
        with open(fp, encoding="utf-8", errors="replace") as f:
            for ln in f:
                s = ln.strip()
                if not s:
                    continue
                r = json.loads(s)
                k = (r.get("source"), str(r.get("id")))
                if k in inv_key:
                    scr[k] = r

    deep = {}
    for fp in sorted(glob.glob(os.path.join(PIPE, "deepread_results", "*.jsonl"))):
        if os.path.basename(fp).endswith("_errors.jsonl"):
            continue
        with open(fp, encoding="utf-8", errors="replace") as f:
            for ln in f:
                s = ln.strip()
                if not s:
                    continue
                r = json.loads(s)
                k = (r.get("source"), str(r.get("id")))
                st = r.get("status") or r.get("verdict")
                if k in inv_key and st:
                    deep[k] = r

    src_inv = Counter(r["source"] for r in inv)
    src_scr_keep = Counter()
    src_scr_rej = Counter()
    rej_reasons = Counter()
    for k, r in scr.items():
        if r.get("verdict") == "keep":
            src_scr_keep[k[0]] += 1
        elif r.get("verdict") == "reject":
            src_scr_rej[k[0]] += 1
            tag = str(r.get("reason") or "").split(":")[0]
            rej_reasons[tag if tag in STD_REJECT_TAGS else "other_nonstandard"] += 1

    src_deep_done = Counter()
    src_deep_rej = Counter()
    rej_ft_by_domain = Counter()
    yaml_items: list[dict] = []

    for k, r in scr.items():
        if r.get("verdict") != "keep":
            continue
        d = deep.get(k, {})
        st = d.get("status") or d.get("verdict")
        if st == "reject_at_fulltext":
            src_deep_rej[k[0]] += 1
            rej_ft_by_domain[r.get("domain") or "other"] += 1
        elif st == "done":
            yp = os.path.join(YAML_DIR, k[0], f"{safe_id(k[1])}.yaml")
            if os.path.exists(yp) and os.path.getsize(yp) > 0:
                src_deep_done[k[0]] += 1
                yaml_items.append(parse_yaml_summary(yp, inv_key[k], r))

    yaml_by_domain = Counter(it["domain"] for it in yaml_items)
    yaml_by_year = Counter(it["year"] or "unknown" for it in yaml_items)

    def sort_key(it: dict) -> tuple[int, int, str, str]:
        yr = int(it["year"]) if str(it["year"]).isdigit() else 0
        src_rank = {"curated": 0, "ssrn": 1, "arxiv": 2}.get(it["source"], 3)
        return (-yr, src_rank, it["source"], it["id"])

    yaml_items.sort(key=sort_key)

    total_inv = len(inv)
    total_keep1 = sum(src_scr_keep.values())
    total_rej1 = sum(src_scr_rej.values())
    total_done = len(yaml_items)
    total_rej2 = sum(src_deep_rej.values())

    lines: list[str] = []
    lines.append("# nofx 量化研究论文全库 YAML 索引（INDEX）\n")
    lines.append(f"生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}\n")

    lines.append("## 1. 全流程筛选与深读漏斗\n")
    lines.append("| 来源 (Source) | 全库 PDF | 阶段一 Keep (通过率) | 阶段一 Reject | 阶段二 YAML (最终保留 / 全库占比) | 阶段二二次淘汰 (`reject_at_fulltext`) |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for s in ("curated", "arxiv", "ssrn"):
        n_i = src_inv[s]
        k1 = src_scr_keep[s]
        r1 = src_scr_rej[s]
        d2 = src_deep_done[s]
        r2 = src_deep_rej[s]
        lines.append(
            f"| `{s}` | {n_i:,} | {k1:,} ({k1 * 100 / max(n_i, 1):.2f}%) | {r1:,} | "
            f"**{d2:,}** ({d2 * 100 / max(n_i, 1):.2f}%) | {r2:,} |"
        )
    lines.append(
        f"| **合计** | **{total_inv:,}** | **{total_keep1:,} ({total_keep1 * 100 / max(total_inv, 1):.2f}%)** | "
        f"**{total_rej1:,}** | **{total_done:,} ({total_done * 100 / max(total_inv, 1):.2f}%)** | **{total_rej2:,}** |\n"
    )

    lines.append("## 2. 丢弃理由与淘汰分布\n")
    lines.append("### 2.1 阶段一摘要筛选丢弃理由（共 {:,} 篇）\n".format(total_rej1))
    lines.append("| 拒绝标签 | 篇数 | 占 Reject 比例 |")
    lines.append("|---|---:|---:|")
    for tag, cnt in rej_reasons.most_common():
        lines.append(f"| `{tag}` | {cnt:,} | {cnt * 100 / max(total_rej1, 1):.2f}% |")
    lines.append("")

    lines.append("### 2.2 阶段二全文深读二次淘汰分布（共 {:,} 篇，占阶段一 Keep 的 {:.2f}%）\n".format(
        total_rej2, total_rej2 * 100 / max(total_keep1, 1)
    ))
    lines.append("| 原筛选 Domain | 二次淘汰篇数 | 占二次淘汰比例 |")
    lines.append("|---|---:|---:|")
    for dom, cnt in rej_ft_by_domain.most_common():
        lines.append(f"| `{dom}` | {cnt:,} | {cnt * 100 / max(total_rej2, 1):.2f}% |")
    lines.append("")

    lines.append("## 3. 最终 YAML 分布统计（共 {:,} 篇）\n".format(total_done))
    lines.append("### 3.1 按 Domain 分布\n")
    lines.append("| Domain | 篇数 | 占比 | 跳转 |")
    lines.append("|---|---:|---:|---|")
    for dom, cnt in yaml_by_domain.most_common():
        lines.append(f"| `{dom}` | {cnt:,} | {cnt * 100 / max(total_done, 1):.2f}% | [查看明细](#domain-{dom}) |")
    lines.append("")

    lines.append("### 3.2 按年份分布（Top 15 + 其余）\n")
    lines.append("| 年份 | 篇数 |")
    lines.append("|---|---:|")
    for yr, cnt in sorted(yaml_by_year.items(), key=lambda x: (-int(x[0]) if x[0].isdigit() else 99999, x[0]))[:15]:
        lines.append(f"| {yr} | {cnt:,} |")
    lines.append("")

    curated_items = [it for it in yaml_items if it["source"] == "curated"]
    lines.append(f"## 4. 精选库（`curated`：{len(curated_items)} 份 YAML）\n")
    lines.append("> 注：精选库共 25 篇，其中 9 篇在阶段一因无明确买卖规则淘汰（如 AlphaEval、PBO、Deflated Sharpe、Qlib、AlphaIllusion 等评估/系统综述类），1 篇（`ExpertFactors`）在阶段二正文核验后归入 `reject_at_fulltext`，其余 15 篇均已生成完整 YAML。\n")
    lines.append("| ID | 年份 | Domain | 市场 | 周期 | 策略名称 | YAML |")
    lines.append("|---|---:|---|---|---|---|---|")
    for it in curated_items:
        mkts = ", ".join(it["markets"]) if it["markets"] else "-"
        lines.append(
            f"| `{it['id']}` | {it['year'] or '-'} | `{it['domain']}` | {md_cell(mkts, 30)} | "
            f"{md_cell(it['timeframe'], 40)} | {md_cell(it['strategy_name'] or it['title'], 80)} | "
            f"[yaml]({it['rel_path']}) |"
        )
    lines.append("")

    lines.append("## 5. 全量 YAML 分类目录（按 Domain 分组、最新年份优先）\n")
    by_dom: dict[str, list[dict]] = defaultdict(list)
    for it in yaml_items:
        by_dom[it["domain"]].append(it)

    for dom, _ in yaml_by_domain.most_common():
        dom_items = by_dom[dom]
        lines.append(f"### <a id=\"domain-{dom}\"></a>{dom}（{len(dom_items):,} 篇）\n")
        lines.append("| 来源 | ID | 年份 | 市场 | 周期 | 标题 / 策略 | YAML |")
        lines.append("|---|---|---:|---|---|---|---|")
        for it in dom_items:
            mkts = ", ".join(it["markets"]) if it["markets"] else "-"
            label = it["strategy_name"] or it["title"]
            lines.append(
                f"| `{it['source']}` | `{it['id']}` | {it['year'] or '-'} | {md_cell(mkts, 25)} | "
                f"{md_cell(it['timeframe'], 35)} | {md_cell(label, 90)} | [yaml]({it['rel_path']}) |"
            )
        lines.append("")

    tmp_out = OUT_MD + ".tmp"
    with open(tmp_out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    os.replace(tmp_out, OUT_MD)
    print(f"Wrote {OUT_MD} ({len(lines)} lines, {total_done} YAMLs indexed)")


if __name__ == "__main__":
    main()
