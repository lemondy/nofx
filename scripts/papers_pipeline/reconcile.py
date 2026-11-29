#!/usr/bin/env python3
"""合并筛选/深读账本并与 inventory 对账，产出补跑清单与统计。

用法: python3 scripts/papers_pipeline/reconcile.py [--emit-worklists]
- 读 _pipeline/screening_results/*.jsonl、_pipeline/deepread_results/*.jsonl
- 打印统计；--emit-worklists 时写：
  _pipeline/work_missing_verdict.csv（摘要筛选缺判定）
  _pipeline/work_todeepread.csv（verdict=keep 且未深读）
  _pipeline/work_missing_yaml.csv（深读 done 但 yaml 缺文件）
"""
from __future__ import annotations

import csv
import glob
import json
import os
import sys
from collections import Counter

PAPERS_ROOT = "/Volumes/homes/liz/nofx_data/papers"
PIPE = os.path.join(PAPERS_ROOT, "_pipeline")
YAML_DIR = os.path.join(PAPERS_ROOT, "yaml")


def safe_id(pid: str) -> str:
    return pid.replace("/", "__")


def load_jsonl_dir(d: str) -> list[dict]:
    out = []
    for fp in sorted(glob.glob(os.path.join(d, "*.jsonl"))):
        if os.path.basename(fp).endswith("_errors.jsonl"):
            continue
        with open(fp, encoding="utf-8") as f:
            for ln, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    print(f"WARN bad jsonl {fp}:{ln}", flush=True)
    return out


def main() -> None:
    emit = "--emit-worklists" in sys.argv
    inv = list(csv.DictReader(open(os.path.join(PIPE, "inventory.csv"), newline="", encoding="utf-8")))
    inv_key = {(r["source"], r["id"]): r for r in inv}

    scr = load_jsonl_dir(os.path.join(PIPE, "screening_results"))
    deep = load_jsonl_dir(os.path.join(PIPE, "deepread_results"))

    verdict = {}
    for r in scr:
        k = (r.get("source"), str(r.get("id")))
        if k in inv_key:
            verdict[k] = r  # 后写覆盖前写
    keep = {k for k, v in verdict.items() if v.get("verdict") == "keep"}
    deep_done = {}
    for r in deep:
        k = (r.get("source"), str(r.get("id")))
        st = r.get("status") or r.get("verdict")
        if st:
            deep_done[k] = st

    def yaml_exists(source: str, pid: str) -> bool:
        return os.path.exists(os.path.join(YAML_DIR, source, f"{safe_id(pid)}.yaml"))

    done_yaml = {k for k in keep if deep_done.get(k) == "done" and yaml_exists(k[0], k[1])}
    rej_ft = {k for k, v in deep_done.items() if v == "reject_at_fulltext"}

    c_verdict = Counter(v.get("verdict") for v in verdict.values())
    c_reason = Counter(str(v.get("reason") or "").split(":")[0] for v in verdict.values() if v.get("verdict") == "reject")
    c_domain = Counter(v.get("domain") for v in verdict.values() if v.get("verdict") == "keep")

    print(f"inventory={len(inv)} screened={len(verdict)} ({len(verdict) * 100 // max(len(inv), 1)}%)")
    print(f"verdicts={dict(c_verdict)}")
    print(f"reject reasons={dict(c_reason)}")
    print(f"keep domains={dict(c_domain)}")
    print(f"keep={len(keep)} deep_done_yaml={len(done_yaml)} reject_at_fulltext={len(rej_ft)}")

    if emit:
        miss_v = [r for r in inv if (r["source"], r["id"]) not in verdict]
        to_deep = [inv_key[k] for k in keep if k not in deep_done and k not in rej_ft]
        miss_yaml = [inv_key[k] for k in keep if deep_done.get(k) == "done" and k not in done_yaml]
        for name, rows in [
            ("work_missing_verdict.csv", miss_v),
            ("work_todeepread.csv", to_deep),
            ("work_missing_yaml.csv", miss_yaml),
        ]:
            with open(os.path.join(PIPE, name), "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=["source", "id", "pdf_path", "title", "year"])
                w.writeheader()
                for r in rows:
                    w.writerow({k: r.get(k, "") for k in ["source", "id", "pdf_path", "title", "year"]})
            print(f"wrote {name} rows={len(rows)}")


if __name__ == "__main__":
    main()
