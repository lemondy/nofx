"""Causal daily crypto microstructure data (taker_buy_volume, taker_buy_quote_volume, trade_count).

Reads historical 1d bars from the local LAN NAS MariaDB ``nofx.crypto_klines``
(``market='binance_um'``, ``interval='1d'``) and caches them under:
  ``<root>/crypto/alt_daily/<field>/<SYMBOL>.json``
as ascending ``[[YYYY-MM-DD, float], ...]`` rows.

Causality: Day-t UTC 1d kline closes at 23:59:59.999 UTC of day t, identical to
daily OHLCV close/volume. No forward-looking values are ever stored.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

from . import data_fetch, panel

MICRO_FIELDS: tuple[tuple[str, str], ...] = (
    ("taker_buy_volume", "taker_buy_volume"),
    ("taker_buy_quote_volume", "taker_buy_quote_volume"),
    ("trade_count", "count"),
)


def _atomic_write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


def sync_from_nas(
    *,
    root: str | Path = data_fetch.ROOT,
    symbols: Iterable[str] | None = None,
) -> dict[str, int]:
    """Export 1d taker_buy_volume, taker_buy_quote_volume, and trade_count from NAS MariaDB."""
    from scripts.backtest.nas_klines import ReadOnlyMysqlClient

    root_p = Path(root)
    daily_dir = root_p / "crypto" / "daily"
    if symbols is None:
        sym_list = sorted(p.stem for p in daily_dir.glob("*.json"))
    else:
        sym_list = sorted({str(s).strip().upper() for s in symbols if str(s).strip()})

    alt_root = root_p / "crypto" / "alt_daily"
    written_syms = 0
    total_rows = 0

    with ReadOnlyMysqlClient() as cli:
        for sym in sym_list:
            _, rows = cli.query(
                "SELECT open_time, taker_buy_volume, taker_buy_quote_volume, `count` "
                "FROM crypto_klines "
                f"WHERE market='binance_um' AND symbol='{sym}' AND `interval`='1d' "
                "ORDER BY open_time ASC"
            )
            if not rows:
                continue
            by_field: dict[str, list[list[object]]] = {name: [] for name, _ in MICRO_FIELDS}
            for open_time, tbv, tbqv, cnt in rows:
                if open_time is None:
                    continue
                d_str = dt.datetime.fromtimestamp(int(open_time) / 1000.0, tz=dt.timezone.utc).strftime("%Y-%m-%d")
                vals = (tbv, tbqv, cnt)
                for (fname, _), raw_v in zip(MICRO_FIELDS, vals):
                    if raw_v is None:
                        continue
                    try:
                        fv = float(raw_v)
                    except (TypeError, ValueError):
                        continue
                    if np.isfinite(fv) and fv >= 0.0:
                        by_field[fname].append([d_str, fv])
            for fname, _ in MICRO_FIELDS:
                if by_field[fname]:
                    _atomic_write_json(alt_root / fname / f"{sym}.json", by_field[fname])
            written_syms += 1
            total_rows += len(rows)

    return {"symbols_requested": len(sym_list), "symbols_written": written_syms, "total_rows": total_rows}


def load_crypto_microstructure_fields(
    calendar: pd.DatetimeIndex,
    columns: pd.Index,
    *,
    root: str | Path = data_fetch.ROOT,
) -> dict[str, pd.DataFrame]:
    """Load cached daily microstructure fields aligned strictly to ``calendar`` and ``columns``."""
    alt_root = Path(root) / "crypto" / "alt_daily"
    out: dict[str, pd.DataFrame] = {}
    for fname, _ in MICRO_FIELDS:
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


def main() -> int:
    ap = argparse.ArgumentParser(description="Sync daily crypto microstructure fields from NAS MariaDB")
    ap.add_argument("--root", default=str(data_fetch.ROOT))
    args = ap.parse_args()
    res = sync_from_nas(root=args.root)
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
