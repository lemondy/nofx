"""Prospective, read-only long-seat experiment. No private exchange client."""
import argparse
from datetime import datetime, timezone
import fcntl
import json
import logging
import math
import os
from pathlib import Path
import sqlite3
import time
import tempfile

DEFAULT_ROOT = Path("data/factor_mining/crypto")
DEFAULT_STORE = Path("data/research/fq_long_shadow.sqlite")
WINDOW = 120
PAIR_SKEW = 15


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS signals (
        trader TEXT, as_of TEXT, state TEXT NOT NULL, payload TEXT NOT NULL,
        PRIMARY KEY (trader, as_of))""")


def save(db, trader, event):
    with db:
        db.execute("INSERT OR REPLACE INTO signals VALUES (?, ?, ?, ?)",
                   (trader, event["as_of"], event["status"], json.dumps(event, allow_nan=False)))


def prepare(event, target, account, select):
    a = account()
    evidence = {}
    seats = select(target, a["tilt"], evidence=evidence)
    available = a["available_notional"]
    if available is None or not math.isfinite(available) or available < 0:
        raise ValueError("missing available notional")
    fee = a.get("taker_fee_rate", .0005)
    if not 0 <= fee < .01:
        raise ValueError("invalid fee rate")
    total_weight = sum(s["weight"] for s in seats)
    if total_weight <= 0 or any(not 0 < s["weight"] <= 1 for s in seats):
        raise ValueError("no valid long seats")
    # Budget the seats once. The competing baskets are mutually exclusive.
    last_full = a.get("last_as_of")
    age = (datetime.fromisoformat(target["as_of"]) - datetime.fromisoformat(last_full)).days if last_full else None
    if age is None:
        cycle = "unknown"
    elif age == 0:
        cycle = "already_rebalanced_as_of"
    else:
        cycle = "full_due" if age >= 3 else "between_full_rebalances"
    fraction = 1 / target["horizon"] if cycle == "between_full_rebalances" else 1.
    cap = min(a["equity"] * a["capital_fraction"] * fraction,
              available / (1 + a.get("leverage", 1) * fee) / total_weight)
    event.update(account=a, fee_rate=fee, cycle=cycle, sizing_fraction=fraction, evidence=evidence, seats=[
        dict(s, budget_usdt=cap*s["weight"], legs={
            role: {"symbol": s[role]} for role in ("original", "alternate") if s[role]
        }) for s in seats
    ])


def observe(seat, phase, event, market, clock):
    """Publish the pair together. A retry never mixes an old and a fresh book."""
    cutoff = event["published_at"] if phase == "entry" else event["due_at"]
    legs = seat["legs"]
    if clock() > cutoff + WINDOW:
        seat[phase + "_state"] = "missed"
        return
    quotes = {}
    for role, leg in legs.items():
        if phase == "entry":
            minimum = event["account"]["min_order"]
            if seat["budget_usdt"] < minimum:
                quote = dict(status="blocked", reason="seat_budget_below_minimum",
                             qty=0., notional=0., observed_at=clock())
            else:
                quote = market.entry(leg["symbol"], seat["budget_usdt"], minimum)
        elif leg["entry"]["status"] == "filled":
            quote = market.exit(leg["symbol"], leg["entry"]["qty"])
        else:
            continue
        quotes[role] = quote
    times = [q["observed_at"] for q in quotes.values()]
    if times and (max(times) > cutoff + WINDOW or min(times) < cutoff or max(times)-min(times) > PAIR_SKEW):
        raise ValueError(f"{phase} quotes outside paired observation window")
    if phase == "exit" and any(q["status"] != "filled" for q in quotes.values()):
        raise ValueError("full depth exit unavailable: " + str(quotes))
    for role, quote in quotes.items():
        legs[role][phase] = quote
    seat[phase + "_state"] = "observed"
    seat.pop("error", None)


def settle(seat, event, market):
    for leg in seat["legs"].values():
        if "net_usdt" in leg:
            continue
        entry = leg["entry"]
        if entry["status"] == "blocked":
            leg.update(net_usdt=0., fees_usdt=0., funding_paid_usdt=0.)
            continue
        exit_quote = leg["exit"]
        funding = market.funding(leg["symbol"], entry["observed_at"],
                                 exit_quote["observed_at"], entry["qty"])
        fees = (entry["notional"] + exit_quote["notional"]) * event["fee_rate"]
        leg.update(funding_paid_usdt=funding, fees_usdt=fees,
                   net_usdt=exit_quote["notional"] - entry["notional"] - fees - funding)
    original = seat["legs"]["original"]["net_usdt"]
    alternate = seat["legs"].get("alternate", {}).get("net_usdt")
    seat.update(original_net_usdt=original, alternate_net_usdt=alternate,
                policy_delta_usdt=alternate-original if seat["replace"] else 0.)
    budget = seat["budget_usdt"]
    seat["policy_delta_on_budget"] = seat["policy_delta_usdt"] / budget if budget else None
    seat["original_return_on_budget"] = original / budget if budget else None
    seat["alternate_return_on_budget"] = alternate / budget if budget and alternate is not None else None
    seat.pop("error", None)


def tick(db, trader, target, account, select, market, clock=time.time):
    now = clock()
    published = None
    if target and target.get("status") == "ok" and target.get("market") == "crypto":
        try:
            stamp = datetime.fromisoformat(target["generated_at"].replace("Z", "+00:00"))
            datetime.strptime(target["as_of"], "%Y-%m-%d")
            if stamp.tzinfo and stamp.timestamp() <= now and target.get("horizon") == 3 and target.get("run_id"):
                published = stamp
        except (KeyError, TypeError, ValueError, AttributeError):
            logging.warning("invalid target metadata")
    if published:
        existing = db.execute("SELECT 1 FROM signals WHERE trader=? AND as_of=?",
                              (trader, target["as_of"])).fetchone()
        if not existing:
            event = dict(as_of=target["as_of"], run_id=target["run_id"], published_at=published.timestamp(),
                         first_seen=now, due_at=published.timestamp()+3*86400, seats=[],
                         status="missed_entry" if now-published.timestamp() > WINDOW else "entering")
            save(db, trader, event)

    rows = db.execute("SELECT payload FROM signals WHERE trader=? AND state IN ('entering','open') ORDER BY as_of DESC",
                      (trader,)).fetchall()
    for (raw,) in rows:
        event = json.loads(raw)
        if event["status"] == "entering":
            if not event["seats"]:
                if clock() > event["published_at"] + WINDOW:
                    event["status"] = "missed_entry"
                    save(db, trader, event)
                    continue
                try:
                    if not target or event["run_id"] != target.get("run_id"):
                        raise ValueError("signal superseded before capture")
                    prepare(event, target, account, select)
                except Exception as exc:
                    event["error"] = str(exc)
                    save(db, trader, event)
                    continue
            for seat in event["seats"]:
                if "entry_state" not in seat:
                    try:
                        observe(seat, "entry", event, market, clock)
                    except Exception as exc:
                        seat["error"] = str(exc)
                    save(db, trader, event)
            if all("entry_state" in s for s in event["seats"]):
                event["status"] = "open" if any(s["entry_state"] == "observed" for s in event["seats"]) else "missed_entry"
                event.pop("error", None)
                save(db, trader, event)
        if event["status"] == "open" and clock() >= event["due_at"]:
            # Secure all exit quotes before the slower historical funding lookups.
            for seat in event["seats"]:
                if seat.get("entry_state") != "observed" or "exit_state" in seat:
                    continue
                try:
                    observe(seat, "exit", event, market, clock)
                except Exception as exc:
                    seat["error"] = str(exc)
                save(db, trader, event)
            for seat in event["seats"]:
                if seat.get("exit_state") == "observed" and "policy_delta_usdt" not in seat:
                    if clock() < seat.get("retry_at", 0):
                        continue
                    try:
                        settle(seat, event, market)
                        seat.pop("retry_at", None)
                    except Exception as exc:
                        seat.update(error=str(exc), retry_at=clock()+60)
                    save(db, trader, event)
            if all("policy_delta_usdt" in s or "missed" in (s.get("entry_state"), s.get("exit_state"))
                   for s in event["seats"]):
                event["status"] = "closed" if all("policy_delta_usdt" in s for s in event["seats"]) else "incomplete"
                save(db, trader, event)


def report(db, trader):
    events = [json.loads(row[0]) for row in db.execute(
        "SELECT payload FROM signals WHERE trader=? ORDER BY as_of DESC", (trader,))]
    closed = [e for e in events if e["status"] == "closed"]
    seats = [s for e in closed for s in e["seats"]]
    original = sum(s["original_net_usdt"] for s in seats)
    delta = sum(s["policy_delta_usdt"] for s in seats)
    by_cycle = {}
    for event in closed:
        group = by_cycle.setdefault(event["cycle"], dict(cohorts=0, paired_increment_usdt=0.))
        group["cohorts"] += 1
        group["paired_increment_usdt"] += sum(s["policy_delta_usdt"] for s in event["seats"])
    observed = [s for e in events for s in e["seats"] if "policy_delta_usdt" in s]
    return dict(trader_id=trader, signals=events, complete_cohorts=len(closed),
                total_seats=sum(len(e["seats"]) for e in events), settled_seats=len(observed),
                settled_seat_increment_usdt=sum(s["policy_delta_usdt"] for s in observed),
                incomplete_cohorts=sum(e["status"] == "incomplete" for e in events),
                scope="independent_72h_signal_cohorts", by_cycle=by_cycle,
                original_net_usdt=original, confirmed_policy_net_usdt=original+delta,
                paired_increment_usdt=delta, blocked_entries=sum(
                    leg.get("entry", {}).get("status") == "blocked"
                    for e in events for s in e["seats"] for leg in s["legs"].values()))


def markdown(result):
    from zoneinfo import ZoneInfo
    local = ZoneInfo("Asia/Shanghai")
    rows = ["# 因子量化-加密（实盘） · 多头影子验证", "",
            f"已完整结算 {result['complete_cohorts']} 期，已结算席位 {result['settled_seats']}/{result['total_seats']}，"
            f"未完整结算的到期期数 {result['incomplete_cohorts']}。"]
    if result["complete_cohorts"]:
        rows += ["", f"完整期原策略净损益 {result['original_net_usdt']:+.4f} USDT，"
                 f"确认策略 {result['confirmed_policy_net_usdt']:+.4f} USDT，"
                 f"配对增量 {result['paired_increment_usdt']:+.4f} USDT。"]
    else:
        rows += ["", "等待首个完整的 72 小时配对样本。"]
    rows += ["", "各期独立观察。每日样本可重叠，总和只用于同席位比较。"
             "费用含盘口价差、双边估算 taker 手续费与持有期资金费。"]
    for event in result["signals"][:15]:
        stamp = datetime.fromtimestamp(event["published_at"], local).strftime("%Y-%m-%d %H:%M:%S")
        rows += ["", f"## {stamp} 北京时间发布", "",
                 f"信号日 {event['as_of']}，状态 {event['status']}。"]
        if not event["seats"]:
            rows.append("该信号没有可用的发布时配对样本。")
            continue
        rows += ["", "| 原币 / 替补 | 判定 | 席位 USDT | 原币 / 替补开仓数量 | 原币 / 替补净损益 USDT | 策略增量 USDT |",
                 "|---|---|---:|---|---|---:|"]
        for seat in event["seats"]:
            def qty(role):
                quote = seat["legs"].get(role, {}).get("entry")
                if not quote:
                    return "—"
                return str(quote["qty"]) if quote["status"] == "filled" else f"跳过({quote['reason']})"

            def net(key):
                value = seat.get(key)
                return "—" if value is None else f"{value:+.4f}"

            rows.append(f"| {seat['original']} / {seat['alternate'] or '—'} | "
                        f"{'替换' if seat['replace'] else '保留'} | {seat['budget_usdt']:.2f} | "
                        f"{qty('original')} / {qty('alternate')} | "
                        f"{net('original_net_usdt')} / {net('alternate_net_usdt')} | {net('policy_delta_usdt')} |")
    return "\n".join(rows) + "\n"


def atomic_text(path, body):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        tmp.write(body)
    os.replace(tmp.name, path)


def validate_paths(state, account_db, inputs):
    if state.suffix not in (".db", ".sqlite"):
        raise ValueError("Expected a dedicated .sqlite or .db shadow store")
    protected = [account_db, Path(str(account_db)+"-wal"), Path(str(account_db)+"-shm")]
    for path in (state, state.with_suffix(".json"), state.with_suffix(".md"), state.with_suffix(".lock")):
        if path.resolve().is_relative_to(inputs.resolve()) or path.is_symlink() or any(
            path.resolve() == other.resolve() or (path.exists() and other.exists() and path.samefile(other))
            for other in protected
        ) or (path.exists() and path.stat().st_nlink != 1):
            raise ValueError("Shadow outputs must be isolated from live inputs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["watch", "once", "report"])
    parser.add_argument("--trader-id", required=True)
    parser.add_argument("--state", type=Path, default=DEFAULT_STORE)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--account-db", type=Path, default=Path("data/data.db"))
    args = parser.parse_args()
    if args.action == "report":
        with sqlite3.connect(args.state.resolve().as_uri()+"?mode=ro", uri=True) as db:
            print(json.dumps(report(db, args.trader_id), ensure_ascii=False, indent=2))
        return

    from .fq_shadow_account import read_account
    from .fq_shadow_market import Market
    from .fq_shadow_selection import select_long_seats

    validate_paths(args.state, args.account_db, args.root)
    args.state.parent.mkdir(parents=True, exist_ok=True)
    with args.state.with_suffix(".lock").open("a") as lock, sqlite3.connect(args.state) as db:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        initialize(db)
        market = Market()
        report_path = args.state.with_suffix(".json")
        exported_changes = -1
        while True:
            try:
                target = json.loads((args.root / "quant_targets.json").read_bytes())
            except (OSError, ValueError):
                target = None   # Active positions can still mature.
            try:
                tick(db, args.trader_id, target,
                     lambda: read_account(args.account_db, args.trader_id, time.time()),
                     lambda t, tilt, evidence: select_long_seats(args.root, t, tilt=tilt, evidence=evidence), market)
            except Exception:
                if args.action == "once":
                    raise
                logging.exception("shadow observer tick")
            if db.total_changes != exported_changes:
                summary = report(db, args.trader_id)
                atomic_text(report_path, json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
                atomic_text(report_path.with_suffix(".md"), markdown(summary))
                exported_changes = db.total_changes
            if args.action == "once":
                return
            time.sleep(2)


if __name__ == "__main__":
    main()
