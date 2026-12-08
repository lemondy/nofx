"""Closed-loop nightly lifecycle orchestrator: factor mining S1 gate -> isolated
paper candidate targets -> S2 scoring -> lifecycle_status.json.

Strictly read-only on live traders, SQLite DB (mode=ro), and live quant_targets.json.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import datetime as dt
import fcntl
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
from typing import Any

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
if __package__ in (None, ""):
    sys.path.insert(0, str(REPO_ROOT))

from scripts.backtest import evolution_ledger
from scripts.factor_mining import quant_targets, store
from scripts.promotion import fq_us_s2_report

UTC = dt.timezone.utc
MARKETS = ("crypto", "us", "hk")
TRACK_BY_MARKET = {"crypto": "fq_crypto", "us": "fq_us", "hk": "fq_hk"}
DEFAULT_HORIZONS = {"crypto": 3, "us": 5, "hk": 20}

# S1 admission bar constants (exported for tests and auditability).
MIN_VAL_RANK_IC = 0.0
MIN_ANN_RET = 0.0
MIN_VAL_ICIR = 0.0

DEFAULT_LONG_GROSS = 0.5
DEFAULT_SHORT_GROSS = 0.5
DEFAULT_MAX_NAME_WEIGHT = 0.1
DEFAULT_QUANTILE = 0.2
DEFAULT_VOL_WINDOW = 30
MAX_TOPK_PER_LEG = 10
CRYPTO_SHORT_EXCLUDE_RET7_QUANTILE = 0.9
CRYPTO_MIN_LISTING_DAYS = 90

DEFAULT_HK_UNIVERSE = Path(__file__).with_name("hk_universe.json")
_HK_NUMERIC_BASE_RE = re.compile(r"^HK\d+$")

APPROVAL_VERDICTS = frozenset({"ready", "promote", "pass"})


def _utc_now(now: dt.datetime | None = None) -> dt.datetime:
    if now is None:
        return dt.datetime.now(UTC)
    return now.replace(tzinfo=UTC) if now.tzinfo is None else now.astimezone(UTC)


def _iso(moment: dt.datetime) -> str:
    return _utc_now(moment).strftime("%Y-%m-%dT%H:%M:%SZ")


def _finite(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return num if math.isfinite(num) else None


def _first_finite(*values: Any) -> float | None:
    for val in values:
        num = _finite(val)
        if num is not None:
            return num
    return None


def read_json_safe(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return default


def _load_hk_perp_map(hk_universe_path: Path | None = None) -> dict[str, str]:
    """Load Yahoo-symbol -> Binance HK perp symbol mapping from hk_universe.json."""
    path = Path(hk_universe_path) if hk_universe_path is not None else DEFAULT_HK_UNIVERSE
    doc = read_json_safe(path)
    if not isinstance(doc, dict):
        return {}
    raw_map = doc.get("binance_map")
    if not isinstance(raw_map, dict):
        return {}

    candidates_by_yahoo: dict[str, list[str]] = {}
    for base, yahoo in raw_map.items():
        if not isinstance(base, str) or not isinstance(yahoo, str):
            continue
        base_clean = base.strip().upper()
        yahoo_clean = yahoo.strip().upper()
        if not base_clean or not yahoo_clean:
            continue
        candidates_by_yahoo.setdefault(yahoo_clean, []).append(base_clean)

    perp_map: dict[str, str] = {}
    for yahoo_sym, bases in candidates_by_yahoo.items():
        # Prefer non-numeric aliases (e.g. TENCENT over HK0700) with sorted fallback.
        preferred = min(bases, key=lambda b: (bool(_HK_NUMERIC_BASE_RE.match(b)), b))
        perp_map[yahoo_sym] = f"{preferred}USDT"
    return perp_map


def _lookup_hk_perp(sym: str, perp_map: dict[str, str | None] | None) -> str | None:
    if not perp_map:
        return None
    mapped = perp_map.get(sym)
    if mapped is None:
        mapped = perp_map.get(sym.upper())
    if isinstance(mapped, str) and mapped.strip():
        return mapped.strip()
    return None


def atomic_write_json(path: Path, payload: Any) -> None:
    """Write JSON atomically via temp file + fsync + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(store.finite(payload), ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


@contextmanager
def _pairs_lock(promotion_dir: Path):
    promotion_dir.mkdir(parents=True, exist_ok=True)
    with (promotion_dir / ".pairs.lock").open("a", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _open_readonly(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def _pick_selected_model(qlib_summary: dict) -> dict:
    models = qlib_summary.get("models")
    if not isinstance(models, list) or not models:
        return {}
    preferred = qlib_summary.get("score_model")
    if isinstance(preferred, str) and preferred:
        for entry in models:
            if isinstance(entry, dict) and entry.get("name") == preferred:
                return entry
    for entry in models:
        if isinstance(entry, dict) and entry.get("name") == "ensemble":
            return entry
    for entry in reversed(models):
        if isinstance(entry, dict):
            return entry
    return {}


def extract_s1_metrics(qlib_summary: dict | None, live_scores: dict | None) -> tuple[dict[str, float | None], str]:
    """Extract normalized S1 validation metrics from qlib_summary.json or live_scores.json."""
    if isinstance(qlib_summary, dict) and qlib_summary:
        model = _pick_selected_model(qlib_summary)
        val_neutral = model.get("val_neutral") or {}
        val_raw = model.get("val_raw") or {}
        topk = qlib_summary.get("topk_dropout") or {}
        rank_ic = _first_finite(
            val_neutral.get("rank_ic_mean"),
            val_neutral.get("rank_ic"),
            val_raw.get("rank_ic_mean"),
            val_raw.get("rank_ic"),
        )
        icir = _first_finite(val_neutral.get("icir"), val_raw.get("icir"))
        ann_ret = _first_finite(
            topk.get("ann_ret"),
            topk.get("ls_ret"),
            val_neutral.get("ls_ret"),
            val_raw.get("ls_ret"),
        )
        ls_sharpe = _first_finite(
            topk.get("ls_sharpe"),
            val_neutral.get("ls_sharpe"),
            val_raw.get("ls_sharpe"),
        )
        return {
            "rank_ic": rank_ic,
            "rank_ic_mean": rank_ic,
            "icir": icir,
            "ann_ret": ann_ret,
            "ls_sharpe": ls_sharpe,
        }, "qlib_summary"

    if isinstance(live_scores, dict) and isinstance(live_scores.get("s1"), dict):
        s1 = live_scores["s1"]
        rank_ic = _first_finite(s1.get("rank_ic_mean"), s1.get("rank_ic"))
        icir = _finite(s1.get("icir"))
        ann_ret = _first_finite(s1.get("ann_ret"), s1.get("ls_ret"))
        ls_sharpe = _finite(s1.get("ls_sharpe"))
        return {
            "rank_ic": rank_ic,
            "rank_ic_mean": rank_ic,
            "icir": icir,
            "ann_ret": ann_ret,
            "ls_sharpe": ls_sharpe,
        }, "live_scores"

    return {"rank_ic": None, "rank_ic_mean": None, "icir": None, "ann_ret": None, "ls_sharpe": None}, "none"


def evaluate_s1_gate(
    metrics: dict[str, float | None],
    source_kind: str,
    as_of: str | None,
    prev_market_status: dict | None,
) -> tuple[bool, str]:
    """Evaluate S1 admission bar against quality thresholds and previous baseline."""
    if source_kind == "none":
        return False, "missing_qlib_summary"

    rank_ic = metrics.get("rank_ic_mean")
    icir = metrics.get("icir")
    ann_ret = metrics.get("ann_ret")

    if rank_ic is None or rank_ic <= MIN_VAL_RANK_IC:
        return False, f"s1_rejected: rank_ic ({rank_ic}) <= {MIN_VAL_RANK_IC}"
    if ann_ret is None or ann_ret <= MIN_ANN_RET:
        return False, f"s1_rejected: ann_ret ({ann_ret}) <= {MIN_ANN_RET}"

    prev = prev_market_status or {}
    deployed_baseline = prev.get("deployed_baseline")
    if not isinstance(deployed_baseline, dict) and prev.get("stage") == "live_approved":
        deployed_baseline = prev.get("metrics")
    baseline_icir = _finite((deployed_baseline or {}).get("icir"))
    prev_stage = prev.get("stage")
    prev_as_of = prev.get("as_of")
    prev_icir = _finite((prev.get("metrics") or {}).get("icir"))

    if baseline_icir is not None:
        if icir is not None and icir > baseline_icir:
            return True, f"s1_passed_beats_baseline (icir={icir:.4f} > {baseline_icir:.4f})"
        if (
            prev_stage in ("paper_candidate", "paper_validation", "s1_passed")
            and as_of and prev_as_of and as_of > prev_as_of
            and icir is not None and icir >= baseline_icir
        ):
            return True, f"s1_passed_fresh_as_of_refresh ({as_of})"
        return False, f"s1_rejected: icir ({icir}) <= baseline ({baseline_icir})"

    if (
        prev_stage in ("paper_candidate", "paper_validation", "s1_passed")
        and prev_as_of and as_of and as_of == prev_as_of
        and prev_icir is not None and icir is not None and icir < prev_icir
    ):
        return False, f"s1_rejected: icir ({icir}) < active candidate ({prev_icir})"

    if prev_as_of and as_of and as_of > prev_as_of:
        return True, f"s1_passed_fresh_as_of_refresh ({as_of})"
    return True, "s1_passed"


def _load_daily_closes(root: Path, market: str, symbol: str, as_of: str | None) -> dict[str, float]:
    path = root / market / "daily" / f"{symbol}.json"
    rows = read_json_safe(path)
    if not isinstance(rows, list):
        return {}
    as_of_date = str(as_of)[:10] if as_of else None
    closes_by_date: dict[str, float] = {}
    for row in rows:
        if not isinstance(row, list) or len(row) < 5 or not isinstance(row[0], str):
            continue
        date_str = row[0][:10]
        if as_of_date and date_str > as_of_date:
            continue
        close = _finite(row[4])
        if close is not None and close > 0:
            closes_by_date[date_str] = close
    return closes_by_date


def _compute_ret7(closes_by_date: dict[str, float]) -> float | None:
    if not closes_by_date:
        return None
    latest_date = max(closes_by_date)
    try:
        prev_date = (dt.date.fromisoformat(latest_date) - dt.timedelta(days=7)).isoformat()
    except ValueError:
        return None
    prev_close = closes_by_date.get(prev_date)
    if prev_close is None or prev_close <= 0:
        return None
    return _finite(closes_by_date[latest_date] / prev_close - 1.0)


def _daily_volatility(root: Path, market: str, symbol: str, as_of: str | None, window: int = DEFAULT_VOL_WINDOW) -> float | None:
    closes_by_date = _load_daily_closes(root, market, symbol, as_of)
    if len(closes_by_date) < window + 1:
        return None
    ordered_dates = sorted(closes_by_date)
    closes = [closes_by_date[d] for d in ordered_dates[-(window + 1):]]
    series = pd.Series(closes, dtype=float)
    std = series.pct_change().dropna().std(ddof=1)
    val = _finite(std)
    return val if val is not None and val > 0 else None


def _capped_equal(symbols: list[str], gross: float, cap: float) -> dict[str, float]:
    if not symbols or gross <= 0:
        return {}
    per = min(gross / len(symbols), cap)
    return {sym: per for sym in symbols}


def build_candidate_targets(
    market: str,
    root: Path,
    qlib_scores: dict | None,
    qlib_summary: dict | None,
    live_scores: dict | None,
    *,
    perp_map: dict[str, str | None] | None = None,
    now: dt.datetime | None = None,
) -> dict[str, Any]:
    """Build quant_targets_candidate.json in exact quant_targets.json v1 schema."""
    generated = _utc_now(now)
    q_scores = qlib_scores if isinstance(qlib_scores, dict) else {}
    q_sum = qlib_summary if isinstance(qlib_summary, dict) else {}
    l_scores = live_scores if isinstance(live_scores, dict) else {}

    topk = q_sum.get("topk_dropout") if isinstance(q_sum.get("topk_dropout"), dict) else {}
    as_of = q_scores.get("as_of") or topk.get("latest_as_of") or l_scores.get("as_of")
    horizon = int(q_scores.get("horizon") or q_sum.get("horizon") or DEFAULT_HORIZONS[market])
    run_id = (
        q_scores.get("run_id")
        or q_sum.get("run_id")
        or l_scores.get("run_id")
        or f"qlib-{market}-{as_of or generated.strftime('%Y-%m-%d')}-h{horizon}"
    )

    factor_ids = list(q_scores.get("factor_ids") or q_sum.get("factor_ids") or [])
    if not factor_ids and isinstance(q_sum.get("top_features"), list):
        factor_ids = [
            str(item["name"])
            for item in q_sum["top_features"][:10]
            if isinstance(item, dict) and item.get("name")
        ]

    raw_scores = q_scores.get("scores")
    parsed_scores: dict[str, tuple[float, float | None]] = {}
    if isinstance(raw_scores, dict) and raw_scores:
        for sym, entry in raw_scores.items():
            if not isinstance(entry, dict):
                continue
            z = _finite(entry.get("z") if "z" in entry else entry.get("score"))
            if z is None:
                continue
            pct = _finite(entry.get("pct"))
            parsed_scores[str(sym)] = (z, pct)
    else:
        for list_key in ("top_long", "top_short"):
            items = q_scores.get(list_key) or topk.get(list_key) or []
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict) and item.get("symbol"):
                        z = _finite(item.get("score") if "score" in item else item.get("z"))
                        if z is not None:
                            parsed_scores[str(item["symbol"])] = (z, None)

    if market == "us":
        def format_sym(s: str) -> str:
            return s if s.endswith("BUSDT") else f"{s}BUSDT"
    elif market == "hk":
        def format_sym(s: str) -> str:
            return _lookup_hk_perp(s, perp_map) or s
    else:
        format_sym = str
    rule = {
        "name": f"qlib_ls_invvol_v1_{market}",
        "quantile": DEFAULT_QUANTILE,
        "long_gross": DEFAULT_LONG_GROSS,
        "short_gross": DEFAULT_SHORT_GROSS,
        "max_name_weight": DEFAULT_MAX_NAME_WEIGHT,
        "vol_window": DEFAULT_VOL_WINDOW,
        "long_only": False,
    }
    if market == "crypto":
        rule["short_exclude_ret7_quantile"] = CRYPTO_SHORT_EXCLUDE_RET7_QUANTILE
        rule["min_listing_days"] = CRYPTO_MIN_LISTING_DAYS

    result: dict[str, Any] = {
        "version": 1,
        "market": market,
        "status": "insufficient_universe",
        "reason": None,
        "source": "pipeline_lifecycle",
        "generated_at": _iso(generated),
        "as_of": as_of,
        "run_id": run_id,
        "horizon": horizon,
        "rule": rule,
        "factor_ids": factor_ids,
        "universe_size": len(parsed_scores),
        "weights": {},
        "excluded": {},
        "pct": {},
    }

    if len(parsed_scores) < 2:
        result["reason"] = "fewer_than_2_scored_symbols"
        return result

    ordered = sorted(parsed_scores.keys(), key=lambda s: (parsed_scores[s][0], s))
    n_total = len(ordered)
    for idx, sym in enumerate(ordered):
        _, pct = parsed_scores[sym]
        if pct is None:
            pct = (idx + 1) / n_total
        result["pct"][format_sym(sym)] = round(float(pct), 6)

    leg_n = max(1, min(MAX_TOPK_PER_LEG, int(math.floor(n_total * DEFAULT_QUANTILE)) or 1))
    if leg_n * 2 > n_total:
        leg_n = n_total // 2
    eff_max_name_weight = DEFAULT_MAX_NAME_WEIGHT
    if leg_n > 0 and leg_n * DEFAULT_MAX_NAME_WEIGHT < DEFAULT_LONG_GROSS:
        eff_max_name_weight = min(0.25, round(DEFAULT_LONG_GROSS / leg_n, 6))
    rule["max_name_weight"] = eff_max_name_weight
    shorts = ordered[:leg_n]
    longs = list(reversed(ordered[-leg_n:]))

    if market == "us" and perp_map is not None:
        filtered_shorts = []
        for sym in shorts:
            raw_sym = sym[:-5] if sym.endswith("BUSDT") else sym
            perp = perp_map.get(raw_sym)
            if not isinstance(perp, str) or not perp.strip():
                result["excluded"][format_sym(sym)] = "no_perp"
            else:
                filtered_shorts.append(sym)
        shorts = filtered_shorts

        filtered_longs = []
        for sym in longs:
            raw_sym = sym[:-5] if sym.endswith("BUSDT") else sym
            if raw_sym not in perp_map:
                result["excluded"][format_sym(sym)] = "not_listed"
            else:
                filtered_longs.append(sym)
        longs = filtered_longs
    elif market == "hk":
        if perp_map is not None and not perp_map:
            result["reason"] = "missing_hk_perp_map"
            return result
        if perp_map:
            def _filter_hk_leg(syms: list[str]) -> list[str]:
                kept: list[str] = []
                for sym in syms:
                    if _lookup_hk_perp(sym, perp_map) is None:
                        result["excluded"][sym] = "not_listed"
                    else:
                        kept.append(sym)
                return kept

            shorts = _filter_hk_leg(shorts)
            longs = _filter_hk_leg(longs)
    elif market == "crypto":
        daily_dir = root / "crypto" / "daily"
        if daily_dir.is_dir():
            closes_map = {sym: _load_daily_closes(root, "crypto", sym, as_of) for sym in ordered}
            if any(closes_map.values()):
                ret7_by_sym: dict[str, float] = {}
                for sym, closes_by_date in closes_map.items():
                    r7 = _compute_ret7(closes_by_date)
                    if r7 is not None:
                        ret7_by_sym[sym] = r7
                ret7_threshold = (
                    float(np.quantile(list(ret7_by_sym.values()), CRYPTO_SHORT_EXCLUDE_RET7_QUANTILE))
                    if ret7_by_sym
                    else None
                )
                filtered_shorts = []
                for sym in shorts:
                    reasons: list[str] = []
                    if ret7_threshold is not None and sym in ret7_by_sym and ret7_by_sym[sym] >= ret7_threshold:
                        reasons.append("short_ret7_top_decile")
                    if len(closes_map.get(sym) or {}) < CRYPTO_MIN_LISTING_DAYS:
                        reasons.append("short_listing_lt_90d")
                    if reasons:
                        result["excluded"][format_sym(sym)] = ",".join(reasons)
                    else:
                        filtered_shorts.append(sym)
                shorts = filtered_shorts

    if not rule["long_only"] and (not longs or not shorts):
        result["status"] = "insufficient_universe"
        result["reason"] = "empty_long_or_short_leg_after_exclusions"
        return result

    weights_raw: dict[str, float] = {}
    for leg_syms, sign, gross in ((longs, 1.0, DEFAULT_LONG_GROSS), (shorts, -1.0, DEFAULT_SHORT_GROSS)):
        if not leg_syms:
            continue
        vols = {s: _daily_volatility(root, market, s, as_of) for s in leg_syms}
        valid_vols = [float(v) for v in vols.values() if v is not None and math.isfinite(v) and v > 0]
        if valid_vols:
            median_vol = float(np.median(valid_vols))
            vol_series = pd.Series(
                {
                    s: float(vols[s]) if (vols[s] is not None and math.isfinite(vols[s]) and vols[s] > 0) else median_vol
                    for s in leg_syms
                },
                dtype=float,
            )
            leg_w = quant_targets._capped_invvol(vol_series, gross, eff_max_name_weight).to_dict()
        else:
            leg_w = _capped_equal(leg_syms, gross, eff_max_name_weight)
        for sym, w in leg_w.items():
            rounded = round(float(sign * w), 6)
            if math.isfinite(rounded) and rounded != 0.0:
                weights_raw[format_sym(sym)] = rounded

    if not weights_raw:
        result["reason"] = "empty_weights_after_exclusions"
        return result
    if not rule["long_only"] and (
        not any(w > 0 for w in weights_raw.values()) or not any(w < 0 for w in weights_raw.values())
    ):
        result["status"] = "insufficient_universe"
        result["reason"] = "empty_long_or_short_leg_after_exclusions"
        return result

    result["weights"] = weights_raw
    result["status"] = "ok"
    result["reason"] = None
    return result


def _inspect_candidate_traders(db_path: Path, root: Path) -> list[dict[str, Any]]:
    """Read-only scan of paper factor_quant traders pointing to candidate targets."""
    if not db_path.exists():
        return []
    matches: list[dict[str, Any]] = []
    try:
        with closing(_open_readonly(db_path)) as conn:
            rows = conn.execute(
                "SELECT t.id, t.user_id, t.strategy_id, t.is_running, s.config "
                "FROM traders t JOIN strategies s ON s.id = t.strategy_id"
            ).fetchall()
    except sqlite3.Error:
        return []

    for row in rows:
        try:
            cfg = json.loads(row["config"] or "{}")
        except (ValueError, TypeError):
            continue
        if not isinstance(cfg, dict) or cfg.get("strategy_type") != "factor_quant":
            continue
        fq = cfg.get("factor_quant_config")
        if not isinstance(fq, dict) or fq.get("allow_live") is True:
            continue
        targets_path = str(fq.get("targets_path") or "").strip()
        if not targets_path.endswith("quant_targets_candidate.json"):
            continue
        market = fq.get("market") or ""
        if not market:
            for candidate_mkt in MARKETS:
                if f"/{candidate_mkt}/quant_targets_candidate.json" in targets_path or (
                    Path(targets_path).resolve() == (root / candidate_mkt / "quant_targets_candidate.json").resolve()
                ):
                    market = candidate_mkt
                    break
        matches.append({
            "trader_id": row["id"],
            "strategy_id": row["strategy_id"],
            "market": market,
            "targets_path": targets_path,
            "is_running": bool(row["is_running"]),
        })
    return matches


def _update_fq_pairs_tracking_locked(
    promotion_dir: Path,
    root: Path,
    db_path: Path,
    passed_markets: dict[str, dict[str, Any]],
    now: dt.datetime,
) -> dict[str, Any]:
    """Update fq_pairs.json tracking metadata (caller MUST hold _pairs_lock)."""
    fq_path = promotion_dir / "fq_pairs.json"
    traders = _inspect_candidate_traders(db_path, root)
    traders_by_market = {t["market"]: t for t in traders if t.get("market")}

    doc = read_json_safe(fq_path)
    if not isinstance(doc, dict) or not isinstance(doc.get("pairs"), list):
        if fq_path.exists():
            return {"note": "", "pairs": []}
        doc = {"note": "factor_quant 配对登记（闭环生命周期自动追踪）", "pairs": []}

    pairs = doc["pairs"]
    changed = False
    now_iso = _iso(now)
    seen_trader_ids = {p.get("candidate_trader_id") for p in pairs if isinstance(p, dict) and p.get("candidate_trader_id")}

    for pair in pairs:
        if not isinstance(pair, dict):
            continue
        cand_tid = pair.get("candidate_trader_id")
        cand_targets = str(pair.get("candidate_targets") or "")
        matched_market = pair.get("market")
        if not matched_market:
            for mkt in MARKETS:
                if mkt in passed_markets and (
                    cand_targets.endswith(f"{mkt}/quant_targets_candidate.json")
                    or traders_by_market.get(mkt, {}).get("trader_id") == cand_tid
                ):
                    matched_market = mkt
                    break
        if matched_market and matched_market in passed_markets:
            info = passed_markets[matched_market]
            pair["last_synced_at"] = now_iso
            pair["last_candidate_as_of"] = info.get("as_of")
            pair["candidate_run_id"] = info.get("run_id")
            pair["s1_metrics"] = info.get("metrics")
            changed = True

    for mkt, trader in traders_by_market.items():
        if mkt not in passed_markets:
            continue
        if trader["trader_id"] in seen_trader_ids:
            continue
        info = passed_markets[mkt]
        pair_id = f"fq-{mkt}-candidate"
        if any(isinstance(p, dict) and p.get("id") == pair_id for p in pairs):
            continue
        pairs.append({
            "id": pair_id,
            "title": f"{mkt.upper()} 因子量化闭环候选",
            "market": mkt,
            "candidate_trader_id": trader["trader_id"],
            "candidate_strategy_id": trader["strategy_id"],
            "candidate_targets": str(root / mkt / "quant_targets_candidate.json"),
            "start_as_of": info.get("as_of"),
            "created_at": now_iso,
            "last_synced_at": now_iso,
            "last_candidate_as_of": info.get("as_of"),
            "candidate_run_id": info.get("run_id"),
            "s1_metrics": info.get("metrics"),
        })
        seen_trader_ids.add(trader["trader_id"])
        changed = True

    if changed:
        atomic_write_json(fq_path, doc)
    return doc


class _DuplicateLedgerKey(Exception):
    pass


def _append_s1_ledger(
    ledger_path: Path,
    market: str,
    run_id: str,
    as_of: str | None,
    metrics: dict[str, float | None],
    baseline_version: str,
) -> bool:
    track = TRACK_BY_MARKET[market]
    dedupe_key = f"{market}:{run_id}:{as_of or ''}"

    def build(_k: int, previous: list[dict]) -> dict[str, Any]:
        if any(
            row.get("key") == dedupe_key or row.get("dedupe_key") == dedupe_key
            for row in previous
        ):
            raise _DuplicateLedgerKey
        return {
            "stage": "S1",
            "change_type": "A",
            "idea_id": f"qlib-{market}-{as_of or run_id}",
            "baseline_version": baseline_version,
            "verdict": "pass",
            "key": dedupe_key,
            "dedupe_key": dedupe_key,
            "market": market,
            "run_id": run_id,
            "as_of": as_of,
            "metrics": metrics,
            "report": "scripts/factor_mining/pipeline_lifecycle.py",
        }

    try:
        evolution_ledger.append_event(ledger_path, track, build)
        return True
    except _DuplicateLedgerKey:
        return False


def _collect_ready_pairs(promotion_dir: Path, fq_report: dict) -> list[dict[str, Any]]:
    ready: list[dict[str, Any]] = []
    llm_report = read_json_safe(promotion_dir / "report.json")
    sources = (
        ("report", (llm_report or {}).get("pairs") if isinstance(llm_report, dict) else []),
        ("fq_report", (fq_report or {}).get("pairs") if isinstance(fq_report, dict) else []),
    )
    for source_name, pairs in sources:
        if not isinstance(pairs, list):
            continue
        for item in pairs:
            if not isinstance(item, dict):
                continue
            verdict = item.get("verdict")
            if (
                verdict in APPROVAL_VERDICTS
                and not item.get("promoted_at")
                and not item.get("ended_at")
                and not item.get("rolled_back_at")
            ):
                ready.append({
                    "id": item.get("id"),
                    "title": item.get("title"),
                    "source": source_name,
                    "verdict": verdict,
                    "promoted_at": item.get("promoted_at"),
                })
    return ready


def run_lifecycle(
    *,
    root: Path,
    promotion_dir: Path,
    db_path: Path,
    perp_map_path: Path | None = None,
    hk_universe_path: Path | None = None,
    ledger_path: Path | None = None,
    now: dt.datetime | None = None,
) -> dict[str, Any]:
    """Run one idempotent closed-loop lifecycle pass across crypto/us/hk."""
    now_dt = _utc_now(now)
    now_iso = _iso(now_dt)
    root = Path(root)
    promotion_dir = Path(promotion_dir)
    db_path = Path(db_path)

    prev_status = read_json_safe(root / "lifecycle_status.json")
    prev_markets = prev_status.get("markets") if isinstance(prev_status, dict) else {}
    if not isinstance(prev_markets, dict):
        prev_markets = {}

    us_perp_map = quant_targets._load_perp_map(perp_map_path) if perp_map_path is not None else quant_targets._load_perp_map(quant_targets.DEFAULT_PERP_MAP)
    hk_perp_map = _load_hk_perp_map(hk_universe_path)

    market_statuses: dict[str, dict[str, Any]] = {}
    passed_markets: dict[str, dict[str, Any]] = {}

    for market in MARKETS:
        mdir = root / market
        qlib_summary = read_json_safe(mdir / "qlib_summary.json")
        qlib_scores = read_json_safe(mdir / "qlib_scores.json")
        live_scores = read_json_safe(mdir / "live_scores.json")
        prev_mkt = prev_markets.get(market) if isinstance(prev_markets.get(market), dict) else {}

        metrics, source_kind = extract_s1_metrics(qlib_summary, live_scores)
        topk = (qlib_summary or {}).get("topk_dropout") if isinstance(qlib_summary, dict) else {}
        as_of = (
            (qlib_scores or {}).get("as_of")
            or (topk or {}).get("latest_as_of")
            or (live_scores or {}).get("as_of")
        )
        passed, reason = evaluate_s1_gate(metrics, source_kind, as_of, prev_mkt)

        cand_path = mdir / "quant_targets_candidate.json"
        existing_cand = str(cand_path) if cand_path.exists() else prev_mkt.get("candidate_targets_path")
        run_id = (
            (qlib_scores or {}).get("run_id")
            or (qlib_summary or {}).get("run_id")
            or (live_scores or {}).get("run_id")
            or f"qlib-{market}-{as_of or now_dt.strftime('%Y-%m-%d')}"
        )

        deployed_baseline = prev_mkt.get("deployed_baseline")
        if not isinstance(deployed_baseline, dict) and prev_mkt.get("stage") == "live_approved":
            deployed_baseline = prev_mkt.get("metrics")

        if passed:
            mkt_perp_map: dict[str, str | None] | None = None
            if market == "us":
                mkt_perp_map = us_perp_map
            elif market == "hk":
                mkt_perp_map = hk_perp_map
            target_doc = build_candidate_targets(
                market,
                root,
                qlib_scores,
                qlib_summary,
                live_scores,
                perp_map=mkt_perp_map,
                now=now_dt,
            )
            if target_doc.get("status") == "ok" and target_doc.get("weights"):
                atomic_write_json(cand_path, target_doc)
                existing_cand = str(cand_path)
                run_id = target_doc["run_id"]
                stage = "paper_candidate"
                passed_markets[market] = {
                    "as_of": target_doc.get("as_of"),
                    "run_id": run_id,
                    "metrics": metrics,
                    "candidate_targets_path": existing_cand,
                }
                if ledger_path is not None:
                    baseline_ver = str(
                        (deployed_baseline or {}).get("run_id")
                        or prev_mkt.get("run_id")
                        or f"qlib_{market}_baseline"
                    )
                    try:
                        _append_s1_ledger(ledger_path, market, run_id, target_doc.get("as_of"), metrics, baseline_ver)
                    except OSError:
                        pass
            else:
                passed = False
                stage = "s1_rejected"
                reason = f"candidate_targets_invalid: {target_doc.get('reason') or target_doc.get('status')}"
        else:
            prev_stage = prev_mkt.get("stage")
            if (
                cand_path.is_file()
                and prev_stage in ("paper_candidate", "paper_validation", "s1_passed")
                and as_of
                and prev_mkt.get("as_of") == as_of
                and "< active candidate (" in reason
            ):
                passed = True
                stage = prev_stage if prev_stage in ("paper_candidate", "paper_validation") else "paper_candidate"
                run_id = str(prev_mkt.get("run_id") or run_id)
                if isinstance(prev_mkt.get("metrics"), dict):
                    metrics = prev_mkt["metrics"]
                existing_cand = str(cand_path)
                reason = f"retained_active_candidate ({as_of}; {reason})"
                passed_markets[market] = {
                    "as_of": as_of,
                    "run_id": run_id,
                    "metrics": metrics,
                    "candidate_targets_path": existing_cand,
                }
            else:
                stage = "no_data" if source_kind == "none" else "s1_rejected"

        status_entry: dict[str, Any] = {
            "market": market,
            "stage": stage,
            "s1_passed": passed,
            "reason": reason,
            "as_of": as_of,
            "run_id": run_id,
            "candidate_targets_path": existing_cand,
            "metrics": metrics,
            "updated_at": now_iso,
        }
        if isinstance(deployed_baseline, dict):
            status_entry["deployed_baseline"] = deployed_baseline
        market_statuses[market] = status_entry

    with _pairs_lock(promotion_dir):
        fq_pairs_doc = _update_fq_pairs_tracking_locked(promotion_dir, root, db_path, passed_markets, now_dt)
        for pair in fq_pairs_doc.get("pairs", []):
            if not isinstance(pair, dict):
                continue
            mkt = pair.get("market")
            if mkt in market_statuses:
                if pair.get("promoted_at") and not pair.get("rolled_back_at"):
                    market_statuses[mkt]["stage"] = "live_approved"
                elif market_statuses[mkt]["s1_passed"] and pair.get("candidate_trader_id"):
                    market_statuses[mkt]["stage"] = "paper_validation"

        fq_report = fq_us_s2_report.score_fq_pairs(fq_pairs_doc, db_path, now=now_dt)
        atomic_write_json(promotion_dir / "fq_report.json", fq_report)

        ready_pairs = _collect_ready_pairs(promotion_dir, fq_report)
    lifecycle_status = {
        "schema_version": 1,
        "updated_at": now_iso,
        "markets": market_statuses,
        "ready_for_approval": ready_pairs,
        "ready_count": len(ready_pairs),
    }
    atomic_write_json(root / "lifecycle_status.json", lifecycle_status)
    return {
        "lifecycle_status": lifecycle_status,
        "fq_report": fq_report,
        "fq_pairs": fq_pairs_doc,
    }


def _resolve_ledger_arg(ledger_arg: str | None, root: Path) -> Path | None:
    if ledger_arg is not None:
        cleaned = ledger_arg.strip()
        if not cleaned or cleaned.lower() == "none":
            return None
        return Path(cleaned)
    prod_root = (REPO_ROOT / "data/factor_mining").resolve()
    if root.resolve() == prod_root:
        return REPO_ROOT / evolution_ledger.DEFAULT_PATH
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO_ROOT / "data/factor_mining")
    parser.add_argument(
        "--promotion-dir",
        type=Path,
        default=Path(os.environ.get("PROMOTION_DIR") or (REPO_ROOT / "data/promotion")),
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=Path(os.environ.get("NOFX_DB") or (REPO_ROOT / "data/data.db")),
    )
    parser.add_argument("--perp-map", type=Path, default=quant_targets.DEFAULT_PERP_MAP)
    parser.add_argument("--ledger", default=None, help="Optional evolution ledger JSONL path")
    args = parser.parse_args(argv)

    ledger_path = _resolve_ledger_arg(args.ledger, args.root)
    result = run_lifecycle(
        root=args.root,
        promotion_dir=args.promotion_dir,
        db_path=args.db,
        perp_map_path=args.perp_map,
        ledger_path=ledger_path,
    )
    ls = result["lifecycle_status"]
    summary = {
        "updated_at": ls["updated_at"],
        "ready_count": ls["ready_count"],
        "markets": {
            m: {"stage": s["stage"], "s1_passed": s["s1_passed"], "as_of": s["as_of"]}
            for m, s in ls["markets"].items()
        },
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
