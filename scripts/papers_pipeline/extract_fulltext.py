#!/usr/bin/env python3
"""对 keep 论文抽取全文文本（pdftotext 全文），供深读 worker 直接读文本而非 PDF。

用法: python3 scripts/papers_pipeline/extract_fulltext.py [--source work_todeepread.csv]
输入: _pipeline/work_todeepread.csv（reconcile.py --emit-worklists 产出；列 source,id,pdf_path,...）
输出: _pipeline/fulltext/<source>/<safe_id>.txt（截断 ~200KB，约 5 万 tokens 上限附近）
断点续跑：输出存在且非空则跳过。
"""
from __future__ import annotations

import csv
import os
import subprocess
import sys
from multiprocessing import Pool

PAPERS = "/Volumes/homes/liz/nofx_data/papers"
PIPE = os.path.join(PAPERS, "_pipeline")
FT_DIR = os.path.join(PIPE, "fulltext")
MAX_CHARS = 200_000


def safe_id(pid: str) -> str:
    return pid.replace("/", "__")


def out_path(source: str, pid: str) -> str:
    d = os.path.join(FT_DIR, source)
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{safe_id(pid)}.txt")


def extract_one(row: dict) -> tuple[str, str, str]:
    out = out_path(row["source"], row["id"])
    if os.path.exists(out) and os.path.getsize(out) > 0:
        return "skip", row["source"], row["id"]
    tmp = out + ".tmp"
    try:
        p = subprocess.run(
            ["pdftotext", "-q", row["pdf_path"], tmp],
            capture_output=True,
            timeout=120,
        )
        if p.returncode != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) == 0:
            if os.path.exists(tmp):
                os.remove(tmp)
            return "fail", row["source"], row["id"]
        with open(tmp, "r", encoding="utf-8", errors="replace") as f:
            text = f.read(MAX_CHARS)
        with open(out, "w", encoding="utf-8") as f:
            f.write(text)
        os.remove(tmp)
        return "ok", row["source"], row["id"]
    except Exception:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        return "fail", row["source"], row["id"]


def main() -> None:
    src = "work_todeepread.csv"
    if "--source" in sys.argv:
        src = sys.argv[sys.argv.index("--source") + 1]
    rows = list(csv.DictReader(open(os.path.join(PIPE, src), newline="", encoding="utf-8")))
    print(f"papers to extract: {len(rows)}", flush=True)
    n_ok = n_skip = n_fail = 0
    with Pool(10) as pool:
        for i, (res, src_name, pid) in enumerate(pool.imap_unordered(extract_one, rows, chunksize=10)):
            if res == "ok":
                n_ok += 1
            elif res == "skip":
                n_skip += 1
            else:
                n_fail += 1
                print(f"FAIL {src_name}:{pid}", flush=True)
            if (i + 1) % 100 == 0:
                print(f"progress {i + 1}/{len(rows)} ok={n_ok} skip={n_skip} fail={n_fail}", flush=True)
    print(f"FINAL ok={n_ok} skip={n_skip} fail={n_fail} -> {FT_DIR}", flush=True)


if __name__ == "__main__":
    main()
