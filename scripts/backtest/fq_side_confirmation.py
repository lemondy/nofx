"""Offline, frozen 2026-11-29 crypto H1 confirmation of H3 boundary seats."""
import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.backtest import fq_crypto_yaml_s1_study as study
from scripts.backtest import nt_engine
from scripts.factor_mining import ensemble, panel

PREREG = Path("docs/research/2026-11-29-fq-crypto-side-confirm-prereg.md")
PREREG_HASH = "706488222aa313b134f99d6ec57b18169c437ef5e4b99b7d83b30b7e6dc8af16"
SPLITS = [("2025-06-01", "2026-05-25"), ("2026-06-01", "2026-11-26")]
SEEDS = range(20261129, 20261149)
SIDES = {"long": 1, "short": -1}


def verify_inputs(root):
    raw = PREREG.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == PREREG_HASH
    for pattern in ("zoo.json", "ensemble.json", "live_scores.json", "daily/*.json", "alt_daily/**/*.json"):
        digest = hashlib.sha256()
        for path in sorted(root.glob(pattern)):
            digest.update(str(path.relative_to(root)).encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
        assert digest.hexdigest().encode() in raw, pattern


def score_panels(root, panels):
    factors = json.loads((root / "zoo.json").read_bytes())["factors"]
    horizons = json.loads((root / "ensemble.json").read_bytes())["horizons"]
    live = json.loads((root / "live_scores.json").read_bytes())
    scores = {}
    for h in (1, 3):
        active = [f for f in factors if f["horizon"] == h and f["id"] in horizons[str(h)]["factor_ids"]
                  and f.get("forward", {}).get("verdict") != "failed"]
        scores[h] = ensemble.ensemble_scores(active, panels)
        latest = scores[h].loc[live["as_of"]].dropna()
        expected = live["horizons"][str(h)]["scores"]
        assert set(latest.index) == set(expected)
        assert max(abs(z - expected[s]["z"]) for s, z in latest.items()) <= 0.000051
    return scores


def match_seats(sign, weights, pct, fast, vol, short_ok):
    # Put the weakest three incumbents in best-to-worst matching order.
    strength = lambda s: (-sign * pct[s], s)
    held = sorted((s for s, w in weights.items() if sign*w > 0), key=strength)
    eligible = [s for s in pct if s not in weights and sign*(pct[s] - .5) > 0
                and s in fast and s in vol and (sign == 1 or s in short_ok)]
    remaining = sorted(eligible, key=strength)[:6]
    pairs = []
    for incumbent in held[-3:]:
        if incumbent not in fast or incumbent not in vol or not remaining:
            continue
        alternate = min(remaining, key=lambda s: (abs(math.log(vol[s]/vol[incumbent])), s))
        remaining.remove(alternate)
        pairs.append((incumbent, alternate, sign*(fast[alternate]-fast[incumbent]) > 0))
    return pairs


def substitute(weights, pairs):
    result = weights.copy()
    for incumbent, alternate, _ in pairs:
        result[alternate] = result.pop(incumbent)
    return result


def targets_for_split(panels, scores, regimes, dates, rngs):
    rows = {}
    counts = {s: [] for s in SIDES}
    close = panels.fields["close"]
    ret7 = close.pct_change(7, fill_method=None)
    vol30 = close.pct_change(fill_method=None).rolling(30).std()
    history = close.notna().cumsum()
    for date in dates[::3]:
        tgt = study._target_from_scores(panels, scores[3].loc[date], date)
        if tgt["status"] != "ok":
            continue
        weights = study.squeeze._apply_go_regime_tilt(tgt, regime=regimes[date.date()],
                                                      close_slice=close.loc[:date], date=date)
        pct = tgt["pct"]
        changes = {"base": weights}
        fast = scores[1].loc[date].dropna().to_dict()
        vol = vol30.loc[date].where(vol30.loc[date] > 0).dropna().to_dict()
        ret = ret7.loc[date, list(pct)]
        short_ok = set(ret.index[(ret.lt(ret.quantile(.9)) | ret.isna()) &
                                 history.loc[date, ret.index].ge(90)]) - set(tgt["excluded"])
        for side, sign in SIDES.items():
            pairs = match_seats(sign, weights, pct, fast, vol, short_ok)
            selected = [p for p in pairs if p[2]]
            counts[side].append(len(selected))
            changes[side] = substitute(weights, selected)
            changes[side+"_only"] = {s: w for s, w in weights.items() if sign*w > 0}
            for seed in SEEDS:
                indices = rngs[side, seed].choice(len(pairs), size=len(selected), replace=False)
                changes[f"{side}_{seed}"] = substitute(weights, [pairs[i] for i in indices])
        for name, w in changes.items():
            if not name.endswith("_only"):
                assert sorted(w.values()) == sorted(weights.values())
            rows.setdefault(name, {})[date] = w
    return {k: study._targets_frame(v, sorted(v), close.columns) for k,v in rows.items()}, counts


def run(root, out):
    verify_inputs(root / "crypto")
    p = panel.load_panels("crypto", root=root)
    z = score_panels(root / "crypto", p)
    frames = study.frames_from_panels(p)
    carry = study.ltw._build_crypto_carry(p)
    regimes = study.squeeze.compute_btc_regimes(frames["BTCUSDT"])
    date = pd.Timestamp("2026-11-27")
    current = study._target_from_scores(p, z[3].loc[date], date)
    w = study.squeeze._apply_go_regime_tilt(current, regime=regimes[date.date()],
                                           close_slice=p.fields["close"].loc[:date], date=date)
    assert {s[:-4] for s,x in w.items() if x > 0} == set("TRUMP HBAR SOL DOT PENGU AAVE BERA ETH FIL APT".split())
    assert {s[:-4] for s,x in w.items() if x < 0} == set("PROM ERA ICNT INJ ETHFI NEAR ZRO QNT PUMP UNI 1000PEPE XPL STRK ARB ICP ENA".split())
    result = {"s0": w, "splits": SPLITS, "summaries": {}, "changes": [], "paired": {}, "placebo": {}}
    rngs = {(side, seed): np.random.default_rng(seed) for side in SIDES for seed in SEEDS}
    curves = {}
    for first,last in SPLITS:
        dates = pd.date_range(first,last)
        targets, counts = targets_for_split(p, z, regimes, dates, rngs)
        result["changes"].append({s: dict(anchors=len(x), swaps=sum(x), changed=sum(n>0 for n in x)) for s,x in counts.items()})
        sub = {s: f.loc[first:last] for s,f in frames.items() if not f.loc[first:last].empty}
        with nt_engine.PortfolioEngineSession(sub, market="crypto", execution="next_open", initial_capital=100000.,
                                              commission=.0005, slippage=.0003, carry=carry, periods_per_year=365) as session:
            for i,(name,t) in enumerate(targets.items()):
                bt = session.run(t, risk_overlay=nt_engine.PortfolioRiskOverlay(long_stop_pct=.2,short_stop_pct=.2),
                                 compute_full_metrics=False)
                eq = bt["equity"].reindex(dates.tz_localize("UTC"))
                assert eq.notna().all() and (eq>0).all() and not bt["bankrupt"], name
                returns = eq.pct_change().dropna()
                curves.setdefault(name, []).append(returns)
                if name in ("base","long","short","long_only","short_only"):
                    metrics = nt_engine.compute_metrics(eq, periods_per_year=365, initial_capital=100000.)
                    result["summaries"].setdefault(name, []).append(dict(metrics=metrics, commission=bt["commission"],
                        funding=bt["carry"], fills=bt["fill_count"], stops=bt["risk_stats"]["stop_loss_count"]))
                if i%10==0: print(first,i,name,flush=True)
    for side in SIDES:
        pair = study.paired_statistics(*curves[side], *curves["base"])
        result["paired"][side] = {k:v for k,v in pair.items() if k!="weekly"}
        result["placebo"][side] = [float(pd.concat(curves[f"{side}_{seed}"]).sub(pd.concat(curves["base"])).mean()*1e4) for seed in SEEDS]
    for name in result["summaries"]:
        rets=pd.concat(curves[name])
        eq=pd.concat([pd.Series([100000.],index=[rets.index.min()-pd.Timedelta(days=1)]),100000.*(1+rets).cumprod()])
        result["summaries"][name].append(dict(combined=nt_engine.compute_metrics(eq,periods_per_year=365,initial_capital=100000.)))
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")


def record_results(path):
    result = json.loads(path.read_bytes())
    for side in SIDES:
        idea = f"fq-crypto-{side}-h1-boundary-confirm-v1"
        pair = result["paired"][side]
        draws = result["placebo"][side]
        if len(draws) != len(SEEDS):
            raise ValueError("Incomplete placebo distribution")
        percentile = sum(x < pair["mean_delta_daily_bps"] for x in draws) / len(draws)

        def build(k, previous):
            if any(r.get("idea_id") == idea for r in previous):
                raise ValueError(f"Experiment already recorded: {idea}")
            threshold = study.incremental_filter.z_threshold(k)
            passed = (min(pair["val_delta_raw"], pair["ho_delta_raw"]) > 0
                      and pair["z_week"] >= 1 and percentile >= .90)
            verdict = "fail"
            if passed:
                verdict = "strong" if pair["z_week"] >= threshold else "screen_pass"
            return dict(idea_id=idea, stage="S1", change_type="E",
                        baseline_version="20261129_H3_regime_3day_S20", verdict=verdict,
                        prereg_path=str(PREREG), prereg_sha256=PREREG_HASH,
                        engine=f"nautilus_trader {nt_engine.nt_version()}",
                        delta=pair["mean_delta_raw"], z=pair["z_week"], z_nw3=pair["z_nw3"],
                        val_delta=pair["val_delta_raw"], holdout_delta=pair["ho_delta_raw"],
                        n_days=pair["n_days"], placebo_n=len(draws), placebo_pct=percentile,
                        z_threshold=threshold, result_sha256=hashlib.sha256(path.read_bytes()).hexdigest())

        prior = study.evolution_ledger.read_rows(study.LEDGER)
        if any(r.get("idea_id") == idea for r in prior):
            continue
        row = study.evolution_ledger.append_event(study.LEDGER, "fq_crypto", build)
        print(side, row["K"], row["verdict"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path("data/factor_mining"))
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--record", action="store_true", help="Append the completed arms to the local research ledger")
    args = parser.parse_args()
    run(args.root, args.out)
    if args.record:
        record_results(args.out)
