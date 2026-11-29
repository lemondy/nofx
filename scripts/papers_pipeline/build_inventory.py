#!/usr/bin/env python3
"""papers 库全量清单：catalog 对账 PDF 存在性，输出 inventory.csv。

用法: python3 scripts/papers_pipeline/build_inventory.py
输入: NAS papers 目录（见 PAPERS_ROOT）
输出: PAPERS_ROOT/_pipeline/inventory.csv
列: source,id,pdf_path,title,authors,year,primary_category,status
"""
from __future__ import annotations

import csv
import os
import re
import sys

PAPERS_ROOT = "/Volumes/homes/liz/nofx_data/papers"
OUT_DIR = os.path.join(PAPERS_ROOT, "_pipeline")
OUT_CSV = os.path.join(OUT_DIR, "inventory.csv")

CURATED_DIRS = [
    "01-因子挖掘",
    "02-交易执行与成本",
    "03-量化系统",
    "04-LLM交易",
    "05-研究可靠性",
    "06-加密市场",
]


def year_of(datestr: str) -> str:
    m = re.match(r"(\d{4})", datestr or "")
    return m.group(1) if m else ""


def add_curated(rows) -> None:
    for d in CURATED_DIRS:
        full = os.path.join(PAPERS_ROOT, d)
        if not os.path.isdir(full):
            print(f"WARN curated dir missing: {d}", file=sys.stderr)
            continue
        for fn in sorted(os.listdir(full)):
            if not fn.lower().endswith(".pdf"):
                continue
            stem = fn[:-4]
            # 命名约定 <Name>-<year>-<venue>-<id>.pdf，取末段数字作 id，取第二段作年份
            year = ""
            idpart = stem
            m = re.search(r"-(20\d{2})-", stem)
            if m:
                year = m.group(1)
            rows.append(
                {
                    "source": "curated",
                    "id": stem,
                    "pdf_path": os.path.join(full, fn),
                    "title": stem,
                    "authors": "",
                    "year": year,
                    "primary_category": d,
                    "status": "downloaded",
                }
            )


def add_arxiv(rows) -> None:
    cat = os.path.join(PAPERS_ROOT, "q-fin-archive", "catalog.csv")
    with open(cat, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r.get("status") != "downloaded" or not r.get("pdf_file"):
                continue
            rows.append(
                {
                    "source": "arxiv",
                    "id": r["id"],
                    "pdf_path": os.path.join(PAPERS_ROOT, "q-fin-archive", r["pdf_file"]),
                    "title": (r.get("title") or "").strip(),
                    "authors": (r.get("authors") or "").strip(),
                    "year": year_of(r.get("published")),
                    "primary_category": r.get("primary_category") or "",
                    "status": "downloaded",
                }
            )


def add_ssrn(rows) -> None:
    cat = os.path.join(PAPERS_ROOT, "ssrn-fen", "catalog.csv")
    root = os.path.join(PAPERS_ROOT, "ssrn-fen")
    selected = os.path.join(root, "nofx-selected")
    n = 0
    with open(cat, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            pid = (r.get("id") or "").strip()
            if not pid:
                continue
            # 优先 nofx-selected 精选版，其次根目录下载版
            for cand in (
                os.path.join(selected, f"{pid}.pdf"),
                os.path.join(root, f"{pid}.pdf"),
            ):
                if os.path.exists(cand):
                    rows.append(
                        {
                            "source": "ssrn",
                            "id": pid,
                            "pdf_path": cand,
                            "title": (r.get("title") or "").strip(),
                            "authors": (r.get("authors") or "").strip(),
                            "year": year_of(r.get("approved_date")),
                            "primary_category": r.get("publication_status") or "",
                            "status": "downloaded",
                        }
                    )
                    n += 1
                    break
    print(f"ssrn matched pdf: {n}", file=sys.stderr)


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    rows: list[dict] = []
    add_curated(rows)
    add_arxiv(rows)
    add_ssrn(rows)
    # 对账：pdf_path 必须真实存在
    missing = 0
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(
            f, fieldnames=["source", "id", "pdf_path", "title", "authors", "year", "primary_category", "status"]
        )
        w.writeheader()
        for r in rows:
            if not os.path.exists(r["pdf_path"]):
                missing += 1
                continue
            w.writerow(r)
    from collections import Counter

    c = Counter(r["source"] for r in rows)
    print(f"inventory rows={len(rows)} missing_pdf={missing} by_source={dict(c)}")
    print(f"wrote {OUT_CSV}")


if __name__ == "__main__":
    main()
