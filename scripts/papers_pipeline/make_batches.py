#!/usr/bin/env python3
"""按 inventory 顺序把摘要打成分批文件（每批 ~100 篇）。

用法: python3 scripts/papers_pipeline/make_batches.py [--batch-size 100]
输出: _pipeline/batches/batch_NNNN.txt + _pipeline/batch_index.csv
curated 与每源前 250 篇进入 pilot 批（文件名前缀 pilot_），其余为全量批。
"""
from __future__ import annotations

import csv
import os
import sys

PAPERS_ROOT = "/Volumes/homes/liz/nofx_data/papers"
INVENTORY = os.path.join(PAPERS_ROOT, "_pipeline", "inventory.csv")
ABS_DIR = os.path.join(PAPERS_ROOT, "_pipeline", "abstracts")
BATCH_DIR = os.path.join(PAPERS_ROOT, "_pipeline", "batches")
PILOT_PER_SOURCE = 250


def main_pilot_ids(rows: list[dict]) -> set[tuple[str, str]]:
    """pilot = 精选 25 + arXiv 前 250（SSRN 不进 pilot，摘要就绪节奏不同）。"""
    pilot: set[tuple[str, str]] = set()
    seen_arxiv = 0
    for r in rows:
        if r["source"] == "curated":
            pilot.add((r["source"], r["id"]))
        elif r["source"] == "arxiv" and seen_arxiv < PILOT_PER_SOURCE:
            pilot.add((r["source"], r["id"]))
            seen_arxiv += 1
    return pilot


def safe_id(pid: str) -> str:
    return pid.replace("/", "__")


def main() -> None:
    batch_size = 100
    if "--batch-size" in sys.argv:
        batch_size = int(sys.argv[sys.argv.index("--batch-size") + 1])
    rows = list(csv.DictReader(open(INVENTORY, newline="", encoding="utf-8")))
    os.makedirs(BATCH_DIR, exist_ok=True)

    pilot_ids = main_pilot_ids(rows)
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else "all"

    batches = []  # (filename, [rows])
    cur: list[dict] = []
    cur_pilot: list[dict] = []
    n_full = n_pilot = 0

    def flush(rows_: list[dict], pilot: bool) -> None:
        nonlocal n_full, n_pilot
        if not rows_:
            return
        name = f"pilot_{n_pilot:04d}.txt" if pilot else f"batch_{n_full:04d}.txt"
        path = os.path.join(BATCH_DIR, name)
        with open(path, "w", encoding="utf-8") as f:
            for r in rows_:
                abs_path = os.path.join(ABS_DIR, r["source"], f"{safe_id(r['id'])}.txt")
                f.write(f"=== {r['source']} {r['id']} ===\n")
                f.write(f"TITLE: {r['title']}\n")
                if os.path.exists(abs_path):
                    with open(abs_path, encoding="utf-8", errors="replace") as af:
                        f.write(af.read().strip())
                        f.write("\n")
                else:
                    f.write("(no abstract text extracted)\n")
        if pilot:
            n_pilot += 1
        else:
            n_full += 1

    for r in rows:
        is_pilot = (r["source"], r["id"]) in pilot_ids
        if only == "pilot" and not is_pilot:
            continue
        if only == "full" and is_pilot:
            continue
        target = cur_pilot if is_pilot else cur
        target.append(r)
        if len(target) >= batch_size:
            flush(target, is_pilot)
            if is_pilot:
                cur_pilot = []
            else:
                cur = []
    flush(cur_pilot, True)
    flush(cur, False)

    with open(os.path.join(PAPERS_ROOT, "_pipeline", "batch_index.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["batch_file", "kind"])
        for i in range(n_pilot):
            w.writerow([f"pilot_{i:04d}.txt", "pilot"])
        for i in range(n_full):
            w.writerow([f"batch_{i:04d}.txt", "full"])
    print(f"batches: pilot={n_pilot} full={n_full} batch_size={batch_size}")


if __name__ == "__main__":
    main()
