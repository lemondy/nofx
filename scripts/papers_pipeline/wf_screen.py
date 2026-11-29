"""Run-workflow script for abstract screening of quantitative finance papers.

Invoked via Antigravity `run_workflow(ScriptPath=..., Args=...)`.
Note: `phase`, `log`, `agent`, `parallel`, `args` are globals injected by
the `run_workflow` runtime and must NOT be imported.
"""

from __future__ import annotations

import json
import os
import re
import time

PAPERS = "/Volumes/homes/liz/nofx_data/papers"
PIPE = os.path.join(PAPERS, "_pipeline")
BATCHES = os.path.join(PIPE, "batches")
RESULTS = os.path.join(PIPE, "screening_results")
ERRORS = os.path.join(PIPE, "screening_errors.jsonl")

HDR = re.compile(r"^=== (\S+) (\S+) ===\r?\n", re.M)
STD_BATCH_RE = re.compile(r"^(pilot|batch)_\d{4}\.txt$")

VALID_DOMAINS = (
    "factor",
    "execution",
    "portfolio",
    "risk",
    "crypto",
    "llm_trading",
    "microstructure",
    "timing",
    "system",
    "other",
)
VALID_VERDICTS = ("keep", "reject")
VALID_CONF = ("high", "medium", "low")

VERDICT_SCHEMA = {
    "type": "object",
    "properties": {
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "source": {"type": "string"},
                    "id": {"type": "string"},
                    "verdict": {"type": "string", "enum": ["keep", "reject"]},
                    "domain": {"type": "string", "enum": list(VALID_DOMAINS)},
                    "reason": {"type": "string"},
                    "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                },
                "required": ["source", "id", "verdict", "domain", "reason", "confidence"],
            },
        }
    },
    "required": ["results"],
}

SCREENING_RULES = """## 1. 摘要筛选判据（screening）

对每篇做二元判定，**两者同时满足才 keep**：

1. **量化交易相关**：任何方面都算——因子/信号、交易执行与成本、组合与仓位、风控、加密交易、LLM/agent 交易、市场微观结构的策略应用、算法交易系统等。
2. **有（或摘要明确声称有）可操作的买卖规则**：入场/出场条件、多空构造规则、调仓规则、信号公式+对应开平仓动作、执行拆单算法、明确的择时规则。纯"发现某异象存在"但摘要未给出任何可操作构造 → reject（reason 标 `anomaly_no_rule`）。

REJECT 类型（写进 reason，用英文短标签）：
- `theory_no_rules`（纯理论/定价模型）
- `econometrics`（计量方法论）
- `anomaly_no_rule`（实证异象无规则）
- `survey_no_rules`（综述）
- `macro_commentary`（宏观/评论）
- `not_quant`（与量化交易无关）
- `other:<说明>`

边界约定：
- 摘要说 "we propose a strategy that buys X when Y" → keep。
- 因子论文给出因子公式且摘要表明用于选股/择时 → keep；只谈因子估计方法不谈交易 → reject。
- 执行/成本论文给出可实现的算法（如最优拆单策略）→ keep；纯均衡理论 → reject。
- LLM 交易 agent 框架论文（有明确决策流程→买卖动作）→ keep。
- 判不准时偏向 keep（宁可深读阶段再淘汰），confidence 标 `low`。
- keep 的 `reason` 用一句话英文概括其可操作规则类型；reject 的 `reason` 用上述英文短标签。

domain 词表：`factor | execution | portfolio | risk | crypto | llm_trading | microstructure | timing | system | other`。"""


def parse_batch(path: str) -> list[tuple[str, str, str]]:
    """Parse a batch text file into [(source, id, full_block_text), ...]."""
    with open(path, encoding="utf-8", errors="replace") as f:
        txt = f.read()
    matches = list(HDR.finditer(txt))
    items: list[tuple[str, str, str]] = []
    for i, m in enumerate(matches):
        start = m.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(txt)
        items.append((m.group(1), m.group(2), txt[start:end].strip()))
    return items


