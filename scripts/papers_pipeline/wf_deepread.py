"""Run-workflow script for Phase 2 full-text deep-read and YAML generation.

Invoked via Antigravity `run_workflow(ScriptPath=..., Args=...)`.
Note: `phase`, `log`, `agent`, `parallel`, `args` are globals injected by
the `run_workflow` runtime and must NOT be imported.
"""

from __future__ import annotations

import csv
import glob
import json
import os
import re
import subprocess
import time

PAPERS = "/Volumes/homes/liz/nofx_data/papers"
PIPE = os.path.join(PAPERS, "_pipeline")
FT_DIR = os.path.join(PIPE, "fulltext")
YAML_DIR = os.path.join(PAPERS, "yaml")
DEEP_DIR = os.path.join(PIPE, "deepread_results")
LEDGER = os.path.join(DEEP_DIR, "wf_deepread.jsonl")
ERR_LEDGER = os.path.join(DEEP_DIR, "wf_deepread_errors.jsonl")
INVENTORY = os.path.join(PIPE, "inventory.csv")
WORKLIST = os.path.join(PIPE, "work_todeepread.csv")
SCR_DIR = os.path.join(PIPE, "screening_results")

MAX_CHARS = 160_000
REF_STRIP_THRESHOLD = 40_000
REF_HEADING_RE = re.compile(
    r"^\s*(?:References|Bibliography|REFERENCES|BIBLIOGRAPHY)\s*$", re.M
)
SAFE_YAML_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
QUOTA_RE = re.compile(r"RESOURCE_EXHAUSTED|code 429|Individual quota reached", re.I)
RESET_RE = re.compile(r"Resets in\s+(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", re.I)


def parse_reset_seconds(err_text: str) -> tuple[int, str]:
    m = RESET_RE.search(err_text or "")
    if not m or not any(m.groups()):
        return 18000, "unknown(default 5h)"
    h = int(m.group(1) or 0)
    mi = int(m.group(2) or 0)
    s = int(m.group(3) or 0)
    return h * 3600 + mi * 60 + s, m.group(0)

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
                        },
                    },
                },
                "required": ["name", "formula", "inputs", "params"],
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
    """Split pdftotext output into numbered pages and strip trailing references if huge."""
    pages = raw_text.split("\x0c")
    while len(pages) > 1 and not pages[-1].strip():
        pages.pop()
    total_pages = len(pages)

    if len(raw_text) > REF_STRIP_THRESHOLD:
        cum_len = 0
        half_len = len(raw_text) * 0.5
        trimmed: list[str] = []
        for idx, pg in enumerate(pages):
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
    """Render scalar string as valid YAML 1.2 double-quoted string."""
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
    """Serialize extracted paper dict into CONTRACT §2 YAML 1.2 without PyYAML."""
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
        "- Do NOT invoke any file, search, or shell tools.\n"
        "- Read carefully and immediately call the `finish` tool with the structured JSON matching schema.\n"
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
            if os.path.basename(fp) == os.path.basename(ERR_LEDGER):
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
                    if src and pid:
                        latest[(str(src), str(pid))] = str(
                            r.get("status") or r.get("verdict") or ""
                        )

    done: set[tuple[str, str]] = set()
    for (src, pid), st in latest.items():
        if st == "reject_at_fulltext":
            done.add((src, pid))
        elif st == "done":
            yp = yaml_out_path(src, pid)
            if os.path.exists(yp) and os.path.getsize(yp) > 0:
                done.add((src, pid))
    return done


