#!/usr/bin/env python3
"""Standalone Codex driver for Phase 2 full-text deep-read and YAML generation.

Usage:
  python3 scripts/papers_pipeline/codex_deepread_driver.py \
      --source ssrn --model gpt-6.1-sol --effort low --workers 4
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

PAPERS = "/Volumes/homes/liz/nofx_data/papers"
PIPE = os.path.join(PAPERS, "_pipeline")
FT_DIR = os.path.join(PIPE, "fulltext")
YAML_DIR = os.path.join(PAPERS, "yaml")
DEEP_DIR = os.path.join(PIPE, "deepread_results")
LOG_DIR = os.path.join(PIPE, "logs")
SCHEMA_PATH = os.path.join(PIPE, "deepread_schema_codex.json")
WORKLIST = os.path.join(PIPE, "work_todeepread.csv")
SCR_DIR = os.path.join(PIPE, "screening_results")

MAX_CHARS = 160_000
REF_STRIP_THRESHOLD = 40_000
REF_HEADING_RE = re.compile(
    r"^\s*(?:References|Bibliography|REFERENCES|BIBLIOGRAPHY)\s*$", re.M
)
SAFE_YAML_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
CODEX_QUOTA_RE = re.compile(
    r"429|rate[_ ]limit|usage[_ ]limit|quota|too many requests|limit reached|insufficient_quota",
    re.I,
)

VALID_DOMAINS = [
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
]
VALID_MARKETS = [
    "crypto",
    "us_equity",
    "equity_general",
    "futures",
    "fx",
    "rate",
    "multi_asset",
    "options",
    "commodities",
    "other",
]

DEEPREAD_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["keep", "reject_at_fulltext"]},
        "reject_reason": {"type": "string"},
        "title": {"type": "string"},
        "authors": {"type": "array", "items": {"type": "string"}},
        "year": {"type": "integer"},
        "venue": {"type": "string"},
        "domain": {"type": "string", "enum": VALID_DOMAINS},
        "has_explicit_rules": {"type": "boolean"},
        "rule_locations": {"type": "array", "items": {"type": "string"}},
        "strategy_name": {"type": "string"},
        "markets": {
            "type": "array",
            "items": {"type": "string", "enum": VALID_MARKETS},
        },
        "timeframe": {"type": "string"},
        "universe": {"type": "string"},
        "data_required": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "freq": {"type": "string"},
                    "source_hint": {"type": "string"},
                },
                "required": ["name", "freq", "source_hint"],
                "additionalProperties": False,
            },
        },
        "signals": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "formula": {"type": "string"},
                    "inputs": {"type": "array", "items": {"type": "string"}},
                    "params": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "key": {"type": "string"},
                                "value": {"type": "string"},
                            },
                            "required": ["key", "value"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["name", "formula", "inputs", "params"],
                "additionalProperties": False,
            },
        },
        "entry_rules": {"type": "array", "items": {"type": "string"}},
        "exit_rules": {"type": "array", "items": {"type": "string"}},
        "position_sizing": {"type": "string"},
        "risk_rules": {"type": "array", "items": {"type": "string"}},
        "results_reported": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "metric": {"type": "string"},
                    "value": {"type": "string"},
                    "conditions": {"type": "string"},
                    "source_loc": {"type": "string"},
                },
                "required": ["metric", "value", "conditions", "source_loc"],
                "additionalProperties": False,
            },
        },
        "caveats": {"type": "array", "items": {"type": "string"}},
        "extraction_notes": {"type": "string"},
    },
    "required": [
        "verdict",
        "reject_reason",
        "title",
        "authors",
        "year",
        "venue",
        "domain",
        "has_explicit_rules",
        "rule_locations",
        "strategy_name",
        "markets",
        "timeframe",
        "universe",
        "data_required",
        "signals",
        "entry_rules",
        "exit_rules",
        "position_sizing",
        "risk_rules",
        "results_reported",
        "caveats",
        "extraction_notes",
    ],
    "additionalProperties": False,
}

DEEPREAD_RULES = """## 深读与结构化抽取契约（CONTRACT §2）

1. **二次淘汰（`verdict: "reject_at_fulltext"`）**：
   - 通读全文后，若发现摘要过度承诺，正文实际上**没有**可操作的买卖规则（例如只有纯理论/均衡证明、纯计量检验/参数估计、仅报告实证异象但无任何交易规则/调仓/执行/择时动作），设置 `verdict="reject_at_fulltext"`、`has_explicit_rules=false`，在 `reject_reason` 简明写明淘汰理由，其余策略数组留空 `[]`、字符串留空 `""`。
