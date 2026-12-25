import { useEffect, useMemo, useRef, useState } from 'react'
import { Badge, Button, Card, EmptyState } from '../components/ui'
import {
  L,
  fmtInt,
  fmtNum,
  fmtText,
  isNum,
} from '../components/factorMining/format'
import { getAuthHeaders } from '../lib/api/helpers'
import {
  approvePromotionPair,
  rollbackPromotionPair,
} from '../lib/api/promotion'
import type {
  BeatsLiveStatus,
  LifecycleStatus,
  PromotionComparison,
  PromotionPair,
  PromotionReport,
  PromotionStats,
  PromotionVerdict,
} from '../types/promotion'

type BadgeVariant = 'up' | 'warn' | 'neutral' | 'down' | 'info'

const VERDICT_VARIANT: Record<PromotionVerdict, BadgeVariant> = {
  ready: 'up',
  promote: 'up',
  pass: 'up',
  holdback_done: 'up',
  holdback_ok: 'info',
  hold: 'warn',
  inconclusive: 'warn',
  fewer_trades: 'warn',
  rollback_suggested: 'down',
  harm_stop: 'down',
  fail: 'down',
  reject: 'down',
  insufficient: 'neutral',
  pending: 'neutral',
  ended: 'neutral',
}

const STAGE_LABEL: Record<string, { zh: string; en: string; variant: BadgeVariant }> = {
  live_approved: { zh: '已实盘', en: 'Live Approved', variant: 'up' },
  paper_validation: { zh: '模拟盘验证中', en: 'Paper Validation', variant: 'info' },
  paper_candidate: { zh: '候选已生成', en: 'Paper Candidate', variant: 'up' },
  s1_passed: { zh: 'S1 已通过', en: 'S1 Passed', variant: 'up' },
  s1_rejected: { zh: 'S1 未通过', en: 'S1 Rejected', variant: 'warn' },
  no_data: { zh: '暂无 S1 数据', en: 'No S1 Data', variant: 'neutral' },
}

const percent = (value: unknown) =>
  isNum(value) ? `${(value * 100).toFixed(2)}%` : '—'
const percentagePoints = (value: unknown) =>
  isNum(value) ? `${(value * 100).toFixed(2)} pp` : '—'

function metrics(language: string) {
  return [
    { key: 'n', label: L('笔数', 'Trades', language), format: fmtInt },
    {
      key: 'net_pnl_usdt',
      label: L('净盈亏 (USDT)', 'Net P&L (USDT)', language),
      format: (value: unknown) => fmtNum(value, 2),
    },
    {
      key: 'period_return',
      label: L('期间收益', 'Period return', language),
      format: percent,
    },
    { key: 'max_drawdown', label: 'MaxDD', format: percent },
    {
      key: 'win_rate',
      label: L('胜率', 'Win rate', language),
      format: percent,
    },
    {
      key: 'avg_r',
      label: 'avgR',
      format: (value: unknown) => fmtNum(value, 3),
    },
  ] satisfies {
    key: keyof PromotionStats
    label: string
    format: (value: unknown) => string
  }[]
}

function Progress({
  label,
  value,
  min,
  days = false,
}: {
  label: string
  value?: number | null
  min: number
  days?: boolean
}) {
  const current = isNum(value) ? Math.max(0, Math.min(value, min)) : 0
  return (
    <div className="min-w-0">
      <div className="mb-1 flex flex-wrap justify-between gap-x-2 text-xs text-fg-3">
        <span>{label}</span>
        <span className="tabular-nums text-fg-2">
          {days ? fmtNum(value, 2) : fmtInt(value)} /{' '}
          {fmtNum(min, days && !Number.isInteger(min) ? 2 : 0)}
        </span>
      </div>
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={min}
        aria-valuenow={current}
        className="h-1.5 overflow-hidden rounded-full bg-surface-2"
      >
        <div
          className="h-full rounded-full bg-brand"
          style={{ width: `${(current / min) * 100}%` }}
        />
      </div>
    </div>
  )
}

function Comparison({
  label,
  comparison,
  rates = false,
  sample,
  note,
}: {
  label: string
  comparison?: PromotionComparison | null
  rates?: boolean
  sample: string
  note?: string | null
}) {
  const format = rates ? percentagePoints : (v: unknown) => fmtNum(v, 3)
  return (
    <div className="min-w-0 rounded-md bg-surface-2 p-3 text-[13px]">
      <p className="font-medium text-fg-2">{label}</p>
      <p className="mt-1 break-words tabular-nums">
        {format(comparison?.mean_diff)} · {sample}
      </p>
      {comparison?.ci95 && (
        <p className="mt-1 break-words text-xs text-fg-2">
          95% CI [{comparison.ci95.map(format).join(', ')}]
        </p>
      )}
      {note && <p className="mt-1 break-words text-xs text-fg-3">{note}</p>}
    </div>
  )
}

