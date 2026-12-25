"""H1: QBX + Hard-to-Fool Absolute Gate Audit on Accepted Crypto/HK Factors.

Bound to:
  docs/research/2026-12-20-h1-hard-gate-audit-prereg.md
  PREREG_SHA256 = f909a9dc2abebddcb675bf7ac9c05291fdcbc57b049d632f6c552f740bd49207

Audits all `status == "accepted"` factors in crypto (12) and hk (3) against:
  G1: Unseen-symbol 50/50 split (deterministic alternating alphabetical groups A/B)
  G2: 2x transaction cost survival in NautilusTrader 1.222.0 (10bp fee + 6bp slip)
  G3: Per-half (val) & per-year (train+val) IC stability (>= 75% years positive)
  G4: Beats at least one zero-search simple pre-specified baseline (same horizon)

Holdout is 100% sealed (only `train` and `val` labels are constructed).
Zero edits to evaluate.py, run_nightly.sh, or live trading configs.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import time
from typing import Any

import numpy as np
import pandas as pd

from scripts.backtest import evolution_ledger, nt_engine
from scripts.factor_mining import config as fm_config, evaluate, expr, panel

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-20-h1-hard-gate-audit-prereg.md"
PREREG_SHA256 = "f909a9dc2abebddcb675bf7ac9c05291fdcbc57b049d632f6c552f740bd49207"
RESULTS_JSON = REPO / "docs/research/2026-12-20-h1-hard-gate-audit-results.json"
REPORT_MD = REPO / "docs/research/2026-12-20-h1-hard-gate-audit-report.md"
FM_ROOT = REPO / "data/factor_mining"
LEDGER = REPO / "data/evolution/ledger.jsonl"

SIMPLE_BASELINES: dict[str, list[dict[str, Any]]] = {
    "crypto": [
        {"id": "SIMPLE_VOL20", "expr": "Std($ret,20)", "direction": -1},
        {"id": "SIMPLE_REV20", "expr": "Mean($ret,20)", "direction": -1},
    ],
    "hk": [
        {"id": "SIMPLE_VOL20", "expr": "Std($ret,20)", "direction": -1},
        {"id": "SIMPLE_MOM20", "expr": "Mean($ret,20)", "direction": 1},
    ],
}


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"H1 prereg SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _make_nt_frames(panels_obj: panel.Panels, dates: pd.DatetimeIndex) -> dict[str, pd.DataFrame]:
    frames: dict[str, pd.DataFrame] = {}
    for sym in panels_obj.mask.columns:
        sub = pd.DataFrame(
            {k: panels_obj.fields[k][sym].reindex(dates) for k in ("open", "high", "low", "close", "volume")},
            index=dates,
        ).dropna()
        if len(sub) >= 10:
            sub.index = pd.DatetimeIndex(sub.index).tz_localize("UTC")
            frames[str(sym)] = sub.astype(float)
    return frames


def _build_ls_targets(score: pd.DataFrame, mask: pd.DataFrame, val_dates: pd.DatetimeIndex, h: int) -> pd.DataFrame:
    """Top/bottom 20% equal-weight L/S targets (1.0x gross) rebalanced every h bars."""
    rebal_dates = val_dates[::max(1, h)]
    rows: dict[pd.Timestamp, dict[str, float]] = {}
    for d in rebal_dates:
        if d not in score.index or d not in mask.index:
            continue
        m = mask.loc[d].astype(bool)
        s = score.loc[d].where(m).replace([np.inf, -np.inf], np.nan).dropna()
        n = len(s)
        q = max(1, int(n * 0.20))
        if n < 5:
            rows[pd.Timestamp(d, tz="UTC")] = {}
            continue
        ranked = s.sort_values(ascending=False)
        longs = list(ranked.index[:q])
        shorts = list(ranked.index[-q:])
        w: dict[str, float] = {}
        wl = 0.50 / float(len(longs))
        ws = -0.50 / float(len(shorts))
        for sym in longs:
            w[str(sym)] = wl
        for sym in shorts:
            w[str(sym)] = ws
        rows[pd.Timestamp(d, tz="UTC")] = w
    return pd.DataFrame.from_dict(rows, orient="index").reindex(columns=[str(c) for c in score.columns], fill_value=0.0).sort_index()


def _eval_one_factor(
    *,
    market: str,
    panels_obj: panel.Panels,
    nt_frames: dict[str, pd.DataFrame],
    group_a: list[str],
    group_b: list[str],
    splits_cache: dict[int, tuple[dict[str, Any], pd.DataFrame, pd.DataFrame]],
    factor_expr: str,
    direction: int,
    h: int,
    factor_id: str,
) -> dict[str, Any]:
    cfg = fm_config.MARKETS[market]
    splits, excess, _ = splits_cache[h]
    raw_score = expr.evaluate_expr(factor_expr, panels_obj.fields) * float(direction)
    raw_score = raw_score.replace([np.inf, -np.inf], np.nan)

    tr_mask = splits["train"]
    va_mask = splits["val"]
    val_dates = panels_obj.mask.index[va_mask]
    tv_mask = tr_mask | va_mask

    # Full IC on val (matching evaluate.py definition, strictly excluding holdout)
    min_names_full = max(4, int(cfg["min_names"]))
    min_names_half = max(3, int(cfg["min_names"] // 2))
    ic_val_full = evaluate.cs_rank_ic(raw_score.loc[va_mask], excess.loc[va_mask], panels_obj.mask.loc[va_mask], min_names_full)
    ic_tv_full = evaluate.cs_rank_ic(raw_score.loc[tv_mask], excess.loc[tv_mask], panels_obj.mask.loc[tv_mask], min_names_full)

    # G1: Unseen-symbol 50/50 alphabetical alternating split (zero label peeking)
    ic_a = evaluate.cs_rank_ic(
        raw_score.loc[va_mask, group_a], excess.loc[va_mask, group_a],
        panels_obj.mask.loc[va_mask, group_a], min_names_half,
    ).dropna()
    ic_b = evaluate.cs_rank_ic(
        raw_score.loc[va_mask, group_b], excess.loc[va_mask, group_b],
        panels_obj.mask.loc[va_mask, group_b], min_names_half,
    ).dropna()
    ic_a_m = float(ic_a.mean()) if len(ic_a) else 0.0
    ic_b_m = float(ic_b.mean()) if len(ic_b) else 0.0
    ic_ratio = (min(ic_a_m, ic_b_m) / max(ic_a_m, ic_b_m)) if max(ic_a_m, ic_b_m) > 1e-9 else 0.0
    g1_ok = (ic_a_m > 0.0) and (ic_b_m > 0.0) and (ic_ratio >= 0.25)

    # G2: NautilusTrader 1x vs 2x cost survival on val
    tgt = _build_ls_targets(raw_score, panels_obj.mask, val_dates, h)
    active = [c for c in tgt.columns if c in nt_frames and (tgt[c].abs() > 0).any()]
    sub_frames = {s: nt_frames[s] for s in active}
    ppy = 365 if market == "crypto" else 252
    nt_market = "crypto" if market == "crypto" else "equity"

    def _run_cost(comm: float, slip: float) -> dict[str, Any]:
        bt = nt_engine.run_portfolio(
            sub_frames, tgt[active], market=nt_market, bar_interval="1d",
            initial_capital=100_000.0, execution="next_open",
            commission=comm, slippage=slip, leverage=1.0,
            carry=None, risk_overlay=None, fractional=True, periods_per_year=ppy,
        )
        m = bt["metrics"]
        return {
            "total_return": round(float(m.get("total_return", 0.0)), 6),
            "sharpe": round(float(m.get("sharpe", 0.0)), 4),
            "max_drawdown": round(float(m.get("max_drawdown", 0.0)), 6),
        }

    c1 = _run_cost(0.0005, 0.0003)
    c2 = _run_cost(0.0010, 0.0006)
    g2_ok = (c2["total_return"] > 0.0) and (c2["sharpe"] > 0.0)

    # G3: Val halves & train+val calendar-year IC stability
    ic_v = ic_val_full.dropna()
    mid = len(ic_v) // 2
    vh1 = float(ic_v.iloc[:mid].mean()) if mid >= 5 else 0.0
    vh2 = float(ic_v.iloc[mid:].mean()) if (len(ic_v) - mid) >= 5 else 0.0
    by_year: dict[str, float] = {}
    tv_clean = ic_tv_full.dropna()
    for yr, grp in tv_clean.groupby(tv_clean.index.year):
        if len(grp) >= 30:
            by_year[str(yr)] = round(float(grp.mean()), 5)
    pos_yrs = sum(1 for v in by_year.values() if v > 0)
    tot_yrs = len(by_year)
    yr_frac = (pos_yrs / tot_yrs) if tot_yrs > 0 else 0.0
    g3_ok = (vh1 > 0.0) and (vh2 > 0.0) and (yr_frac >= 0.75)

    return {
        "id": factor_id,
        "market": market,
        "horizon": h,
        "direction": direction,
        "expr": factor_expr,
        "val_ic_full": round(float(ic_v.mean()), 5) if len(ic_v) else 0.0,
        "val_ic_group_a": round(ic_a_m, 5),
        "val_ic_group_b": round(ic_b_m, 5),
        "min_group_ic": round(min(ic_a_m, ic_b_m), 5),
        "group_ic_ratio": round(ic_ratio, 4),
        "val_ic_h1": round(vh1, 5),
        "val_ic_h2": round(vh2, 5),
        "yearly_ic": by_year,
        "pos_year_frac": round(yr_frac, 4),
        "nt_1x": c1,
        "nt_2x": c2,
        "gates": {
            "G1_unseen_symbol": g1_ok,
            "G2_cost_2x": g2_ok,
            "G3_period_stability": g3_ok,
        },
    }


def audit_market(market: str, root: Path) -> dict[str, Any]:
    zoo_path = root / market / "zoo.json"
    zoo = json.loads(zoo_path.read_text(encoding="utf-8"))
    accepted = [f for f in zoo.get("factors", []) if f.get("status") == "accepted"]
    if not accepted:
        return {"market": market, "accepted_count": 0, "factors": [], "baselines": []}

    panels_obj = panel.load_panels(market, root)
    syms = sorted(str(s) for s in panels_obj.mask.columns)
    group_a = syms[0::2]
    group_b = syms[1::2]
    horizons = sorted({int(f["horizon"]) for f in accepted})
    splits_cache: dict[int, tuple[dict[str, Any], pd.DataFrame, pd.DataFrame]] = {}
    all_val_dates: set[pd.Timestamp] = set()
    for h in horizons:
        sp = panel.make_splits(panels_obj.mask.index, h, panels_obj.windows)
        exc, raw = panel.forward_target(panels_obj, h)
        # Double-check holdout strictly masked
        assert exc.loc[sp["holdout"]].isna().all().all(), "holdout leak guard triggered"
        splits_cache[h] = (sp, exc, raw)
        all_val_dates.update(panels_obj.mask.index[sp["val"]])

    bt_dates = pd.DatetimeIndex(sorted(all_val_dates))
    # Include trailing +h bars strictly capped before holdout start for next_open closeout
    cal = panels_obj.mask.index
    first_hold = min(cal[sp["holdout"]][0] for sp, _, _ in splits_cache.values() if sp["holdout"].any())
    bt_dates = cal[(cal >= bt_dates[0]) & (cal < first_hold)]
    nt_frames = _make_nt_frames(panels_obj, bt_dates)

    print(f"[H1 {market}] Evaluating {len(SIMPLE_BASELINES[market]) * len(horizons)} simple baselines + {len(accepted)} accepted factors (holdout sealed < {first_hold.date()})...", flush=True)
    baselines_out: list[dict[str, Any]] = []
    base_by_h: dict[int, list[dict[str, Any]]] = {}
    for h in horizons:
        base_by_h[h] = []
        for b in SIMPLE_BASELINES[market]:
            res = _eval_one_factor(
                market=market, panels_obj=panels_obj, nt_frames=nt_frames,
                group_a=group_a, group_b=group_b, splits_cache=splits_cache,
                factor_expr=b["expr"], direction=int(b["direction"]), h=h, factor_id=f"{b['id']}_h{h}",
            )
            baselines_out.append(res)
            base_by_h[h].append(res)

    factors_out: list[dict[str, Any]] = []
    for f in accepted:
        h = int(f["horizon"])
        res = _eval_one_factor(
            market=market, panels_obj=panels_obj, nt_frames=nt_frames,
            group_a=group_a, group_b=group_b, splits_cache=splits_cache,
            factor_expr=str(f["expr"]), direction=int(f["direction"]), h=h, factor_id=str(f["id"]),
        )
        # G4: beats at least one simple baseline of same horizon on 2x Sharpe OR min_group_ic
        g4_ok = any(
            (res["nt_2x"]["sharpe"] > b["nt_2x"]["sharpe"]) or (res["min_group_ic"] > b["min_group_ic"])
            for b in base_by_h[h]
        )
        res["gates"]["G4_beats_simple"] = g4_ok
        g = res["gates"]
        if all(g.values()):
            res["verdict"] = "hard_pass"
        elif g["G1_unseen_symbol"] and g["G2_cost_2x"] and g["G3_period_stability"]:
            res["verdict"] = "fragile"
        elif res["nt_1x"]["total_return"] > 0 and not g["G2_cost_2x"] and g["G1_unseen_symbol"]:
            res["verdict"] = "fragile"
        else:
            res["verdict"] = "hard_fail"
        factors_out.append(res)

    counts = {v: sum(1 for r in factors_out if r["verdict"] == v) for v in ("hard_pass", "fragile", "hard_fail")}
    return {
        "market": market,
        "zoo_total": len(zoo.get("factors", [])),
        "accepted_count": len(accepted),
        "group_a_size": len(group_a),
        "group_b_size": len(group_b),
        "counts": counts,
        "baselines": baselines_out,
        "factors": factors_out,
    }


def write_report(payload: dict[str, Any], sha: str, path: Path) -> None:
    lines = [
        "# H1: QBX + Hard-to-Fool Absolute Gate Audit Report (`holdout` Sealed)",
        "",
        f"- **Generated**: {payload['generated_at']}",
        f"- **Preregistration**: `docs/research/2026-12-20-h1-hard-gate-audit-prereg.md` (`SHA-256: {sha}`)",
        f"- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader `1.222.0`, `next_open`, `1×` = 5bp/3bp, `2×` = 10bp/6bp)",
        f"- **Ledger Chain Verification**: `{payload['ledger_chain']}`",
        "",
    ]
    for mkey in ("crypto", "hk"):
        sec = payload["markets"][mkey]
        lines.extend([
            f"## {mkey.upper()} — `{sec['accepted_count']}` Accepted / `{sec['zoo_total']}` Total Zoo Factors",
            f"- Verdicts: `{sec['counts']}` (Groups A/B = `{sec['group_a_size']}/{sec['group_b_size']}`)",
            "",
            "| Factor | h | `IC_A` / `IC_B` | `vh1`/`vh2` | Yrs+ | NT `1×` Ret/SR | NT `2×` Ret/SR | Gates (G1/G2/G3/G4) | Verdict |",
            "|---|---:|---:|---:|---:|---:|---:|---|---|",
        ])
        for r in sec["baselines"] + sec["factors"]:
            g = r["gates"]
            gstr = "/".join("✓" if g.get(k) else "✗" for k in ("G1_unseen_symbol", "G2_cost_2x", "G3_period_stability", "G4_beats_simple"))
            vstr = r.get("verdict", "baseline")
            lines.append(
                f"| `{r['id']}` | {r['horizon']} | {r['val_ic_group_a']:+.4f} / {r['val_ic_group_b']:+.4f} | "
                f"{r['val_ic_h1']:+.3f}/{r['val_ic_h2']:+.3f} | {r['pos_year_frac']*100:.0f}% | "
                f"{r['nt_1x']['total_return']*100:+.1f}%/{r['nt_1x']['sharpe']:+.2f} | "
                f"{r['nt_2x']['total_return']*100:+.1f}%/{r['nt_2x']['sharpe']:+.2f} | {gstr} | **{vstr}** |"
            )
        lines.append("")
    lines.append("*Holdout remains strictly sealed (`holdout_spent.jsonl` untouched). Live configs untouched.*")
    path.write_text("\n".join(lines), encoding="utf-8")


def append_to_ledger(payload: dict[str, Any], sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    for mkey, track in (("crypto", "fq_crypto"), ("hk", "fq_hk")):
        sec = payload["markets"][mkey]
        c = sec["counts"]
        n_acc = sec["accepted_count"]
        pass_rate = (c["hard_pass"] / n_acc) if n_acc > 0 else 0.0
        dk = f"{track}:h1-hard-gate-audit:{sha[:12]}"
        verdict = "screen_pass" if c["hard_fail"] + c["fragile"] > 0 else "inconclusive"
        metrics = {
            "accepted_count": n_acc,
            "hard_pass": c["hard_pass"],
            "fragile": c["fragile"],
            "hard_fail": c["hard_fail"],
            "hard_pass_rate": round(pass_rate, 4),
            "zoo_total": sec["zoo_total"],
        }

        def _build(_k: int, previous: list[dict[str, Any]], _t=track, _dk=dk, _v=verdict, _m=metrics) -> dict[str, Any]:
            if any(r.get("dedupe_key") == _dk for r in previous):
                raise RuntimeError(f"duplicate:{_dk}")
            return {
                "stage": "S1",
                "change_type": "B",
                "idea_id": f"h1-hard-gate-audit-{_t}",
                "baseline_version": "evaluate_py_frozen_zoo_accepted",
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
    ap.add_argument("--out-json", type=Path, default=RESULTS_JSON)
    ap.add_argument("--out-md", type=Path, default=REPORT_MD)
    ap.add_argument("--append-ledger", action="store_true")
    args = ap.parse_args()
    t0 = time.monotonic()
    sha = guard_prereg()
    markets = {m: audit_market(m, args.root) for m in ("crypto", "hk")}
    payload = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "prereg_sha256": sha,
        "elapsed_sec": round(time.monotonic() - t0, 2),
        "ledger_chain": evolution_ledger.verify_chain(LEDGER),
        "markets": markets,
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_md.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    write_report(payload, sha, args.out_md)
    if args.append_ledger:
        written = append_to_ledger(payload, sha)
        print("Appended ledger:", [(r["track"], r["K"], r["verdict"], "hash=", r["record_hash"][:10]) for r in written])
    for m in ("crypto", "hk"):
        print(f"H1 {m}: {markets[m]['counts']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