2. **保留抽取（`verdict: "keep"`，`has_explicit_rules: true`）**：
   - **语言规范**：规则、策略概括、条件、caveats、extraction_notes 全部用**中文**清晰描述；公式、变量名、指标名、数据字段名保留**英文/LaTeX 原文**。
   - **忠实原文**：公式尽量保留原文表达式与编号（如 `Eq.(5)`）；`rule_locations` 与 `results_reported[].source_loc` 必须精确到原文页码/节号/表号（例如 `"p.7 §4.4"`、`"Table 3 p.12"`）。
   - **提取要点**：
     - `signals`：逐条提取信号/指标公式（最多 ~6 条核心公式）、`inputs` 与 `params`（键值对数组 `[{"key":..., "value":...}]`）。
     - `entry_rules` / `exit_rules`：逐条写出明确的买入/开多/开空/执行拆单/调仓入场条件，以及平仓/止损/止盈/轮动出场条件（各最多 ~6 条，保持精炼）。
     - `data_required`：所需数据字段、频率、来源提示。
     - `results_reported`：如实照抄作者报告的核心结果（Sharpe、年化收益、IC、最大回撤、成本后表现等，最多 ~8 条），注明测试期/市场/是否扣费等 `conditions` 与 `source_loc`。
     - `caveats`：客观指出方法论与回测隐患（如未扣交易成本、幸存者偏差、前视偏差、标签重叠、样本过短、无真实样本外、纯仿真市场等，最多 ~6 条）。
   - **篇幅控制**：保持精炼，避免冗长，使最终 YAML 控制在 150 行以内。"""


def safe_id(pid: str) -> str:
    return pid.replace("/", "__")


def ft_path(source: str, pid: str) -> str:
    return os.path.join(FT_DIR, source, f"{safe_id(pid)}.txt")


def yaml_out_path(source: str, pid: str) -> str:
    return os.path.join(YAML_DIR, source, f"{safe_id(pid)}.yaml")


def prepare_paged_text(raw_text: str, max_chars: int = MAX_CHARS) -> tuple[str, str]:
    pages = raw_text.split("\x0c")
    while len(pages) > 1 and not pages[-1].strip():
        pages.pop()
    total_pages = len(pages)

    if len(raw_text) > REF_STRIP_THRESHOLD:
        cum_len = 0
        half_len = len(raw_text) * 0.5
        trimmed: list[str] = []
        for pg in pages:
            if cum_len >= half_len:
                m = REF_HEADING_RE.search(pg)
                if m:
                    head_part = pg[: m.start()].rstrip()
                    if head_part:
                        trimmed.append(head_part)
                    break
            trimmed.append(pg)
            cum_len += len(pg) + 1
        if trimmed:
            pages = trimmed

    parts: list[str] = []
    cur_len = 0
    last_page = 0
    truncated = False
    for i, pg in enumerate(pages, 1):
        chunk = f"=== [PDF Page {i} / {total_pages}] ===\n{pg.strip()}\n"
        if cur_len + len(chunk) > max_chars:
            if not parts:
                parts.append(chunk[:max_chars])
                last_page = i
            truncated = True
            break
        parts.append(chunk)
        cur_len += len(chunk) + 1
        last_page = i

    pages_str = f"1-{last_page}" + (" (truncated)" if truncated else "")
    return "\n".join(parts), pages_str


def load_paged_fulltext(txt_path: str, max_chars: int = MAX_CHARS) -> tuple[str, str]:
    with open(txt_path, encoding="utf-8", errors="replace") as f:
        raw_text = f.read()
    return prepare_paged_text(raw_text, max_chars=max_chars)


def yq(val: object) -> str:
    return json.dumps("" if val is None else str(val), ensure_ascii=False)


def yopt(val: object) -> str:
    if val is None:
        return "null"
    s = str(val).strip()
    return "null" if not s else yq(s)


def format_flow_map(item: dict, keys: list[str]) -> str:
    inner = ", ".join(f"{k}: {yq(item.get(k, ''))}" for k in keys)
    return "{" + inner + "}"


def format_params_map(params_list: list[dict]) -> str:
    if not params_list:
        return "{}"
    pairs = []
    for p in params_list:
        if not isinstance(p, dict):
            continue
        k = str(p.get("key") or "").strip()
        if not k:
            continue
        v = str(p.get("value") or "")
        k_out = k if SAFE_YAML_KEY_RE.match(k) else yq(k)
        pairs.append(f"{k_out}: {yq(v)}")
    return "{" + ", ".join(pairs) + "}"


def render_yaml(meta_info: dict, data: dict) -> str:
    lines: list[str] = []

    raw_year = data.get("year")
    inv_year_str = str(meta_info.get("year") or "").strip()
    if isinstance(raw_year, int) and 1900 <= raw_year <= 2030:
        year_str = str(raw_year)
    elif inv_year_str.isdigit():
        year_str = inv_year_str
    else:
        year_str = "null"

    title = str(data.get("title") or meta_info.get("title") or "").strip()
    authors = [str(a).strip() for a in (data.get("authors") or []) if str(a).strip()]
    authors_str = "[" + ", ".join(yq(a) for a in authors) + "]"

    lines.append("meta:")
    lines.append(f"  source: {yq(meta_info['source'])}")
    lines.append(f"  id: {yq(meta_info['id'])}")
    lines.append(f"  title: {yq(title)}")
    lines.append(f"  authors: {authors_str}")
    lines.append(f"  year: {year_str}")
    lines.append(f"  venue: {yopt(data.get('venue'))}")
    lines.append(f"  pdf_path: {yq(meta_info['pdf_path'])}")
    lines.append(f"  pages_read: {yq(meta_info['pages_read'])}")

    domain = str(data.get("domain") or meta_info.get("domain") or "other").strip()
    if domain not in VALID_DOMAINS:
        domain = "other"
    rule_locs = [str(x).strip() for x in (data.get("rule_locations") or []) if str(x).strip()]
    lines.append("classification:")
    lines.append(f"  domain: {domain}")
    lines.append(f"  has_explicit_rules: {'true' if data.get('has_explicit_rules') else 'false'}")
    lines.append(f"  rule_locations: [{', '.join(yq(x) for x in rule_locs)}]")

    markets = [str(m).strip() for m in (data.get("markets") or []) if str(m).strip()]
    data_req = [d for d in (data.get("data_required") or []) if isinstance(d, dict)]

    lines.append("strategy:")
    lines.append(f"  name: {yopt(data.get('strategy_name'))}")
    lines.append(f"  markets: [{', '.join(yq(m) for m in markets)}]")
    lines.append(f"  timeframe: {yopt(data.get('timeframe'))}")
    lines.append(f"  universe: {yopt(data.get('universe'))}")
    if not data_req:
        lines.append("  data_required: []")
    else:
        lines.append("  data_required:")
        for d in data_req:
            lines.append(f"    - {format_flow_map(d, ['name', 'freq', 'source_hint'])}")

    signals = [s for s in (data.get("signals") or []) if isinstance(s, dict)]
    if not signals:
        lines.append("signals: []")
    else:
        lines.append("signals:")
        for sig in signals:
            lines.append(f"  - name: {yq(sig.get('name', ''))}")
            lines.append(f"    formula: {yq(sig.get('formula', ''))}")
            inputs = [str(x).strip() for x in (sig.get("inputs") or []) if str(x).strip()]
            lines.append(f"    inputs: [{', '.join(yq(x) for x in inputs)}]")
            lines.append(f"    params: {format_params_map(sig.get('params') or [])}")

    for field in ("entry_rules", "exit_rules"):
        items = [str(x).strip() for x in (data.get(field) or []) if str(x).strip()]
        if not items:
            lines.append(f"{field}: []")
        else:
            lines.append(f"{field}:")
            for item in items:
                lines.append(f"  - {yq(item)}")

    lines.append(f"position_sizing: {yopt(data.get('position_sizing'))}")

    risk_rules = [str(x).strip() for x in (data.get("risk_rules") or []) if str(x).strip()]
    if not risk_rules:
        lines.append("risk_rules: []")
    else:
        lines.append("risk_rules:")
        for rr in risk_rules:
            lines.append(f"  - {yq(rr)}")

    results = [r for r in (data.get("results_reported") or []) if isinstance(r, dict)]
    if not results:
        lines.append("results_reported: []")
    else:
        lines.append("results_reported:")
        for r in results:
            lines.append(
                f"  - {format_flow_map(r, ['metric', 'value', 'conditions', 'source_loc'])}"
            )

    caveats = [str(x).strip() for x in (data.get("caveats") or []) if str(x).strip()]
    if not caveats:
        lines.append("caveats: []")
    else:
        lines.append("caveats:")
        for c in caveats:
            lines.append(f"  - {yq(c)}")

    lines.append(f"extraction_notes: {yopt(data.get('extraction_notes'))}")
    return "\n".join(lines) + "\n"


def build_prompt(meta_info: dict, paged_text: str) -> str:
    return (
        f"Deep-read paper `{meta_info['source']} {meta_info['id']}` "
        f"(title: {meta_info.get('title', '')}, year: {meta_info.get('year', '')}, "
        f"screening_domain: {meta_info.get('domain', 'other')}).\n\n"
        "IMPORTANT INSTRUCTIONS:\n"
        "- The full paper text (with explicit `[PDF Page k / N]` markers) is provided inline below.\n"
        "- Do NOT run shell commands, do NOT read files, and do NOT invoke any tools.\n"
        "- Read carefully and return ONLY the final JSON object strictly matching the output schema.\n"
        "- If `verdict == \"keep\"`, you MUST populate `has_explicit_rules: true` and concrete "
        "`signals` / `entry_rules` (empty rules are invalid for keep; use `reject_at_fulltext` if no actionable rules exist).\n\n"
        f"{DEEPREAD_RULES}\n\n"
        "--- PAPER TEXT BEGIN ---\n"
        f"{paged_text}\n"
        "--- PAPER TEXT END ---"
    )


def load_screening_meta() -> dict[tuple[str, str], dict]:
    scr: dict[tuple[str, str], dict] = {}
    for fp in sorted(glob.glob(os.path.join(SCR_DIR, "*.jsonl"))):
        with open(fp, encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.strip()
                if not s:
                    continue
                try:
                    r = json.loads(s)
                except json.JSONDecodeError:
                    continue
                if r.get("source") and r.get("id"):
                    scr[(str(r["source"]), str(r["id"]))] = r
    return scr


def load_deep_done() -> set[tuple[str, str]]:
    latest: dict[tuple[str, str], str] = {}
    if os.path.isdir(DEEP_DIR):
        for fp in sorted(glob.glob(os.path.join(DEEP_DIR, "*.jsonl"))):
            if os.path.basename(fp).endswith("_errors.jsonl"):
                continue
            with open(fp, encoding="utf-8", errors="replace") as f:
                for line in f:
                    s = line.strip()
                    if not s:
                        continue
                    try:
                        r = json.loads(s)
                    except json.JSONDecodeError:
                        continue
                    src = r.get("source")
                    pid = r.get("id")
                    st = r.get("status") or r.get("verdict")
                    if src and pid and st:
                        latest[(str(src), str(pid))] = str(st)

    done: set[tuple[str, str]] = set()
    for (src, pid), st in latest.items():
        if st == "reject_at_fulltext":
            done.add((src, pid))
        elif st == "done":
            yp = yaml_out_path(src, pid)
            if os.path.exists(yp) and os.path.getsize(yp) > 0:
                done.add((src, pid))
    return done


def parse_json_payload(raw_text: str) -> dict:
    txt = raw_text.strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt)
        txt = re.sub(r"\s*```$", "", txt)
    return json.loads(txt)


def run_codex_one(
    item: dict, model: str, effort: str, timeout: int
) -> tuple[str, dict]:
    """Run codex exec for one paper with up to 1 retry on non-quota transient error.

    Returns (status, payload) where status in ("done", "reject_at_fulltext", "quota", "error").
    """
    src = item["source"]
    pid = item["id"]
    fp = ft_path(src, pid)
    try:
        paged_text, pages_read = load_paged_fulltext(fp)
    except Exception as exc:
        return "error", {"source": src, "id": pid, "error": f"read_fulltext: {exc}"}

    meta_info = {
        "source": src,
        "id": pid,
        "title": item.get("title", ""),
        "year": item.get("year", ""),
        "pdf_path": item.get("pdf_path", ""),
        "domain": item.get("domain", "other"),
        "pages_read": pages_read,
    }
    prompt = build_prompt(meta_info, paged_text)
    last_err = "unknown error"

    for attempt in range(2):
        tmp_out = f"/tmp/codex_dr_{os.getpid()}_{threading.get_ident()}_{safe_id(pid)}_{attempt}.json"
        cmd = [
            "codex",
            "exec",
            "-m",
            model,
            "-c",
            f'model_reasoning_effort="{effort}"',
            "--ephemeral",
            "-s",
            "read-only",
            "-C",
            "/tmp",
            "--skip-git-repo-check",
            "--ignore-rules",
            "--output-schema",
            SCHEMA_PATH,
            "-o",
            tmp_out,
            "-",
        ]
        try:
            proc = subprocess.run(
                cmd,
                input=prompt.encode("utf-8"),
                capture_output=True,
                timeout=timeout,
            )
            stdout_s = (proc.stdout or b"").decode("utf-8", errors="replace")
            stderr_s = (proc.stderr or b"").decode("utf-8", errors="replace")
            combined = f"{stderr_s}\n{stdout_s}"
            if proc.returncode != 0:
                if CODEX_QUOTA_RE.search(combined):
                    return "quota", {"source": src, "id": pid, "error": combined[-600:].strip()}
                last_err = f"codex rc={proc.returncode}: {combined[-500:].strip()}"
                continue

            if not os.path.exists(tmp_out) or os.path.getsize(tmp_out) == 0:
                last_err = f"missing/empty output file; stderr={stderr_s[-300:].strip()}"
                continue

            with open(tmp_out, encoding="utf-8", errors="replace") as f:
                res = parse_json_payload(f.read())

            if not isinstance(res, dict):
                last_err = f"non-dict JSON: {type(res).__name__}"
                continue
            verdict = str(res.get("verdict") or "").strip()
            if verdict not in ("keep", "reject_at_fulltext"):
                last_err = f"invalid verdict: {verdict!r}"
                continue
            if verdict == "keep" and not res.get("signals") and not res.get("entry_rules"):
                last_err = "verdict=keep returned empty signals and entry_rules"
                continue

            return verdict, {
                "source": src,
                "id": pid,
                "pages_read": pages_read,
                "meta_info": meta_info,
                "data": res,
            }
        except subprocess.TimeoutExpired:
            last_err = f"timeout after {timeout}s"
        except Exception as exc:
            err_s = f"{type(exc).__name__}: {exc}"
            if CODEX_QUOTA_RE.search(err_s):
                return "quota", {"source": src, "id": pid, "error": err_s}
            last_err = err_s
        finally:
            if os.path.exists(tmp_out):
                try:
                    os.remove(tmp_out)
                except OSError:
                    pass

    return "error", {"source": src, "id": pid, "error": last_err}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gpt-6.1-sol")
    ap.add_argument("--effort", default="low")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--source", default="ssrn", choices=["ssrn", "arxiv", "all"])
    ap.add_argument("--order", default="newest", choices=["newest", "oldest"])
    ap.add_argument("--max-papers", type=int, default=0)
    ap.add_argument("--timeout", type=int, default=240)
    args = ap.parse_args()

    os.makedirs(DEEP_DIR, exist_ok=True)
    os.makedirs(YAML_DIR, exist_ok=True)
    os.makedirs(LOG_DIR, exist_ok=True)

    with open(SCHEMA_PATH, "w", encoding="utf-8") as sf:
        json.dump(DEEPREAD_SCHEMA, sf, ensure_ascii=False, indent=2)

    scr_meta = load_screening_meta()
    done_set = load_deep_done()
    work_rows = list(csv.DictReader(open(WORKLIST, newline="", encoding="utf-8")))

    conf_rank = (
        {"high": 1, "medium": 2, "low": 3}
        if args.order == "newest"
        else {"low": 1, "medium": 2, "high": 3}
    )

    pending: list[tuple[tuple[int, int, int, str, str], dict]] = []
    for r in work_rows:
        src = r["source"]
        pid = r["id"]
        if (src, pid) in done_set:
            continue
        if args.source != "all" and src != args.source:
            continue
        fp = ft_path(src, pid)
        if not os.path.exists(fp) or os.path.getsize(fp) == 0:
            continue

        sc = scr_meta.get((src, pid), {})
        conf = str(sc.get("confidence") or "low").lower()
        tier = 0 if src == "curated" else conf_rank.get(conf, 3)
        yr_str = str(r.get("year") or "").strip()
        yr_int = int(yr_str) if yr_str.isdigit() else 0
        id_int = int(pid) if pid.isdigit() else 0
        item = dict(r)
        item["domain"] = sc.get("domain", "other")
        item["confidence"] = conf
        if args.order == "newest":
            sort_key = (tier, -yr_int, -id_int, src, pid)
        else:
            sort_key = (tier, yr_int, id_int, src, pid)
        pending.append((sort_key, item))

    pending.sort(key=lambda x: x[0])
    items = [x[1] for x in pending]
    if args.max_papers > 0:
        items = items[: args.max_papers]

    ledger_path = os.path.join(DEEP_DIR, f"codex_{args.source}.jsonl")
    err_path = os.path.join(DEEP_DIR, f"codex_{args.source}_errors.jsonl")
    log_path = os.path.join(LOG_DIR, f"codex_{args.source}.log")

    lock = threading.Lock()
    stop_event = threading.Event()
    t0 = time.time()

    def log_msg(msg: str) -> None:
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{ts}] {msg}"
        with lock:
            print(line, flush=True)
            with open(log_path, "a", encoding="utf-8") as lf:
                lf.write(line + "\n")

    log_msg(
        f"START model={args.model} effort={args.effort} workers={args.workers} "
        f"source={args.source} order={args.order} pending={len(items)} already_done={len(done_set)}"
    )
    if not items:
        return

    stats = {"done": 0, "rej_ft": 0, "err": 0, "quota": 0, "consec_quota": 0, "processed": 0}
    sample_quota_err: list[str] = []

    def worker_task(it: dict) -> None:
        if stop_event.is_set():
            return
        status, payload = run_codex_one(it, args.model, args.effort, args.timeout)
        src = it["source"]
        pid = it["id"]

        if status == "keep":
            os.makedirs(os.path.join(YAML_DIR, src), exist_ok=True)
            yp = yaml_out_path(src, pid)
            tmp = yp + ".tmp"
            yml_txt = render_yaml(payload["meta_info"], payload["data"])
            with open(tmp, "w", encoding="utf-8") as yf:
                yf.write(yml_txt)
            os.replace(tmp, yp)
            rec = json.dumps(
                {
                    "id": pid,
                    "source": src,
                    "status": "done",
                    "yaml": yp,
                    "pages_read": payload["pages_read"],
                },
                ensure_ascii=False,
            )
            with lock:
                with open(ledger_path, "a", encoding="utf-8") as lf:
                    lf.write(rec + "\n")
                    lf.flush()
                stats["done"] += 1
                stats["processed"] += 1
                stats["consec_quota"] = 0
        elif status == "reject_at_fulltext":
            rec = json.dumps(
                {
                    "id": pid,
                    "source": src,
                    "status": "reject_at_fulltext",
                    "verdict": "reject_at_fulltext",
                    "reason": str(payload["data"].get("reject_reason") or "").strip(),
                },
                ensure_ascii=False,
            )
            with lock:
                with open(ledger_path, "a", encoding="utf-8") as lf:
                    lf.write(rec + "\n")
                    lf.flush()
                stats["rej_ft"] += 1
                stats["processed"] += 1
                stats["consec_quota"] = 0
        elif status == "quota":
            with lock:
                stats["quota"] += 1
                stats["processed"] += 1
                stats["consec_quota"] += 1
                if not sample_quota_err:
                    sample_quota_err.append(payload["error"])
                if stats["consec_quota"] >= 3:
                    stop_event.set()
        else:
            rec = json.dumps(payload, ensure_ascii=False)
            with lock:
                with open(err_path, "a", encoding="utf-8") as ef:
                    ef.write(rec + "\n")
                    ef.flush()
                stats["err"] += 1
                stats["processed"] += 1
                stats["consec_quota"] = 0

        with lock:
            p = stats["processed"]
            should_log = len(items) <= 10 or p % 10 == 0 or p == len(items)
        if should_log:
            log_msg(
                f"PROGRESS {p}/{len(items)} done={stats['done']} rej_ft={stats['rej_ft']} "
                f"err={stats['err']} quota={stats['quota']} elapsed={time.time() - t0:.1f}s"
            )

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = [pool.submit(worker_task, it) for it in items]
        for fut in as_completed(futs):
            fut.result()

    if stop_event.is_set():
        err_preview = sample_quota_err[0] if sample_quota_err else "quota/rate limit reached"
        log_msg(f"CODEX_QUOTA_EXHAUSTED: {err_preview}")
        sys.exit(2)

    log_msg(
        f"FINISHED total={len(items)} done={stats['done']} rej_ft={stats['rej_ft']} "
        f"err={stats['err']} quota={stats['quota']} elapsed={time.time() - t0:.1f}s"
    )


if __name__ == "__main__":
    main()
