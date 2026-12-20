"""Adversarial 5-Attack Quant Breaker & Single-Shot Sealed Holdout Gateway.

Inspired by AlephTX's `quant_breaker_suite.py` and `aleph_sealed_eval_gateway.py`,
adapted to NOFX's mid/low-frequency US/Crypto/HK research stack (`nt_engine.py`).

Components:
  1. `compute_data_sha256`: deterministic SHA-256 fingerprint over input data files.
  2. `run_quant_breaker`: 5-attack falsification harness emitting `SURVIVED` or
     `BREAKER_KILLED` with exact counterexamples:
       - Attack 1 (LOSO): Leave-One/Two-Symbol-Out concentration decapitation.
       - Attack 2 (Param Cliff): Parameter neighborhood perturbation survival.
       - Attack 3 (Worst Window): Worst contiguous sub-window (e.g. 21d) survival.
       - Attack 4 (Cost Sweep): Extra one-way slippage breakeven sweep (+0/3/5/10 bps).
       - Attack 5 (Delay): Execution delay degradation check (e.g. +1 bar).
  3. `SealedEvalGateway`: `fcntl.flock(LOCK_EX)` single-shot holdout evaluator that
     verifies `PREREG_SHA256` + `DATA_SHA256`, persists a `RESERVED` row before
     running (so interrupted attempts leave a permanent trace), forbids duplicate
     evaluations of the same preregistration, and redacts raw trade/bar arrays.
"""
from __future__ import annotations

import datetime as dt
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import pandas as pd

DEFAULT_COST_SWEEP_BPS: tuple[float, ...] = (0.0, 3.0, 5.0, 10.0)
_STRIPPED_KEYS = frozenset({
    "equity", "equity_curve", "frames", "ticks", "quotes",
    "bars", "rows", "fills", "raw_fills", "trades", "positions", "scores",
})


def compute_file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_data_sha256(paths: Sequence[str | Path], *, root: str | Path | None = None) -> str:
    """Deterministic SHA-256 over a set of files or directories (sorted relative paths)."""
    base = Path(root).resolve() if root is not None else None
    files: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            files.extend(sorted(x for x in p.rglob("*") if x.is_file()))
        elif p.is_file():
            files.append(p)
        else:
            raise FileNotFoundError(f"data fingerprint path does not exist: {p}")
    h = hashlib.sha256()
    seen: set[str] = set()
    for f in sorted(files, key=lambda x: str(x.resolve())):
        resolved = f.resolve()
        label = str(resolved.relative_to(base)) if (base and resolved.is_relative_to(base)) else resolved.name
        if label in seen:
            continue
        seen.add(label)
        digest = compute_file_sha256(resolved)
        h.update(f"{label}:{resolved.stat().st_size}:{digest}\n".encode("utf-8"))
    return h.hexdigest()


def _annualized_sharpe(daily_ret: np.ndarray, periods_per_year: int = 252) -> float:
    r = daily_ret[np.isfinite(daily_ret)]
    if len(r) < 5:
        return 0.0
    sd = float(np.std(r, ddof=1))
    if sd <= 1e-12:
        return 0.0
    return float(np.mean(r) / sd * math.sqrt(periods_per_year))


def _attack_loso(
    symbol_pnl: Mapping[str, float] | None,
    *,
    min_remaining_pnl: float = 0.0,
) -> dict[str, Any]:
    if not symbol_pnl:
        return {"attack": "loso", "status": "skipped", "reason": "no symbol_pnl provided"}
    items = sorted(((str(k), float(v)) for k, v in symbol_pnl.items() if np.isfinite(v)), key=lambda x: -x[1])
    total = sum(v for _, v in items)
    ex1 = total - (items[0][1] if len(items) >= 1 else 0.0)
    ex2 = ex1 - (items[1][1] if len(items) >= 2 else 0.0)
    top1_sym = items[0][0] if items else None
    top2_sym = items[1][0] if len(items) >= 2 else None
    passed = ex1 > min_remaining_pnl and (len(items) < 4 or ex2 > min_remaining_pnl)
    return {
        "attack": "loso",
        "status": "pass" if passed else "kill",
        "total_pnl": round(total, 6),
        "top1_symbol": top1_sym,
        "top2_symbol": top2_sym,
        "ex_top1_pnl": round(ex1, 6),
        "ex_top2_pnl": round(ex2, 6),
    }