function LifecycleBanner({
  lifecycle,
  language,
}: {
  lifecycle: LifecycleStatus
  language: string
}) {
  const markets = lifecycle.markets ? Object.entries(lifecycle.markets) : []
  if (markets.length === 0) return null

  return (
    <Card
      className="mb-4 p-4"
      role="region"
      aria-label={L('因子闭环生命周期', 'Closed-Loop Factor Lifecycle', language)}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-fg">
            {L('闭环因子生命周期', 'Closed-Loop Factor Lifecycle', language)}
          </h2>
          <p className="mt-0.5 text-xs text-fg-3">
            {L(
              '每日挖掘 → S1 筛选 → 模拟盘验证 → 实盘审批',
              'Daily Mining → S1 Gate → Paper Validation → Live Approval',
              language
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs text-fg-3">
          {isNum(lifecycle.ready_count) && lifecycle.ready_count > 0 && (
            <Badge variant="up">
              {L(
                `${lifecycle.ready_count} 个待审批`,
                `${lifecycle.ready_count} ready`,
                language
              )}
            </Badge>
          )}
          {lifecycle.updated_at && (
            <span>
              {L('同步于', 'Synced', language)} {lifecycle.updated_at}
            </span>
          )}
        </div>
      </div>

      <div className="mt-3 grid gap-3 sm:grid-cols-3">
        {markets.map(([market, status]) => {
          const stageMeta = STAGE_LABEL[status.stage] ?? {
            zh: status.stage,
            en: status.stage,
            variant: 'neutral' as BadgeVariant,
          }
          return (
            <div
              key={market}
              className="min-w-0 rounded-md border border-line bg-surface-2/50 p-3 text-xs"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold uppercase text-fg">
                  {market}
                </span>
                <Badge variant={stageMeta.variant} size="xs">
                  {L(stageMeta.zh, stageMeta.en, language)}
                </Badge>
              </div>
              <p className="mt-1.5 text-fg-3">
                as_of: <span className="text-fg-2">{fmtText(status.as_of)}</span>
              </p>
              {status.candidate_targets_path && (
                <p className="mt-1 break-all text-fg-3">
                  targets:{' '}
                  <code className="text-fg-2">{status.candidate_targets_path}</code>
                </p>
              )}
              {status.reason && (
                <p className="mt-1 break-words text-fg-3">{status.reason}</p>
              )}
            </div>
          )
        })}
      </div>
    </Card>
  )
}

const VENUE_LABEL: Record<string, { zh: string; en: string; variant: BadgeVariant }> = {
  ui_running: { zh: 'UI 模拟运行中', en: 'UI Paper Running', variant: 'up' },
  ui_stopped: { zh: 'UI 模拟待启动', en: 'UI Paper Stopped', variant: 'warn' },
  ui_stopped_shadow_running: { zh: 'UI 待启动 · 影子追踪中', en: 'UI Stopped · Shadow Live', variant: 'info' },
  shadow_running: { zh: '影子账本追踪中', en: 'Shadow Tracking', variant: 'info' },
  s1_only: { zh: '仅 S1 回测', en: 'S1 Only', variant: 'neutral' },
}

function BeatsLivePanel({
  status,
  language,
}: {
  status: BeatsLiveStatus
  language: string
}) {
  const items = Array.isArray(status.items) ? status.items : []
  if (items.length === 0) return null
  const base = status.live_baseline
  return (
    <Card className="mb-4 p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-fg">
            {L('模拟 vs 实盘胜出榜', 'Paper vs Live Outperformers', language)}
          </h2>
          <p className="mt-0.5 text-xs text-fg-3">
            {L(
              `对照基线：${base?.us_name ?? '因子量化-美股（实盘）'} · ${base?.us_rule ?? 'mom_ls_invvol_v1'}`,
              `Live baseline: ${base?.us_name ?? 'US Live'} · ${base?.us_rule ?? 'mom_ls_invvol_v1'}`,
              language
            )}
            {isNum(base?.us_return_pct)
              ? ` · ${L('实盘累计', 'Live ret', language)} ${(base.us_return_pct * 100).toFixed(2)}%`
              : ''}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <Badge variant="up">
            {L(
              `S1 优于实盘 ${status.s1_beats_live_count ?? 0}`,
              `${status.s1_beats_live_count ?? 0} beat live (S1)`,
              language
            )}
          </Badge>
          {isNum(status.s2_beats_live_count) && status.s2_beats_live_count > 0 && (
            <Badge variant="info">
              {L(
                `S2 领先实盘 ${status.s2_beats_live_count}`,
                `${status.s2_beats_live_count} ahead (S2)`,
                language
              )}
            </Badge>
          )}
        </div>
      </div>

      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[720px] border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-line text-fg-3">
              <th className="py-2 pr-3 font-medium">{L('策略', 'Strategy', language)}</th>
              <th className="py-2 pr-3 font-medium">{L('S1 判定', 'S1 vs Live', language)}</th>
              <th className="py-2 pr-3 font-medium">{L('S1 指标', 'S1 Metrics', language)}</th>
              <th className="py-2 pr-3 font-medium">{L('S2 前向 / 差值', 'S2 Return / Δ', language)}</th>
              <th className="py-2 font-medium">{L('落地状态', 'Deployment', language)}</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => {
              const vMeta = VENUE_LABEL[item.venue] ?? {
                zh: item.venue,
                en: item.venue,
                variant: 'neutral' as BadgeVariant,
              }
              const s1Badge: { label: string; variant: BadgeVariant } =
                item.s1_beats_live === true
                  ? {
                      label:
                        item.s1_verdict === 'screen_pass'
                          ? L(`✓ 优于实盘 · 过筛 (K=${item.s1_k ?? '-'})`, `✓ Beats Live · Pass (K=${item.s1_k ?? '-'})`, language)
                          : L(`✓ 优于实盘 · 部分 (K=${item.s1_k ?? '-'})`, `✓ Beats Live · Partial (K=${item.s1_k ?? '-'})`, language),
                      variant: item.s1_verdict === 'screen_pass' ? 'up' : 'warn',
                    }
                  : item.s1_beats_live === false
                    ? {
                        label: L(`✗ 弱于实盘 (K=${item.s1_k ?? '-'})`, `✗ Below Live (K=${item.s1_k ?? '-'})`, language),
                        variant: 'down',
                      }
                    : {
                        label: L('观测中', 'Observing', language),
                        variant: 'neutral',
                      }
              return (
                <tr key={item.id} className="border-b border-line/60 align-top">
                  <td className="py-2 pr-3">
                    <div className="font-medium text-fg">{item.name}</div>
                    {item.trader_name && (
                      <div className="text-[11px] text-fg-3">{item.trader_name}</div>
                    )}
                    {item.note && (
                      <div className="mt-0.5 text-[11px] text-fg-3">{item.note}</div>
                    )}
                  </td>
                  <td className="py-2 pr-3 whitespace-nowrap">
                    <Badge variant={s1Badge.variant} size="xs">
                      {s1Badge.label}
                    </Badge>
                  </td>
                  <td className="py-2 pr-3 tabular-nums text-fg-2">
                    {isNum(item.s1_return_pct) ? (
                      <div>
                        {(item.s1_return_pct * 100 >= 0 ? '+' : '') + (item.s1_return_pct * 100).toFixed(1)}%
                        {isNum(item.s1_sharpe) ? ` · SR ${item.s1_sharpe.toFixed(2)}` : ''}
                        {isNum(item.s1_max_dd) ? ` · DD ${(item.s1_max_dd * 100).toFixed(1)}%` : ''}
                      </div>
                    ) : (
                      <span>—</span>
                    )}
                    {item.s1_summary && (
                      <div className="mt-0.5 text-[11px] text-fg-3">{item.s1_summary}</div>
                    )}
                  </td>
                  <td className="py-2 pr-3 tabular-nums whitespace-nowrap">
                    {isNum(item.paper_return_pct) ? (
                      <div>
                        <span className="text-fg-2">
                          {(item.paper_return_pct * 100 >= 0 ? '+' : '') + (item.paper_return_pct * 100).toFixed(2)}%
                        </span>
                        {isNum(item.s2_delta_vs_live_pct) && (
                          <span
                            className={`ml-1.5 text-[11px] ${item.s2_beats_live ? 'text-up' : 'text-down'}`}
                          >
                            ({item.s2_delta_vs_live_pct >= 0 ? '+' : ''}
                            {(item.s2_delta_vs_live_pct * 100).toFixed(2)} pp)
                          </span>
                        )}
                      </div>
                    ) : (
                      <span className="text-fg-3">—</span>
                    )}
                  </td>
                  <td className="py-2 whitespace-nowrap">
                    <Badge variant={vMeta.variant} size="xs">
                      {L(vMeta.zh, vMeta.en, language)}
                    </Badge>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </Card>
  )
}

function PairCard({
  pair,
  language,
  onMutated,
}: {
  pair: PromotionPair
  language: string
  onMutated: () => void
}) {
  const [confirmMode, setConfirmMode] = useState<'approve' | 'rollback' | null>(
    null
  )
  const [rollbackReason, setRollbackReason] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)

  const rows = metrics(language)
  const minDays = isNum(pair.min_days) ? Math.max(7, pair.min_days) : 7
  const minTrades =
    isNum(pair.min_trades) && pair.min_trades > 0 ? pair.min_trades : 20
  const verdict = pair.verdict ?? 'insufficient'
  const badgeVariant: BadgeVariant = VERDICT_VARIANT[verdict] ?? 'neutral'

  const isFQ = Boolean(
    pair.source === 'fq_report' ||
      pair.stage === 'S2' ||
      pair.mode === 'pair' ||
      isNum(pair.nw_z) ||
      isNum(pair.cum_return) ||
      isNum(pair.common_rebalances) ||
      isNum(pair.candidate?.sharpe) ||
      isNum(pair.candidate?.cum_return)
  )
  const fqMinDays = isNum(pair.thresholds?.min_days)
    ? pair.thresholds.min_days
    : isNum(pair.min_days)
      ? pair.min_days
      : 126
  const fqMinRebalances = isNum(pair.thresholds?.min_rebalances)
    ? pair.thresholds.min_rebalances
    : 6
  const fqRebalances =
    (pair.mode === 'pair' ? pair.common_rebalances : pair.rebalances) ??
    pair.candidate?.rebalances

  const hasLiveTrader = Boolean(pair.live_trader_id && pair.live_trader_id.trim())
  const eligibleVerdict =
    verdict === 'ready' || verdict === 'promote' || verdict === 'pass'
  const canApprove =
    eligibleVerdict &&
    hasLiveTrader &&
    !pair.promoted_at &&
    !pair.ended_at &&
    !pair.rolled_back_at
  const needsLiveBindingBadge =
    eligibleVerdict &&
    !hasLiveTrader &&
    !pair.promoted_at &&
    !pair.ended_at &&
    !pair.rolled_back_at
  const canRollback = Boolean(pair.promoted_at && !pair.rolled_back_at)

  const handleConfirm = async () => {
    if (!confirmMode) return
    setSubmitting(true)
    setActionError(null)
    try {
      if (confirmMode === 'approve') {
        await approvePromotionPair(pair.id)
      } else {
        await rollbackPromotionPair(pair.id, rollbackReason)
      }
      setConfirmMode(null)
      setRollbackReason('')
      onMutated()
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : L('操作失败', 'Action failed', language)
      )
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Card
      className="min-w-0 p-4"
      role="article"
      aria-label={pair.title || pair.id}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <h2 className="break-words text-[15px] font-semibold">
            {pair.title || pair.id}
          </h2>
          <p className="mt-1 break-all text-xs text-fg-3">
            feature: {fmtText(pair.feature)}
          </p>
          {pair.candidate_targets && (
            <p className="mt-1 break-all text-xs text-fg-3">
              targets: {pair.candidate_targets}
            </p>
          )}
          <p className="mt-1 break-words text-xs text-fg-3">
            {L('开始于', 'Started', language)}{' '}
            {fmtText(pair.started_at || pair.start || pair.start_as_of)}
          </p>
          {pair.ended_at && (
            <p className="mt-1 break-words text-xs text-fg-3">
              {L('已结束于', 'Ended', language)} {fmtText(pair.ended_at)}
            </p>
          )}
          {(pair.promoted_at || pair.holdback_until || pair.rolled_back_at) && (
            <div className="mt-2 flex flex-wrap gap-1.5 text-xs">
              {pair.promoted_at && (
                <Badge variant="info" size="xs">
                  {L('已上线', 'Promoted', language)}: {pair.promoted_at}
                </Badge>
              )}
              {pair.holdback_until && (
                <Badge variant="neutral" size="xs">
                  {L('保留对照至', 'Holdback until', language)}:{' '}
                  {pair.holdback_until}
                </Badge>
              )}
              {pair.rolled_back_at && (
                <Badge variant="warn" size="xs">
                  {L('已回滚', 'Rolled back', language)}: {pair.rolled_back_at}
                </Badge>
              )}
            </div>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant={badgeVariant}>{verdict}</Badge>
          {needsLiveBindingBadge && (
            <Badge variant="warn" size="xs">
              {L(
                '未绑定实盘交易员，仅在模拟观测',
                'No live trader bound (paper observation only)',
                language
              )}
            </Badge>
          )}
          {canApprove && (
            <Button
              size="sm"
              variant="up"
              onClick={() => {
                setActionError(null)
                setConfirmMode('approve')
              }}
            >
              {L('应用到实盘', 'Apply to Live', language)}
            </Button>
          )}
          {canRollback && (
            <Button
              size="sm"
              variant={verdict === 'rollback_suggested' ? 'down' : 'danger'}
              onClick={() => {
                setActionError(null)
                setConfirmMode('rollback')
              }}
            >
              {L('回滚实盘', 'Rollback Live', language)}
            </Button>
          )}
        </div>
      </div>

      {confirmMode && (
        <div
          role="dialog"
          aria-label={
            confirmMode === 'approve'
              ? L('确认应用到实盘', 'Confirm Apply to Live', language)
              : L('确认回滚实盘', 'Confirm Rollback Live', language)
          }
          className="mt-3 rounded-md border border-line bg-surface-2 p-3 text-xs"
        >
          {confirmMode === 'approve' ? (
            <div className="space-y-1.5 text-fg-2">
              <p className="font-semibold text-fg">
                {L(
                  '确认将该候选配置应用到正式实盘交易员？',
                  'Confirm applying this candidate configuration to the live trader?',
                  language
                )}
              </p>
              <p>
                ID: <code className="text-fg">{pair.id}</code>
                {pair.live_trader_id && (
                  <>
                    {' · '}
                    {L('实盘交易员', 'Live trader', language)}:{' '}
                    <code className="text-fg">{pair.live_trader_id}</code>
                  </>
                )}
              </p>
              {pair.feature && (
                <p>
                  {L('变更字段', 'Feature', language)}:{' '}
                  <code>
                    {pair.feature} = {JSON.stringify(pair.feature_value)}
                  </code>
                </p>
              )}
              {pair.candidate_targets && (
                <p>
                  {L('目标权重文件', 'Target file', language)}:{' '}
                  <code>{pair.candidate_targets}</code>
                </p>
              )}
              <p className="text-fg-3">
                {L(
                  '操作前将自动备份 SQLite 数据库及旧目标文件，并开启 28 天保留对照观察期。',
                  'A SQLite database backup and previous target snapshot will be created automatically, followed by a 28-day holdback observation period.',
                  language
                )}
              </p>
            </div>
          ) : (
            <div className="space-y-2 text-fg-2">
              <p className="font-semibold text-down">
                {L(
                  '确认回滚正式实盘交易员至上线前备份配置？',
                  'Confirm rolling back the live trader to its pre-promotion backup config?',
                  language
                )}
              </p>
              <p className="text-fg-3">
                {L(
                  '将自动备份当前数据库、恢复原策略配置/目标权重并热重载交易员。',
                  'This will backup the current database, restore the pre-promotion config/targets, and reload the trader.',
                  language
                )}
              </p>
              <input
                type="text"
                aria-label={L('回滚原因（可选）', 'Rollback reason (optional)', language)}
                placeholder={L('回滚原因（可选）', 'Rollback reason (optional)', language)}
                value={rollbackReason}
                onChange={(e) => setRollbackReason(e.target.value)}
                className="w-full rounded border border-line bg-surface-1 px-2.5 py-1.5 text-xs text-fg focus:outline-none focus:ring-1 focus:ring-brand"
              />
            </div>
          )}

          {actionError && (
            <p role="alert" className="mt-2 text-xs text-down">
              {actionError}
            </p>
          )}

          <div className="mt-3 flex flex-wrap justify-end gap-2">
            <Button
              size="sm"
              variant="secondary"
              disabled={submitting}
              onClick={() => {
                setConfirmMode(null)
                setActionError(null)
              }}
            >
              {L('取消', 'Cancel', language)}
            </Button>
            <Button
              size="sm"
              variant={confirmMode === 'approve' ? 'up' : 'down'}
              loading={submitting}
              onClick={() => void handleConfirm()}
            >
              {confirmMode === 'approve'
                ? L('确认应用到实盘', 'Confirm Apply', language)
                : L('确认回滚', 'Confirm Rollback', language)}
            </Button>
          </div>
        </div>
      )}

      {isFQ ? (
        <>
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            <Progress
              label={L(
                'S2 交易日数 / 最少天数',
                'S2 trading days / minimum',
                language
              )}
              value={pair.n_days}
              min={fqMinDays}
            />
            <Progress
              label={L(
                '共同调仓次数 / 最少次数',
                'Rebalances / minimum',
                language
              )}
              value={fqRebalances}
              min={fqMinRebalances}
            />
          </div>

          {pair.control ? (
            <table className="mt-4 w-full table-fixed border-collapse text-xs sm:text-[13px]">
              <caption className="sr-only">
                {L('因子量化 S2 配对指标', 'Factor-quant S2 pair metrics', language)}
              </caption>
              <thead>
                <tr className="border-b border-line text-fg-3">
                  <th scope="col" className="w-[34%] py-2 text-left font-medium">
                    {L('指标', 'Metric', language)}
                  </th>
                  {(['candidate', 'control'] as const).map((role) => (
                    <th
                      key={role}
                      scope="col"
                      className="px-1 py-2 text-right font-medium"
                    >
                      {role === 'candidate'
                        ? L('候选', 'Candidate', language)
                        : L('对照', 'Control', language)}
                      <span className="mt-1 block break-all text-[10px] font-normal">
                        {fmtText(pair[role]?.trader_id || pair[`${role}_trader_id`])}
                      </span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {[
                  {
                    label: L('累计收益', 'Cumulative return', language),
                    cand: percent(pair.candidate?.cum_return),
                    ctrl: percent(pair.control?.cum_return),
                  },
                  {
                    label: 'MaxDD',
                    cand: percent(pair.candidate?.max_drawdown),
                    ctrl: percent(pair.control?.max_drawdown),
                  },
                  {
                    label: 'Sharpe',
                    cand: fmtNum(pair.candidate?.sharpe, 2),
                    ctrl: fmtNum(pair.control?.sharpe, 2),
                  },
                  {
                    label: L('日均收益', 'Mean daily return', language),
                    cand: percent(pair.candidate?.mean_daily_return),
                    ctrl: percent(pair.control?.mean_daily_return),
                  },
                  {
                    label: L('调仓次数', 'Rebalances', language),
                    cand: fmtInt(pair.candidate?.rebalances),
                    ctrl: fmtInt(pair.control?.rebalances),
                  },
                  {
                    label: L('交易日数', 'Trading days', language),
                    cand: fmtInt(pair.candidate?.n_days),
                    ctrl: fmtInt(pair.control?.n_days),
                  },
                  {
                    label: L('25% 熔断', '25% Kill Switch', language),
                    cand: pair.candidate?.kill_fired ? 'YES' : 'NO',
                    ctrl: pair.control?.kill_fired ? 'YES' : 'NO',
                  },
                ].map((row) => (
                  <tr key={row.label} className="border-b border-line">
                    <th
                      scope="row"
                      className="break-words py-2 text-left font-normal text-fg-3"
                    >
                      {row.label}
                    </th>
                    <td className="break-all px-1 py-2 text-right tabular-nums">
                      {row.cand}
                    </td>
                    <td className="break-all px-1 py-2 text-right tabular-nums">
                      {row.ctrl}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <dl className="mt-4 grid grid-cols-2 gap-3 rounded-md border border-line p-3 text-xs sm:grid-cols-3 lg:grid-cols-6">
              <div>
                <dt className="text-fg-3">{L('累计收益', 'Cum return', language)}</dt>
                <dd className="mt-1 tabular-nums">{percent(pair.cum_return)}</dd>
              </div>
              <div>
                <dt className="text-fg-3">MaxDD</dt>
                <dd className="mt-1 tabular-nums">{percent(pair.max_drawdown)}</dd>
              </div>
              <div>
                <dt className="text-fg-3">NW z</dt>
                <dd className="mt-1 tabular-nums">{fmtNum(pair.nw_z, 2)}</dd>
              </div>
              <div>
                <dt className="text-fg-3">{L('日均收益', 'Mean daily', language)}</dt>
                <dd className="mt-1 tabular-nums">{percent(pair.mean_daily_return)}</dd>
              </div>
              <div>
                <dt className="text-fg-3">{L('交易日数', 'Days', language)}</dt>
                <dd className="mt-1 tabular-nums">{fmtInt(pair.n_days)}</dd>
              </div>
              <div>
                <dt className="text-fg-3">{L('调仓次数', 'Rebalances', language)}</dt>
                <dd className="mt-1 tabular-nums">{fmtInt(fqRebalances)}</dd>
              </div>
            </dl>
          )}
        </>
      ) : (
        <>
          <div className="mt-4 grid gap-3 sm:grid-cols-3">
            <Progress
              label={L('已运行天数 / 最少天数', 'Elapsed days / minimum', language)}
              value={pair.elapsed_days}
              min={minDays}
              days
            />
            <Progress
              label={L(
                '候选笔数 / 最少笔数',
                'Candidate trades / minimum',
                language
              )}
              value={pair.candidate?.n}
              min={minTrades}
            />
            <Progress
              label={L('对照笔数 / 最少笔数', 'Control trades / minimum', language)}
              value={pair.control?.n}
              min={minTrades}
            />
          </div>

          <table className="mt-4 w-full table-fixed border-collapse text-xs sm:text-[13px]">
            <caption className="sr-only">
              {L('候选与对照指标', 'Candidate and control metrics', language)}
            </caption>
            <thead>
              <tr className="border-b border-line text-fg-3">
                <th scope="col" className="w-[34%] py-2 text-left font-medium">
                  {L('指标', 'Metric', language)}
                </th>
                {(['candidate', 'control'] as const).map((role) => (
                  <th
                    key={role}
                    scope="col"
                    className="px-1 py-2 text-right font-medium"
                  >
                    {role === 'candidate'
                      ? L('候选', 'Candidate', language)
                      : L('对照', 'Control', language)}
                    <span className="mt-1 block break-all text-[10px] font-normal">
                      {fmtText(pair[role]?.trader_id || pair[`${role}_trader_id`])}
                    </span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map(({ key, label, format }) => (
                <tr key={key} className="border-b border-line">
                  <th
                    scope="row"
                    className="break-words py-2 text-left font-normal text-fg-3"
                  >
                    {label}
                  </th>
                  <td className="break-all px-1 py-2 text-right tabular-nums">
                    {format(pair.candidate?.[key])}
                  </td>
                  <td className="break-all px-1 py-2 text-right tabular-nums">
                    {format(pair.control?.[key])}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          {pair.live && (
            <div className="mt-3 rounded-md border border-line p-3">
              <p className="break-all text-xs text-fg-3">
                {L(
                  '正式参照（不参与判定）',
                  'Live reference (excluded from verdict)',
                  language
                )}
                {' · '}
                {fmtText(pair.live.trader_id || pair.live_trader_id)}
              </p>
              <dl className="mt-2 grid grid-cols-2 gap-2 text-xs sm:grid-cols-3 lg:grid-cols-6">
                {rows.map(({ key, label, format }) => (
                  <div key={key} className="min-w-0">
                    <dt className="text-fg-3">{label}</dt>
                    <dd className="mt-1 break-all tabular-nums">
                      {format(pair.live?.[key])}
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
          )}

          <p className="mt-4 text-xs text-fg-3">
            {L(
              '配对差：候选 − 对照（pp 为百分点）',
              'Paired differences: candidate − control (pp = percentage points)',
              language
            )}
          </p>
          <div className="mt-2 grid gap-3 sm:grid-cols-2">
            <Comparison
              label={L(
                '完整日收益差均值',
                'Mean completed-day return difference',
                language
              )}
              comparison={pair.paired_daily}
              rates
              sample={`${fmtInt(pair.paired_daily?.n_days)} ${L('配对日', 'paired days', language)}`}
              note={pair.paired_daily?.ci_note}
            />
            <Comparison
              label={L(
                'avgR 差（按周聚类）',
                'avgR difference (weekly clusters)',
                language
              )}
              comparison={pair.weekly_avg_r}
              sample={`${fmtInt(pair.weekly_avg_r?.n_weeks)} ${L('周', 'weeks', language)}`}
              note={pair.weekly_avg_r?.note}
            />
          </div>
          <p className="mt-2 text-xs text-fg-3">
            {L('期间累计收益差', 'Period cumulative return difference', language)}：{' '}
            {percentagePoints(pair.paired_daily?.cumulative_return_diff)}
          </p>
        </>
      )}
      {!!pair.reasons?.length && (
        <ul className="mt-3 list-disc space-y-1 break-words pl-5 text-[13px] text-fg-2">
          {pair.reasons.map((reason, index) => (
            <li key={index}>{reason}</li>
          ))}
        </ul>
      )}
      {!!pair.warnings?.length && (
        <ul className="mt-3 list-disc space-y-1 break-words pl-5 text-xs text-warn">
          {pair.warnings.map((warning, index) => (
            <li key={index}>{warning}</li>
          ))}
        </ul>
      )}
      {pair.caveats && (
        <p className="mt-3 break-words text-xs leading-relaxed text-fg-3">
          {pair.caveats}
        </p>
      )}
    </Card>
  )
}

export default function PaperPromotionPage({ language }: { language: string }) {
  const [report, setReport] = useState<PromotionReport | null>(null)
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState(false)
  const [refresh, setRefresh] = useState(0)

  const reqSeqRef = useRef(0)
  useEffect(() => {
    let active = true
    let timer: number | undefined
    const controller = new AbortController()
    const load = async (seq: number) => {
      try {
        const response = await fetch('/api/promotion/report', {
          headers: getAuthHeaders(),
          signal: controller.signal,
        })
        if (!response.ok) throw new Error(`HTTP ${response.status}`)
        const data = (await response.json()) as PromotionReport | null
        if (active && seq === reqSeqRef.current) {
          setReport(data)
          setFailed(Boolean((data as { errors?: unknown } | null)?.errors))
        }
      } catch {
        if (active && seq === reqSeqRef.current) setFailed(true)
      } finally {
        if (active && seq === reqSeqRef.current) setLoading(false)
      }
    }
    const tick = async () => {
      window.clearTimeout(timer)
      const seq = ++reqSeqRef.current
      if (!document.hidden) await load(seq)
      if (active && seq === reqSeqRef.current)
        timer = window.setTimeout(tick, 30_000)
    }
    const onVisible = () => {
      if (!document.hidden) {
        window.clearTimeout(timer)
        void tick()
      }
    }
    document.addEventListener('visibilitychange', onVisible)
    void tick()
    return () => {
      active = false
      ++reqSeqRef.current
      controller.abort()
      window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [refresh])

  const pairs = useMemo(() => {
    const basePairs = Array.isArray(report?.pairs) ? report.pairs : []
    const fqPairs = Array.isArray(report?.fq_report?.pairs)
      ? report.fq_report.pairs
      : []
    if (fqPairs.length === 0) return basePairs
    const seen = new Set(basePairs.map((p) => p.id))
    return [
      ...basePairs,
      ...fqPairs
        .filter((p) => !seen.has(p.id))
        .map((p) => ({ ...p, source: 'fq_report' as const })),
    ]
  }, [report])

  const lifecycle = report?.lifecycle_status ?? report?.lifecycle ?? null

  return (
    <div className="mx-auto min-w-0 max-w-[1100px] px-4 py-6 sm:px-6">
      <h1 className="text-xl font-semibold text-fg">
        {L('模拟盘晋升报告', 'Paper Promotion Report', language)}
      </h1>
      <p className="mt-2 text-[13px] leading-relaxed text-fg-3">
        {L(
          '候选 vs 对照，模拟盘 ≥7 天仍为正向，才可手动上线正式交易员；S2 报告本身只读提示，仅在人工二次确认后才变更实盘策略配置（自动备份数据库并开启 28 天保留对照）',
          'Candidate vs control: at least 7 days of positive paper validation before manually applying to a live trader; S2 scoring is read-only/advisory, and promotion or rollback changes live strategy configuration only upon explicit user confirmation (with automatic DB backup and 28-day holdback).',
          language
        )}
      </p>
      <Card className="my-4 flex flex-wrap items-center justify-between gap-2 p-3 text-[13px] text-fg-3">
        <span className="min-w-0 break-words" role="status">
          {loading
            ? L('加载中…', 'Loading…', language)
            : `${L('更新于', 'Updated', language)} ${fmtText(report?.generated_at)}`}
        </span>
        <button
          type="button"
          className="text-brand"
          onClick={() => setRefresh((value) => value + 1)}
        >
          {L('刷新', 'Refresh', language)}
        </button>
      </Card>
      {report?.beats_live && (
        <BeatsLivePanel status={report.beats_live} language={language} />
      )}
      {lifecycle && <LifecycleBanner lifecycle={lifecycle} language={language} />}
      {failed && (
        <p role="alert" className="mb-4 text-[13px] text-down">
          {L(
            '接口请求失败，稍后自动重试；也可点击刷新',
            'Request failed, will retry automatically; you can also refresh',
            language
          )}
        </p>
      )}
      {!loading && !failed && pairs.length === 0 && (
        <Card className="p-4">
          <EmptyState
            title={L(
              '暂无候选 / 对照实验',
              'No candidate / control experiments',
              language
            )}
          />
          <p className="text-center text-[13px] text-fg-3">
            {L('运行', 'Run', language)}{' '}
            <code className="break-all text-fg-2">
              scripts/promotion/create_pair.py …
            </code>
            {L(
              '，建立候选与对照模拟交易员，并登记到 data/promotion/pairs.json；夜间任务每日更新报告。',
              ' to create candidate and control paper traders and register data/promotion/pairs.json; the nightly job updates the report daily.',
              language
            )}
          </p>
        </Card>
      )}
      <div className="space-y-4">
        {pairs.map((pair) => (
          <PairCard
            key={pair.id}
            pair={pair}
            language={language}
            onMutated={() => setRefresh((value) => value + 1)}
          />
        ))}
      </div>
      {report?.caveats && (
        <p className="mt-4 break-words text-xs leading-relaxed text-fg-3">
          {report.caveats}
        </p>
      )}
    </div>
  )
}
