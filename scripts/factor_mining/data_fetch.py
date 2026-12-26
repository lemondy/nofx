"""Daily OHLCV fetcher for the factor-mining pipeline (the only networked module).

crypto: Binance USDT-M perpetual 1d klines (fapi), full history per symbol.
us:     Yahoo chart API 1d bars of the underlyings of Binance bStock pairs,
        OHLC rescaled by adjclose/close so splits and dividends do not create
        fake returns (volume is left as reported).

Each symbol is stored as ``<root>/<market>/daily/<SYMBOL>.json``: a list of
``[date, open, high, low, close, volume, vwap]`` rows (UTC date, ascending).
crypto vwap = quoteVolume/volume; us vwap = (high+low+close)/3 because Yahoo
has no true vwap. Incomplete (current-day) bars are never stored.

crypto only, side files under ``<root>/crypto/alt_daily/<field>/<SYMBOL>.json``
(rows ``[date, value]``, UTC date, completed days only, best effort):
  funding  mean of the funding-rate settlements whose fundingTime falls inside
           that UTC day (00:00/08:00/16:00 on 8h symbols). The 00:00 settlement
           of day t+1 belongs to t+1, never to t.
  premium  close of that day's 1d premiumIndexKlines bar (bar closes 23:59:59.999).
Both are fully known by the close of their own day, so a day-t value is usable
for a decision taken after close t. History: funding from listing (2019-09),
premium from ~2019-12. Open interest, long/short ratios and taker buy/sell
ratio only expose ~30 days upstream, so they are accumulated by ``alt_accum``
(opt-in) rather than exposed as fields.
"""
import argparse
import datetime as dt
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

def _default_data_dir() -> Path:
    env = os.environ.get('QORA_DATA_DIR') or os.environ.get('NOFX_DATA_DIR')
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2] / 'data'


DATA = _default_data_dir()
ROOT = Path(os.environ.get('FACTOR_MINING_DIR') or DATA / 'factor_mining')
# FM_PROXY may list several comma-separated candidates; the first is used until it keeps failing.
PROXY = os.environ.get('FM_PROXY', 'http://127.0.0.1:7890')
BREAKER_DEFAULT = 8        # consecutive exhausted requests before the circuit opens (env FM_FETCH_BREAKER, 0 = off)
JITTER = 0.25              # backoff is scaled by a uniform factor in [1-JITTER, 1+JITTER]
RETRIES = 5               # attempts per request (backoff 2/4/8/16 s between them, +-JITTER)
ROTATE_AFTER = 2           # consecutive connection failures on one proxy before trying the next candidate
CRYPTO_EXCLUDED = {'APRUSDT', 'MANAUSDT', 'STXUSDT', 'USELESSUSDT'}
# Leveraged / inverse products are not stocks for cross-sectional purposes; SPY is the benchmark.
US_EXCLUDED = {
    # ETFs, leveraged/inverse ETPs, sector/country funds, and non-US-equity synthetics
    'AMDL', 'ARTY', 'BITO', 'BWET', 'DRAM', 'EIDO', 'EWJ', 'EWT', 'EWY', 'EWZ',
    'EWZS', 'GDX', 'IBIT', 'IGV', 'INTW', 'IWM', 'KORU', 'KSTR', 'LYTE', 'MSTU',
    'MUU', 'MVLL', 'NVDL', 'QQQ', 'RAM', 'SKDD', 'SKUU', 'SMH', 'SNXX', 'SOXL',
    'SOXS', 'SOXX', 'SPY', 'SQQQ', 'STXX', 'TBT', 'TMF', 'TQQQ', 'TSLL', 'TZA',
    'URNM', 'UVXY', 'XBI', 'XLE', 'ZCSH',
    # Dead/404, non-US/HK-mismapped, or brand-new (<252d) contracts on Binance
    'BBX', 'QNTX', 'USDEX', 'ANT', 'BOT', 'BSP', 'CBRS', 'PAYP', 'SECZ', 'SHAZ',
    'SKHY', 'SPCX', 'USDE', 'CK', 'MINIMAX', 'SHI', 'TENCENT', 'Y', 'ZHIPU',
    # HK-listed *BUSDT tokens added to Binance (exclude from US Yahoo fetch; keep BYD = US Boyd Gaming)
    'GIGADEV', 'KUAISHOU', 'MEITUAN', 'POPMART', 'XIAOMI', 'ZHONGJI',
}
US_YAHOO_ALIAS = {'BRKB': 'BRK-B'}
BENCHMARK = 'SPY'
HK_BENCHMARK = '2800.HK'
HK_UNIVERSE_PATH = Path(__file__).with_name('hk_universe.json')
HK_TZ = dt.timezone(dt.timedelta(hours=8))
UA = 'Mozilla/5.0 (nofx-factor-mining)'
DAY_MS = 86400000
CRYPTO_START = dt.datetime(2019, 9, 1, tzinfo=dt.timezone.utc)
FAPI = 'https://fapi.binance.com'
ALT_FIELDS = ('funding', 'premium')
FUNDING_PAGE = 1000


