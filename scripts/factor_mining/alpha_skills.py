"""Train-only structured alpha-skill distiller (CoCo-Alpha / QuantaAlpha light, zero GPU).

Strictly reads ``llm_memory.jsonl`` (which contains ONLY ``train_screen``, ``train_ic``,
and ``train_t`` — ``val`` and ``holdout`` never enter!). Emits compact prompt skill hints:
  - Top consistent operator families by train pass rate
  - High-failure operators / patterns to avoid
  - Under-explored operator families for diversity
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from . import expr, llm_memory, store


def _extract_ops(expression: str) -> list[str]:
    try:
        _, meta = expr._parse(expression)
        ops = []
        for name in expr.OPERATORS:
            if f"{name}(" in expression:
                ops.append(name)
        return ops or list(meta.get("fields") or [])
    except expr.ExprError:
        return []


def distill_train_skills(root: Path | str, market: str, *, current_run_id: str = "", nights: int = 5) -> dict[str, Any]:
    """Distill structured train-only alpha-skills from recent LLM mining memory."""
    rows = store.read_jsonl(llm_memory._path(root, market))
    seen_op_total: Counter[str] = Counter()
    seen_op_pass: Counter[str] = Counter()
    run_ids: list[str] = []
    for row in rows:
        rid = str(row.get("run_id") or "")
        if rid == current_run_id:
            continue
        if rid not in run_ids:
            run_ids.append(rid)
    keep_runs = set(run_ids[-nights:]) if nights > 0 else set()

    total_items = 0
    pass_items = 0
    fail_reasons: Counter[str] = Counter()
    for row in rows:
        if str(row.get("run_id") or "") not in keep_runs:
            continue
        for item in row.get("items") or []:
            total_items += 1
            verdict = str(item.get("train_screen") or "")
            is_pass = verdict == "pass"
            if is_pass:
                pass_items += 1
            elif verdict:
                fail_reasons[verdict] += 1
            for op in set(_extract_ops(str(item.get("expr") or ""))):
                seen_op_total[op] += 1
                if is_pass:
                    seen_op_pass[op] += 1

    op_stats = []
    for op, tot in seen_op_total.items():
        if tot < 3:
            continue
        rate = seen_op_pass[op] / tot
        op_stats.append({"op": op, "total": tot, "pass": seen_op_pass[op], "pass_rate": round(rate, 4)})
    op_stats.sort(key=lambda x: (-x["pass_rate"], -x["total"]))

    under_explored = [op for op in sorted(expr.OPERATORS.keys()) if seen_op_total[op] < 3][:8]
    return {
        "market": market,
        "source": "train_only_llm_memory",
        "nights_used": len(keep_runs),
        "total_items": total_items,
        "pass_items": pass_items,
        "top_ops": op_stats[:6],
        "avoid_ops": [x for x in sorted(op_stats, key=lambda y: (y["pass_rate"], -y["total"])) if x["pass_rate"] == 0.0][:6],
        "fail_reasons": dict(fail_reasons.most_common(5)),
        "under_explored_ops": under_explored,
    }


def format_skill_prompt_block(skills: dict[str, Any]) -> str:
    """Format compact, train-only prompt guidance for the LLM miner."""
    if not skills or skills.get("total_items", 0) == 0:
        return ""
    lines = [f"[TRAIN-ONLY ALPHA SKILLS | {skills['nights_used']} nights, {skills['pass_items']}/{skills['total_items']} passed train screen]"]
    if skills.get("top_ops"):
        top = ", ".join(f"{x['op']}({x['pass']}/{x['total']})" for x in skills["top_ops"][:5])
        lines.append(f"- Higher train consistency: {top}")
    if skills.get("avoid_ops"):
        bad = ", ".join(f"{x['op']}(0/{x['total']})" for x in skills["avoid_ops"][:5])
        lines.append(f"- Zero train pass (avoid repeating blindly): {bad}")
    if skills.get("under_explored_ops"):
        lines.append(f"- Under-explored operators: {', '.join(skills['under_explored_ops'][:6])}")
    return "\n".join(lines)
