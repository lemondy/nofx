"""Point-in-time US macro & cross-asset data fetcher and causal aligner.

Fetches official US macro series from FRED public CSV endpoints (no API key
required) and daily market-priced cross-asset series from Yahoo Chart API,
saving each series to ``<root>/us/macro/<SERIES_ID>.json`` as ascending
``[[YYYY-MM-DD, float], ...]`` rows.

Strict PIT Causality Rules (zero lookahead):
- Market-close Yahoo series (^VIX, ^TNX, ^IRX, DX-Y.NYB, HYG, LQD, CL=F, GC=F):
  known at US market close on observation date d -> available_date = d.
- Daily FRED series (DFF, DGS2, DGS10, T10Y2Y, DFII10, T10YIE, BAMLH0A0HYM2):
  often published after close or next morning -> conservative +1 calendar day
  buffer (available_date = d + 1 day) before forward-filling to trading days.
- Weekly FRED series (ICSA, week ending Saturday, released Thursday 08:30 ET):
  available_date = d + 6 calendar days (Friday, conservative +1d buffer).
- Monthly FRED employment series (UNRATE, EMRATIO, PAYEMS, stamped YYYY-MM-01,
  released first Friday of month M+1):
  available_date = first day of month M+1 + 9 calendar days (>= 10th of M+1).
- Monthly FRED inflation series (CPIAUCSL, stamped YYYY-MM-01, released mid
  month M+1):
  available_date = first day of month M+1 + 17 calendar days (>= 18th of M+1).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess
import time
from typing import Any

import numpy as np
import pandas as pd

from . import data_fetch, store

MACRO_START = "2010-01-01"

# FRED public CSV series: id -> (frequency, pit_rule, description)
FRED_SERIES: dict[str, dict[str, str]] = {
    # Policy rate & Treasury yield curve
    "DFF": {"freq": "daily", "pit": "daily_t1", "desc": "Effective Federal Funds Rate"},
    "DGS2": {"freq": "daily", "pit": "daily_t1", "desc": "2-Year Treasury Yield"},
    "DGS10": {"freq": "daily", "pit": "daily_t1", "desc": "10-Year Treasury Yield"},
    "T10Y2Y": {"freq": "daily", "pit": "daily_t1", "desc": "10Y-2Y Treasury Yield Spread"},
    "DFII10": {"freq": "daily", "pit": "daily_t1", "desc": "10-Year TIPS Real Yield"},
    "T10YIE": {"freq": "daily", "pit": "daily_t1", "desc": "10-Year Breakeven Inflation"},
    # Volatility & credit stress
    "VIXCLS": {"freq": "daily", "pit": "daily_t1", "desc": "CBOE Volatility Index (VIX)"},
    "BAMLH0A0HYM2": {"freq": "daily", "pit": "daily_t1", "desc": "ICE BofA US High Yield OAS"},
    # Labor market & inflation (strictly PIT release-lagged)
    "UNRATE": {"freq": "monthly", "pit": "monthly_emp", "desc": "US Unemployment Rate"},
    "EMRATIO": {"freq": "monthly", "pit": "monthly_emp", "desc": "US Employment-Population Ratio"},
    "PAYEMS": {"freq": "monthly", "pit": "monthly_emp", "desc": "US Total Nonfarm Payrolls"},
    "ICSA": {"freq": "weekly", "pit": "weekly_thu", "desc": "US Initial Jobless Claims"},
    "CPIAUCSL": {"freq": "monthly", "pit": "monthly_cpi", "desc": "US CPI All Urban Consumers"},
}

# Yahoo Chart API market-priced daily cross-asset series: local_id -> yahoo_symbol
YAHOO_MACRO_SERIES: dict[str, dict[str, str]] = {
    "DXY": {"yahoo": "UUP", "pit": "close_t", "desc": "US Dollar Index ETF (UUP)"},
    "HYG": {"yahoo": "HYG", "pit": "close_t", "desc": "High Yield Corporate Bond ETF"},
    "LQD": {"yahoo": "LQD", "pit": "close_t", "desc": "Investment Grade Corporate Bond ETF"},
    "WTI": {"yahoo": "CL=F", "pit": "close_t", "desc": "WTI Crude Oil Futures"},
    "GOLD": {"yahoo": "GC=F", "pit": "close_t", "desc": "Gold Futures"},
}

ALL_MACRO_IDS = tuple(FRED_SERIES.keys()) + tuple(YAHOO_MACRO_SERIES.keys())


def macro_dir(root: str | Path = data_fetch.ROOT) -> Path:
    return Path(root) / "us" / "macro"


def _parse_fred_csv(text: str) -> list[list[Any]]:
    rows: list[list[Any]] = []
    for line in text.splitlines()[1:]:
        parts = line.strip().split(",")
        if len(parts) < 2:
            continue
        date_s, val_s = parts[0].strip(), parts[1].strip()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_s) or not val_s or val_s == ".":
            continue
        try:
            val = float(val_s)
        except ValueError:
            continue
        if np.isfinite(val):
            rows.append([date_s, val])
    rows.sort(key=lambda r: r[0])
    return rows


def _curl_fred_csv(series_id: str, start: str = MACRO_START, timeout: int = 45, proxy: str | None = None) -> list[list[Any]]:
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}&cosd={start}"
    cmd = ["curl", "-sSL", "--max-time", str(timeout), "--retry", "2", "--retry-delay", "2"]
    if proxy:
        cmd.extend(["--proxy", proxy])
    cmd.append(url)
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 15)
    if proc.returncode != 0 or not proc.stdout.strip():
        raise RuntimeError(f"curl failed ({proc.returncode}): {proc.stderr.strip()[:200]}")
    if not proc.stdout.startswith("observation_date,") and not proc.stdout.startswith("DATE,"):
        raise RuntimeError(f"unexpected FRED response for {series_id}: {proc.stdout[:120]!r}")
    return _parse_fred_csv(proc.stdout)


def _fetch_fred_series(series_id: str, start: str = MACRO_START, timeout: int = 45) -> list[list[Any]]:
    proxies = data_fetch._proxy_list(os.environ.get("FM_MACRO_PROXY", ""))
    candidates: list[str | None] = [None] + proxies
    last_err: Exception | None = None
    for prx in candidates:
        try:
            return _curl_fred_csv(series_id, start=start, timeout=timeout, proxy=prx)
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"FRED fetch failed for {series_id}: {last_err}")


def _fetch_yahoo_series(yahoo_sym: str, http: data_fetch.Http, years: int = 17) -> list[list[Any]]:
    bars = data_fetch._yahoo_rows(http, yahoo_sym, years=years, require_equity=False)
    # Each bar is [date, open, high, low, close, volume, vwap]; keep [date, close]
    out: list[list[Any]] = []
    for row in bars:
        if len(row) >= 5 and isinstance(row[0], str) and np.isfinite(float(row[4])):
            out.append([row[0], float(row[4])])
    out.sort(key=lambda r: r[0])
    return out


def _merge_rows(existing: list[list[Any]], fresh: list[list[Any]]) -> list[list[Any]]:
    merged: dict[str, float] = {}
    for src in (existing, fresh):
        for row in src:
            if isinstance(row, list) and len(row) >= 2 and isinstance(row[0], str):
                try:
                    v = float(row[1])
                except (TypeError, ValueError):
                    continue
                if np.isfinite(v):
                    merged[row[0]] = v
    return [[d, merged[d]] for d in sorted(merged)]


def _read_macro_file(path: Path) -> list[list[Any]]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, list) else []
    except (OSError, ValueError):
        return []


def fetch_us_macro(
    root: str | Path = data_fetch.ROOT,
    *,
    include_fred: bool = True,
    include_yahoo: bool = True,
    fred_timeout: int = 45,
    spacing: float = 0.8,
) -> dict[str, Any]:
    """Fetch/update US macro & cross-asset series into ``<root>/us/macro/``."""
    out_dir = macro_dir(root)
    out_dir.mkdir(parents=True, exist_ok=True)
    now_dt = dt.datetime.now(dt.timezone.utc)
    end_ms = int(now_dt.timestamp() * 1000)
    start_ms = int(dt.datetime.fromisoformat(MACRO_START).replace(tzinfo=dt.timezone.utc).timestamp() * 1000)

    ok_ids: list[str] = []
    errors: dict[str, str] = {}

    if include_yahoo:
        http = data_fetch.Http(spacing=0.25)
        for sid, spec in YAHOO_MACRO_SERIES.items():
            path = out_dir / f"{sid}.json"
            existing = _read_macro_file(path)
            try:
                fresh = _fetch_yahoo_series(spec["yahoo"], http)
                if fresh:
                    merged = _merge_rows(existing, fresh)
                    store.write_json(path, merged)
                    ok_ids.append(sid)
                else:
                    errors[sid] = "empty yahoo response"
            except Exception as exc:
                errors[sid] = str(exc)

    if include_fred:
        for sid in FRED_SERIES:
            path = out_dir / f"{sid}.json"
            existing = _read_macro_file(path)
            try:
                fresh = _fetch_fred_series(sid, start=MACRO_START, timeout=fred_timeout)
                if fresh:
                    merged = _merge_rows(existing, fresh)
                    store.write_json(path, merged)
                    ok_ids.append(sid)
                else:
                    errors[sid] = "empty fred response"
            except Exception as exc:
                errors[sid] = str(exc)
            if spacing > 0:
                time.sleep(spacing)

    summary = {
        "updated_at": now_dt.isoformat(),
        "ok": sorted(ok_ids),
        "ok_count": len(ok_ids),
        "total": (len(FRED_SERIES) if include_fred else 0) + (len(YAHOO_MACRO_SERIES) if include_yahoo else 0),
        "errors": errors,
    }
    store.write_json(out_dir / "meta.json", summary)
    return summary


def _pit_available_date(obs_date: pd.Timestamp, pit_rule: str) -> pd.Timestamp:
    if pit_rule == "close_t":
        return obs_date
    if pit_rule == "daily_t1":
        return obs_date + dt.timedelta(days=1)
    if pit_rule == "weekly_thu":
        return obs_date + dt.timedelta(days=6)
    if pit_rule == "monthly_emp":
        next_month = (obs_date + pd.offsets.MonthBegin(1)).normalize()
        return next_month + dt.timedelta(days=9)
    if pit_rule == "monthly_cpi":
        next_month = (obs_date + pd.offsets.MonthBegin(1)).normalize()
        return next_month + dt.timedelta(days=17)
    raise ValueError(f"unknown pit_rule: {pit_rule}")


def align_series_pit(
    rows: list[list[Any]],
    calendar: pd.DatetimeIndex,
    pit_rule: str,
) -> pd.Series:
    """Strictly causal PIT alignment onto ``calendar`` via backward-only as-of mapping."""
    if not rows or len(calendar) == 0:
        return pd.Series(np.nan, index=calendar, dtype=np.float64)
    avail: dict[pd.Timestamp, float] = {}
    for row in rows:
        if not isinstance(row, list) or len(row) < 2:
            continue
        try:
            d = pd.Timestamp(row[0]).normalize()
            v = float(row[1])
        except (TypeError, ValueError):
            continue
        if not np.isfinite(v):
            continue
        ad = _pit_available_date(d, pit_rule)
        # Later observation with same available date overwrites earlier one
        avail[ad] = v
    if not avail:
        return pd.Series(np.nan, index=calendar, dtype=np.float64)
    sr = pd.Series(avail, dtype=np.float64).sort_index()
    src_dates = sr.index.to_numpy()
    cal_dates = pd.DatetimeIndex(calendar).normalize().to_numpy()
    pos = np.searchsorted(src_dates, cal_dates, side="right") - 1
    vals = np.where(pos >= 0, sr.to_numpy()[np.maximum(pos, 0)], np.nan)
    return pd.Series(vals, index=calendar, dtype=np.float64)


def load_us_macro_panel(
    calendar: pd.DatetimeIndex,
    root: str | Path = data_fetch.ROOT,
) -> pd.DataFrame:
    """Load all available US macro & cross-asset series strictly PIT-aligned to ``calendar``."""
    base = macro_dir(root)
    cols: dict[str, pd.Series] = {}
    for sid, spec in FRED_SERIES.items():
        rows = _read_macro_file(base / f"{sid}.json")
        if rows:
            cols[sid] = align_series_pit(rows, calendar, spec["pit"])
    for sid, spec in YAHOO_MACRO_SERIES.items():
        rows = _read_macro_file(base / f"{sid}.json")
        if rows:
            cols[sid] = align_series_pit(rows, calendar, spec["pit"])
    if not cols:
        return pd.DataFrame(index=calendar, dtype=np.float64)
    return pd.DataFrame(cols, index=calendar, dtype=np.float64)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch US macro & cross-asset series (FRED + Yahoo)")
    parser.add_argument("--root", default=str(data_fetch.ROOT))
    parser.add_argument("--fred-only", action="store_true")
    parser.add_argument("--yahoo-only", action="store_true")
    parser.add_argument("--fred-timeout", type=int, default=45)
    args = parser.parse_args(argv)
    res = fetch_us_macro(
        root=args.root,
        include_fred=not args.yahoo_only,
        include_yahoo=not args.fred_only,
        fred_timeout=args.fred_timeout,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok_count"] > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
