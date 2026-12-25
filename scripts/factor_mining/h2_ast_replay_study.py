"""H2: AlphaAgent AST Structural Novelty Pre-Filter Offline Replay on Real Zoo History.

Bound to:
  docs/research/2026-12-20-h2-ast-novelty-skills-prereg.md
  PREREG_SHA256 = fcc995d77c4eb0d75777cdb1fe4723db2d7b9804ce378477e1a2f66dfc3ab21c

Zero LLM API cost, zero holdout access: replays the AST canonicalization & Jaccard
similarity filter over real `data/factor_mining/{crypto,hk}/zoo.json` records.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import time
from typing import Any

import numpy as np
from scipy.stats import spearmanr

from scripts.backtest import evolution_ledger
from scripts.factor_mining import ast_novelty, expr

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-20-h2-ast-novelty-skills-prereg.md"
PREREG_SHA256 = "fcc995d77c4eb0d75777cdb1fe4723db2d7b9804ce378477e1a2f66dfc3ab21c"
RESULTS_JSON = REPO / "docs/research/2026-12-20-h2-ast-novelty-skills-results.json"
REPORT_MD = REPO / "docs/research/2026-12-20-h2-ast-novelty-skills-report.md"
FM_ROOT = REPO / "data/factor_mining"
LEDGER = REPO / "data/evolution/ledger.jsonl"

NOVELTY_MAX_SIM = 0.75
DIAG_THRESHOLDS = (0.60, 0.70, 0.75, 0.80, 0.85, 0.90)


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"H2 prereg SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _replay_market(market: str, root: Path, *, max_candidates: int = 2000) -> dict[str, Any]:
    zoo = json.loads((root / market / "zoo.json").read_text(encoding="utf-8"))
    all_factors = zoo.get("factors", [])
    # Deterministic slice: all accepted + all redundant + all rejected + first max_candidates candidates
    accepted = [f for f in all_factors if f.get("status") == "accepted"]
    redundant = [f for f in all_factors if f.get("status") == "redundant"]
    rejected = [f for f in all_factors if f.get("status") == "rejected"]
    candidates = [f for f in all_factors if f.get("status") == "candidate"][:max_candidates]

    stream = accepted + redundant + rejected + candidates
    sigs: list[tuple[dict[str, Any], frozenset[str]]] = []
    parse_errs = 0
    for f in stream:
        try:
            sigs.append((f, ast_novelty.canonical_signature_set(str(f.get("expr") or ""))))
        except expr.ExprError:
            parse_errs += 1

    # Compute sequential max similarity against earlier kept factors of same horizon
    # Also compute max similarity of redundant factors specifically vs accepted factors
    kept_by_h: dict[int, list[frozenset[str]]] = {}
    records: list[dict[str, Any]] = []
    for f, sig in sigs:
        h = int(f.get("horizon") or 0)
        pool = kept_by_h.setdefault(h, [])
        msim = ast_novelty.max_similarity(sig, pool) if pool else 0.0
        blocked = msim >= NOVELTY_MAX_SIM
        if not blocked:
            pool.append(sig)
        records.append({
            "id": str(f.get("id")),
            "status": str(f.get("status")),
            "horizon": h,
            "max_sim": msim,
            "blocked": blocked,
            "corr_max": f.get("corr_max"),
        })

    total = len(records)
    blocked_total = sum(1 for r in records if r["blocked"])
    skip_rate = blocked_total / total if total else 0.0

    # Specifically measure redundant recall against accepted+earlier pool
    red_recs = [r for r in records if r["status"] == "redundant"]
    red_recall = (sum(1 for r in red_recs if r["blocked"]) / len(red_recs)) if red_recs else 0.0

    # False rejection among accepted factors
    acc_recs = [r for r in records if r["status"] == "accepted"]
    acc_blocked = sum(1 for r in acc_recs if r["blocked"])
    acc_blocked_frac = (acc_blocked / len(acc_recs)) if acc_recs else 0.0
    # Distinct truly uncorrelated accepted check (using stored zoo corr_max < 0.50 if available)
    acc_distinct = [r for r in acc_recs if r["corr_max"] is None or float(r["corr_max"]) < 0.50]
    acc_distinct_blocked = sum(1 for r in acc_distinct if r["blocked"])
    distinct_loss = (acc_distinct_blocked / len(acc_distinct)) if acc_distinct else 0.0

    # Spearman correlation between AST max_sim and stored runtime corr_max
    pair_sim = [r["max_sim"] for r in records if isinstance(r["corr_max"], (int, float)) and np.isfinite(float(r["corr_max"]))]
    pair_corr = [float(r["corr_max"]) for r in records if isinstance(r["corr_max"], (int, float)) and np.isfinite(float(r["corr_max"]))]
    if len(pair_sim) >= 10 and np.std(pair_sim) > 1e-12 and np.std(pair_corr) > 1e-12:
        sp = spearmanr(pair_sim, pair_corr)
        sp_rho = float(sp.statistic)
        sp_p = float(sp.pvalue)
    else:
        sp_rho, sp_p = 0.0, 1.0

    # Non-K diagnostic threshold sweep
    diag_sweep: dict[str, Any] = {}
    for th in DIAG_THRESHOLDS:
        kb: dict[int, list[frozenset[str]]] = {}
        b_tot = b_red = b_acc = 0
        for f, sig in sigs:
            h = int(f.get("horizon") or 0)
            pool = kb.setdefault(h, [])
            ms = ast_novelty.max_similarity(sig, pool) if pool else 0.0
            blk = ms >= th
            if not blk:
                pool.append(sig)
            else:
                b_tot += 1
                if f.get("status") == "redundant":
                    b_red += 1
                elif f.get("status") == "accepted":
                    b_acc += 1
        diag_sweep[str(th)] = {
            "skip_rate": round(b_tot / max(total, 1), 4),
            "redundant_recall": round(b_red / max(len(red_recs), 1), 4),
            "accepted_blocked": b_acc,
            "accepted_total": len(acc_recs),
        }

    # Frozen verdict
    g_skip = skip_rate >= 0.20
    g_red = red_recall >= 0.25
    g_distinct = distinct_loss <= 0.33
    g_rho = sp_rho > 0.20
    if g_skip and g_red and g_distinct and g_rho:
        verdict = "screen_pass"
    elif (g_skip and g_rho) or g_red:
        verdict = "partial"
    else:
        verdict = "fail"

    return {
        "market": market,
        "zoo_total": len(all_factors),
        "evaluated": total,
        "parse_errors": parse_errs,
        "skip_rate": round(skip_rate, 4),
        "blocked_total": blocked_total,
        "redundant_total": len(red_recs),
        "redundant_recall": round(red_recall, 4),
        "accepted_total": len(acc_recs),
        "accepted_blocked": acc_blocked,
        "accepted_blocked_frac": round(acc_blocked_frac, 4),
        "distinct_accepted_total": len(acc_distinct),
        "distinct_accepted_blocked": acc_distinct_blocked,
        "distinct_loss_frac": round(distinct_loss, 4),
        "spearman_n": len(pair_sim),
        "spearman_rho": round(sp_rho, 4),
        "spearman_p": round(sp_p, 6),
        "gates": {
            "skip_rate_ge_20pct": g_skip,
            "redundant_recall_ge_25pct": g_red,
            "distinct_loss_le_33pct": g_distinct,
            "spearman_gt_020": g_rho,
        },
        "verdict": verdict,
        "accepted_details": acc_recs,
        "diag_threshold_sweep": diag_sweep,
    }


def write_report(payload: dict[str, Any], sha: str, path: Path) -> None:
    lines = [
        "# H2: AlphaAgent AST Structural Novelty Pre-Filter Replay Report",
        "",
        f"- **Generated**: {payload['generated_at']}",
        f"- **Preregistration**: `docs/research/2026-12-20-h2-ast-novelty-skills-prereg.md` (`SHA-256: {sha}`)",
        f"- **Frozen Threshold**: `NOVELTY_MAX_SIM = {NOVELTY_MAX_SIM}` (Jaccard over canonical AST subtrees, zero LLM cost, `holdout` sealed)",
        "",
        "## Summary",
        "",
        "| Market | Evaluated | Pre-Filter Skip Rate | Redundant Recall | Accepted Blocked | Distinct Accepted Loss | Spearman ρ (`AST` vs `corr_max`) | Verdict |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for m in ("crypto", "hk"):
        s = payload["markets"][m]
        lines.append(
            f"| `{m}` | {s['evaluated']} | {s['skip_rate']*100:.1f}% | {s['redundant_recall']*100:.1f}% | "
            f"{s['accepted_blocked']}/{s['accepted_total']} | {s['distinct_loss_frac']*100:.1f}% | "
            f"{s['spearman_rho']:+.3f} (p={s['spearman_p']:.2e}, n={s['spearman_n']}) | **{s['verdict']}** |"
        )
    for m in ("crypto", "hk"):
        s = payload["markets"][m]
        lines.extend(["", f"### {m.upper()} Diagnostic Threshold Sweep (non-K)", "", "| Threshold | Skip Rate | Redundant Recall | Accepted Blocked |", "|---:|---:|---:|---:|"])
        for th, d in s["diag_threshold_sweep"].items():
            lines.append(f"| `{th}` | {d['skip_rate']*100:.1f}% | {d['redundant_recall']*100:.1f}% | {d['accepted_blocked']}/{d['accepted_total']} |")
        lines.extend(["", f"### {m.upper()} Accepted Factors AST Check", "", "| ID | h | Max Sim | Blocked@0.75 | Runtime `corr_max` |", "|---|---:|---:|---|---:|"])
        for r in s["accepted_details"]:
            cm = f"{r['corr_max']:.3f}" if isinstance(r["corr_max"], (int, float)) else "—"
            lines.append(f"| `{r['id']}` | {r['horizon']} | {r['max_sim']:.3f} | {'YES' if r['blocked'] else 'no'} | {cm} |")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def append_to_ledger(payload: dict[str, Any], sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    for mkey, track in (("crypto", "fq_crypto"), ("hk", "fq_hk")):
        sec = payload["markets"][mkey]
        dk = f"{track}:h2-ast-novelty-replay:{sha[:12]}"
        metrics = {
            "evaluated": sec["evaluated"],
            "skip_rate": sec["skip_rate"],
            "redundant_recall": sec["redundant_recall"],
            "accepted_blocked": sec["accepted_blocked"],
            "accepted_total": sec["accepted_total"],
            "distinct_loss_frac": sec["distinct_loss_frac"],
            "spearman_rho": sec["spearman_rho"],
        }

        def _build(_k: int, previous: list[dict[str, Any]], _t=track, _dk=dk, _v=sec["verdict"], _m=metrics) -> dict[str, Any]:
            if any(r.get("dedupe_key") == _dk for r in previous):
                raise RuntimeError(f"duplicate:{_dk}")
            return {
                "stage": "S1",
                "change_type": "B",
                "idea_id": f"h2-ast-novelty-prefilter-{_t}",
                "baseline_version": "diversity_py_runtime_corr_only",
                "verdict": _v,
                "dedupe_key": _dk,
                "prereg": str(PREREG.relative_to(REPO)),
                "prereg_sha256": sha,
                "report": str(REPORT_MD.relative_to(REPO)),
                "metrics": _m,
            }

        try:
            written.append(evolution_ledger.append_event(ledger_path, track, _build))
        except RuntimeError as exc:
            if not str(exc).startswith("duplicate:"):
                raise
    return written


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=FM_ROOT)
    ap.add_argument("--append-ledger", action="store_true")
    args = ap.parse_args()
    t0 = time.monotonic()
    sha = guard_prereg()
    markets = {m: _replay_market(m, args.root) for m in ("crypto", "hk")}
    payload = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "prereg_sha256": sha,
        "elapsed_sec": round(time.monotonic() - t0, 2),
        "markets": markets,
    }
    RESULTS_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    write_report(payload, sha, REPORT_MD)
    if args.append_ledger:
        written = append_to_ledger(payload, sha)
        print("Appended ledger:", [(r["track"], r["K"], r["verdict"], "hash=", r["record_hash"][:10]) for r in written])
    for m in ("crypto", "hk"):
        s = markets[m]
        print(f"H2 {m}: skip={s['skip_rate']*100:.1f}% red_recall={s['redundant_recall']*100:.1f}% acc_blk={s['accepted_blocked']}/{s['accepted_total']} rho={s['spearman_rho']:+.3f} verdict={s['verdict']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