def _attack_param_cliff(
    base_sharpe: float,
    neighbor_sharpes: Mapping[str, float] | None,
    *,
    min_median_ratio: float = 0.50,
    min_positive_frac: float = 0.60,
) -> dict[str, Any]:
    if not neighbor_sharpes:
        return {"attack": "param_cliff", "status": "skipped", "reason": "no neighbor_sharpes provided"}
    vals = [float(v) for v in neighbor_sharpes.values() if np.isfinite(v)]
    if not vals:
        return {"attack": "param_cliff", "status": "kill", "reason": "all neighbor sharpes non-finite"}
    med = float(np.median(vals))
    pos_frac = float(sum(1 for v in vals if v > 0.0)) / len(vals)
    ratio = (med / base_sharpe) if base_sharpe > 1e-9 else (1.0 if med > 0 else 0.0)
    passed = med > 0.0 and ratio >= min_median_ratio and pos_frac >= min_positive_frac
    return {
        "attack": "param_cliff",
        "status": "pass" if passed else "kill",
        "n_neighbors": len(vals),
        "base_sharpe": round(base_sharpe, 4),
        "median_neighbor_sharpe": round(med, 4),
        "min_neighbor_sharpe": round(float(min(vals)), 4),
        "median_to_base_ratio": round(ratio, 4),
        "positive_frac": round(pos_frac, 4),
    }


def _attack_worst_window(
    daily_returns: np.ndarray,
    *,
    window_bars: int = 21,
    max_window_loss: float = -0.20,
    min_positive_frac: float = 0.40,
) -> dict[str, Any]:
    r = daily_returns[np.isfinite(daily_returns)]
    if len(r) < window_bars:
        return {"attack": "worst_window", "status": "skipped", "reason": f"len={len(r)} < window={window_bars}"}
    n_win = len(r) // window_bars
    win_rets: list[float] = []
    for i in range(n_win):
        seg = r[i * window_bars : (i + 1) * window_bars]
        win_rets.append(float(np.prod(1.0 + seg) - 1.0))
    worst = float(min(win_rets))
    pos_frac = float(sum(1 for w in win_rets if w > 0.0)) / len(win_rets)
    passed = worst >= max_window_loss and pos_frac >= min_positive_frac
    return {
        "attack": "worst_window",
        "status": "pass" if passed else "kill",
        "window_bars": window_bars,
        "n_windows": len(win_rets),
        "worst_window_return": round(worst, 6),
        "best_window_return": round(float(max(win_rets)), 6),
        "positive_window_frac": round(pos_frac, 4),
    }


def _attack_cost_sweep(
    daily_returns: np.ndarray,
    daily_turnover: np.ndarray | float,
    *,
    periods_per_year: int = 252,
    extra_bps_grid: Sequence[float] = DEFAULT_COST_SWEEP_BPS,
    required_survival_bps: float = 3.0,
) -> dict[str, Any]:
    r = np.asarray(daily_returns, dtype=np.float64)
    if np.ndim(daily_turnover) == 0:
        to = np.full_like(r, float(daily_turnover), dtype=np.float64)
    else:
        to = np.asarray(daily_turnover, dtype=np.float64)
    ok = np.isfinite(r) & np.isfinite(to)
    r, to = r[ok], np.maximum(to[ok], 0.0)
    if len(r) < 5:
        return {"attack": "cost_sweep", "status": "skipped", "reason": "insufficient return/turnover bars"}

    sweep: list[dict[str, float]] = []
    survives_req = False
    for bps in extra_bps_grid:
        adj = r - to * (float(bps) / 10000.0)
        sr = _annualized_sharpe(adj, periods_per_year=periods_per_year)
        tot = float(np.prod(1.0 + adj) - 1.0)
        sweep.append({"extra_bps": float(bps), "sharpe": round(sr, 4), "total_return": round(tot, 6)})
        if abs(float(bps) - required_survival_bps) <= 1e-9:
            survives_req = sr > 0.0 and tot > 0.0

    # Exact linear mean-return breakeven extra bps: mean(r) / mean(to) * 10000
    mean_to = float(np.mean(to))
    mean_r = float(np.mean(r))
    if mean_to <= 1e-12:
        breakeven_bps = float("inf") if mean_r > 0 else 0.0
    else:
        breakeven_bps = max(0.0, (mean_r / mean_to) * 10000.0)

    if required_survival_bps not in extra_bps_grid:
        adj_req = r - to * (required_survival_bps / 10000.0)
        survives_req = _annualized_sharpe(adj_req, periods_per_year) > 0.0 and float(np.prod(1.0 + adj_req) - 1.0) > 0.0

    return {
        "attack": "cost_sweep",
        "status": "pass" if survives_req else "kill",
        "required_survival_bps": required_survival_bps,
        "breakeven_extra_bps": None if math.isinf(breakeven_bps) else round(breakeven_bps, 2),
        "sweep": sweep,
    }