def load_covered() -> set[tuple[str, str]]:
    """Scan existing screening_results/*.jsonl for covered (source, id) pairs."""
    cov: set[tuple[str, str]] = set()
    if not os.path.isdir(RESULTS):
        return cov
    for fn in sorted(os.listdir(RESULTS)):
        if not fn.endswith(".jsonl"):
            continue
        fp = os.path.join(RESULTS, fn)
        with open(fp, encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.strip()
                if not s:
                    continue
                try:
                    r = json.loads(s)
                except json.JSONDecodeError:
                    continue
                if r.get("verdict") in VALID_VERDICTS and r.get("id") and r.get("source"):
                    cov.add((str(r["source"]), str(r["id"])))
    return cov


def build_prompt(batch_name: str, items: list[tuple[str, str, str]]) -> str:
    """Build a self-contained single-turn prompt with inline paper abstracts."""
    keys_list = "\n".join(f"- {s} {pid}" for s, pid, _ in items)
    body = "\n\n".join(block for _, _, block in items)
    return (
        f"Screen {len(items)} paper abstracts from `{batch_name}`.\n\n"
        "IMPORTANT INSTRUCTIONS:\n"
        "- All papers to screen are provided inline below. Do NOT invoke any file, search, or shell tools.\n"
        "- Immediately classify EVERY SINGLE paper below and call the `finish` tool with "
        f"`{{\"results\": [...]}}` containing EXACTLY {len(items)} entries—one for every paper listed.\n"
        "- Copy `source` and `id` verbatim from each `=== <source> <id> ===` header.\n\n"
        f"{SCREENING_RULES}\n\n"
        f"Expected papers ({len(items)}):\n{keys_list}\n\n"
        "--- PAPERS BEGIN ---\n"
        f"{body}\n"
        "--- PAPERS END ---"
    )


def normalize_results(
    raw_res: object, items: list[tuple[str, str, str]]
) -> dict[tuple[str, str], dict]:
    """Match and canonicalize model output items against expected (source, id) keys."""
    if not isinstance(raw_res, dict):
        return {}
    entries = raw_res.get("results")
    if not isinstance(entries, list):
        return {}

    expected = [(s, pid) for s, pid, _ in items]
    exact_set = set(expected)

    id_to_keys: dict[str, list[tuple[str, str]]] = {}
    for s, pid in expected:
        id_to_keys.setdefault(pid.lower(), []).append((s, pid))

    matched: dict[tuple[str, str], dict] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        r_src = str(entry.get("source") or "").strip()
        r_id = str(entry.get("id") or "").strip()
        if not r_id:
            continue

        key: tuple[str, str] | None = None
        if (r_src, r_id) in exact_set:
            key = (r_src, r_id)
        else:
            # Strip accidental "arXiv:" / "ssrn:" prefix or case mismatch if ID uniquely matches chunk.
            cleaned = re.sub(r"^(arxiv|ssrn|curated)[:\s]+", "", r_id, flags=re.I).strip()
            cands = id_to_keys.get(cleaned.lower()) or id_to_keys.get(r_id.lower())
            if cands and len(cands) == 1:
                key = cands[0]

        if key is None or key in matched:
            continue

        verdict = str(entry.get("verdict") or "").strip().lower()
        if verdict not in VALID_VERDICTS:
            continue

        domain = str(entry.get("domain") or "other").strip().lower()
        if domain not in VALID_DOMAINS:
            domain = "other"

        conf = str(entry.get("confidence") or "medium").strip().lower()
        if conf not in VALID_CONF:
            conf = "medium"

        reason = str(entry.get("reason") or "").strip()
        if not reason:
            reason = (
                "other:unspecified"
                if verdict == "reject"
                else "explicit trading rules stated in abstract"
            )

        matched[key] = {
            "id": key[1],
            "source": key[0],
            "verdict": verdict,
            "domain": domain,
            "reason": reason,
            "confidence": conf,
        }
    return matched


async def screen_chunk(
    batch_name: str,
    items: list[tuple[str, str, str]],
    model_tier: str,
    depth: int = 0,
    retried: bool = False,
) -> dict:
    """Screen a chunk of papers with missing-ID repair and fault-isolated auto-bisect.

    Never raises out of `parallel()` so sibling chunks cannot be cancelled.
    """
    if not items:
        return {"batch": batch_name, "records": [], "errors": []}

    prompt = build_prompt(batch_name, items)
    tag = f"d{depth}" + ("r" if retried else "")
    role = f"Screen {batch_name} ({len(items)}p {tag})"

    err_msg: str | None = None
    matched: dict[tuple[str, str], dict] = {}
    try:
        res = await agent(prompt, schema=VERDICT_SCHEMA, role=role, model=model_tier)
        matched = normalize_results(res, items)
    except Exception as exc:
        err_msg = f"{type(exc).__name__}: {exc}"

    if err_msg is None:
        missing = [it for it in items if (it[0], it[1]) not in matched]
        # Focused 1-shot repair when only 1..5 items were omitted.
        if 1 <= len(missing) <= 5 and len(missing) < len(items):
            try:
                rep_prompt = build_prompt(f"{batch_name}:repair", missing)
                rep_res = await agent(
                    rep_prompt,
                    schema=VERDICT_SCHEMA,
                    role=f"Repair {batch_name} ({len(missing)}p)",
                    model=model_tier,
                )
                matched.update(normalize_results(rep_res, missing))
                missing = [it for it in items if (it[0], it[1]) not in matched]
            except Exception:
                pass

        if not missing:
            ordered = [matched[(s, pid)] for s, pid, _ in items]
            return {"batch": batch_name, "records": ordered, "errors": []}

        # If partial results came back, keep what succeeded and recurse on remaining subset.
        if 0 < len(missing) < len(items) and depth < 6:
            sub = await screen_chunk(
                batch_name, missing, model_tier, depth=depth + 1, retried=False
            )
            ordered = [matched[(s, pid)] for s, pid, _ in items if (s, pid) in matched]
            ordered.extend(sub["records"])
            return {"batch": batch_name, "records": ordered, "errors": sub["errors"]}

        err_msg = f"zero matched items out of {len(items)}"

    # Failure or 0% match path: retry once, then bisect down to single paper.
    if not retried:
        return await screen_chunk(
            batch_name, items, model_tier, depth=depth, retried=True
        )

    if len(items) > 1 and depth < 8:
        mid = len(items) // 2
        left = await screen_chunk(
            batch_name, items[:mid], model_tier, depth=depth + 1, retried=False
        )
        right = await screen_chunk(
            batch_name, items[mid:], model_tier, depth=depth + 1, retried=False
        )
        return {
            "batch": batch_name,
            "records": left["records"] + right["records"],
            "errors": left["errors"] + right["errors"],
        }

    s, pid, _ = items[0]
    return {
        "batch": batch_name,
        "records": [],
        "errors": [{"batch": batch_name, "source": s, "id": pid, "error": err_msg}],
    }


def make_chunks(
    batch_name: str, items: list[tuple[str, str, str]], chunk_size: int
) -> list[tuple[str, list[tuple[str, str, str]]]]:
    return [
        (batch_name, items[i : i + chunk_size])
        for i in range(0, len(items), chunk_size)
    ]


async def run_calibrate(model_tier: str, chunk_size: int, batch_name: str) -> None:
    phase(f"Calibrate ({model_tier} on {batch_name})")
    t0 = time.time()
    batch_path = os.path.join(BATCHES, batch_name)
    items = parse_batch(batch_path)
    chunks = make_chunks(batch_name, items, chunk_size)

    chunk_outputs = await parallel(
        chunks, lambda c: screen_chunk(c[0], c[1], model_tier)
    )
    preds: dict[tuple[str, str], dict] = {}
    errors: list[dict] = []
    for out in chunk_outputs:
        for r in out["records"]:
            preds[(r["source"], r["id"])] = r
        errors.extend(out["errors"])

    gt_name = batch_name.replace(".txt", ".jsonl")
    gt_path = os.path.join(RESULTS, gt_name)
    gt: dict[tuple[str, str], dict] = {}
    with open(gt_path, encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if not s:
                continue
            r = json.loads(s)
            gt[(str(r["source"]), str(r["id"]))] = r

    elapsed = time.time() - t0
    covered_n = len(preds)
    agree_n = sum(
        1 for k, g in gt.items() if k in preds and preds[k]["verdict"] == g["verdict"]
    )
    gt_keeps = {k: g for k, g in gt.items() if g["verdict"] == "keep"}
    gt_high_keeps = {k: g for k, g in gt_keeps.items() if g.get("confidence") == "high"}
    new_keeps = {k: p for k, p in preds.items() if p["verdict"] == "keep"}

    high_recall = sum(
        1 for k in gt_high_keeps if k in preds and preds[k]["verdict"] == "keep"
    )
    all_recall = sum(
        1 for k in gt_keeps if k in preds and preds[k]["verdict"] == "keep"
    )

    summary = (
        f"Calibrate {model_tier} on {batch_name}: time={elapsed:.1f}s, "
        f"covered={covered_n}/{len(items)}, agree={agree_n}/{len(gt)} "
        f"({agree_n * 100.0 / max(len(gt), 1):.1f}%), "
        f"keeps={len(new_keeps)} vs baseline={len(gt_keeps)}, "
        f"high_keep_recall={high_recall}/{len(gt_high_keeps)}, "
        f"all_keep_recall={all_recall}/{len(gt_keeps)}, errors={len(errors)}"
    )
    log(summary)
    print(summary)

    disagreements = []
    for s, pid, _ in items:
        k = (s, pid)
        g = gt.get(k)
        p = preds.get(k)
        if not p:
            disagreements.append((pid, g["verdict"] if g else "?", g.get("confidence") if g else "?", "MISSING", "-", "error"))
        elif g and p["verdict"] != g["verdict"]:
            disagreements.append(
                (pid, g["verdict"], g.get("confidence", "?"), p["verdict"], p["confidence"], p["reason"])
            )
    for d in disagreements:
        line = f"DIFF {d[0]}: orig={d[1]}({d[2]}) -> new={d[3]}({d[4]}) | {d[5]}"
        log(line)
        print(line)
    if errors:
        log(f"Errors: {errors}")
        print(f"Errors: {errors}")


async def run_screen(
    model_tier: str, chunk_size: int, wave_batches: int, max_batches: int | None
) -> None:
    phase(f"Screen ({model_tier})")
    t_start = time.time()
    os.makedirs(RESULTS, exist_ok=True)
    covered = load_covered()
    initial_cov = len(covered)

    all_batches = sorted(f for f in os.listdir(BATCHES) if STD_BATCH_RE.match(f))
    pending: list[tuple[str, list[tuple[str, str, str]]]] = []
    for bn in all_batches:
        items = parse_batch(os.path.join(BATCHES, bn))
        uncov = [it for it in items if (it[0], it[1]) not in covered]
        if uncov:
            pending.append((bn, uncov))

    if max_batches is not None:
        pending = pending[:max_batches]

    total_papers = sum(len(u) for _, u in pending)
    init_msg = (
        f"Pending batches={len(pending)} ({total_papers} papers), "
        f"already_covered={initial_cov}, model={model_tier}, "
        f"chunk_size={chunk_size}, wave_batches={wave_batches}"
    )
    log(init_msg)
    print(init_msg)
    if not pending:
        return

    total_written = 0
    total_keep = 0
    total_reject = 0
    total_errors = 0

    for w_idx in range(0, len(pending), wave_batches):
        wave = pending[w_idx : w_idx + wave_batches]
        wave_num = w_idx // wave_batches + 1
        wave_chunks: list[tuple[str, list[tuple[str, str, str]]]] = []
        for bn, uncov in wave:
            wave_chunks.extend(make_chunks(bn, uncov, chunk_size))

        wave_outputs = await parallel(
            wave_chunks, lambda c: screen_chunk(c[0], c[1], model_tier)
        )

        by_batch: dict[str, list[dict]] = {bn: [] for bn, _ in wave}
        wave_errors: list[dict] = []
        for out in wave_outputs:
            by_batch[out["batch"]].extend(out["records"])
            wave_errors.extend(out["errors"])

        w_keep = 0
        w_rej = 0
        for bn, _ in wave:
            recs = by_batch[bn]
            to_write = [r for r in recs if (r["source"], r["id"]) not in covered]
            if not to_write:
                continue
            out_path = os.path.join(RESULTS, bn.replace(".txt", ".jsonl"))
            with open(out_path, "a", encoding="utf-8") as f:
                for r in to_write:
                    ordered_rec = {
                        "id": r["id"],
                        "source": r["source"],
                        "verdict": r["verdict"],
                        "domain": r["domain"],
                        "reason": r["reason"],
                        "confidence": r["confidence"],
                    }
                    f.write(json.dumps(ordered_rec, ensure_ascii=False) + "\n")
                    covered.add((r["source"], r["id"]))
                    if r["verdict"] == "keep":
                        w_keep += 1
                    else:
                        w_rej += 1
                f.flush()

        if wave_errors:
            with open(ERRORS, "a", encoding="utf-8") as ef:
                for err in wave_errors:
                    ef.write(json.dumps(err, ensure_ascii=False) + "\n")
                ef.flush()

        total_keep += w_keep
        total_reject += w_rej
        total_written += w_keep + w_rej
        total_errors += len(wave_errors)
        elapsed = time.time() - t_start
        done_batches = min(w_idx + len(wave), len(pending))
        w_total = w_keep + w_rej
        w_rate = w_keep * 100.0 / max(w_total, 1)
        msg = (
            f"Wave {wave_num}: batches={done_batches}/{len(pending)} "
            f"({wave[0][0]}..{wave[-1][0]}), wave_written={w_total} "
            f"(keep={w_keep}, reject={w_rej}, rate={w_rate:.1f}%), "
            f"cum_covered={len(covered)}, errors={len(wave_errors)}, elapsed={elapsed:.1f}s"
        )
        log(msg)
        print(msg)

    final_msg = (
        f"SCREENING RUN DONE: written={total_written} (keep={total_keep}, "
        f"reject={total_reject}, rate={total_keep * 100.0 / max(total_written, 1):.1f}%), "
        f"errors={total_errors}, total_covered={len(covered)}, elapsed={time.time() - t_start:.1f}s"
    )
    log(final_msg)
    print(final_msg)


async def main() -> None:
    mode = str(args.get("mode", "screen"))
    model_tier = str(args.get("model", "flash_lite"))
    chunk_size = int(args.get("chunk_size", 25))
    wave_batches = int(args.get("wave_batches", 5))
    max_b_raw = args.get("max_batches", None)
    max_batches = int(max_b_raw) if max_b_raw is not None else None
    cal_batch = str(args.get("calibrate_batch", "batch_0345.txt"))

    if mode == "calibrate":
        await run_calibrate(model_tier, chunk_size, cal_batch)
    elif mode == "screen":
        await run_screen(model_tier, chunk_size, wave_batches, max_batches)
    else:
        raise ValueError(f"Unknown mode: {mode}")


await main()