class CircuitOpen(RuntimeError):
    """Raised instantly once an Http instance has seen too many consecutive failed requests."""


def _proxy_list(proxy):
    if isinstance(proxy, str):
        proxy = proxy.split(',')
    return [p.strip() for p in (proxy or ()) if p and p.strip()]


def _breaker_limit(value=None):
    if value is None:
        try:
            value = int(os.environ.get('FM_FETCH_BREAKER', BREAKER_DEFAULT))
        except ValueError:
            value = BREAKER_DEFAULT
    return max(0, value)


class Http:
    """Proxy-aware JSON GET with spacing, bounded jittered retries and a circuit breaker.

    ``proxy`` is one URL or several (comma-separated string / list); a candidate that fails
    ``ROTATE_AFTER`` connection attempts in a row hands over to the next one. After ``breaker``
    consecutive requests that failed after exhausting their retries (0 disables) the circuit
    opens and every further ``get`` raises ``CircuitOpen`` at once instead of retrying; any
    success resets the count. A 400/401/403/404 reply proves the network works, so it resets
    the count too. ``get`` is the test seam.
    """
    def __init__(self, spacing=0.4, proxy=PROXY, sleep=time.sleep, *, deadline=None,
                 clock=time.monotonic, breaker=None, rand=random.random):
        self.proxies = _proxy_list(proxy)
        self.openers = [urllib.request.build_opener(
            urllib.request.ProxyHandler({'http': p, 'https': p})) for p in self.proxies]
        if not self.openers:
            self.openers = [urllib.request.build_opener()]
        self.proxy_index, self.conn_failures = 0, 0
        self.spacing, self.sleep, self.last = spacing, sleep, 0.0
        self.deadline, self.clock = deadline, clock
        self.breaker, self.rand = _breaker_limit(breaker), rand
        self.consecutive_failures, self.open_reason = 0, None

    @property
    def opener(self):
        return self.openers[self.proxy_index]

    def _remaining(self):
        if self.deadline is None:
            return float('inf')
        remaining = self.deadline - self.clock()
        if remaining <= 0:
            raise TimeoutError('fetch deadline exceeded')
        return remaining

    def _sleep(self, seconds):
        self.sleep(min(seconds, self._remaining()))
        self._remaining()

    def _backoff(self, seconds):
        return seconds * (1 + JITTER * (2 * self.rand() - 1))

    def _connection_failed(self):
        self.conn_failures += 1
        if len(self.openers) > 1 and self.conn_failures >= ROTATE_AFTER:
            self.proxy_index = (self.proxy_index + 1) % len(self.openers)
            self.conn_failures = 0
            print(f'fetch: rotating to proxy {self.proxies[self.proxy_index]}', file=sys.stderr)

    def _fail(self, url, err, reachable=False):
        # An HTTP 4xx reply (delisted symbol, bad request) means the network path works.
        self.consecutive_failures = 0 if reachable else self.consecutive_failures + 1
        if self.breaker and self.consecutive_failures >= self.breaker and not self.open_reason:
            self.open_reason = (f'{self.consecutive_failures} consecutive requests failed '
                                f'after retries, last: {url}: {err}')[:300]
        raise RuntimeError(f'{url}: {err}')

    def _retry_sleep(self, attempt, seconds):
        if attempt < RETRIES - 1:          # nothing to wait for after the last attempt
            self._sleep(self._backoff(seconds))

    def get(self, url, params=None):
        if self.open_reason:
            raise CircuitOpen(f'fetch circuit open: {self.open_reason}')
        if params:
            url += '?' + urllib.parse.urlencode(params)
        err = None
        for attempt in range(RETRIES):
            self._sleep(max(0.0, self.spacing - (self.clock() - self.last)))
            self.last = self.clock()
            try:
                req = urllib.request.Request(url, headers={'User-Agent': UA})
                with self.opener.open(req, timeout=min(30, self._remaining())) as resp:
                    data = json.load(resp)
                self.consecutive_failures = self.conn_failures = 0
                return data
            except urllib.error.HTTPError as exc:
                err = exc
                if exc.code in (400, 401, 403, 404):
                    self._fail(url, err, reachable=True)
                self._retry_sleep(attempt, min(120, 8 * 2 ** attempt) if exc.code in (418, 429) else 2 ** (attempt + 1))
            except (OSError, ValueError) as exc:
                err = exc
                if isinstance(exc, OSError):
                    self._connection_failed()
                self._retry_sleep(attempt, 2 ** (attempt + 1))
        self._fail(url, err)