async def deepread_one(
    item: dict, paged_text: str, pages_read: str, model_tier: str
) -> dict:
    """Deep-read one paper with fault isolation and 1 retry."""
    src = item["source"]
    pid = item["id"]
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
    role = f"DeepRead {src}:{pid} ({model_tier})"

    last_err: str | None = None
    for attempt in range(2):
        try:
            res = await agent(
                prompt,
                schema=DEEPREAD_SCHEMA,
                role=role if attempt == 0 else f"{role} retry",
                model=model_tier,
            )
            if not isinstance(res, dict):
                raise ValueError(f"Non-dict result: {type(res).__name__}")
            verdict = str(res.get("verdict") or "").strip()
            if verdict not in ("keep", "reject_at_fulltext"):
                raise ValueError(f"Invalid verdict: {verdict!r}")
            if verdict == "keep":
                has_signals = bool(res.get("signals"))
                has_entries = bool(res.get("entry_rules"))
                if not has_signals and not has_entries:
                    raise ValueError("verdict=keep returned empty signals and entry_rules")
            return {
                "ok": True,
                "source": src,
                "id": pid,
                "verdict": verdict,
                "pages_read": pages_read,
                "meta_info": meta_info,
                "data": res,
            }
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            if QUOTA_RE.search(last_err):
                rs, rraw = parse_reset_seconds(last_err)
                return {
                    "ok": False,
                    "quota": True,
                    "reset_seconds": rs,
                    "reset_raw": rraw,
                    "source": src,
                    "id": pid,
                    "error": last_err,
                }

    return {
        "ok": False,
        "source": src,
        "id": pid,
        "error": last_err or "unknown error",
    }


def extract_pdf_memory(pdf_path: str) -> str:
    p = subprocess.run(
        ["pdftotext", "-q", pdf_path, "-"],
        capture_output=True,
        timeout=120,
    )
    if p.returncode != 0:
        raise RuntimeError(f"pdftotext failed on {pdf_path}: {p.returncode}")
    return p.stdout.decode("utf-8", errors="replace")[:200_000]


