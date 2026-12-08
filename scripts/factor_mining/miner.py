"""Offline seed/mutation/LLM search supervised by a frozen evaluator.

The persisted split envelope uses the shortest horizon; every horizon has its
own h+2 purged masks internally (the file schema has one shared date envelope).
"""
import ast
from collections import Counter, defaultdict
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import random
import re
import shutil
import signal
import subprocess
import time
from typing import TypedDict

from . import allocation, evaluate, feedback, forward, llm_memory, options, panel, tiers, zoo
from .config import CORR_REDUNDANT, MARKETS
from .data_fetch import ROOT
from .ensemble import build_ensemble
from .diversity import diverse_select
from .expr import OPERATORS, ExprError, canonical, dsl_help, evaluate_expr, expr_hash, validate_expr
from .families import family_fine
from .panel import forward_target, load_panels, make_splits
from . import store


class Candidate(TypedDict):
    expr: str
    source: str
    family: str


def family(expr):
    if re.search(r'\b(Corr|Cov)\(', expr):
        return 'price_volume'
    if '$volume' in expr or re.search(r'\bRank\(', expr):
        return 'volume'
    if re.search(r'\b(Std|Skew|Kurt|Mad)\(', expr):
        return 'volatility'
    if re.search(r'\b(Delta|Ref)\(\$close', expr):
        return 'momentum'
    return 'other'


def _is_degenerate_ast(node) -> bool:
    """Reject self-canceling ops ($open-$open, $close/$close) and extreme power blowups."""
    for cur in ast.walk(node):
        if isinstance(cur, ast.BinOp) and isinstance(cur.op, (ast.Sub, ast.Div, ast.Mod)):
            if ast.dump(cur.left) == ast.dump(cur.right):
                return True
        if isinstance(cur, ast.Compare) and len(cur.comparators) == 1:
            if ast.dump(cur.left) == ast.dump(cur.comparators[0]):
                return True
        if isinstance(cur, ast.BinOp) and isinstance(cur.op, ast.Pow):
            if isinstance(cur.left, ast.BinOp) and isinstance(cur.left.op, ast.Pow):
                return True
            if isinstance(cur.right, ast.Constant) and isinstance(cur.right.value, (int, float)):
                if abs(float(cur.right.value)) > 3.0:
                    return True
            elif isinstance(cur.right, ast.UnaryOp) and isinstance(cur.right.op, ast.USub):
                operand = cur.right.operand
                if (isinstance(operand, ast.Constant) and isinstance(operand.value, (int, float))
                        and float(operand.value) > 3.0):
                    return True
    return False


def mutate(expr, rng, pool) -> list[str]:
    """Make validated local AST edits, wrappers, and pool combinations."""
    original = canonical(expr)
    tree = ast.parse(re.sub(r'\$([a-z]+)', r'FM_\1', expr), mode='eval')
    variants = []
    windows = (3, 5, 7, 10, 14, 20, 30, 40, 60, 90, 120)
    groups = (('Mean', 'EMA', 'WMA', 'Median'), ('Std', 'Mad'), ('Max', 'Min'),
              ('Corr', 'Cov'), ('Skew', 'Kurt'))
    def emit():
        if _is_degenerate_ast(tree):
            return
        variants.append(re.sub(r'\bFM_([a-z]+)\b', r'$\1', ast.unparse(tree)))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = node.func.id
            if OPERATORS[name]['window_arg']:
                pos = 2 if name in ('Corr', 'Cov') else 1
                old = node.args[pos]
                near = sorted(windows, key=lambda w: (abs(w-old.value), w))
                for window in [w for w in near if w != old.value][:2]:
                    node.args[pos] = ast.Constant(window)
                    emit()
                node.args[pos] = old
            for group in groups:
                if name in group:
                    choices = [op for op in group if op != name]
                    rng.shuffle(choices)
                    for op in choices:
                        node.func.id = op
                        emit()
                    node.func.id = name
        elif isinstance(node, ast.Name) and node.id in ('FM_close', 'FM_vwap', 'FM_open'):
            old = node.id
            for field in ('FM_close', 'FM_vwap', 'FM_open'):
                if field != old:
                    node.id = field
                    emit()
            node.id = old
    window = rng.choice(windows)
    variants.extend((f'CSRank({expr})', f'Mean({expr},{window})', f'Delta({expr},{window})'))
    if pool:
        other = rng.choice(pool)
        other = other['expr'] if isinstance(other, dict) else other
        variants.extend(f'CSRank({expr}){op}CSRank({other})' for op in ('+', '-', '*'))
    rng.shuffle(variants)
    valid, seen = [], {original}
    for variant in variants:
        try:
            v_tree = ast.parse(re.sub(r'\$([a-z]+)', r'FM_\1', variant), mode='eval')
            if _is_degenerate_ast(v_tree):
                continue
            key = canonical(variant)
        except (ValueError, SyntaxError):
            continue
        if key not in seen:
            valid.append(key)
            seen.add(key)
    return valid


