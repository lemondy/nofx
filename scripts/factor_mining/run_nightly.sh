#!/bin/sh
set -u
FM_SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
FM_REPO_DIR=$(CDPATH= cd -- "$FM_SCRIPT_DIR/../.." && pwd)
AR_PYTHON=${AR_PYTHON:-/Users/zhangyun/workspace/nofx/.venv/bin/python}
FM_ROOT=${FACTOR_MINING_DIR:-/Users/zhangyun/workspace/nofx/data/factor_mining}
mkdir -p "$FM_ROOT"
FM_LOG=$FM_ROOT/nightly.log
if [ -f "$FM_LOG" ] && [ "$(wc -c < "$FM_LOG")" -gt 2097152 ]; then
    : > "$FM_LOG"
fi
cd "$FM_REPO_DIR" || exit 1
PYTHONPATH="$FM_REPO_DIR${PYTHONPATH:+:$PYTHONPATH}"
PYTHONDONTWRITEBYTECODE=1
NOFX_REPO_ROOT=${NOFX_REPO_ROOT:-$FM_REPO_DIR}
NOFX_DB=${NOFX_DB:-$FM_REPO_DIR/data/data.db}
FM_LLM_PROVIDER=${FM_LLM_PROVIDER:-}
FM_LLM_MODEL_ID=${FM_LLM_MODEL_ID:-}
FM_IC_DEDUP=${FM_IC_DEDUP:-1}
FM_DSR_WARN=${FM_DSR_WARN:-1}
FM_QLIB_MINING=${FM_QLIB_MINING:-1}
export PYTHONPATH PYTHONDONTWRITEBYTECODE NOFX_REPO_ROOT NOFX_DB FM_LLM_PROVIDER FM_LLM_MODEL_ID FM_IC_DEDUP FM_DSR_WARN FM_QLIB_MINING
# Data pre-flight: the Binance proxy occasionally drops for minutes. Before each market's
# mining run, retry a fetch-only pass (incremental, so cheap) up to FM_FETCH_RETRIES rounds,
# FM_FETCH_RETRY_SLEEP seconds apart. The extra waiting (sleeps plus later rounds) is capped
# at FM_FETCH_BUDGET seconds in total across both markets (default 2400 = 40 min), so the
# job cannot slip into the next day. When it never succeeds we log `fetch preflight FAILED`
# and carry on exactly as before (stale data is then used and recorded as a fetch error).
fm_uint() { case $1 in ''|*[!0-9]*) echo "$2" ;; *) echo "$1" ;; esac; }
FM_FETCH_RETRIES=$(fm_uint "${FM_FETCH_RETRIES:-4}" 4)
FM_FETCH_RETRY_SLEEP=$(fm_uint "${FM_FETCH_RETRY_SLEEP:-600}" 600)
FM_FETCH_BUDGET=$(fm_uint "${FM_FETCH_BUDGET:-2400}" 2400)
FM_FETCH_DEADLINE=$(( $(date +%s) + FM_FETCH_BUDGET ))
fetch_preflight() {
    fp_market=$1
    fp_round=1
    [ "$FM_FETCH_RETRIES" -gt 0 ] || return 0
    while :; do
        echo "fetch preflight $fp_market round $fp_round/$FM_FETCH_RETRIES $(date '+%H:%M:%S')"
        "$AR_PYTHON" -m scripts.factor_mining.run_mining --market "$fp_market" --fetch-only
        fp_rc=$?
        if [ "$fp_rc" -eq 0 ]; then
            echo "fetch preflight OK: $fp_market"
            return 0
        fi
        if [ "$fp_rc" -eq 2 ]; then
            echo "fetch preflight FAILED: $fp_market (another factor-mining run holds the lock)"
            return 1
        fi
        if [ "$fp_round" -ge "$FM_FETCH_RETRIES" ]; then
            echo "fetch preflight FAILED: $fp_market after $fp_round rounds (exit $fp_rc); continuing with existing data"
            return 1
        fi
        if [ $(( $(date +%s) + FM_FETCH_RETRY_SLEEP )) -ge "$FM_FETCH_DEADLINE" ]; then
            echo "fetch preflight FAILED: $fp_market after $fp_round rounds (exit $fp_rc, retry budget ${FM_FETCH_BUDGET}s exhausted); continuing with existing data"
            return 1
        fi
        echo "fetch preflight $fp_market exit $fp_rc, retrying in ${FM_FETCH_RETRY_SLEEP}s"
        sleep "$FM_FETCH_RETRY_SLEEP"
        fp_round=$(( fp_round + 1 ))
    done
}
# US factor mining is paused by default (2026-11-06: price/volume and fundamental factor
# studies found no stable US premium). The US daily bars are still fetched because the
# fq_us momentum and volscale target steps below read them. FM_US_MINING=1 restores mining.
FM_US_MINING=${FM_US_MINING:-0}
FM_HK_MINING=${FM_HK_MINING:-1}
FM_US_PERP_MAP=${FM_US_PERP_MAP:-$FM_ROOT/../cache/usstock_symbols.json}
for FM_MARKET in crypto us hk; do
    (
        echo "=== $FM_MARKET $(date '+%Y-%m-%d %H:%M:%S') ==="
        if [ "$FM_MARKET" = us ] && [ "$FM_US_MINING" != 1 ]; then
            echo "us mining paused (FM_US_MINING=$FM_US_MINING); fetching us bars only"
            [ "$FM_FETCH_RETRIES" -gt 0 ] || FM_FETCH_RETRIES=1
            fetch_preflight us || echo "us fetch-only failed; us targets use existing bars"
            if [ "$FM_QLIB_MINING" = 1 ]; then
                echo "=== us qlib $(date '+%Y-%m-%d %H:%M:%S') ==="
                "$AR_PYTHON" -m scripts.factor_mining.qlib_kernel --market us --root "$FM_ROOT" || \
                    echo "us qlib exited non-zero"
            fi
            exit 0
        fi
        if [ "$FM_MARKET" = hk ] && [ "$FM_HK_MINING" != 1 ]; then
            echo "hk mining paused (FM_HK_MINING=$FM_HK_MINING); skipping"
            exit 0
        fi
        fetch_preflight "$FM_MARKET" || true
        "$AR_PYTHON" -m scripts.factor_mining.run_mining --market "$FM_MARKET" \
            --mutations "${FM_MUTATIONS:-1500}" --llm "${FM_LLM:-60}" || \
            echo "$FM_MARKET exited non-zero"
        if [ "$FM_QLIB_MINING" = 1 ]; then
            echo "=== $FM_MARKET qlib $(date '+%Y-%m-%d %H:%M:%S') ==="
            "$AR_PYTHON" -m scripts.factor_mining.qlib_kernel --market "$FM_MARKET" --root "$FM_ROOT" || \
                echo "$FM_MARKET qlib exited non-zero"
        fi
    ) >> "$FM_LOG" 2>&1
