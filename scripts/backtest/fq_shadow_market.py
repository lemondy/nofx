"""Read public USD-M data and quote hypothetical long trades against visible depth."""
import math
import time
from decimal import Decimal

from scripts.factor_mining.data_fetch import FAPI, Http

ZERO = Decimal(0)
EIGHT_HOURS_MS = 8 * 3600 * 1000


def _number(value):
    try:
        d = Decimal(str(value))
    except ArithmeticError as exc:
        raise RuntimeError("Malformed numeric market data") from exc
    if not d.is_finite():
        raise RuntimeError("Non-finite numeric market data")
    return d


def _positive(value):
    d = _number(value)
    if d <= 0:
        raise RuntimeError("Expected positive market data")
    return d


def _blocked(reason, observed):
    return dict(status="blocked", reason=reason, price=0., qty=0., notional=0., observed_at=observed)


def _common_step(steps):
    unit = Decimal(1).scaleb(min(x.as_tuple().exponent for x in steps))
    return unit * math.lcm(*(int(x / unit) for x in steps))


class Market:
    def __init__(self, timeout=12, *, clock=time.time):
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be positive")
        self.timeout = timeout
        self.clock = clock
        self.http = Http(spacing=.05, breaker=0)
        self.symbols = {}
        self.rules_expire = 0.

    def _get(self, endpoint, **params):
        self.http.deadline = time.monotonic() + self.timeout
        return self.http.get(f"{FAPI}/fapi/v1/{endpoint}", params)

    def _rules(self, symbol):
        if self.clock() >= self.rules_expire:
            data = self._get("exchangeInfo")
            symbols = data["symbols"]
            if not isinstance(symbols, list) or not symbols:
                raise RuntimeError("Empty exchange information")
            self.symbols = {r["symbol"]: r for r in symbols}
            self.rules_expire = self.clock() + 60
        info = self.symbols.get(symbol)
        if not info or (info["status"], info["quoteAsset"], info["contractType"]) != ("TRADING", "USDT", "PERPETUAL"):
            return None
        return {f["filterType"]: f for f in info["filters"]}

    def _fresh(self, milliseconds):
        observed = self.clock()
        age = observed - float(_positive(milliseconds) / 1000)
        if age > 15 or age < -5:
            raise RuntimeError("Market snapshot timestamp outside freshness tolerance")
        return observed

    def entry(self, symbol, budget, min_order):
        return self._quote(symbol, budget=_positive(budget), minimum=_number(min_order))

    def exit(self, symbol, qty):
        return self._quote(symbol, requested=_positive(qty))

    def _quote(self, symbol, *, budget=None, minimum=ZERO, requested=None):
        entry = budget is not None
        rules = self._rules(symbol)
        if rules is None:
            return _blocked("inactive_usdt_perpetual", self.clock())
        lots = [rules[name] for name in ("LOT_SIZE", "MARKET_LOT_SIZE")]
        steps = [_number(f["stepSize"]) for f in lots if _number(f["stepSize"]) > 0]
        step = _common_step(steps)
        lo = max(_number(f["minQty"]) for f in lots)
        hi = min(_positive(f["maxQty"]) for f in lots if _number(f["maxQty"]) > 0)
        if not entry and (requested < lo or requested > hi or requested % step):
            return _blocked("quantity_filter", self.clock())
        if entry:
            mark = self._get("premiumIndex", symbol=symbol)
            if mark["symbol"] != symbol:
                raise RuntimeError("Mark symbol mismatch")
            self._fresh(mark["time"])
            mark_price = _positive(mark["markPrice"])
            exchange_min = _positive(rules["MIN_NOTIONAL"]["notional"])

        book = self._get("depth", symbol=symbol, limit=100)
        observed = self._fresh(book["E"])
        levels = [(_positive(px), _positive(size)) for px, size in book["asks" if entry else "bids"]]
        if levels != sorted(levels, key=lambda pair: pair[0], reverse=not entry):
            raise RuntimeError("Unsorted market depth")
        if not levels:
            return _blocked("empty_depth", observed)

        if entry:
            cash, size = budget, ZERO
            for px, available in levels:
                take = min(available, cash / px, hi - size)
                cash -= take * px
                size += take
                if take < available or size >= hi:
                    break
            else:
                next_lot = step - size % step
                if cash >= levels[-1][0] * next_lot:
                    return _blocked("insufficient_ask_depth", observed)
            requested = (size // step) * step
            if requested <= 0 or requested < lo:
                return _blocked("quantity_filter", observed)

        remaining, notional = requested, ZERO
        for px, available in levels:
            take = min(remaining, available)
            notional += take * px
            remaining -= take
            if remaining == 0:
                break
        if remaining:
            return _blocked("insufficient_depth", observed)
        if entry and (notional < minimum or requested * mark_price < exchange_min):
            return _blocked("minimum_notional", observed)
        if entry and notional > budget:
            return _blocked("budget", observed)
        return dict(status="filled", reason="visible_depth", price=float(notional / requested),
                    qty=float(requested), notional=float(notional), observed_at=observed)

    def funding(self, symbol, start_sec, end_sec, qty):
        """Long pays quantity × settlement mark × rate for events in (start, end]."""
        size = _positive(qty)
        start = math.floor(_number(start_sec) * 1000)
        end = math.floor(_number(end_sec) * 1000)
        if start < 0 or end < start or end > self.clock() * 1000:
            raise ValueError("Invalid observed funding interval")
        if start == end:
            return 0.
        # Include a prior event as a coverage witness, even for an interval with
        # no settlements. A blank API response must not look like free funding.
        cursor = max(0, start - EIGHT_HOURS_MS - 60000)
        events = []
        while cursor <= end:
            rows = self._get("fundingRate", symbol=symbol, startTime=cursor, endTime=end, limit=1000)
            if not isinstance(rows, list) or len(rows) > 1000:
                raise RuntimeError("Invalid funding history")
            for row in rows:
                ts = int(row["fundingTime"])
                if row["symbol"] != symbol or not cursor <= ts <= end or (events and ts <= events[-1][0]):
                    raise RuntimeError("Funding history timestamps or symbols inconsistent")
                events.append((ts, row))
            if len(rows) < 1000:
                break
            cursor = events[-1][0] + 1
        if not events or events[0][0] > start:
            raise RuntimeError("Funding history does not cover entry")
        # USD-M perpetuals normally settle at least once per eight hours.
        # Flag an uncovered UTC 8h boundary, including a temporarily delayed
        # publication. Ignore up to a minute of settlement timestamp jitter.
        observed_slots = {(ts + 60000) // EIGHT_HOURS_MS for ts, _ in events
                          if min(ts % EIGHT_HOURS_MS, EIGHT_HOURS_MS - ts % EIGHT_HOURS_MS) <= 60000}
        for slot in range(start // EIGHT_HOURS_MS + 1, end // EIGHT_HOURS_MS + 1):
            if slot not in observed_slots:
                raise RuntimeError("Funding history missing expected settlement")
        # Some perpetuals settle more frequently. An unexplained gap after
        # a known shorter interval requires reconciliation, including changes
        # of cadence which the rate-history endpoint cannot disambiguate.
        hour_ms = 3600000
        cadence = EIGHT_HOURS_MS
        for (before, _), (after, _) in zip(events, events[1:]):
            gap = after - before
            if after > start and gap > cadence + 60000:
                raise RuntimeError("Unresolved change or gap in funding cadence")
            hours = round(gap / hour_ms)
            if 1 <= hours <= 8 and abs(gap - hours * hour_ms) < 60000:
                cadence = hours * hour_ms
        last_slot = round(events[-1][0] / hour_ms) * hour_ms
        if end >= last_slot + cadence:
            raise RuntimeError("Funding settlement not yet confirmed")
        total = sum((size * _positive(row["markPrice"]) * _number(row["fundingRate"])
                     for ts, row in events if start < ts <= end), ZERO)
        return float(total)
