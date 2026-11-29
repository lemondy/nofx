#!/usr/bin/env python3
"""opencode 驱动器：多槽位跑摘要筛选 chunk，每 chunk 一个全新 opencode 会话。

用法: python3 scripts/papers_pipeline/oc_driver.py [--slots 8] [--chunk 8] [--timeout-min 160]
设计：
- 动态计算 pending：以 screening_results/*.jsonl 已覆盖的 (source,id) 为准，凡未覆盖的批次进队列
- 每槽位串行取 chunk → opencode run（全新会话，--auto --archived）→ 校验账本覆盖 → 缺失篇目重排（每 chunk 最多 2 次）
- 全程日志 _pipeline/driver.log；失败清单 _pipeline/driver_failures.jsonl
- 可随时 kill 重启，幂等
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
from queue import PriorityQueue

PAPERS = "/Volumes/homes/liz/nofx_data/papers"
PIPE = os.path.join(PAPERS, "_pipeline")
BATCHES = os.path.join(PIPE, "batches")
RESULTS = os.path.join(PIPE, "screening_results")
MODEL = "zhipuai-coding-plan/glm-5.3-flash"

SPEC_TPL = """目标：对以下批次文件逐一完成论文摘要筛选，判定行实时追加写入账本文件。

开工前先读两个文件：
1) /Volumes/homes/liz/nofx_data/papers/_pipeline/WORKER_PROMPT.md（worker 指令全文）
2) /Volumes/homes/liz/nofx_data/papers/_pipeline/CONTRACT.md 的「1. 摘要筛选判据」一节

你负责的批次文件（按顺序处理，每个约 50 篇，用 Read 分多次读全，不要只读开头）：
{batch_list}

账本文件（唯一允许写入的文件）：{ledger}（追加模式）