done
(
    echo "=== us momentum targets $(date '+%Y-%m-%d %H:%M:%S') ==="
    "$AR_PYTHON" -m scripts.factor_mining.quant_targets --market us --root "$FM_ROOT" --perp-map "$FM_US_PERP_MAP" --write || \
        echo "us momentum targets exited non-zero"
) >> "$FM_LOG" 2>&1
(
    echo "=== us volscale targets $(date '+%Y-%m-%d %H:%M:%S') ==="
    "$AR_PYTHON" -m scripts.factor_mining.quant_targets --market us --root "$FM_ROOT" --perp-map "$FM_US_PERP_MAP" --rule volscale --write || \
        echo "us volscale targets exited non-zero"
) >> "$FM_LOG" 2>&1
(
    echo "=== promotion report $(date '+%Y-%m-%d %H:%M:%S') ==="
    NOFX_DB="${NOFX_DB:-/Users/zhangyun/workspace/nofx/data/data.db}" \
    FACTOR_MINING_DIR="$FM_ROOT" \
    PROMOTION_DIR="${PROMOTION_DIR:-/Users/zhangyun/workspace/nofx/data/promotion}" \
    "$AR_PYTHON" -m scripts.promotion.report || \
        echo "promotion report exited non-zero"
) >> "$FM_LOG" 2>&1
(
    echo "=== dsr quality audit $(date '+%Y-%m-%d %H:%M:%S') ==="
    "$AR_PYTHON" -m scripts.backtest.dsr_audit --root "$FM_ROOT" \
        --out-json "$FM_ROOT/dsr_audit.json" --out-md "$FM_ROOT/dsr_audit.md" || \
        echo "dsr quality audit exited non-zero"
) >> "$FM_LOG" 2>&1
(
    echo "=== pipeline lifecycle $(date '+%Y-%m-%d %H:%M:%S') ==="
    "$AR_PYTHON" -m scripts.factor_mining.pipeline_lifecycle --root "$FM_ROOT" \
        --promotion-dir "${PROMOTION_DIR:-/Users/zhangyun/workspace/nofx/data/promotion}" \
        --db "$NOFX_DB" || \
        echo "pipeline lifecycle exited non-zero"
) >> "$FM_LOG" 2>&1
