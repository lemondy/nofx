"""Pre-registered S1 Study: BTC/ETH 4h Donchian 40/20 + Vol-Scale vs EMA6_60-Vol20 (fq_crypto K=72-73).

Bound to:
  docs/research/2026-12-25-crypto-donchian-4h-vol-s1-prereg.md
  PREREG_SHA256 = 9c38559983e99f1d94b08de6e912e41278816fab70c802b74c296e80b56d6142

Primary trials:
  - H1 (fq_crypto K=72): BTC_ETH_DON4H_40_20_VOL20
  - H2 (fq_crypto K=73): BTC_ETH_DON4H_40_20_VOL25

Imports donchian_4h_targets.compute_donchian_4h_vol_history directly (single source of truth).
All simulations and metrics run 100% via scripts/backtest/nt_engine.py (NautilusTrader 1.222.0 + QuantStats).
Holdout 2026-05-29+ is strictly sealed. Live data/data.db is untouched.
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

from scripts.backtest import evolution_ledger, nas_klines, nt_engine, zenom_strategies_s1_study as zs
from scripts.factor_mining import donchian_4h_targets as d4, ema_cta_targets as ec, panel, quant_targets

REPO = Path(__file__).resolve().parents[2]
PREREG = REPO / "docs/research/2026-12-25-crypto-donchian-4h-vol-s1-prereg.md"
PREREG_SHA256 = "9c38559983e99f1d94b08de6e912e41278816fab70c802b74c296e80b56d6142"
RESULTS_JSON = REPO / "docs/research/2026-12-25-crypto-donchian-4h-vol-s1-results.json"
REPORT_MD = REPO / "docs/research/2026-12-25-crypto-donchian-4h-vol-s1-report.md"
FM_ROOT = REPO / "data/factor_mining"
LEDGER = REPO / "data/evolution/ledger.jsonl"

INITIAL_CAPITAL = 100_000.0
COMM_1X, SLIP_1X = 0.0005, 0.0003
COMM_2X, SLIP_2X = 0.0010, 0.0006
FETCH_START, EVAL_START, EVAL_END = "2020-01-01", "2020-01-15", "2026-05-28"
OVERLAP_START = "2021-01-01"
HOLDOUT = "2026-05-29"

SUBS = [
    ("sub_2020_22", "2020-01-15", "2022-12-31"),
    ("overlap_2021_26", OVERLAP_START, EVAL_END),
    ("sub_2023_26", "2023-01-01", EVAL_END),
    ("val", "2025-05-04", EVAL_END),
]


def guard_prereg() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    if actual != PREREG_SHA256:
        raise ValueError(f"Preregistration SHA-256 mismatch: expected {PREREG_SHA256}, got {actual}")
    return actual


def _ema_cta_vol20_history(close_1d: pd.DataFrame) -> pd.DataFrame:
    """Exact full-history mirror of ema_cta_targets.compute_cta_vol20_state (parity-asserted)."""
    cols = [s for s in ec.MAJORS if s in close_1d.columns]
    c = close_1d[cols].astype(float).where(lambda x: np.isfinite(x) & x.gt(0)).sort_index()
    ret_1d = c.pct_change(fill_method=None)
    ema6 = c.ewm(span=6, adjust=False).mean()
    ema60 = c.ewm(span=60, adjust=False).mean()
    vol30 = ret_1d.rolling(30, min_periods=20).std(ddof=1)
    valid_cnt = c.notna().cumsum()
    ready = c.notna() & valid_cnt.ge(60) & np.isfinite(ema6) & np.isfinite(ema60) & np.isfinite(vol30) & vol30.gt(0)
    eval_dates = [d for d in c.index if d >= pd.Timestamp(ec.PARITY_ANCHOR)]

    daily_raw: dict[pd.Timestamp, dict[str, float]] = {}
    rebal_raw: dict[pd.Timestamp, dict[str, float]] = {}
    prev_sigs: dict[str, float] | None = None
    last_w = {sym: 0.0 for sym in cols}
    for idx, d in enumerate(eval_dates):
        cur_sigs: dict[str, float] = {}
        cur_vols: dict[str, float] = {}
        for sym in cols:
            if bool(ready.at[d, sym]):
                diff = float(ema6.at[d, sym] - ema60.at[d, sym])
                sv = 1.0 if diff > 0 else (-1.0 if diff < 0 else 0.0)
                cur_sigs[sym] = sv
                if sv != 0.0:
                    cur_vols[sym] = float(vol30.at[d, sym])
            else:
                cur_sigs[sym] = 0.0
        flipped = prev_sigs is not None and cur_sigs != prev_sigs
        if (prev_sigs is None) or flipped or (idx % 7 == 0):
            if not cur_vols:
                w_row = {sym: 0.0 for sym in cols}
            else:
                w_abs = quant_targets._capped_invvol(pd.Series(cur_vols, dtype=float), 1.0, 0.20).to_dict()
                w_row = {sym: round(cur_sigs[sym] * float(w_abs.get(sym, 0.0)), 6) for sym in cols}
            last_w = w_row
            rebal_raw[d] = w_row
        prev_sigs = cur_sigs
        daily_raw[d] = last_w

    w_df = pd.DataFrame.from_dict(daily_raw, orient="index").reindex(columns=cols, fill_value=0.0).sort_index()
    r_proxy = (w_df.shift(1).fillna(0.0) * ret_1d.reindex(w_df.index).fillna(0.0)).sum(axis=1)
    port_vol20 = r_proxy.rolling(20, min_periods=15).std(ddof=1) * math.sqrt(365.0)
    scales = (0.20 / port_vol20.clip(lower=1e-6)).clip(lower=0.25, upper=1.0).fillna(1.0)

    out_rows: dict[pd.Timestamp, dict[str, float]] = {}
    for d, raw_w in rebal_raw.items():
        sc = float(scales.loc[d])
        out_rows[d] = {sym: round(sc * float(v), 6) for sym, v in raw_w.items()}
    scaled_df = pd.DataFrame.from_dict(out_rows, orient="index").reindex(columns=cols, fill_value=0.0).sort_index()

    # Exact parity check against production ema_cta_targets.compute_cta_vol20_state
    ref = ec.compute_cta_vol20_state(close_1d)
    assert ref is not None
    last_rebal = scaled_df.index[-1]
    assert last_rebal.strftime("%Y-%m-%d") == ref["last_rebalance_as_of"], (last_rebal, ref["last_rebalance_as_of"])
    got_nonzero = {k: float(v) for k, v in scaled_df.iloc[-1].items() if float(v) != 0.0}
    assert got_nonzero == ref["weights"], (got_nonzero, ref["weights"])
    return scaled_df


def _daily_sync_targets(w_4h: pd.DataFrame) -> pd.DataFrame:
    """Sample 4h target state once per UTC day (00:00 UTC bar) to test 1d vs 4h cadence."""
    sampled = pd.DataFrame(np.nan, index=w_4h.index, columns=w_4h.columns, dtype=float)
    is_midnight = w_4h.index.hour == 0
    sampled.loc[is_midnight] = w_4h.loc[is_midnight]
    return sampled.ffill().fillna(0.0)


def _avg_gross_pct(w_df: pd.DataFrame, eval_start: str) -> float:
    sub = w_df.loc[w_df.index >= pd.Timestamp(eval_start, tz="UTC")]
    return round(float(sub.abs().sum(axis=1).mean() * 100.0), 2) if not sub.empty else 0.0


def _classify(
    m1: dict[str, Any],
    m2: dict[str, Any],
    ema_overlap_sr: float,
) -> tuple[str, dict[str, bool]]:
    s = m1["subs"]
    gates = {
        "ret_pos": m1["total_return"] > 0.0,
        "sr_ge_070": m1["sharpe"] >= 0.70,
        "cost_2x_pos": m2["total_return"] > 0.0,
        "early_pos": (s.get("sub_2020_22") or {}).get("total_return", -1.0) > 0.0,
        "late_pos": (s.get("sub_2023_26") or {}).get("total_return", -1.0) > 0.0,
        "val_pos": (s.get("val") or {}).get("total_return", -1.0) > 0.0,
        "dd_ok": m1["max_drawdown"] >= -0.35,
        "beats_ema_overlap_sr": (s.get("overlap_2021_26") or {}).get("sharpe", -99.0) > ema_overlap_sr,
    }
    if all(gates.values()):
        return "screen_pass", gates
    if m1["total_return"] > 0.0 and m1["sharpe"] >= 0.50:
        return "partial", gates
    return "fail", gates


def _pick_winner(h1: dict[str, Any], h2: dict[str, Any]) -> str:
    ok1 = h1["max_drawdown"] >= -0.35
    ok2 = h2["max_drawdown"] >= -0.35
    if ok1 and ok2:
        if abs(h1["sharpe"] - h2["sharpe"]) <= 0.02:
            return "vol25"
        return "vol25" if h2["sharpe"] > h1["sharpe"] else "vol20"
    if ok1 and not ok2:
        return "vol20"
    if ok2 and not ok1:
        return "vol25"
    return "vol20"


def run_study() -> dict[str, Any]:
    print("1/3 Loading BTC/ETH 4h (NAS MySQL) & 10-coin daily panel (holdout 2026-05-29+ sealed)...", flush=True)
    btc_4h = zs._fetch_crypto_df("BTCUSDT", "4h", start=FETCH_START, end=EVAL_END)
    eth_4h = zs._fetch_crypto_df("ETHUSDT", "4h", start=FETCH_START, end=EVAL_END)
    frames_4h = {"BTCUSDT": btc_4h, "ETHUSDT": eth_4h}
    fr_4h = {s: zs._load_funding_map(s, holdout=HOLDOUT) for s in d4.SYMBOLS}
    carry_pair = nt_engine.CarryConfig(market="crypto", funding_rates=fr_4h, funding_multiplier=3.0)

    w_vol20, _ = d4.compute_donchian_4h_vol_history(frames_4h, vol_target_ann=0.20, eval_start=EVAL_START)
    w_vol25, _ = d4.compute_donchian_4h_vol_history(frames_4h, vol_target_ann=0.25, eval_start=EVAL_START)
    w_unscaled, _ = d4.compute_donchian_4h_vol_history(frames_4h, vol_target_ann=0.25, unscaled=True, eval_start=EVAL_START)
    w_daily_sync = _daily_sync_targets(w_vol25)

    t_bh = pd.DataFrame(
        {"BTCUSDT": (btc_4h.index >= pd.Timestamp(EVAL_START, tz="UTC")).astype(float)},
        index=btc_4h.index,
    )

    print("2/3 Running NautilusTrader 4h BTC/ETH Donchian Vol20/Vol25 + diagnostics...", flush=True)
    with nt_engine.PortfolioEngineSession(
        frames_4h, market="crypto", bar_interval="4h",
        initial_capital=INITIAL_CAPITAL, execution="next_open",
        commission=COMM_1X, slippage=SLIP_1X, leverage=1.0, carry=carry_pair, periods_per_year=365,
    ) as s1:
        h1_1x, eq_h1 = zs._pack_result(s1.run(zs._transition_targets(w_vol20)), w_vol20, is_crypto=True, eval_start=EVAL_START, eval_end=EVAL_END, subs_spec=SUBS)
        h2_1x, eq_h2 = zs._pack_result(s1.run(zs._transition_targets(w_vol25)), w_vol25, is_crypto=True, eval_start=EVAL_START, eval_end=EVAL_END, subs_spec=SUBS)
        uns_1x, eq_uns = zs._pack_result(s1.run(zs._transition_targets(w_unscaled)), w_unscaled, is_crypto=True, eval_start=EVAL_START, eval_end=EVAL_END, subs_spec=SUBS)
        dsy_1x, _ = zs._pack_result(s1.run(zs._transition_targets(w_daily_sync)), w_daily_sync, is_crypto=True, eval_start=EVAL_START, eval_end=EVAL_END, subs_spec=SUBS)

    with nt_engine.PortfolioEngineSession(
        frames_4h, market="crypto", bar_interval="4h",
        initial_capital=INITIAL_CAPITAL, execution="next_open",
        commission=COMM_2X, slippage=SLIP_2X, leverage=1.0, carry=carry_pair, periods_per_year=365,
    ) as s2:
        h1_2x, _ = zs._pack_result(s2.run(zs._transition_targets(w_vol20)), w_vol20, is_crypto=True, eval_start=EVAL_START, eval_end=EVAL_END, subs_spec=SUBS)
        h2_2x, _ = zs._pack_result(s2.run(zs._transition_targets(w_vol25)), w_vol25, is_crypto=True, eval_start=EVAL_START, eval_end=EVAL_END, subs_spec=SUBS)

    h1_1x["avg_gross_pct"] = _avg_gross_pct(w_vol20, EVAL_START)
    h2_1x["avg_gross_pct"] = _avg_gross_pct(w_vol25, EVAL_START)
    uns_1x["avg_gross_pct"] = _avg_gross_pct(w_unscaled, EVAL_START)
    dsy_1x["avg_gross_pct"] = _avg_gross_pct(w_daily_sync, EVAL_START)

    rr_bh = nt_engine.run_portfolio(
        {"BTCUSDT": btc_4h}, zs._transition_targets(t_bh), market="crypto", bar_interval="4h",
        initial_capital=INITIAL_CAPITAL, execution="next_open",
        commission=COMM_1X, slippage=SLIP_1X, leverage=1.0, carry=None, periods_per_year=365,
    )
    btc_bh, _ = zs._pack_result(rr_bh, t_bh, is_crypto=True, eval_start=EVAL_START, eval_end=EVAL_END, subs_spec=SUBS)

    print("3/3 Running exact 10-coin EMA6_60-Vol20 benchmark (2021-01-01..2026-05-28, real funding)...", flush=True)
    cp = panel.load_panels("crypto", FM_ROOT, tier="all")
    keep = cp.mask.index < pd.Timestamp(HOLDOUT)
    close_1d = cp.fields["close"].loc[keep]
    w_ema = _ema_cta_vol20_history(close_1d)
    ema_cols = [s for s in ec.MAJORS if s in close_1d.columns]
    ema_frames: dict[str, pd.DataFrame] = {}
    ema_fr: dict[str, dict[dt.date, float]] = {}
    for sym in ema_cols:
        df = pd.DataFrame(
            {k: cp.fields[k].loc[keep, sym] for k in ("open", "high", "low", "close", "volume")},
            index=cp.mask.index[keep],
        ).dropna()
        ema_frames[sym] = df
        ema_fr[sym] = zs._load_funding_map(sym, holdout=HOLDOUT)

    # Align targets index to UTC for nt_engine
    w_ema_utc = w_ema.copy()
    w_ema_utc.index = pd.DatetimeIndex(pd.to_datetime(w_ema_utc.index)).tz_localize("UTC")
    carry_ema = nt_engine.CarryConfig(market="crypto", funding_rates=ema_fr, funding_multiplier=3.0)
    rr_ema = nt_engine.run_portfolio(
        ema_frames, w_ema_utc, market="crypto", bar_interval="1d",
        initial_capital=INITIAL_CAPITAL, execution="next_open",
        commission=COMM_1X, slippage=SLIP_1X, leverage=1.0, carry=carry_ema, periods_per_year=365,
    )
    ema_m, eq_ema = zs._pack_result(
        rr_ema, w_ema_utc, is_crypto=True, eval_start=OVERLAP_START, eval_end=EVAL_END,
        subs_spec=[("overlap_2021_26", OVERLAP_START, EVAL_END), ("sub_2023_26", "2023-01-01", EVAL_END), ("val", "2025-05-04", EVAL_END)],
    )
    ema_m["avg_gross_pct"] = _avg_gross_pct(w_ema_utc, OVERLAP_START)
    ema_overlap_sr = float(ema_m["sharpe"])

    # Correlations & 50/50 blends over overlap_2021_26
    synergy: dict[str, Any] = {}
    r_ema = eq_ema.pct_change().dropna()
    for lbl, eq in [("VOL20", eq_h1), ("VOL25", eq_h2), ("UNSCALED", eq_uns)]:
        eq_ov = eq.loc[eq.index >= pd.Timestamp(OVERLAP_START, tz="UTC")]
        r_d = eq_ov.pct_change().dropna()
        idx = r_d.index.intersection(r_ema.index)
        b_eq = INITIAL_CAPITAL * (1.0 + 0.50 * r_d.loc[idx] + 0.50 * r_ema.loc[idx]).cumprod()
        synergy[lbl] = {
            "corr_ema": round(float(r_d.loc[idx].corr(r_ema.loc[idx])), 3),
            "blend50_ema": zs._metrics_pack(b_eq, 365),
        }

    v1, g1 = _classify(h1_1x, h1_2x, ema_overlap_sr)
    v2, g2 = _classify(h2_1x, h2_2x, ema_overlap_sr)
    winner = _pick_winner(h1_1x, h2_1x)
    beats_ema_any = (
        (h1_1x["subs"]["overlap_2021_26"]["sharpe"] > ema_overlap_sr and h1_1x["total_return"] > 0)
        or (h2_1x["subs"]["overlap_2021_26"]["sharpe"] > ema_overlap_sr and h2_1x["total_return"] > 0)
    )

    print(
        f"  [H1 Vol20] ret={h1_1x['total_return']*100:+.2f}% SR={h1_1x['sharpe']:+.3f} DD={h1_1x['max_drawdown']*100:.2f}% "
        f"2x={h1_2x['total_return']*100:+.2f}% ov21={h1_1x['subs']['overlap_2021_26']['total_return']*100:+.2f}% (SR {h1_1x['subs']['overlap_2021_26']['sharpe']:+.3f}) "
        f"val={h1_1x['subs']['val']['total_return']*100:+.2f}% gross={h1_1x['avg_gross_pct']}% -> {v1}",
        flush=True,
    )
    print(
        f"  [H2 Vol25] ret={h2_1x['total_return']*100:+.2f}% SR={h2_1x['sharpe']:+.3f} DD={h2_1x['max_drawdown']*100:.2f}% "
        f"2x={h2_2x['total_return']*100:+.2f}% ov21={h2_1x['subs']['overlap_2021_26']['total_return']*100:+.2f}% (SR {h2_1x['subs']['overlap_2021_26']['sharpe']:+.3f}) "
        f"val={h2_1x['subs']['val']['total_return']*100:+.2f}% gross={h2_1x['avg_gross_pct']}% -> {v2}",
        flush=True,
    )
    print(
        f"  [EMA6_60-Vol20 10c] ov21={ema_m['total_return']*100:+.2f}% SR={ema_m['sharpe']:+.3f} DD={ema_m['max_drawdown']*100:.2f}% "
        f"val={ema_m['subs']['val']['total_return']*100:+.2f}% gross={ema_m['avg_gross_pct']}% fund={ema_m.get('funding_paid',0):+.0f}",
        flush=True,
    )
    print(f"  [WINNER] {winner} | beats_ema_any={beats_ema_any}", flush=True)

    return {
        "window": [EVAL_START, EVAL_END],
        "overlap_window": [OVERLAP_START, EVAL_END],
        "holdout_sealed": HOLDOUT,
        "H1_VOL20": {"net_1x": h1_1x, "net_2x": h1_2x},
        "H2_VOL25": {"net_1x": h2_1x, "net_2x": h2_2x},
        "diagnostics": {
            "EMA6_60_VOL20_10COIN_EXACT": ema_m,
            "BTC_ETH_DON4H_UNSCALED": uns_1x,
            "BTC_ETH_DON4H_DAILY_SYNC": dsy_1x,
            "BTC_BH_SPOT": btc_bh,
        },
        "synergy_vs_ema": synergy,
        "winner": winner,
        "beats_ema_any": beats_ema_any,
        "trials": {
            "h1": {"idea_id": "crypto-don4h-btc-eth-40-20-vol20-v1", "verdict": v1, "gates": g1},
            "h2": {"idea_id": "crypto-don4h-btc-eth-40-20-vol25-v1", "verdict": v2, "gates": g2},
        },
    }


def append_to_ledger(payload: dict[str, Any], prereg_sha: str, *, ledger_path: Path = LEDGER) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    for tkey, block in (("h1", payload["H1_VOL20"]), ("h2", payload["H2_VOL25"])):
        tr = payload["trials"][tkey]
        m1, m2 = block["net_1x"], block["net_2x"]
        dk = f"fq_crypto:{tr['idea_id']}:{prereg_sha[:12]}"
        metrics = {
            "total_return": m1["total_return"],
            "cagr": m1["cagr"],
            "sharpe": m1["sharpe"],
            "max_drawdown": m1["max_drawdown"],
            "cost2x_total_return": m2["total_return"],
            "overlap_2021_26_return": m1["subs"]["overlap_2021_26"]["total_return"],
            "overlap_2021_26_sharpe": m1["subs"]["overlap_2021_26"]["sharpe"],
            "ema_overlap_sharpe": payload["diagnostics"]["EMA6_60_VOL20_10COIN_EXACT"]["sharpe"],
            "val_return": m1["subs"]["val"]["total_return"],
            "funding_paid": m1.get("funding_paid"),
            "profit_factor": m1["trades"]["profit_factor"],
            "n_trades": m1["trades"]["n_trades"],
        }

        def _build(_k: int, previous: list[dict[str, Any]], _tr=tr, _dk=dk, _m=metrics) -> dict[str, Any]:
            if any(r.get("dedupe_key") == _dk for r in previous):
                raise RuntimeError(f"duplicate:{_dk}")
            return {
                "stage": "S1",
                "change_type": "E",
                "idea_id": _tr["idea_id"],
                "baseline_version": "ema6_60_vol20_cta_v1",
                "verdict": _tr["verdict"],
                "dedupe_key": _dk,
                "prereg": str(PREREG.relative_to(REPO)),
                "prereg_sha256": prereg_sha,
                "report": str(REPORT_MD.relative_to(REPO)),
                "metrics": _m,
            }

        try:
            written.append(evolution_ledger.append_event(ledger_path, "fq_crypto", _build))
        except RuntimeError as exc:
            if not str(exc).startswith("duplicate:"):
                raise
    return written


def _fmt_sub(sub: dict[str, Any] | None) -> str:
    return f"{sub['total_return']*100:+.1f}% ({sub['sharpe']:+.2f})" if sub else "n/a"


def write_report(payload: dict[str, Any], prereg_sha: str, path: Path) -> None:
    tr = payload["trials"]
    h1, h2 = payload["H1_VOL20"], payload["H2_VOL25"]
    dg = payload["diagnostics"]
    lines = [
        "# `BTC/ETH 4h Donchian 40/20 + Vol-Scale` vs `EMA6_60-Vol20` — S1 Report",
        "",
        f"- **Generated**: {payload['generated_at']}",
        f"- **Preregistration**: `docs/research/2026-12-25-crypto-donchian-4h-vol-s1-prereg.md` (`SHA-256: {prereg_sha}`)",
        f"- **Window**: `{payload['window'][0]}..{payload['window'][1]}` (overlap vs `EMA6_60-Vol20`: `{payload['overlap_window'][0]}..{payload['overlap_window'][1]}`, `holdout {payload['holdout_sealed']}+` **SEALED**)",
        f"- **Selected S2 Variant**: **`{payload['winner'].upper()}`** (`beats_ema_any={payload['beats_ema_any']}`)",
        "",
        "## Primary Verdicts (`fq_crypto K=72–73`)",
        f"- **H1 (`K=72`) `BTC_ETH_DON4H_40_20_VOL20`**: **`{tr['h1']['verdict']}`** — `{tr['h1']['gates']}`",
        f"- **H2 (`K=73`) `BTC_ETH_DON4H_40_20_VOL25`**: **`{tr['h2']['verdict']}`** — `{tr['h2']['gates']}`",
        "",
        "## Head-to-Head Summary (`1×` & `2×`, Real Binance Funding × `3.0`)",
        "",
        "| Arm | Full 1× Ret / CAGR / SR / DD | 2× Ret | `overlap 2021–26` / `2023–26` / `val` | Trades / PF / Avg | Gross / Funding |",
        "|---|---|---:|---|---|---|",
    ]
    def _row(lbl: str, m: dict[str, Any], ret2: str = "-") -> str:
        t, s = m["trades"], m["subs"]
        return (
            f"| `{lbl}` | {m['total_return']*100:+.2f}% / {m['cagr']*100:+.2f}% / {m['sharpe']:+.3f} / {m['max_drawdown']*100:.2f}% | "
            f"{ret2} | {_fmt_sub(s.get('overlap_2021_26'))} / {_fmt_sub(s.get('sub_2023_26'))} / {_fmt_sub(s.get('val'))} | "
            f"{t['n_trades']} / {t['profit_factor']:.2f} / {t['avg_trade_ret']*100:+.2f}% | "
            f"{m.get('avg_gross_pct', 0):.1f}% / {m.get('funding_paid', 0):+.0f} |"
        )
    lines.append(_row("H1 DON4H_VOL20 (K=72)", h1["net_1x"], f"{h1['net_2x']['total_return']*100:+.2f}%"))
    lines.append(_row("H2 DON4H_VOL25 (K=73)", h2["net_1x"], f"{h2['net_2x']['total_return']*100:+.2f}%"))
    for k in ("EMA6_60_VOL20_10COIN_EXACT", "BTC_ETH_DON4H_UNSCALED", "BTC_ETH_DON4H_DAILY_SYNC", "BTC_BH_SPOT"):
        lines.append(_row(f"diag {k}", dg[k]))
    lines.extend([
        "",
        "## Synergy (`50/50` Blend vs `EMA6_60-Vol20`, `2021-01-01..2026-05-28`)",
        f"```json\n{json.dumps(payload['synergy_vs_ema'], indent=2)}\n```",
        "",
    ])
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-ledger", action="store_true")
    parser.add_argument("--append-from-results", action="store_true")
    args = parser.parse_args()

    prereg_sha = guard_prereg()
    if args.append_from_results:
        payload = json.loads(RESULTS_JSON.read_text(encoding="utf-8"))
        assert payload["prereg_sha256"] == prereg_sha
        rows = append_to_ledger(payload, prereg_sha)
        print(f"Appended {len(rows)} ledger rows: {[(r['track'], r['K'], r['idea_id'], r['verdict']) for r in rows]}", flush=True)
        return 0

    t0 = time.time()
    payload = run_study()
    payload["generated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    payload["elapsed_s"] = round(time.time() - t0, 1)
    payload["prereg_sha256"] = prereg_sha

    RESULTS_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    write_report(payload, prereg_sha, REPORT_MD)

    if not args.no_ledger:
        rows = append_to_ledger(payload, prereg_sha)
        print(f"Appended {len(rows)} ledger rows: {[(r['track'], r['K'], r['idea_id'], r['verdict']) for r in rows]}", flush=True)
    print(f"Done in {payload['elapsed_s']}s -> {REPORT_MD.relative_to(REPO)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