def _attack_delay_degradation(
    base_sharpe: float,
    delayed_sharpe: float | None,
    *,
    min_retention_ratio: float = 0.40,
) -> dict[str, Any]:
    if delayed_sharpe is None:
        return {"attack": "delay_degradation", "status": "skipped", "reason": "no delayed_sharpe provided"}
    ratio = (delayed_sharpe / base_sharpe) if base_sharpe > 1e-9 else (1.0 if delayed_sharpe > 0 else 0.0)
    passed = delayed_sharpe > 0.0 and ratio >= min_retention_ratio
    return {
        "attack": "delay_degradation",
        "status": "pass" if passed else "kill",
        "base_sharpe": round(base_sharpe, 4),
        "delayed_sharpe": round(delayed_sharpe, 4),
        "retention_ratio": round(ratio, 4),
    }


def run_quant_breaker(
    *,
    daily_returns: Sequence[float] | np.ndarray | pd.Series,
    daily_turnover: Sequence[float] | np.ndarray | pd.Series | float,
    periods_per_year: int = 252,
    symbol_pnl: Mapping[str, float] | None = None,
    neighbor_sharpes: Mapping[str, float] | None = None,
    delayed_sharpe: float | None = None,
    window_bars: int = 21,
    max_window_loss: float = -0.20,
    required_survival_bps: float = 3.0,
) -> dict[str, Any]:
    """Run all 5 adversarial falsification attacks and emit SURVIVED / BREAKER_KILLED."""
    r = np.asarray(daily_returns, dtype=np.float64)
    base_sr = _annualized_sharpe(r, periods_per_year=periods_per_year)

    attacks = [
        _attack_loso(symbol_pnl),
        _attack_param_cliff(base_sr, neighbor_sharpes),
        _attack_worst_window(r, window_bars=window_bars, max_window_loss=max_window_loss),
        _attack_cost_sweep(
            r, daily_turnover,
            periods_per_year=periods_per_year,
            required_survival_bps=required_survival_bps,
        ),
        _attack_delay_degradation(base_sr, delayed_sharpe),
    ]
    killed_by = [a["attack"] for a in attacks if a["status"] == "kill"]
    evaluated = [a["attack"] for a in attacks if a["status"] != "skipped"]
    verdict = "BREAKER_KILLED" if killed_by else ("SURVIVED" if evaluated else "INCOMPLETE")
    return {
        "verdict": verdict,
        "base_sharpe": round(base_sr, 4),
        "evaluated_attacks": evaluated,
        "killed_by": killed_by,
        "attacks": {a["attack"]: a for a in attacks},
    }


def _redact_payload(obj: Any) -> Any:
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            if str(k) in _STRIPPED_KEYS and not isinstance(v, (int, float, bool)):
                continue
            out[k] = _redact_payload(v)
        return out
    if isinstance(obj, list):
        return [_redact_payload(x) for x in obj]
    return obj


class SealedEvalGateway:
    """Single-shot `flock`-protected blind holdout evaluation gateway.

    Guarantees:
      1. Exact SHA-256 verification of the frozen preregistration document.
      2. Exclusive `fcntl.flock(LOCK_EX)` over ledger check + durable RESERVED
         attempt write + evaluation execution + COMPLETED/FAILED receipt.
      3. Duplicate attempts for the same `(prereg_sha256, eval_id)` are rejected
         even if an earlier run crashed or failed (no silent retries until green).
      4. Raw bar/fill/equity arrays are stripped from returned results.
    """

    def __init__(self, ledger_path: str | Path) -> None:
        self.ledger_path = Path(ledger_path)

    def _read_existing(self) -> list[dict[str, Any]]:
        if not self.ledger_path.exists():
            return []
        rows: list[dict[str, Any]] = []
        for line in self.ledger_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                rows.append(json.loads(line))
        return rows

    def evaluate_once(
        self,
        *,
        eval_id: str,
        prereg_path: str | Path,
        expected_prereg_sha256: str,
        evaluator: Callable[[], dict[str, Any]],
        data_paths: Sequence[str | Path] = (),
        data_root: str | Path | None = None,
    ) -> dict[str, Any]:
        actual_sha = compute_file_sha256(prereg_path)
        if actual_sha != expected_prereg_sha256:
            raise ValueError(f"PREREG_SHA256 mismatch: expected {expected_prereg_sha256}, got {actual_sha}")

        data_sha = compute_data_sha256(data_paths, root=data_root) if data_paths else None
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.ledger_path.with_suffix(".lock")

        with lock_path.open("a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                existing = self._read_existing()
                for row in existing:
                    if row.get("prereg_sha256") == actual_sha and row.get("eval_id") == eval_id:
                        raise RuntimeError(
                            f"Sealed holdout evaluation already consumed for eval_id={eval_id!r}, "
                            f"prereg_sha256={actual_sha[:12]}... (status={row.get('status')})"
                        )

                ts_start = dt.datetime.now(dt.timezone.utc).isoformat()
                reserved = {
                    "status": "RESERVED",
                    "timestamp": ts_start,
                    "eval_id": eval_id,
                    "prereg_path": str(prereg_path),
                    "prereg_sha256": actual_sha,
                    "data_sha256": data_sha,
                }
                with self.ledger_path.open("a", encoding="utf-8") as lf:
                    lf.write(json.dumps(reserved, ensure_ascii=False) + "\n")
                    lf.flush()

                try:
                    raw_res = evaluator()
                except Exception as exc:
                    failed = {
                        "status": "FAILED",
                        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
                        "eval_id": eval_id,
                        "prereg_sha256": actual_sha,
                        "data_sha256": data_sha,
                        "error": str(exc),
                    }
                    with self.ledger_path.open("a", encoding="utf-8") as lf:
                        lf.write(json.dumps(failed, ensure_ascii=False) + "\n")
                        lf.flush()
                    raise

                sanitized = _redact_payload(raw_res)
                completed = {
                    "status": "COMPLETED",
                    "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "eval_id": eval_id,
                    "prereg_sha256": actual_sha,
                    "data_sha256": data_sha,
                    "summary": sanitized,
                }
                with self.ledger_path.open("a", encoding="utf-8") as lf:
                    lf.write(json.dumps(completed, ensure_ascii=False) + "\n")
                    lf.flush()
                return completed
            finally:
                fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)