每篇一行 JSON：{{"id":"...","source":"...","verdict":"keep|reject","domain":"...","reason":"...","confidence":"high|medium|low"}}（字段与词表照 CONTRACT §1；source/id 从批次文件 === <source> <id> === 行照抄）。判不准偏向 keep 且 confidence=low；keep 的 reason 用一句话英文概括规则类型。
禁止触碰：批次文件本身、CONTRACT.md、WORKER_PROMPT.md、其他任何文件。
每完成一批立即落盘该批全部判定行再做下一批。单批读取失败：账本追加 {{"id":"__BATCH_FAIL__","batch":"<名>","error":"简述"}} 后继续。
完成后回复：已处理批次清单、总篇数、keep/reject 数。"""

BATCH_HDR = re.compile(r"^=== (\S+) (\S+) ===")

log_lock = threading.Lock()


def log(msg: str) -> None:
    ts = time.strftime("%H:%M:%S")
    with log_lock:
        line = f"[{ts}] {msg}"
        print(line, flush=True)
        with open(os.path.join(PIPE, "driver.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")


def batch_ids(path: str) -> list[tuple[str, str]]:
    out = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = BATCH_HDR.match(line)
            if m:
                out.append((m.group(1), m.group(2)))
    return out


def covered_ids() -> set[tuple[str, str]]:
    cov: set[tuple[str, str]] = set()
    if not os.path.isdir(RESULTS):
        return cov
    for fn in os.listdir(RESULTS):
        if not fn.endswith(".jsonl"):
            continue
        with open(os.path.join(RESULTS, fn), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if r.get("verdict") in ("keep", "reject") and r.get("id") and r.get("source"):
                    cov.add((r["source"], str(r["id"])))
    return cov


def ledger_lines(path: str) -> int:
    try:
        with open(path, "rb") as f:
            return sum(1 for _ in f)
    except OSError:
        return 0


def run_chunk(slot: int, chunk_name: str, batch_files: list[str], ledger: str, timeout_s: int, attempts: int) -> tuple[str, list[str]]:
    """返回 (status, missing_batch_files)。status: ok|fail"""
    ids = []
    for bf in batch_files:
        ids.extend(batch_ids(bf))
    if not ids:
        return "ok", []
    id_set = set(ids)
    spec = SPEC_TPL.format(
        batch_list="\n".join(f"- /Volumes/homes/liz/nofx_data/papers/_pipeline/batches/{os.path.basename(b)}" for b in batch_files),
        ledger=ledger,
    )
    before = ledger_lines(ledger)
    cmd = ["opencode", "run", "-m", MODEL, "--auto", "--archived", "--title", f"papers-scr-{slot}-{chunk_name}", spec]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
        tail = (p.stdout or "")[-500:]
        log(f"slot{slot} {chunk_name} exit={p.returncode} out_tail={tail[-200:]!r}")
        if p.returncode != 0:
            log(f"slot{slot} {chunk_name} STDERR tail={(p.stderr or '')[-400:]!r}")
    except subprocess.TimeoutExpired:
        log(f"slot{slot} {chunk_name} TIMEOUT after {timeout_s}s")
        return "fail", batch_files
    # 校验覆盖：等 NAS 写稳定
    time.sleep(5)
    new_cov: set[tuple[str, str]] = set()
    with open(ledger, encoding="utf-8", errors="replace") as f:
        for _ in range(before):
            f.readline()
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("verdict") in ("keep", "reject") and r.get("id"):
                new_cov.add((r["source"], str(r["id"])))
    missing_by_batch = []
    for bf in batch_files:
        bset = set(batch_ids(bf))
        if bset and not bset.issubset(new_cov):
            missing_by_batch.append(bf)
    if missing_by_batch:
        n_missing_ids = sum(len(set(batch_ids(b)) - new_cov) for b in missing_by_batch)
        log(f"slot{slot} {chunk_name} missing {len(missing_by_batch)} batches ({n_missing_ids} ids)")
        return "partial", missing_by_batch
    return "ok", []


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--slots", type=int, default=8)
    ap.add_argument("--chunk", type=int, default=8)
    ap.add_argument("--timeout-min", type=int, default=160)
    args = ap.parse_args()

    os.makedirs(RESULTS, exist_ok=True)
    batch_files = sorted(
        os.path.join(BATCHES, f) for f in os.listdir(BATCHES) if re.match(r"^batch_\d{4}\.txt$", f)
    )
    cov = covered_ids()
    queue: PriorityQueue = PriorityQueue()
    n_pending_batches = 0
    for bf in batch_files:
        bset = set(batch_ids(bf))
        if bset - cov:
            queue.put((0, bf, 0))  # (attempt, file, seq)
            n_pending_batches += 1
    log(f"pending batches={n_pending_batches}/{len(batch_files)} covered_ids={len(cov)} slots={args.slots} chunk={args.chunk}")
    if n_pending_batches == 0:
        log("nothing to do")
        return

    # 把批次切成 chunk 队列
    work_q: list[list[str]] = []
    cur: list[str] = []
    for _ in range(queue.qsize()):
        _, bf, _ = queue.get()
        cur.append(bf)
        if len(cur) >= args.chunk:
            work_q.append(cur)
            cur = []
    if cur:
        work_q.append(cur)

    stop = threading.Event()
    chunk_idx = [0]

    def slot_worker(slot: int) -> None:
        ledger = os.path.join(RESULTS, f"oc_w{slot}.jsonl")
        while not stop.is_set():
            with log_lock:
                if not work_q:
                    return
                chunk_files = work_q.pop(0)
                chunk_idx[0] += 1
                idx = chunk_idx[0]
            name = f"c{idx:03d}"
            tries = 0
            files = chunk_files
            while files and tries < 2 and not stop.is_set():
                tries += 1
                status, missing = run_chunk(slot, name, files, ledger, args.timeout_min * 60, tries)
                if status == "ok":
                    log(f"slot{slot} {name} OK ({len(files)} batches)")
                    break
                if tries >= 2:
                    with log_lock, open(os.path.join(PIPE, "driver_failures.jsonl"), "a", encoding="utf-8") as f:
                        for bf in missing or files:
                            f.write(json.dumps({"batch": os.path.basename(bf), "slot": slot, "chunk": name, "attempts": tries}) + "\n")
                    log(f"slot{slot} {name} FAILED after {tries} tries, {len(missing or files)} batches dropped to failures")
                    break
                # partial：只重跑缺失批次
                log(f"slot{slot} {name} retry with {len(missing)} missing batches")
                files = missing
        # 收尾：若队列已空，标记
        with log_lock:
            if not work_q:
                stop.set()

    threads = [threading.Thread(target=slot_worker, args=(s,), daemon=True) for s in range(1, args.slots + 1)]
    for t in threads:
        t.start()
    while any(t.is_alive() for t in threads):
        time.sleep(60)
        with log_lock:
            remain = len(work_q)
        log(f"heartbeat remaining_chunks={remain}")
    log("ALL DONE")


if __name__ == "__main__":
    main()