def _num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float('inf') else None


def _valid(row):
    _, o, h, l, c, v, w = row
    return all(x is not None for x in (o, h, l, c, v, w)) and min(o, l, c) > 0 and h >= max(o, c) and l <= min(o, c) and v >= 0


def date_of(ms):
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime('%Y-%m-%d')


def read_symbol(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (FileNotFoundError, ValueError):
        return []


def write_symbol(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(rows, separators=(',', ':')), encoding='utf-8')
    os.replace(tmp, path)


def merge(old, new):
    by_date = {r[0]: r for r in old}
    by_date.update((r[0], r) for r in new)
    return [by_date[d] for d in sorted(by_date)]


def crypto_rows(http, symbol, start_ms, now_ms):
    rows = []
    while start_ms < now_ms:
        page = http.get('https://fapi.binance.com/fapi/v1/klines',
                        {'symbol': symbol, 'interval': '1d', 'startTime': start_ms, 'limit': 1500})
        if not isinstance(page, list) or not page:
            break
        for k in page:
            open_ms = int(k[0])
            if open_ms + DAY_MS > now_ms:        # current day still forming
                continue
            vol, qv = _num(k[5]), _num(k[7])
            vwap = qv / vol if vol and qv else _num(k[4])
            rows.append([date_of(open_ms), _num(k[1]), _num(k[2]), _num(k[3]), _num(k[4]), vol, vwap])
        nxt = int(page[-1][0]) + DAY_MS
        if len(page) < 1500 or nxt <= start_ms:
            break
        start_ms = nxt
    return [r for r in rows if _valid(r)]


def hk_cutoff_date(now_ms=None):
    """Latest HK calendar date whose daily bar is NOT yet closed (for `< cutoff` filter)."""
    now_utc = (dt.datetime.fromtimestamp(now_ms / 1000, dt.timezone.utc)
               if now_ms is not None else dt.datetime.now(dt.timezone.utc))
    now_hk = now_utc.astimezone(HK_TZ)
    # HKEX regular session closes at 16:00 HKT; after 16:15 HKT today's bar is settled.
    if (now_hk.hour, now_hk.minute) >= (16, 15):
        return (now_hk.date() + dt.timedelta(days=1)).isoformat()
    return now_hk.date().isoformat()


def _yahoo_rows(http, ticker, years=6, *, cutoff_date=None, date_tz=dt.timezone.utc, require_equity=False):
    yahoo_ticker = US_YAHOO_ALIAS.get(ticker, ticker)
    res = http.get(f'https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(yahoo_ticker)}',
                   {'range': f'{years}y', 'interval': '1d', 'includeAdjustedClose': 'true'})
    result = (res.get('chart') or {}).get('result') or []
    if not result:
        return []
    r = result[0]
    if require_equity:
        inst_type = (r.get('meta') or {}).get('instrumentType')
        if inst_type and inst_type != 'EQUITY':
            return []
    ts = r.get('timestamp') or []
    q = ((r.get('indicators') or {}).get('quote') or [{}])[0]
    adj = (((r.get('indicators') or {}).get('adjclose') or [{}])[0]).get('adjclose') or []
    rows = []
    for i, t in enumerate(ts):
        o, h, l, c, v = (_num((q.get(k) or [None] * len(ts))[i]) for k in ('open', 'high', 'low', 'close', 'volume'))
        a = _num(adj[i]) if i < len(adj) else None
        if None in (o, h, l, c, v) or not c or v <= 0:
            continue
        f = a / c if a else 1.0
        o, h, l, c = o * f, h * f, l * f, c * f
        bar_date = dt.datetime.fromtimestamp(int(t), date_tz).strftime('%Y-%m-%d')
        rows.append([bar_date, o, h, l, c, v, (h + l + c) / 3])
    if cutoff_date is None:
        cutoff_date = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d')
    return [r for r in rows if r[0] < cutoff_date and _valid(r)]


def us_rows(http, ticker, years=6):
    # Yahoo's last row can be the live session; keep only dates strictly before today (UTC).
    return _yahoo_rows(http, ticker, years=years, require_equity=(ticker != BENCHMARK))


def hk_rows(http, ticker, years=6, now_ms=None):
    return _yahoo_rows(
        http,
        ticker,
        years=years,
        cutoff_date=hk_cutoff_date(now_ms),
        date_tz=HK_TZ,
        require_equity=(ticker != HK_BENCHMARK),
    )


def funding_daily(settlements, today):
    """Daily mean funding rate per UTC date from ``(fundingTime_ms, rate)`` pairs.

    A settlement is assigned to the UTC date of its own timestamp, so the 00:00
    settlement of t+1 is never part of day t. Days >= ``today`` (YYYY-MM-DD)
    are dropped as possibly incomplete. Row: ``[date, mean_rate]``.
    """
    by_day = {}
    for ms, rate in settlements:
        if rate is not None:
            by_day.setdefault(date_of(int(ms)), []).append(rate)
    return [[d, sum(v) / len(v)] for d, v in sorted(by_day.items()) if d < today]


def funding_rows(http, symbol, start_ms, now_ms):
    settlements = []
    while start_ms < now_ms:
        page = http.get(FAPI + '/fapi/v1/fundingRate',
                        {'symbol': symbol, 'startTime': start_ms, 'endTime': now_ms, 'limit': FUNDING_PAGE})
        if not isinstance(page, list) or not page:
            break
        settlements.extend((int(r['fundingTime']), _num(r.get('fundingRate'))) for r in page)
        nxt = int(page[-1]['fundingTime']) + 1
        if len(page) < FUNDING_PAGE or nxt <= start_ms:
            break
        start_ms = nxt
    return funding_daily(settlements, date_of(now_ms))


def premium_rows(http, symbol, start_ms, now_ms):
    rows = []
    while start_ms < now_ms:
        page = http.get(FAPI + '/fapi/v1/premiumIndexKlines',
                        {'symbol': symbol, 'interval': '1d', 'startTime': start_ms, 'limit': 1500})
        if not isinstance(page, list) or not page:
            break
        for k in page:
            open_ms = int(k[0])
            value = _num(k[4])
            if open_ms + DAY_MS > now_ms or value is None:   # current day still forming
                continue
            rows.append([date_of(open_ms), value])
        nxt = int(page[-1][0]) + DAY_MS
        if len(page) < 1500 or nxt <= start_ms:
            break
        start_ms = nxt
    return rows


def _day_ms(date):
    return int(dt.datetime.strptime(date, '%Y-%m-%d').replace(tzinfo=dt.timezone.utc).timestamp() * 1000)


def update_alt(root, symbols, http, now_ms, log=print):
    """Incrementally refresh the crypto funding/premium side files; never raises.

    Returns {'ok': n_symbol_fields, 'failed': {'field/SYMBOL': reason}}.
    """
    fetchers = {'funding': funding_rows, 'premium': premium_rows}
    ok, failed, circuit = 0, {}, None
    for sym in symbols:
        for field in ALT_FIELDS:
            if circuit:      # breaker open: fail the rest at once, no reads or waiting
                failed[f'{field}/{sym}'] = circuit
                continue
            path = Path(root) / 'crypto' / 'alt_daily' / field / f'{sym}.json'
            try:
                old = read_symbol(path)
                start = _day_ms(old[-1][0]) - 3 * DAY_MS if old else int(CRYPTO_START.timestamp() * 1000)
                new = fetchers[field](http, sym, start, now_ms)
                if new:
                    write_symbol(path, merge(old, new))
                ok += 1
            except Exception as exc:    # alt data must never break the OHLCV update
                failed[f'{field}/{sym}'] = f'{type(exc).__name__}: {exc}'[:160]
                reason = getattr(http, 'open_reason', None)
                if isinstance(exc, CircuitOpen) or reason:
                    circuit = failed[f'{field}/{sym}'] if isinstance(exc, CircuitOpen) else f'fetch circuit open: {reason}'[:160]
    log(f'crypto alt: updated {ok}/{len(symbols) * len(ALT_FIELDS)}, failed {len(failed)}')
    return {'ok': ok, 'failed': failed}


def crypto_universe(path=DATA / 'alt_data' / 'universe_src.json'):
    syms = json.loads(Path(path).read_text(encoding='utf-8')).get('crypto', [])
    return sorted(s for s in set(syms) if s.endswith('USDT') and s not in CRYPTO_EXCLUDED)


def us_universe(http):
    info = http.get('https://api.binance.com/api/v3/exchangeInfo')
    out = []
    for s in info.get('symbols', []):
        name = s.get('symbol', '')
        if s.get('status') == 'TRADING' and name.endswith('BUSDT'):
            out.append(name[:-5])
    keep = sorted({u for u in out if u not in US_EXCLUDED and u.isalpha()} | {BENCHMARK})
    return keep


def _load_hk_universe_config(path=HK_UNIVERSE_PATH):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def hk_universe(http=None, path=HK_UNIVERSE_PATH):
    cfg = _load_hk_universe_config(path)
    benchmark = cfg.get('benchmark') or HK_BENCHMARK
    excluded = set(cfg.get('excluded') or ())
    binance_map = {str(k).upper(): str(v).upper() for k, v in (cfg.get('binance_map') or {}).items()}
    keep = {str(s).upper() for s in (cfg.get('symbols') or ()) if str(s).strip()}
    if http is not None:
        try:
            info = http.get(FAPI + '/fapi/v1/exchangeInfo')
        except CircuitOpen:
            raise
        except Exception:
            info = None
        if isinstance(info, dict):
            for s in info.get('symbols') or ():
                if s.get('underlyingType') != 'HK_EQUITY' or s.get('status') != 'TRADING':
                    continue
                base = str(s.get('baseAsset') or '').upper()
                if not base or base in excluded:
                    continue
                if base in binance_map:
                    keep.add(binance_map[base])
                else:
                    m = re.fullmatch(r'HK(\d{4})', base)
                    if m:
                        keep.add(f'{m.group(1)}.HK')
    keep = (keep - excluded) | {benchmark}
    return sorted(keep)


KLINE_SOURCES = ('api', 'nas-mysql', 'hybrid')


def _nas_bulk_rows(market, symbols, existing_by_sym, now_ms, log):
    from scripts.backtest import nas_klines
    today = dt.datetime.fromtimestamp(now_ms / 1000, dt.timezone.utc).strftime('%Y-%m-%d')
    if market == 'crypto':
        if all(existing_by_sym.get(s) for s in symbols):
            earliest_last = min(existing_by_sym[s][-1][0] for s in symbols)
            start_ms = int(dt.datetime.strptime(earliest_last, '%Y-%m-%d')
                           .replace(tzinfo=dt.timezone.utc).timestamp() * 1000) - 3 * DAY_MS
        else:
            start_ms = int(CRYPTO_START.timestamp() * 1000)
        raw = nas_klines.bulk_crypto_panel_rows(
            symbols, start=start_ms, interval='1d', closed_only=True, now_ms=now_ms,
        )
    else:
        cutoff = (dt.datetime.fromtimestamp(now_ms / 1000, dt.timezone.utc).date()
                  - dt.timedelta(days=366 * 6)).isoformat()
        raw = nas_klines.bulk_us_panel_rows(
            symbols, start=cutoff, closed_only=True, today_utc=today,
        )
    return {s: [r for r in rows if _valid(r)] for s, rows in raw.items()}


def update(market, root=ROOT, http=None, symbols=None, now_ms=None, log=print,
           alt=True, alt_http=None, accumulate=None, accum_dir=None, source=None):
    """Refresh daily OHLCV (and, for crypto, funding/premium side files).

    ``source`` selects where OHLCV comes from (default: env ``FM_KLINE_SOURCE``
    or ``'api'``): ``'api'`` uses Binance/Yahoo HTTP; ``'nas-mysql'`` reads
    strictly from the LAN NAS MariaDB store; ``'hybrid'`` loads from NAS first
    and tops up only newer bars via HTTP (falling back cleanly on either side).

    ``accumulate`` (default: env FM_ALT_ACCUM == '1') additionally appends the
    short-history snapshots (OI, long/short ratios, taker ratio) to ``accum_dir``
    (default ``<root>/alt``); see ``alt_accum``. Alt steps are best effort.
    """
    source = source or os.environ.get('FM_KLINE_SOURCE') or 'api'
    if source not in KLINE_SOURCES:
        raise ValueError(f'Unknown kline source {source!r}; expected one of {KLINE_SOURCES}')
    if market == 'hk' and source == 'nas-mysql':
        raise ValueError('nas-mysql does not store hk daily bars; use api or hybrid')
    alt_http = alt_http or (http if http is not None else Http(spacing=0.8))
    http = http or Http()
    now_ms = now_ms or int(time.time() * 1000)
    base = Path(root) / market / 'daily'
    if symbols is None:
        if market == 'crypto':
            symbols = crypto_universe()
        elif market == 'hk':
            symbols = hk_universe(http)
        elif source == 'nas-mysql':
            existing_us = sorted(p.stem for p in base.glob('*.json'))
            symbols = existing_us or us_universe(http)
        else:
            symbols = us_universe(http)
    existing_by_sym = {sym: read_symbol(base / f'{sym}.json') for sym in symbols}
    nas_by_sym = {}
    if source in ('nas-mysql', 'hybrid') and market in ('crypto', 'us'):
        try:
            nas_by_sym = _nas_bulk_rows(market, symbols, existing_by_sym, now_ms, log)
        except Exception as exc:
            if source == 'nas-mysql':
                raise
            log(f'{market}: NAS MySQL unavailable ({type(exc).__name__}: {exc}); falling back to api')
            nas_by_sym = {}

    ok, failed, circuit = 0, {}, None
    for sym in symbols:
        old = existing_by_sym[sym]
        nas_rows = nas_by_sym.get(sym, [])
        merged_old = merge(old, nas_rows) if nas_rows else old
        if source == 'nas-mysql':
            if not merged_old:
                failed[sym] = 'no data in nas-mysql'
                continue
            write_symbol(base / f'{sym}.json', merged_old)
            ok += 1
            continue
        if circuit:          # breaker open: every remaining symbol fails at once
            if merged_old and nas_rows:
                write_symbol(base / f'{sym}.json', merged_old)
                ok += 1
            else:
                failed[sym] = circuit
            continue
        path = base / f'{sym}.json'
        try:
            if market == 'crypto':
                if merged_old:
                    start = int(dt.datetime.strptime(merged_old[-1][0], '%Y-%m-%d').replace(tzinfo=dt.timezone.utc).timestamp() * 1000) - 3 * DAY_MS
                else:
                    start = int(CRYPTO_START.timestamp() * 1000)
                new = crypto_rows(http, sym, start, now_ms)
            elif market == 'hk':
                new = hk_rows(http, sym, now_ms=now_ms)
            else:
                new = us_rows(http, sym)
        except RuntimeError as exc:
            if merged_old and nas_rows:
                write_symbol(path, merged_old)
                ok += 1
                continue
            failed[sym] = str(exc)[:160]
            log(f'{market} {sym}: FAIL {failed[sym]}')
            reason = getattr(http, 'open_reason', None)      # the failure that tripped it, or a later one
            if isinstance(exc, CircuitOpen) or reason:
                circuit = failed[sym] if isinstance(exc, CircuitOpen) else f'fetch circuit open: {reason}'[:160]
                log(f'{market}: {circuit}; skipping remaining symbols')
            continue
        if not new and not merged_old:
            failed[sym] = 'no data'
            continue
        # US/HK adjusted history changes after dividends/splits, so replace it wholesale when HTTP succeeded.
        rows = new if market in ('us', 'hk') and new else merge(merged_old, new)
        if market in ('us', 'hk'):
            rows = [r for r in rows if len(r) >= 6 and r[5] is not None and float(r[5]) > 0]
            if not rows:
                failed[sym] = 'no positive-volume bars'
                continue
        write_symbol(path, rows)
        ok += 1
    extra = {'kline_source': source}
    if market == 'crypto' and alt:
        alt_symbols = [s for s in symbols if s not in failed]
        try:
            extra['alt'] = update_alt(root, alt_symbols, alt_http, now_ms, log)
        except Exception as exc:
            extra['alt'] = {'ok': 0, 'failed': {'*': f'{type(exc).__name__}: {exc}'[:160]}}
        if accumulate is None:
            accumulate = os.environ.get('FM_ALT_ACCUM') == '1'
        if accumulate:
            try:
                from . import alt_accum
                extra['accum'] = alt_accum.accumulate(alt_symbols, alt_http, now_ms,
                                                      accum_dir or Path(root) / 'alt', log=log)
            except Exception as exc:
                extra['accum'] = {'ok': 0, 'failed': {'*': f'{type(exc).__name__}: {exc}'[:160]}}
    stamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    meta = Path(root) / market / 'data_meta.json'
    meta.parent.mkdir(parents=True, exist_ok=True)
    meta.write_text(json.dumps({'updated_at': stamp, 'ok': ok, 'failed': failed, **extra}, ensure_ascii=False),
                    encoding='utf-8')
    log(f'{market}: updated {ok}/{len(symbols)}, failed {len(failed)}')
    return {'ok': ok, 'failed': failed}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--market', choices=('crypto', 'us', 'hk', 'all'), default='all')
    p.add_argument('--symbols', nargs='*')
    p.add_argument('--root', default=str(ROOT))
    p.add_argument('--source', choices=KLINE_SOURCES, default=None,
                   help='kline source (default: env FM_KLINE_SOURCE or api)')
    p.add_argument('--no-alt', action='store_true', help='skip crypto funding/premium side files')
    p.add_argument('--accumulate', action='store_true', help='also append OI/long-short/taker daily snapshots')
    p.add_argument('--accum-dir', default=None, help='default: <root>/alt')
    a = p.parse_args(argv)
    for m in (('crypto', 'us', 'hk') if a.market == 'all' else (a.market,)):
        update(m, root=a.root, symbols=a.symbols or None, alt=not a.no_alt,
               accumulate=a.accumulate or None, accum_dir=a.accum_dir, source=a.source)
    return 0


if __name__ == '__main__':
    sys.exit(main())