def _resolve_repo_root(workdir):
    """Find the NOFX repository root containing go.mod and cmd/fmprompt."""
    env_root = os.environ.get('NOFX_REPO_ROOT')
    if env_root:
        cand = Path(env_root).expanduser().resolve()
        if (cand / 'go.mod').is_file() and (cand / 'cmd' / 'fmprompt').is_dir():
            return cand
    module_root = Path(__file__).resolve().parents[2]
    if (module_root / 'go.mod').is_file() and (module_root / 'cmd' / 'fmprompt').is_dir():
        return module_root
    work = Path(workdir).resolve()
    for base in (work, *work.parents):
        if (base / 'go.mod').is_file() and (base / 'cmd' / 'fmprompt').is_dir():
            return base
    return module_root


def resolve_llm_config(root=ROOT) -> dict:
    """Resolve factor mining LLM settings: explicit env vars override persisted llm_config.json."""
    cfg = {'enabled': True, 'provider': 'openai', 'model_id': ''}
    path = Path(root) / 'llm_config.json'
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(raw, dict):
                if isinstance(raw.get('enabled'), bool):
                    cfg['enabled'] = raw['enabled']
                if isinstance(raw.get('provider'), str) and raw['provider'].strip():
                    cfg['provider'] = raw['provider'].strip()
                if isinstance(raw.get('model_id'), str):
                    cfg['model_id'] = raw['model_id'].strip()
        except (OSError, ValueError):
            pass
    env_provider = os.environ.get('FM_LLM_PROVIDER', '').strip()
    env_model_id = (os.environ.get('FM_LLM_MODEL_ID') or '').strip()
    if env_provider:
        cfg['enabled'] = True
        cfg['provider'] = env_provider
        cfg['model_id'] = ''
    if env_model_id:
        cfg['enabled'] = True
        cfg['model_id'] = env_model_id
    return cfg


def _build_model_command(repo_root, prompt_path, out_path, *, root=ROOT):
    """Build cmd/fmprompt invocation targeting the configured system AI provider."""
    prompt_abs = str(Path(prompt_path).resolve())
    out_abs = str(Path(out_path).resolve())
    db_path = os.environ.get('NOFX_DB') or str(repo_root / 'data' / 'data.db')
    resolved = resolve_llm_config(root)
    provider = resolved['provider'] or 'openai'
    timeout = os.environ.get('FM_LLM_TIMEOUT') or '12m'
    fmprompt_bin = os.environ.get('FM_PROMPT_BIN')
    if fmprompt_bin:
        cmd = [fmprompt_bin]
    else:
        go_bin = shutil.which('go') or ('/opt/homebrew/bin/go' if Path('/opt/homebrew/bin/go').is_file() else 'go')
        cmd = [go_bin, 'run', './cmd/fmprompt']
    cmd.extend(['--db', db_path, '--provider', provider,
                '--prompt', prompt_abs, '--out', out_abs, '--timeout', timeout])
    if resolved['model_id']:
        cmd.extend(['--model-id', resolved['model_id']])
    user_id = os.environ.get('FM_LLM_USER_ID')
    if user_id:
        cmd.extend(['--user-id', user_id])
    return cmd


def model_call(workdir, prompt_path, out_path):
    out_path = Path(out_path)
    workdir_p = Path(workdir).resolve()
    repo_root = _resolve_repo_root(workdir_p)
    # Infer factor mining root from <root>/llm_work/<run_id>[/batchK] when present.
    cfg_root = ROOT
    for candidate_dir in workdir_p.parents:
        if candidate_dir.name == 'llm_work':
            cfg_root = candidate_dir.parent
            break
    command = _build_model_command(repo_root, prompt_path, out_path, root=cfg_root)
    process = subprocess.Popen(command, cwd=str(repo_root), stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, start_new_session=True)
    captured = b''
    try:
        captured, _ = process.communicate(timeout=15 * 60)
        if process.returncode:
            raise RuntimeError(f'fmprompt exited {process.returncode}')
    finally:
        # Kill the complete process group, including grandchildren after early exit.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()
        if not out_path.exists():
            out_path.write_bytes(captured)


