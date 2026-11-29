#!/usr/bin/env python3
"""批量抽取 PDF 首两页文本（标题+摘要区），输出到 NAS abstracts/。

用法: python3 scripts/papers_pipeline/extract_abstracts.py [--workers 10]
- 断点续跑：输出文件已存在且非空则跳过
- 每篇截断 ~6000 字符（够装摘要，控 token）
- 失败清单落 _pipeline/abstracts_failed.csv
"""
from __future__ import annotations

import csv
import os
import re
import subprocess
import sys
from multiprocessing import Pool

PAPERS_ROOT = "/Volumes/homes/liz/nofx_data/papers"
INVENTORY = os.path.join(PAPERS_ROOT, "_pipeline", "inventory.csv")
ABS_DIR = os.path.join(PAPERS_ROOT, "_pipeline", "abstracts")
MAX_CHARS = 6000

COUNTER = {"done": 0, "skip": 0, "fail": 0, "total": 0}


def safe_id(pid: str) -> str:
    return pid.replace("/", "__")


def out_path(row_source: str, pid: str) -> str:
    d = os.path.join(ABS_DIR, row_source)
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{safe_id(pid)}.txt")


def extract_one(row: dict) -> str:
    """返回 'ok' | 'skip' | 'fail'。"""
    out = out_path(row["source"], row["id"])
    if os.path.exists(out) and os.path.getsize(out) > 0:
        return "skip"
    tmp = out + ".tmp"
    try:
        p = subprocess.run(
            ["pdftotext", "-l", "2", "-q", row["pdf_path"], tmp],
            capture_output=True,
            timeout=60,
        )
        if p.returncode != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) == 0:
            if os.path.exists(tmp):
                os.remove(tmp)
            return "fail"
        with open(tmp, "r", encoding="utf-8", errors="replace") as f:
            text = f.read(MAX_CHARS)
        with open(out, "w", encoding="utf-8") as f:
            f.write(text)
        os.remove(tmp)
        return "ok"
    except Exception:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        return "fail"


def init_counter(total: int) -> None:
    COUNTER["total"] = total


def report(articles_done: int) -> None:
    COUNTER["done"] += articles_done
    t = COUNTER
    print(
        f"progress ok={t['done']} total={t['total']} ({t['done'] * 100 // max(t['total'], 1)}%)",
        flush=True,
    )


def main() -> None:
    workers = 10
    if "--workers" in sys.argv:
        workers = int(sys.argv[sys.argv.index("--workers") + 1])
    rows = []
    with open(INVENTORY, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append({"source": r["source"], "id": r["id"], "pdf_path": r["pdf_path"]})
    print(f"inventory rows={len(rows)} workers={workers}", flush=True)
    fails = []
    with Pool(workers, initializer=init_counter, initargs=(len(rows),)) as pool:
        for i, res in enumerate(pool.imap_unordered(extract_one, rows, chunksize=20)):
            if res == "fail":
                fails.append(rows[i])
            if res == "ok":
                pass
            # 统计口径：imap 顺序与 rows 一致
            if (i + 1) % 1000 == 0:
                done = sum(
                    1
                    for s in rows[: i + 1]
                    if os.path.exists(out_path(s["source"], s["id"]))
                )
                report(done)
    # 最终对账
    n_ok = 0
    for r in rows:
        if os.path.exists(out_path(r["source"], r["id"])):
            n_ok += 1
    fail_csv = os.path.join(PAPERS_ROOT, "_pipeline", "abstracts_failed.csv")
    with open(fail_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["source", "id", "pdf_path"])
        for r in fails:
            if not os.path.exists(out_path(r["source"], r["id"])):
                w.writerow([r["source"], r["id"], r["pdf_path"]])
    print(f"FINAL extracted={n_ok}/{len(rows)} failed_listed={len(fails)} -> {fail_csv}", flush=True)


if __name__ == "__main__":
    main()
