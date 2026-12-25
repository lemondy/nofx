"""Strictly PIT-causal loader & daily aggregator for downloaded AlphaPilot Parquet datasets.

Datasets consumed (free Parquet downloads under ``data/alphapilot/``):
  1. US Events:
     - ``events/1d/us/*.parquet``: ``eps_surprise``, ``dividend_ttm``,
       ``insider_buy_90d``, ``insider_sell_90d`` (already stamped next UTC day
       ``release_date + 1d 00:00 UTC`` by AlphaPilot).
     - ``earnings/us.parquet``: ``date``, ``symbol``, ``eps``, ``eps_consensus``,
       ``analysts`` (strictly shifted ``+1`` calendar day so ``date + 1d <= t``).
     - ``index_members/us.parquet``: historical constituent intervals (diagnostic).
  2. Crypto Positioning & Spot-Perp Flow:
     - ``oi/1h/crypto/*.parquet``: ``open_interest``, ``top_account_ratio``,
       ``top_position_ratio``, ``account_ratio`` aggregated to UTC day end.
     - ``spot/1h/crypto/*.parquet``: ``spot_close`` (UTC day end, scaled by 1000x
       for ``1000*USDT`` perp contracts), ``spot_volume`` & ``spot_taker_buy_volume``
       (UTC day sum, divided by 1000x for ``1000*USDT`` so USD notional is exact).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

from . import data_fetch, panel

REPO = Path(__file__).resolve().parents[2]
DEFAULT_AP_DIR = REPO / "data" / "alphapilot"

AP_CRYPTO_ALT_FIELDS: tuple[str, ...] = (
    "ap_open_interest",
    "ap_top_account_ratio",
    "ap_top_position_ratio",
    "ap_account_ratio",
    "ap_spot_close",
    "ap_spot_volume",
    "ap_spot_taker_buy_volume",
)


def _atomic_write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


def _crypto_symbol_to_ap_coin(symbol: str) -> tuple[str, float]:
    """Map Binance USDT-M symbol to AlphaPilot ``coin`` and contract price multiplier."""
    base = symbol[:-4] if symbol.endswith("USDT") else symbol
    if base.startswith("1000") and len(base) > 4:
        return base[4:], 1000.0
    return base, 1.0


def build_crypto_daily_caches(
    *,
    ap_dir: str | Path = DEFAULT_AP_DIR,
    root: str | Path = data_fetch.ROOT,
    symbols: Iterable[str] | None = None,
) -> dict[str, int]:
    """Aggregate hourly AlphaPilot ``oi/1h/crypto`` & ``spot/1h/crypto`` into compact daily JSONs."""
    ap_root = Path(ap_dir)
    root_p = Path(root)
    if symbols is None:
        sym_list = sorted(p.stem for p in (root_p / "crypto" / "daily").glob("*.json"))
    else:
        sym_list = sorted({str(s).strip().upper() for s in symbols if str(s).strip()})

    coin_to_syms: dict[str, list[tuple[str, float]]] = {}
    for sym in sym_list:
        coin, mult = _crypto_symbol_to_ap_coin(sym)
        coin_to_syms.setdefault(coin, []).append((sym, mult))
    target_coins = set(coin_to_syms.keys())

    # Collect daily aggregates per coin: field -> coin -> {date_str: value}
    daily_oi: dict[str, dict[str, dict[str, float]]] = {
        "ap_open_interest": {},
        "ap_top_account_ratio": {},
        "ap_top_position_ratio": {},
        "ap_account_ratio": {},
    }
    oi_files = sorted((ap_root / "oi" / "1h" / "crypto").glob("*.parquet"))
    for pf in oi_files:
        df = pd.read_parquet(
            pf,
            columns=["datetime", "coin", "open_interest", "top_account_ratio", "top_position_ratio", "account_ratio"],
        )
        df = df[df["coin"].isin(target_coins)]
        if df.empty:
            continue
        df = df.sort_values("datetime")
        df["date"] = pd.to_datetime(df["datetime"], utc=True).dt.strftime("%Y-%m-%d")
        grp = df.groupby(["coin", "date"], sort=False).last()
        for (coin, d_str), row in grp.iterrows():
            for dst_field, src_col in (
                ("ap_open_interest", "open_interest"),
                ("ap_top_account_ratio", "top_account_ratio"),
                ("ap_top_position_ratio", "top_position_ratio"),
                ("ap_account_ratio", "account_ratio"),
            ):
                val = row[src_col]
                if pd.notna(val):
                    fv = float(val)
                    if np.isfinite(fv) and fv > 0.0:
                        daily_oi[dst_field].setdefault(str(coin), {})[str(d_str)] = fv

    daily_spot: dict[str, dict[str, dict[str, float]]] = {
        "ap_spot_close": {},
        "ap_spot_volume": {},
        "ap_spot_taker_buy_volume": {},
    }
    spot_files = sorted((ap_root / "spot" / "1h" / "crypto").glob("*.parquet"))
    for pf in spot_files:
        df = pd.read_parquet(pf, columns=["datetime", "coin", "spot_close", "spot_volume", "spot_taker_buy_volume"])
        df = df[df["coin"].isin(target_coins)]
        if df.empty:
            continue
        df = df.sort_values("datetime")
        df["date"] = pd.to_datetime(df["datetime"], utc=True).dt.strftime("%Y-%m-%d")
        grp = df.groupby(["coin", "date"], sort=False).agg(
            spot_close=("spot_close", "last"),
            spot_volume=("spot_volume", "sum"),
            spot_taker_buy_volume=("spot_taker_buy_volume", "sum"),
        )
        for (coin, d_str), row in grp.iterrows():
            sc = row["spot_close"]
            sv = row["spot_volume"]
            stbv = row["spot_taker_buy_volume"]
            if pd.notna(sc) and np.isfinite(float(sc)) and float(sc) > 0.0:
                daily_spot["ap_spot_close"].setdefault(str(coin), {})[str(d_str)] = float(sc)
            if pd.notna(sv) and np.isfinite(float(sv)) and float(sv) >= 0.0:
                daily_spot["ap_spot_volume"].setdefault(str(coin), {})[str(d_str)] = float(sv)
            if pd.notna(stbv) and np.isfinite(float(stbv)) and float(stbv) >= 0.0:
                daily_spot["ap_spot_taker_buy_volume"].setdefault(str(coin), {})[str(d_str)] = float(stbv)

    alt_root = root_p / "crypto" / "alt_daily"
    written = {f: 0 for f in AP_CRYPTO_ALT_FIELDS}
    for coin, sym_entries in coin_to_syms.items():
        for sym, mult in sym_entries:
            for fname in ("ap_open_interest", "ap_top_account_ratio", "ap_top_position_ratio", "ap_account_ratio"):
                mp = daily_oi[fname].get(coin)
                if mp:
                    rows = [[d, v] for d, v in sorted(mp.items())]
                    _atomic_write_json(alt_root / fname / f"{sym}.json", rows)
                    written[fname] += 1
            for fname, scale in (
                ("ap_spot_close", mult),
                ("ap_spot_volume", 1.0 / mult),
                ("ap_spot_taker_buy_volume", 1.0 / mult),
            ):
                mp = daily_spot[fname].get(coin)
                if mp:
                    rows = [[d, v * scale] for d, v in sorted(mp.items())]
                    _atomic_write_json(alt_root / fname / f"{sym}.json", rows)
                    written[fname] += 1

    return {
        "oi_files": len(oi_files),
        "spot_files": len(spot_files),
        **written,
    }


def load_crypto_ap_fields(
    calendar: pd.DatetimeIndex,
    columns: pd.Index,
    *,
    root: str | Path = data_fetch.ROOT,
) -> dict[str, pd.DataFrame]:
    """Load cached daily AlphaPilot crypto fields aligned strictly to ``calendar`` and ``columns``."""
    alt_root = Path(root) / "crypto" / "alt_daily"
    out: dict[str, pd.DataFrame] = {}
    for fname in AP_CRYPTO_ALT_FIELDS:
        fdir = alt_root / fname
        if not fdir.is_dir():
            continue
        series_map = {str(s): panel._read_alt(fdir / f"{s}.json") for s in columns}
        if any(len(sr) for sr in series_map.values()):
            out[fname] = pd.DataFrame(
                {str(s): sr.reindex(calendar) for s, sr in series_map.items()},
                index=calendar,
                dtype=np.float64,
            )
    return out


def _us_symbol_aliases(columns: Iterable[str]) -> tuple[set[str], dict[str, str]]:
    """Map AlphaPilot US ticker symbols to local panel column names (e.g., BRK-B -> BRKB)."""
    inv_alias = {v: k for k, v in data_fetch.US_YAHOO_ALIAS.items()}
    ap_to_local: dict[str, str] = {}
    for col in columns:
        s = str(col)
        ap_to_local[s] = s
        if s in data_fetch.US_YAHOO_ALIAS:
            ap_to_local[data_fetch.US_YAHOO_ALIAS[s]] = s
        if s in inv_alias:
            ap_to_local[inv_alias[s]] = s
    return set(ap_to_local.keys()), ap_to_local


def load_us_ap_event_panels(
    calendar: pd.DatetimeIndex,
    columns: pd.Index,
    *,
    ap_dir: str | Path = DEFAULT_AP_DIR,
) -> dict[str, pd.DataFrame]:
    """Load strictly PIT-aligned US events (``events/1d/us`` + ``earnings/us``) onto ``(calendar, columns)``."""
    ap_root = Path(ap_dir)
    ev_dir = ap_root / "events" / "1d" / "us"
    if not ev_dir.is_dir():
        return {}
    ev_files = sorted(ev_dir.glob("*.parquet"))
    if not ev_files:
        return {}

    target_ap, ap_to_local = _us_symbol_aliases(columns)
    parts: list[pd.DataFrame] = []
    for pf in ev_files:
        df = pd.read_parquet(
            pf,
            columns=["datetime", "coin", "eps_surprise", "dividend_ttm", "insider_buy_90d", "insider_sell_90d"],
        )
        df = df[df["coin"].isin(target_ap)]
        if not df.empty:
            parts.append(df)
    if not parts:
        return {}

    ev = pd.concat(parts, ignore_index=True)
    ev["sym"] = ev["coin"].map(ap_to_local)
    ev["date"] = pd.to_datetime(ev["datetime"]).dt.tz_localize(None).dt.normalize()
    ev = ev.sort_values("date").drop_duplicates(subset=["date", "sym"], keep="last")

    cal_norm = pd.DatetimeIndex(pd.to_datetime(calendar).tz_localize(None).normalize())
    union_idx = cal_norm.union(pd.DatetimeIndex(ev["date"].unique())).sort_values()

    raw_panels: dict[str, pd.DataFrame] = {}
    for col in ("eps_surprise", "dividend_ttm", "insider_buy_90d", "insider_sell_90d"):
        piv = ev.pivot(index="date", columns="sym", values=col)
        piv = piv.reindex(index=union_idx, columns=columns).astype(np.float64)
        # Forward-fill strictly causally across trading calendar (cap staleness at 120 trading days for events)
        filled = piv.ffill().reindex(cal_norm)
        filled.index = calendar
        raw_panels[col] = filled

    # Compute strictly causal trading days since last PIT earnings release (date + 1d <= t)
    ea_path = ap_root / "earnings" / "us.parquet"
    earn_event_mask = pd.DataFrame(False, index=cal_norm, columns=columns)
    if ea_path.is_file():
        ea = pd.read_parquet(ea_path, columns=["date", "symbol", "eps"])
        ea = ea[ea["symbol"].isin(target_ap) & ea["eps"].notna()]
        if not ea.empty:
            ea = ea.copy()
            ea["sym"] = ea["symbol"].map(ap_to_local)
            # Strictly shift +1 calendar day to guarantee post-close releases are available next day
            ea["avail_date"] = pd.to_datetime(ea["date"]).dt.tz_localize(None).dt.normalize() + pd.Timedelta(days=1)
            cal_arr = cal_norm.to_numpy()
            for sym, grp in ea.groupby("sym"):
                if sym not in earn_event_mask.columns:
                    continue
                pos = np.searchsorted(cal_arr, grp["avail_date"].to_numpy(), side="left")
                pos = pos[(pos >= 0) & (pos < len(cal_arr))]
                if len(pos):
                    earn_event_mask.iloc[np.unique(pos), earn_event_mask.columns.get_loc(sym)] = True

    # Fallback: also mark days where eps_surprise changed value causally
    surp = raw_panels["eps_surprise"].copy()
    surp.index = cal_norm
    surp_changed = surp.notna() & (surp.ne(surp.shift(1)))
    any_earn = earn_event_mask | surp_changed

    day_idx = np.arange(len(cal_norm), dtype=np.float64)[:, None]
    last_earn_idx = np.where(any_earn.to_numpy(dtype=bool), day_idx, np.nan)
    last_earn_df = pd.DataFrame(last_earn_idx, index=cal_norm, columns=columns).ffill()
    age_days = pd.DataFrame(day_idx - last_earn_df.to_numpy(), index=cal_norm, columns=columns)
    age_days = age_days.where(age_days >= 0.0)
    age_days.index = calendar

    # Mask eps_surprise stale > 120 trading days as NaN
    raw_panels["eps_surprise"] = raw_panels["eps_surprise"].where(age_days.le(120.0))
    raw_panels["days_since_earnings"] = age_days
    return raw_panels


def us_index_membership_diagnostic(
    columns: Iterable[str],
    val_start: str,
    val_end: str,
    *,
    ap_dir: str | Path = DEFAULT_AP_DIR,
) -> dict[str, object]:
    """Non-K diagnostic: quantify historical S&P 500 membership overlap for US panel symbols."""
    im_path = Path(ap_dir) / "index_members" / "us.parquet"
    if not im_path.is_file():
        return {"available": False}
    im = pd.read_parquet(im_path)
    sp = im[im["index"] == "sp500"].copy()
    sp["start"] = pd.to_datetime(sp["start"]).dt.normalize()
    sp["end"] = pd.to_datetime(sp["end"]).dt.normalize()
    vs = pd.Timestamp(val_start)
    ve = pd.Timestamp(val_end)

    inv_alias = {v: k for k, v in data_fetch.US_YAHOO_ALIAS.items()}
    sp["local_sym"] = sp["symbol"].map(lambda s: inv_alias.get(str(s), str(s)))

    active_val = sp[(sp["start"] <= ve) & (sp["end"].isna() | (sp["end"] >= vs))]
    active_set = set(active_val["local_sym"].unique())
    ever_set = set(sp["local_sym"].unique())
    col_set = {str(c) for c in columns}
    in_active = col_set & active_set
    delisted_or_removed = active_set - col_set
    return {
        "available": True,
        "val_window": [val_start, val_end],
        "panel_symbols": len(col_set),
        "sp500_active_in_val": len(active_set),
        "panel_in_sp500_active_val": len(in_active),
        "panel_ever_sp500": len(col_set & ever_set),
        "sp500_active_missing_from_panel": len(delisted_or_removed),
        "missing_sample": sorted(delisted_or_removed)[:15],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Aggregate AlphaPilot crypto OI/spot parquets to daily JSON caches")
    ap.add_argument("--ap-dir", default=str(DEFAULT_AP_DIR))
    ap.add_argument("--root", default=str(data_fetch.ROOT))
    args = ap.parse_args()
    res = build_crypto_daily_caches(ap_dir=args.ap_dir, root=args.root)
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