def llm_propose(market, pool_text, failed_text, n, runner, workdir, avoid_text='[]', feedback_text='[]',
                history_text=None, tier='all'):
    tiers.validate_tier(tier)
    stats = dict(llm_proposed=0, llm_valid=0, llm_invalid=0, llm_error=None)
    workdir = Path(workdir).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    prompt_path, out_path = workdir / 'prompt.md', workdir / 'out.md'
    if market == 'crypto':
        description = '虚拟币日线，点时刻成交额前60，持有1/3/7日。'
    elif market == 'hk':
        description = '港股日线，2800.HK（盈富基金）基准，持有5/10/20个交易日。'
    else:
        description = '美股日线，SPY基准，持有5/10/20个交易日。'
    if tier == 'mid_small':
        tier_hint = '当前处于中小盘/次主流流动性分层：可探索量价流动性冲击与短中期均值反转，但需对极端波动与成交额异常进行惩罚。\n'
    elif market in ('us', 'hk') or tier == 'mega_large':
        tier_hint = '当前处于高效率大盘/超大盘分层：优先低换手顺势动量、量价确认与结构趋势特征；禁止堆砌复杂非线性嵌套或短周期均值反转抄底结构。\n'
    else:
        tier_hint = ''
    history = (f'前几晚的探索记录（每晚训练集 top5 与初筛失败数，仅 train 指标；避免重复同类失败写法）：\n'
               f'{history_text}\n' if history_text else '')
    prompt = (f'你是量化因子研究员。{description}\n{tier_hint}{dsl_help()}\n'
              f'训练集 top-10（仅 train 指标）：\n{pool_text}\n'
              f'{history}'
              f'最近10个失败表达式：\n{failed_text}\n'
              f'本次已提出过（不要重复或仅改常数）：\n{avoid_text}\n'
              f'上一批你提出的表达式在训练集上的结果（train_t 为训练集t值；train_screen 为 pass 表示通过训练集初筛，'
              f'fail:原因 表示未通过）。沿 pass 且 train_t 高的结构继续改进，避开同类失败原因的写法：\n{feedback_text}\n'
              f'请提出最多{min(max(n, 0), 20)}条新表达式。只输出一个JSON数组 ["expr",...]，'
              '禁止解释，禁止输出代码，禁止读写其它文件。\n')
    prompt_path.write_text(prompt, encoding='utf-8')
    # A repeated, fixed run_id must not accidentally parse an earlier response.
    out_path.unlink(missing_ok=True)
    try:
        (runner or model_call)(workdir, prompt_path, out_path)
        text = out_path.read_text(encoding='utf-8')
        decoder, arrays = json.JSONDecoder(), []
        for match in re.finditer(r'\[', text):
            try:
                value, end = decoder.raw_decode(text, match.start())
                if isinstance(value, list):
                    arrays.append((end, -match.start(), value))
            except ValueError:
                continue
        if not arrays:
            raise ValueError('no JSON array in LLM output')
        proposals = max(arrays, key=lambda x: x[:2])[2][:min(max(n, 0), 20)]
        stats['llm_proposed'] = len(proposals)
        valid = []
        for expr in proposals:
            try:
                validate_expr(expr)
                valid.append(canonical(expr))
                stats['llm_valid'] += 1
            except (TypeError, ValueError):
                stats['llm_invalid'] += 1
        return valid, stats
    except Exception as exc:
        stats['llm_error'] = f'{type(exc).__name__}: {exc}'
        return [], stats


LLM_BATCH = 20
LLM_MAX_BATCHES = 10