async def run_calibrate() -> None:
    phase("Calibrate Phase 2 Deep-Read (flash_lite vs flash)")
    t0 = time.time()
    scr_meta = load_screening_meta()
    work_rows = list(csv.DictReader(open(WORKLIST, newline="", encoding="utf-8")))
    inv_rows = {
        (r["source"], r["id"]): r
        for r in csv.DictReader(open(INVENTORY, newline="", encoding="utf-8"))
    }

    samples: list[tuple[dict, str, str]] = []
    # 2 reference pilot papers (read from PDF into memory)
    for src, pid in [
        ("curated", "AlphaGen-2023-arXiv-2306.12964"),
        ("arxiv", "2412.16175"),
    ]:
        row = inv_rows[(src, pid)]
        raw = extract_pdf_memory(row["pdf_path"])
        pt, pr = prepare_paged_text(raw)
        item = dict(row)
        item["domain"] = scr_meta.get((src, pid), {}).get("domain", "other")
        samples.append((item, pt, pr))

    # 2 already-extracted work_todeepread papers: 1 curated high, 1 arxiv low
    picked_cur = False
    picked_low = False
    for r in work_rows:
        k = (r["source"], r["id"])
        fp = ft_path(r["source"], r["id"])
        if not os.path.exists(fp) or os.path.getsize(fp) == 0:
            continue
        sc = scr_meta.get(k, {})
        conf = sc.get("confidence", "")
        if not picked_cur and r["source"] == "curated" and conf == "high":
            pt, pr = load_paged_fulltext(fp)
            item = dict(r)
            item["domain"] = sc.get("domain", "other")
            samples.append((item, pt, pr))
            picked_cur = True
        elif not picked_low and r["source"] == "arxiv" and conf == "low":
            pt, pr = load_paged_fulltext(fp)
            item = dict(r)
            item["domain"] = sc.get("domain", "other")
            samples.append((item, pt, pr))
            picked_low = True
        if picked_cur and picked_low:
            break

    tasks = []
    for m in ("flash_lite", "flash"):
        os.makedirs(f"/tmp/deepread_cal_{m}", exist_ok=True)
        for item, pt, pr in samples:
            tasks.append((m, item, pt, pr))

    results = await parallel(
        tasks, lambda t: deepread_one(t[1], t[2], t[3], t[0])
    )

    for (m, item, _, pr), res in zip(tasks, results):
        src, pid = item["source"], item["id"]
        out_dir = f"/tmp/deepread_cal_{m}"
        if not res["ok"]:
            msg = f"CAL [{m}] {src}:{pid} FAILED: {res['error']}"
            log(msg)
            print(msg)
            continue
        data = res["data"]
        verdict = res["verdict"]
        if verdict == "keep":
            yml = render_yaml(res["meta_info"], data)
            out_fp = os.path.join(out_dir, f"{safe_id(pid)}.yaml")
            with open(out_fp, "w", encoding="utf-8") as f:
                f.write(yml)
            n_lines = len(yml.splitlines())
            sigs = data.get("signals") or []
            f0 = sigs[0].get("formula", "")[:90] if sigs else ""
            msg = (
                f"CAL [{m}] {src}:{pid} KEEP lines={n_lines} pages={pr} "
                f"sigs={len(sigs)} entry={len(data.get('entry_rules') or [])} "
                f"exit={len(data.get('exit_rules') or [])} "
                f"res={len(data.get('results_reported') or [])} "
                f"cav={len(data.get('caveats') or [])} | f0={f0!r}"
            )
        else:
            out_fp = os.path.join(out_dir, f"{safe_id(pid)}.reject.json")
            with open(out_fp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            msg = f"CAL [{m}] {src}:{pid} REJECT_AT_FULLTEXT reason={data.get('reject_reason', '')!r}"
        log(msg)
        print(msg)

    done_msg = f"Calibration finished in {time.time() - t0:.1f}s (4 papers x 2 models)"
    log(done_msg)
    print(done_msg)


async def run_deepread(
    model_tier: str,
    wave_size: int,
    max_papers: int | None,
    source_filter: str | None,
    only_extracted: bool,
) -> None:
    phase(f"Deep-Read ({model_tier})")
    t_start = time.time()
    os.makedirs(DEEP_DIR, exist_ok=True)
    os.makedirs(YAML_DIR, exist_ok=True)

    scr_meta = load_screening_meta()
    done_set = load_deep_done()
    work_rows = list(csv.DictReader(open(WORKLIST, newline="", encoding="utf-8")))

    conf_rank = {"high": 1, "medium": 2, "low": 3}
    pending: list[tuple[tuple[int, int, str, str], dict]] = []
    skipped_unextracted = 0

    for r in work_rows:
        src = r["source"]
        pid = r["id"]
        if (src, pid) in done_set:
            continue
        if source_filter and src != source_filter:
            continue
        fp = ft_path(src, pid)
        has_ft = os.path.exists(fp) and os.path.getsize(fp) > 0
        if only_extracted and not has_ft:
            skipped_unextracted += 1
            continue

        sc = scr_meta.get((src, pid), {})
        conf = str(sc.get("confidence") or "low").lower()
        tier = 0 if src == "curated" else conf_rank.get(conf, 3)
        yr_str = str(r.get("year") or "").strip()
        yr_int = int(yr_str) if yr_str.isdigit() else 0
        item = dict(r)
        item["domain"] = sc.get("domain", "other")
        item["confidence"] = conf
        pending.append(((tier, -yr_int, src, pid), item))

    pending.sort(key=lambda x: x[0])
    items = [x[1] for x in pending]
    if max_papers is not None:
        items = items[:max_papers]

    init_msg = (
        f"Deep-Read start: pending={len(items)}, already_done={len(done_set)}, "
        f"skipped_unextracted={skipped_unextracted}, model={model_tier}, "
        f"wave_size={wave_size}, source_filter={source_filter}"
    )
    log(init_msg)
    print(init_msg)
    if not items:
        return

    tot_done = 0
    tot_rej = 0
    tot_err = 0

    for w_idx in range(0, len(items), wave_size):
        wave = items[w_idx : w_idx + wave_size]
        wave_num = w_idx // wave_size + 1

        prepared: list[tuple[dict, str, str]] = []
        pre_errors: list[dict] = []
        for it in wave:
            fp = ft_path(it["source"], it["id"])
            try:
                pt, pr = load_paged_fulltext(fp)
                prepared.append((it, pt, pr))
            except Exception as exc:
                pre_errors.append(
                    {
                        "source": it["source"],
                        "id": it["id"],
                        "error": f"read_fulltext: {exc}",
                    }
                )

        outputs = (
            await parallel(
                prepared,
                lambda p: deepread_one(p[0], p[1], p[2], model_tier),
            )
            if prepared
            else []
        )

        w_done = 0
        w_rej = 0
        w_err = list(pre_errors)
        quota_hits = 0
        max_reset_s = 0
        reset_raw = ""
        ledger_lines: list[str] = []

        for out in outputs:
            src = out["source"]
            pid = out["id"]
            if not out["ok"]:
                if out.get("quota"):
                    quota_hits += 1
                    rs = int(out.get("reset_seconds") or 0)
                    if rs > max_reset_s:
                        max_reset_s = rs
                        reset_raw = str(out.get("reset_raw") or "")
                else:
                    w_err.append({"source": src, "id": pid, "error": out["error"]})
                continue

            verdict = out["verdict"]
            data = out["data"]
            if verdict == "keep":
                os.makedirs(os.path.join(YAML_DIR, src), exist_ok=True)
                yp = yaml_out_path(src, pid)
                tmp = yp + ".tmp"
                yml_txt = render_yaml(out["meta_info"], data)
                with open(tmp, "w", encoding="utf-8") as yf:
                    yf.write(yml_txt)
                os.replace(tmp, yp)
                ledger_lines.append(
                    json.dumps(
                        {
                            "id": pid,
                            "source": src,
                            "status": "done",
                            "yaml": yp,
                            "pages_read": out["pages_read"],
                        },
                        ensure_ascii=False,
                    )
                )
                w_done += 1
            else:
                ledger_lines.append(
                    json.dumps(
                        {
                            "id": pid,
                            "source": src,
                            "status": "reject_at_fulltext",
                            "verdict": "reject_at_fulltext",
                            "reason": str(data.get("reject_reason") or "").strip(),
                        },
                        ensure_ascii=False,
                    )
                )
                w_rej += 1

        if ledger_lines:
            with open(LEDGER, "a", encoding="utf-8") as lf:
                lf.write("\n".join(ledger_lines) + "\n")
                lf.flush()

        if w_err:
            with open(ERR_LEDGER, "a", encoding="utf-8") as ef:
                for e in w_err:
                    ef.write(json.dumps(e, ensure_ascii=False) + "\n")
                ef.flush()

        tot_done += w_done
        tot_rej += w_rej
        tot_err += len(w_err)
        processed = min(w_idx + len(wave), len(items))
        elapsed = time.time() - t_start
        msg = (
            f"Wave {wave_num}: {processed}/{len(items)} "
            f"(wave done={w_done}, rej_ft={w_rej}, err={len(w_err)}, quota={quota_hits}), "
            f"cum done={tot_done}, rej_ft={tot_rej}, err={tot_err}, elapsed={elapsed:.1f}s"
        )
        log(msg)
        print(msg)

        if quota_hits >= 1:
            qmsg = (
                f"QUOTA_EXHAUSTED: wave={wave_num} quota_hits={quota_hits} "
                f"cum_done={tot_done} cum_rej_ft={tot_rej} cum_err={tot_err} "
                f"reset_seconds={max_reset_s} reset_raw={reset_raw!r}"
            )
            log(qmsg)
            print(qmsg)
            break

    final_msg = (
        f"DEEP-READ SLICE DONE: done={tot_done}, reject_at_fulltext={tot_rej}, "
        f"errors={tot_err}, elapsed={time.time() - t_start:.1f}s"
    )
    log(final_msg)
    print(final_msg)


async def main() -> None:
    mode = str(args.get("mode", "deepread"))
    model_tier = str(args.get("model", "flash_lite"))
    wave_size = int(args.get("wave_size", 15))
    max_p_raw = args.get("max_papers", None)
    max_papers = int(max_p_raw) if max_p_raw is not None else None
    src_filter = args.get("source_filter", None)
    if src_filter is not None:
        src_filter = str(src_filter)
    only_extracted = bool(args.get("only_extracted", True))

    if mode == "calibrate":
        await run_calibrate()
    elif mode == "deepread":
        await run_deepread(model_tier, wave_size, max_papers, src_filter, only_extracted)
    else:
        raise ValueError(f"Unknown mode: {mode}")


await main()