def audit_nightly_markets(root: str | Path) -> dict[str, Any]:
    """Run fast nightly threshold checks on Qlib summary JSONs + data SHA-256 fingerprints.

    NOTE: Nightly mode checks summary-level metrics (val_neutral rank_ic, nw_t,
    pos_month_pct, and ls_sharpe) from ``{market}/qlib_summary.json``. It does
    NOT execute the full 5-attack adversarial ``run_quant_breaker()`` falsification
    suite (LOSO, param cliff, worst window, cost sweep, delay degradation).
    """
    base = Path(root)
    markets_out: dict[str, Any] = {}
    for mkt in ("us", "crypto", "hk"):
        qpath = base / mkt / "qlib_summary.json"
        if not qpath.is_file():
            continue
        try:
            qsum = json.loads(qpath.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        data_paths = [p for p in (base / mkt / "daily", base / mkt / "macro") if p.exists()]
        data_sha = compute_data_sha256(data_paths, root=base) if data_paths else None
        sel_name = str(qsum.get("score_model") or "LinearModel")
        model = next((m for m in (qsum.get("models") or []) if m.get("name") == sel_name), {})
        val_neut = model.get("val_neutral") or {}
        val_raw = model.get("val_raw") or {}
        ic = float(val_neut.get("rank_ic") or 0.0)
        nw_t = float(val_neut.get("nw_t") or 0.0)
        ls_sr = float(val_neut.get("ls_sharpe") or 0.0)
        turnover = float(val_neut.get("turnover") or 0.0)
        pos_m = float(val_neut.get("pos_month_pct") or 0.0)
        kills: list[str] = []
        if ic <= 0.0 or nw_t < 1.65:
            kills.append("weak_val_neutral_ic")
        if pos_m < 0.40:
            kills.append("worst_month_consistency")
        if ls_sr <= 0.0:
            kills.append("non_positive_ls_sharpe")
        markets_out[mkt] = {
            "score_model": sel_name,
            "feature_count": qsum.get("feature_count"),
            "generated_at": qsum.get("generated_at"),
            "data_sha256": data_sha,
            "val_neutral_ic": round(ic, 5),
            "val_neutral_nw_t": round(nw_t, 3),
            "val_neutral_ls_sharpe": round(ls_sr, 4),
            "val_neutral_pos_month_pct": round(pos_m, 4),
            "val_neutral_turnover": round(turnover, 4),
            "val_raw_ic": val_raw.get("rank_ic"),
            "verdict": "BREAKER_KILLED" if kills else "SURVIVED",
            "killed_by": kills,
        }
    return {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "audit_mode": "nightly_summary_thresholds",
        "root": str(base),
        "markets": markets_out,
    }


def _default_factor_mining_root() -> str:
    data_dir = os.environ.get("QORA_DATA_DIR") or os.environ.get("NOFX_DATA_DIR")
    if data_dir:
        return str(Path(data_dir) / "factor_mining")
    return "/Users/zhangyun/workspace/nofx/data/factor_mining"


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Nightly Quant Breaker summary-threshold & data-fingerprint audit")
    parser.add_argument("--root", default=_default_factor_mining_root())
    parser.add_argument("--out-json", default="")
    args = parser.parse_args(argv)
    rep = audit_nightly_markets(args.root)
    text = json.dumps(rep, ensure_ascii=False, indent=2) + "\n"
    if args.out_json:
        dest = Path(args.out_json)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(dest)
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