def llm_propose_batches(market, pool_text, failed_text, n, runner, workdir, out_of_time=lambda: False,
                        after_batch=None, history_text=None, tier='all'):
    """One llm_propose call is capped at LLM_BATCH expressions, so a larger n is
    served by several calls; later calls are told what was already proposed.
    A failed batch is recorded in llm_error and the remaining ones still run."""
    tiers.validate_tier(tier)
    total = dict(llm_proposed=0, llm_valid=0, llm_invalid=0, llm_error=None)
    exprs, seen = [], set()
    feedback = '[]'
    remaining = max(n, 0)
    for i in range(min(LLM_MAX_BATCHES, -(-remaining // LLM_BATCH))):
        if i and out_of_time():
            break
        batch_dir = Path(workdir) / f'batch{i}' if i else Path(workdir)
        avoid = json.dumps(exprs[-40:], ensure_ascii=False)
        got, stats = llm_propose(market, pool_text, failed_text, min(remaining, LLM_BATCH), runner, batch_dir,
                                 avoid, feedback, history_text, tier=tier)
        remaining -= LLM_BATCH
        for key in ('llm_proposed', 'llm_valid', 'llm_invalid'):
            total[key] += stats[key]
        if stats['llm_error']:
            total['llm_error'] = stats['llm_error'] if not total['llm_error'] else total['llm_error'] + '; ' + stats['llm_error']
        fresh = []
        for expr in got:
            if expr not in seen:
                seen.add(expr)
                exprs.append(expr)
                fresh.append(expr)
        if after_batch is not None:
            feedback = after_batch(fresh)
    return exprs, total


def summarize_outcomes(outcomes, limit=14):
    """Compact TRAIN-ONLY feedback for the next LLM batch (best first).

    Validation/holdout results, final status and val-based reasons are deliberately
    absent: showing them would let the search adapt to the validation segment."""
    def pick(o):
        return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in o.items()
                if k in ('expr', 'horizon', 'train_t', 'train_ic', 'train_screen')}
    ranked = sorted(outcomes, key=lambda o: -o.get('train_t', float('-inf')))
    return [pick(o) for o in ranked[:limit]]


def frozen_hashes():
    return {'evaluator_sha256': hashlib.sha256(Path(evaluate.__file__).read_bytes()).hexdigest(),
            'expr_sha256': hashlib.sha256(Path(__file__).with_name('expr.py').read_bytes()).hexdigest()}


def build_status_events(run_id, market, ts, factors, old_factors, first_status, K, kept, past_accepted):
    """Build one run's immutable status events (pure bookkeeping, no classification).

    factors maps (horizon, id) to factor dicts carrying the run-final status;
    old_factors is the previous zoo snapshot with its pre-run statuses;
    first_status holds the first-classify status of trials first seen in this
    run; K is the horizon trial counter at final classify; kept are the keys
    retained in the new zoo (previous-zoo keys outside it are reported as
    dropped); past_accepted lists keys already accepted run-final in earlier
    status events or the zoo status_history.

    Returns (events, promoted): events sorted by (horizon, id) with drops
    last; promoted are the keys that entered accepted via promotion or
    re_promotion (for the zoo promotion counters).
    """
    events, promoted = [], []
    for key in sorted(factors):
        h, fid = key
        factor = factors[key]
        to = factor['status']
        if key in first_status:
            previous, kind = None, 'first_admission'
            ledger_status = first_status[key]
        else:
            previous = old_factors.get(key, {}).get('status')
            if previous == to:
                continue
            ledger_status = None
            if to == 'accepted':
                kind = 're_promotion' if key in past_accepted else 'promotion'
                promoted.append(key)
            elif previous == 'accepted':
                kind = 'demotion'
            else:
                kind = 'transition'
        events.append(dict(ts=ts, run_id=run_id, market=market, id=fid, horizon=h,
                           **{'from': previous}, to=to, kind=kind, K=K[h],
                           t_required=evaluate.t_required(K[h]),
                           first_seen=factor.get('first_seen'), ledger_status=ledger_status))
    for key in sorted(old_factors):
        if key in kept:
            continue
        h, fid = key
        events.append(dict(ts=ts, run_id=run_id, market=market, id=fid, horizon=h,
                           **{'from': old_factors[key].get('status')}, to=None, kind='dropped',
                           K=K[h], t_required=evaluate.t_required(K[h]),
                           first_seen=old_factors[key].get('first_seen'), ledger_status=None))
    return events, promoted


class Miner:
    def __init__(self, root=ROOT):
        self.root = Path(root)
        self.fetch_error = None
        self.fetch_seconds = 0.

    def run_market(self, market, *, n_mutations, n_llm, budget_s, seed, use_llm, runner=None, now=None, tier='all'):
        tiers.validate_tier(tier)
        store_market = market if tier == 'all' else f'{market}/tiers/{tier}'
        started = now() if callable(now) else now
        started = started or dt.datetime.now(dt.timezone.utc)
        run_id = (f'{market}-{started.strftime("%Y%m%dT%H%M%S%fZ")}-{seed}'
                  if tier == 'all'
                  else f'{market}-{tier}-{started.strftime("%Y%m%dT%H%M%S%fZ")}-{seed}')
        stamp = started.isoformat()
        clock = time.monotonic()
        hashes = frozen_hashes()
        row = dict(run_id=run_id, market=market, tier=tier, started_at=stamp, finished_at=None,
                   seconds=0., reevaluated=0, forward_updated=0, seed_evaluated=0, mutation_evaluated=0, llm_proposed=0,
                   llm_valid=0, llm_invalid=0, llm_evaluated=0, invalid=0, new_accepted=0,
                   new_candidate=0, trials_total=0, error=self.fetch_error,
                   seed=seed, budget_exhausted=False, **hashes)
        diverse_parents = options.enabled(options.DIVERSE_PARENTS)
        if diverse_parents:
            row['diverse_parents'] = dict(per_horizon={}, llm=None)
        def stage(name):
            store.write_status(dict(running=True, current=dict(market=store_market, stage=name, started_at=stamp),
                                    **hashes), self.root)
        try:
            stage('seed')
            cfg = MARKETS[market]
            panels = load_panels(market, self.root) if tier == 'all' else load_panels(market, self.root, tier=tier)
            store.write_status({'markets': {store_market: panels.meta}}, self.root)
            splits = {h: make_splits(panels.mask.index, h, panels.windows) for h in cfg['horizons']}
            if diverse_parents:
                parent_dates = panels.mask.index[splits[min(cfg['horizons'])]['train']][::5]
            targets = {h: forward_target(panels, h) for h in cfg['horizons']}
            ledger = store.read_ledger(store_market, self.root)
            seen = {(r['horizon'], r['id']) for r in ledger}
            K = Counter(r['horizon'] for r in ledger)
            row['trials_total'] = sum(K.values())
            old_zoo = store.read_json(self.root / store_market / 'zoo.json', {'factors': []})
            factors = {(f['horizon'], f['id']): dict(f) for f in old_zoo['factors']}
            old_forward = {key: f['forward'] for key, f in factors.items() if 'forward' in f}
            old_status = {key: f['status'] for key, f in factors.items()}
            # Frozen pre-run snapshot (per-factor copies: refresh may reuse and
            # re-classify the loaded dicts in place when a field vanished).
            old_factors = {key: dict(f) for key, f in factors.items()}
            # Acceptances observed run-final before this run, for re_promotion
            # detection: the full append-only event log plus whatever earlier
            # evidence survives the truncated zoo status_history.
            past_accepted = {(e['horizon'], e['id'])
                             for e in store.read_status_events(store_market, self.root)
                             if e.get('to') == 'accepted'}
            for key, factor in factors.items():
                if factor['status'] == 'accepted' or any(
                        hist.get('to') == 'accepted' or hist.get('from') == 'accepted'
                        for hist in factor.get('status_history', [])):
                    past_accepted.add(key)
            # One expression evaluation per id across refresh, redundancy,
            # forward display and ensemble construction in this run.
            values_cache = {}
            # First-classify status of trials first seen in this run (the ledger
            # row status), kept aside because the final pass re-classifies.
            first_status = {}
            def values_for(key, expr):
                if key not in values_cache:
                    values_cache[key] = evaluate_expr(expr, panels.fields)
                return values_cache[key]
            def parent_rank(f):
                try:
                    values = values_for(f['id'], f['expr']).loc[parent_dates] * f['direction']
                except ExprError:
                    return None
                return values.where(panels.mask.loc[parent_dates]).rank(axis=1, method='average')
            def discard_unused_values(key, entries=None, *, finished=False):
                # Rejected expressions with no registration cannot be promoted
                # by a growing K. Do not keep their full panels for the run.
                if entries is None:
                    entries = [factors[h, key] for h in cfg['horizons'] if (h, key) in factors]
                if ((finished or all((h, key) in seen for h in cfg['horizons'])) and
                        not any('forward' in f or evaluate.classify(
                            f['train'], f['val'], K[f['horizon']], evaluate.t_required(K[f['horizon']]))
                            != 'rejected' for f in entries)):
                    values_cache.pop(key, None)
            # Refresh every retained (id, horizon) before constructing the search pool.
            # Commit the refresh as a batch: a budget stop preserves the old snapshot.
            stage('reevaluate')
            grouped = defaultdict(list)
            for key, factor in factors.items():
                grouped[factor['id']].append((key, factor))
            refreshed = {}
            for group in grouped.values():
                if time.monotonic() - clock >= budget_s:
                    row['budget_exhausted'] = True
                    return old_zoo
                try:
                    values = values_for(group[0][1]['id'], group[0][1]['expr'])
                except ExprError as exc:
                    if '缺少字段' not in str(exc):
                        raise
                    # An optional data field (e.g. $funding) vanished: keep the previous
                    # snapshot of this factor rather than crash the run or silently drop it.
                    for key, factor in group:
                        refreshed[key] = factor
                    continue
                for key, factor in group:
                    if time.monotonic() - clock >= budget_s:
                        row['budget_exhausted'] = True
                        return old_zoo
                    h = factor['horizon']
                    metrics = evaluate.evaluate_factor(values, *targets[h], panels.mask, splits[h], h, cfg)
                    row['reevaluated'] += 1
                    if time.monotonic() - clock >= budget_s:
                        row['budget_exhausted'] = True
                        return old_zoo
                    if metrics is not None:
                        refreshed[key] = dict(factor, **metrics)
                discard_unused_values(group[0][1]['id'],
                                      [refreshed[key] for key, _ in group if key in refreshed])
            factors = refreshed
            for key in list(values_cache):
                discard_unused_values(key)
            seeds = [dict(expr=s['expr'], source='seed', family=s['family']) for s in zoo.seed_factors(market)]
            rng = random.Random(seed)
            pool = []
            for h in cfg['horizons']:
                ranked = sorted(({k: v for k, v in f.items() if k != 'forward'}
                                 for f in factors.values() if f['horizon'] == h),
                                key=lambda f: (-f['train']['t'], f['id']))
                if diverse_parents:
                    parents, stats = diverse_select(ranked, 20, parent_rank, parent_dates)
                    row['diverse_parents']['per_horizon'][h] = stats
                    pool.extend(parents)
                else:
                    pool.extend(ranked[:20])
            pool.extend(rng.sample(seeds, min(20, len(seeds))))
            candidate_ids = set()
            def add(expr, source, category=None, into=None):
                try:
                    key = expr_hash(expr)
                except ValueError:
                    row['invalid'] += 1
                    return False
                if key in candidate_ids or all((h, key) in seen for h in cfg['horizons']):
                    return False
                candidate_ids.add(key)
                into.append(dict(expr=expr, source=source, family=category or family(expr)))
                return True
            seed_batch, mutation_batch, llm_batch = [], [], []
            for s in seeds:
                add(s['expr'], 'seed', s['family'], seed_batch)
            made = 0
            weights = None
            if options.enabled(options.FAMILY_WEIGHT):
                # Train-only ledger stats (history before this run's evaluations).
                weights = allocation.pool_weights(
                    pool, allocation.family_yield(ledger, family_fine), family_fine)
            for _ in range(max(0, n_mutations) * 10):
                if made >= n_mutations or not pool:
                    break
                parent = rng.choice(pool) if weights is None else rng.choices(pool, weights)[0]
                for expr in mutate(parent['expr'], rng, pool):
                    made += add(expr, 'mutation', None, mutation_batch)
                    if made >= n_mutations:
                        break
            store.append_ledger(store_market, [], self.root)

            def out_of_time():
                return time.monotonic() - clock >= budget_s

            def evaluate_batch(batch):
                """Evaluate candidates in order; returns per-candidate outcomes for feedback."""
                outcomes = []
                for i, candidate in enumerate(batch):
                    if i % 20 == 0 and out_of_time():
                        row['budget_exhausted'] = True
                        break
                    if i == 0 or candidate['source'] != batch[i-1]['source']:
                        stage(candidate['source'])
                    try:
                        key = expr_hash(candidate['expr'])
                        values = values_for(key, candidate['expr'])
                    except Exception:
                        row['invalid'] += 1
                        outcomes.append(dict(expr=candidate['expr'], status='invalid', reason='cannot_evaluate',
                                             train_screen='fail:cannot_evaluate'))
                        continue
                    valid_candidate = False
                    per_horizon = []
                    for h in cfg['horizons']:
                        if (h, key) in seen:
                            continue
                        metrics = evaluate.evaluate_factor(values, *targets[h], panels.mask, splits[h], h, cfg)
                        if metrics is None:
                            row['invalid'] += 1
                            continue
                        K[h] += 1
                        seen.add((h, key))
                        t_req = evaluate.t_required(K[h])
                        state = evaluate.classify(metrics['train'], metrics['val'], K[h], t_req)
                        first_status[h, key] = state
                        per_horizon.append(dict(
                            horizon=h, status=state, train_t=metrics['train']['t'], train_ic=metrics['train']['ic'],
                            val_ic=metrics['val']['ic'], val_t=metrics['val']['t'],
                            reason=feedback.reject_reason(metrics['train'], metrics['val'], t_req),
                            train_screen=feedback.train_screen(metrics['train'], t_req)))
                        factors[h, key] = dict(id=key, **candidate, horizon=h, first_seen=started.date().isoformat(),
                                               run_id=run_id, status=state, corr_max=0., corr_with=None, **metrics)
                        if (h, key) in old_forward:
                            factors[h, key]['forward'] = old_forward[h, key]
                        trial = dict(ts=stamp, run_id=run_id, id=key, expr=candidate['expr'],
                                     source=candidate['source'], horizon=h, train_t=metrics['train']['t'],
                                     train_ic=metrics['train']['ic'], status=state)
                        # Persist each valid trial before another horizon can fail.
                        store.append_ledger(store_market, [trial], self.root)
                        ledger.append(trial)
                        row['trials_total'] = sum(K.values())
                        if not valid_candidate:
                            row[candidate['source'] + '_evaluated'] += 1
                        valid_candidate = True
                    discard_unused_values(key, finished=True)
                    if per_horizon:
                        best = max(per_horizon, key=lambda r: r['train_t'])
                        outcomes.append(dict(expr=candidate['expr'], **best))
                    else:
                        outcomes.append(dict(expr=candidate['expr'], status='invalid', reason='low_coverage_or_seen',
                                         train_screen='fail:low_coverage'))
                return outcomes

            evaluate_batch(seed_batch)
            llm_cfg = resolve_llm_config(self.root)
            if use_llm and n_llm > 0 and (runner is not None or llm_cfg.get('enabled', True)) and not out_of_time():
                stage('llm')
                top = sorted(factors.values(), key=lambda f: (-f['train']['t'], f['id']))
                if diverse_parents:
                    top, stats = diverse_select(top, 10, parent_rank, parent_dates)
                    row['diverse_parents']['llm'] = stats
                else:
                    top = top[:10]
                # Construct the model view explicitly; never serialize zoo/ledger rows.
                pool_text = json.dumps([dict(expr=f['expr'], horizon=f['horizon'], train_t=f['train']['t'])
                                        for f in top], ensure_ascii=False)
                failures = [r['expr'] for r in ledger if r['status'] == 'rejected'][-10:]

                def after_batch(got):
                    """Evaluate one LLM batch right away; its outcomes steer the next batch."""
                    fresh = []
                    for expr in got:
                        add(expr, 'llm', None, fresh)
                    llm_batch.extend(fresh)
                    summary = summarize_outcomes(evaluate_batch(fresh))
                    if memory:
                        llm_memory.record_batch(self.root, store_market, run_id, batches[0], summary)
                        batches[0] += 1
                    return json.dumps(summary, ensure_ascii=False)

                memory = options.enabled(options.LLM_MEMORY)
                batches = [0]
                history_text = None
                if memory:
                    past = llm_memory.history(self.root, store_market, run_id)
                    history_text = json.dumps(past, ensure_ascii=False) if past else None
                _, stats = llm_propose_batches(market, pool_text, json.dumps(failures), n_llm, runner,
                                               self.root / 'llm_work' / run_id, out_of_time, after_batch,
                                               history_text, tier=tier)
                row.update(stats)
            evaluate_batch(mutation_batch)
            row['trials_total'] = sum(K.values())
            self._classify_and_correlate(factors, K, panels, splits, cfg, values_cache)
            for key, factor in factors.items():
                previous = old_status.get(key)
                if previous and previous != factor['status']:
                    history = list(factor.get('status_history', []))
                    history.append(dict(ts=stamp, run_id=run_id, **{'from': previous, 'to': factor['status']}))
                    factor['status_history'] = history[-5:]
                if previous != factor['status'] and factor['status'] in ('accepted', 'candidate'):
                    row['new_' + factor['status']] += 1
            # Zoo counters for factors first seen in this run: the run-final
            # status of their admission run and their promotion count. Older
            # entries keep working without these fields (unknown, never backfilled).
            for key in first_status:
                factor = factors[key]
                factor['first_final_status'] = factor['status']
                factor['promotions'] = 1 if factor['status'] == 'accepted' else 0
            # All selection is finished. Commit display updates as a batch so a
            # budget stop leaves every previous forward record intact.
            to_update = [f for f in factors.values()
                         if 'forward' in f or f['status'] == 'accepted']
            updates = {}
            if to_update:
                stage('forward')
            labels = {}
            for f in to_update:
                # Registration is cheap and must freeze the actual first
                # acceptance even if the metric update has no budget left.
                forward.register(f, splits[f['horizon']]['ranges'], started.date().isoformat())
            for f in to_update:
                h = f['horizon']
                if time.monotonic() - clock >= budget_s:
                    row['budget_exhausted'] = True
                    break
                if h not in labels:
                    start = min(item['forward']['start'] for item in to_update if item['horizon'] == h)
                    labels[h] = panel.forward_labels(panels, h, start)
                updates[h, f['id']] = forward.evaluate_forward(
                    f, values_cache[f['id']], panels, h, cfg, labels=labels[h])
                if time.monotonic() - clock >= budget_s:
                    row['budget_exhausted'] = True
                    break
            else:
                for key, result in updates.items():
                    factors[key]['forward'] = result
                row['forward_updated'] = len(updates)
            forward_counts = forward.summarize(factors.values())
            horizons = {}
            for h in cfg['horizons']:
                counts = Counter(f['status'] for f in factors.values() if f['horizon'] == h)
                # Pruned rejected rows still count toward both trials and rejections.
                counts['rejected'] += K[h] - sum(counts.values())
                horizons[str(h)] = dict(trials=K[h], t_req=evaluate.t_required(K[h]),
                                        forward=forward_counts.get(str(h), dict.fromkeys(forward.VERDICTS, 0)),
                                        **{s: counts[s] for s in ('accepted', 'candidate', 'rejected', 'redundant')})
            priority = {'accepted': 0, 'candidate': 1, 'redundant': 2, 'rejected': 3}
            ordered = sorted(factors.values(), key=lambda f: (priority[f['status']], -f['train']['t'], f['id'], f['horizon']))
            rejected = 0
            retained = []
            for f in ordered:
                if f['status'] == 'rejected':
                    rejected += 1
                    if rejected > 200:
                        continue
                retained.append(f)
            shortest = min(cfg['horizons'])
            split = {s: splits[shortest]['ranges'][s] for s in ('train', 'val')}
            split.update(rolling=splits[shortest]['rolling'], windows=panels.windows, holdout_sealed=True)
            output = dict(market=market, generated_at=stamp, split=split, horizons=horizons, factors=retained)
            if tier != 'all':
                output['tier'] = tier
            # The run's statuses are final. Record first admissions, transitions
            # and drops in one durable append, then bump the promotion counters
            # of the promoted zoo entries. A crash before this point (budget
            # stop or exception) leaves the log untouched for this run.
            events, promoted = build_status_events(
                run_id, store_market, stamp, factors, old_factors, first_status, K,
                {(f['horizon'], f['id']) for f in retained}, past_accepted)
            for key in promoted:
                factor = factors[key]
                # For entries that predate the counter, this counts observed
                # promotions from now on; the earlier count stays unknown.
                factor['promotions'] = (factor.get('promotions') or 0) + 1
            store.append_status_events(store_market, events, self.root)
            # Preserve measured train/val metrics even if ensemble construction fails.
            store.write_zoo(store_market, output, self.root)
            stage('ensemble')
            ensemble = build_ensemble(market, retained, panels, targets, splits, cfg,
                                      values_cache=values_cache,
                                      all_factors=retained,
                                      horizons_meta=output.get('horizons'))
            store.write_ensemble(store_market, ensemble, self.root)
            try:
                from .live_scores import export_live_scores
                selected_ids = None
                if (options.enabled(options.GREEDY_ENSEMBLE)
                        or options.enabled(options.IC_DEDUP)
                        or options.enabled(options.DSR_GATE)):
                    # Live reference scores must use exactly the ensemble.json factors.
                    selected_ids = {int(h): v['factor_ids'] for h, v in ensemble['horizons'].items() if v}
                if tier == 'all':
                    export_live_scores(market, retained, panels, root=self.root, values_cache=values_cache,
                                       selected_ids=selected_ids)
                else:
                    export_live_scores(market, retained, panels, root=self.root, values_cache=values_cache,
                                       selected_ids=selected_ids, output_market=store_market)
            except Exception as exc:
                import sys
                print(f'live_scores export failed for {market}: {type(exc).__name__}: {exc}', file=sys.stderr)
            try:
                from .quant_targets import write_targets
                if tier == 'all':
                    write_targets(market, self.root, panels=panels)
                else:
                    write_targets(market, self.root, panels=panels, tier=tier)
            except Exception as exc:
                import sys
                print(f'quant_targets export failed for {market}: {type(exc).__name__}: {exc}', file=sys.stderr)
            return output
        except BaseException as exc:
            error = f'{type(exc).__name__}: {exc}'
            row['error'] = '; '.join(filter(None, (row['error'], error)))
            raise
        finally:
            row['finished_at'] = store.timestamp()
            row['seconds'] = round(time.monotonic() - clock + self.fetch_seconds, 6)
            try:
                store.write_status(dict(running=False, current=None, **hashes), self.root)
            finally:
                store.append_run(row, self.root)

    @staticmethod
    def _classify_and_correlate(factors, K, panels, splits, cfg, values_cache=None):
        def ranks(f, dates):
            values = (values_cache[f['id']] if values_cache is not None
                      else evaluate_expr(f['expr'], panels.fields))
            values = values.loc[dates] * f['direction']
            return values.where(panels.mask.loc[dates]).rank(axis=1, method='average')
        for h in cfg['horizons']:
            visible = splits[h]['train'] | splits[h]['val']
            dates = panels.mask.index[visible][::5]
            # Only accepted factors are compared again. Keep their ranks for this
            # horizon so a large pool cannot thrash an LRU and recompute expressions.
            kept = []
            current = sorted((f for f in factors.values() if f['horizon'] == h),
                             key=lambda f: (-f['train']['t'], f['first_seen'], f['run_id'], f['id']))
            for f in current:
                f['status'] = evaluate.classify(f['train'], f['val'], K[h], evaluate.t_required(K[h]))
                f['corr_max'], f['corr_with'] = 0., None
                if f['status'] not in ('accepted', 'candidate'):
                    continue
                rank = ranks(f, dates)
                for other, other_rank in kept:
                    corr = evaluate.cross_corr(rank, other_rank, dates)
                    if corr > f['corr_max']:
                        f['corr_max'], f['corr_with'] = corr, other['id']
                if f['corr_max'] >= CORR_REDUNDANT:
                    f['status'] = 'redundant'
                elif f['status'] == 'accepted':
                    kept.append((f, rank))
