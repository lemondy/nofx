import { useState } from 'react'
import { ChevronLeft, ChevronRight } from 'lucide-react'

import type {
  FQLongShadowSignal,
  FQLongShadowSeat as Seat,
  FQLongShadowLeg as Leg,
} from '../types/fqLongShadow'

type Lang = 'zh' | 'en'

const labels: Record<string, [string, string]> = {
  entering: ['等待入场报价', 'Awaiting entry quotes'],
  open: ['观察中', 'Observing'],
  closed: ['已结算', 'Settled'],
  incomplete: ['结算数据不完整', 'Incomplete settlement'],
  missed_entry: ['错过入场报价窗口', 'Entry quote window missed'],
  missed_exit: ['错过出场报价窗口', 'Exit quote window missed'],
  full_due: ['整期调仓', 'Full rebalance'],
  between_full_rebalances: ['调仓间隔期', 'Between rebalances'],
  already_rebalanced_as_of: ['本期已调仓', 'Already rebalanced'],
  unknown: ['周期未知', 'Unknown cycle'],
  missing_h1: ['缺少 H1 分数', 'Missing H1 score'],
  missing_volatility: ['缺少波动率数据', 'Missing volatility'],
  no_alternate: ['无合格替补', 'No eligible alternate'],
  keep: [
    '替补 H1 分数未高于原币',
    'Alternate H1 score did not exceed original',
  ],
  replace: ['替补 H1 分数高于原币', 'Alternate H1 score exceeded original'],
  inactive_usdt_perpetual: ['合约不可交易', 'Contract unavailable'],
  quantity_filter: ['数量未满足交易规则', 'Quantity filter'],
  empty_depth: ['盘口无报价', 'Empty order book'],
  insufficient_ask_depth: ['卖盘深度不足', 'Insufficient ask depth'],
  insufficient_depth: ['盘口深度不足', 'Insufficient depth'],
  minimum_notional: ['低于最小下单金额', 'Below minimum notional'],
  seat_budget_below_minimum: [
    '席位预算低于下单下限',
    'Seat budget below minimum',
  ],
  budget: ['预算不足', 'Insufficient budget'],
  blocked: ['已跳过', 'Skipped'],
}

function label(code: string, lang: Lang) {
  return labels[code]?.[lang === 'zh' ? 0 : 1] ?? code
}

function finite(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}

function money(value?: number | null, signed = false) {
  if (!finite(value)) return '—'
  const digits = Math.abs(value) > 0 && Math.abs(value) < 0.01 ? 6 : 2
  return (signed && value > 0 ? '+' : '') + value.toFixed(digits) + ' USDT'
}

const beijingTime = new Intl.DateTimeFormat('sv-SE', {
  timeZone: 'Asia/Shanghai',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
})

function observationTime(seconds: number, lang: Lang) {
  const date = new Date(seconds * 1000)
  if (!finite(seconds) || !finite(date.getTime())) return '—'
  if (lang === 'zh') return beijingTime.format(date) + ' 北京时间'
  return date.toISOString().slice(0, 16).replace('T', ' ') + ' UTC'
}

function Asset({
  symbol,
  role,
  leg,
  net,
  lang,
}: {
  symbol: string | null
  role: string
  leg?: Leg
  net?: number | null
  lang: Lang
}) {
  const zh = lang === 'zh'
  return (
    <div className="min-w-0">
      <p className="mb-1 text-xs text-fg-3">{role}</p>
      <p className="break-all font-semibold text-fg">{symbol ?? '—'}</p>
      {symbol && (
        <dl className="mt-2 space-y-1 text-xs">
          {(['entry', 'exit'] as const).map((phase) => {
            const quote = leg?.[phase]
            const quantity = finite(quote?.qty)
              ? quote.qty.toLocaleString('en-US', { maximumFractionDigits: 12 })
              : '—'
            return (
              <div key={phase}>
                <div className="flex flex-wrap justify-between gap-x-2">
                  <dt className="text-fg-3">
                    {phase === 'entry'
                      ? zh
                        ? '模拟入场数量'
                        : 'Simulated entry qty'
                      : zh
                        ? '模拟出场数量'
                        : 'Simulated exit qty'}
                  </dt>
                  <dd className="num break-all text-fg">{quantity}</dd>
                </div>
                {quote && quote.status !== 'filled' && (
                  <dd className="break-words text-warn">
                    {label(quote.reason || quote.status, lang)}
                  </dd>
                )}
              </div>
            )
          })}
          <div className="flex flex-wrap justify-between gap-x-2">
            <dt className="text-fg-3">{zh ? '净收益' : 'Net P&L'}</dt>
            <dd className="num text-fg">{money(net, true)}</dd>
          </div>
        </dl>
      )}
    </div>
  )
}

function pairDifference(seat: Seat) {
  return seat.alternate &&
    finite(seat.original_net_usdt) &&
    finite(seat.alternate_net_usdt)
    ? seat.alternate_net_usdt - seat.original_net_usdt
    : null
}

function PeriodComparison({
  signal,
  lang,
}: {
  signal: FQLongShadowSignal
  lang: Lang
}) {
  const zh = lang === 'zh'
  const seats = signal.seats ?? []
  const paired = seats.filter((s) => s.alternate)
  const deltas = paired.map(pairDifference).filter(finite)
  let result = zh ? '结算数据不完整' : 'Incomplete settlement'
  if (signal.status === 'entering' || signal.status === 'open') {
    result = zh ? '等待整期结算' : 'Awaiting period settlement'
  } else if (signal.status === 'closed') {
    if (!paired.length) result = zh ? '无配对' : 'No pairs'
    else if (paired.length === deltas.length)
      result = money(
        deltas.reduce((sum, delta) => sum + delta, 0),
        true
      )
  }
  return (
    <div
      role="group"
      aria-label={zh ? '本期配对比较' : 'Period comparison'}
      className="mt-3 flex flex-wrap items-baseline justify-between gap-2 border-t border-line pt-3 text-xs"
    >
      <span className="text-fg-2">
        {zh
          ? '本期 72 小时净收益差合计（替补 − 原币）'
          : 'Period 72h net P&L difference (alternates − originals)'}{' '}
        <strong className="num text-fg">{result}</strong>
      </span>
      <span className="text-fg-3">
        {zh ? '已结算配对 / 总席位' : 'Settled pairs / total seats'}{' '}
        <span className="num">
          {deltas.length} / {seats.length}
        </span>
      </span>
    </div>
  )
}

function SeatComparison({
  seat,
  lang,
  status,
}: {
  seat: Seat
  lang: Lang
  status: string
}) {
  const zh = lang === 'zh'
  const pending =
    ['open', 'entering'].includes(status) &&
    !seat.error &&
    ![seat.entry_state, seat.exit_state].includes('missed')
  const missing = pending
    ? zh
      ? '待结算'
      : 'Pending'
    : zh
      ? '数据缺失'
      : 'Unavailable'
  const delta = pairDifference(seat)
  return (
    <li className="min-w-0 rounded-lg border border-line p-3">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2 text-xs">
        <span className="font-semibold text-fg">
          {seat.replace
            ? zh
              ? '换入替补'
              : 'Replace'
            : zh
              ? '保留原币'
              : 'Keep original'}
        </span>
        <span className="text-fg-3">
          {zh ? '席位预算' : 'Seat budget'}{' '}
          <span className="num">{money(seat.budget_usdt)}</span>
        </span>
      </div>
      <div className="grid grid-cols-2 gap-4">
        <Asset
          symbol={seat.original}
          role={zh ? '原币' : 'Original'}
          leg={seat.legs?.original}
          net={seat.original_net_usdt}
          lang={lang}
        />
        <Asset
          symbol={seat.alternate}
          role={zh ? '替补' : 'Alternate'}
          leg={seat.legs?.alternate}
          net={seat.alternate_net_usdt}
          lang={lang}
        />
      </div>
      {seat.reason && (
        <p className="mt-2 break-words text-xs text-fg-3">
          {label(seat.reason, lang)}
        </p>
      )}
      {seat.entry_state === 'missed' && (
        <p className="text-xs text-warn">{label('missed_entry', lang)}</p>
      )}
      {seat.exit_state === 'missed' && (
        <p className="text-xs text-warn">{label('missed_exit', lang)}</p>
      )}
      {seat.error && (
        <p className="break-words text-xs text-warn">{seat.error}</p>
      )}
      <dl className="mt-3 space-y-1 border-t border-line pt-2 text-xs">
        <div className="flex flex-wrap justify-between gap-x-2">
          <dt className="text-fg-3">
            {zh
              ? '72 小时净收益差（替补 − 原币）'
              : '72h net P&L difference (alternate − original)'}
          </dt>
          <dd className="num font-semibold text-fg">
            {finite(delta)
              ? money(delta, true)
              : seat.alternate
                ? missing
                : zh
                  ? '无配对'
                  : 'Unpaired'}
          </dd>
        </div>
        <div className="flex flex-wrap justify-between gap-x-2">
          <dt className="text-fg-3">{zh ? '策略增量' : 'Policy increment'}</dt>
          <dd className="num text-fg">
            {finite(seat.policy_delta_usdt)
              ? money(seat.policy_delta_usdt, true)
              : missing}
          </dd>
        </div>
      </dl>
    </li>
  )
}

export function FQLongShadowPanel({
  signals,
  language,
}: {
  signals: FQLongShadowSignal[]
  language: Lang
}) {
  const zh = language === 'zh'
  const [selected, setSelected] = useState<string | null>(null)
  const periods = [...signals].sort(
    (a, b) => b.as_of.localeCompare(a.as_of) || b.published_at - a.published_at
  )
  const index = Math.max(
    0,
    periods.findIndex((p) => p.run_id === selected)
  )
  const signal = periods[index]
  const navClass =
    'inline-flex min-h-9 items-center gap-1 rounded px-2 text-xs text-fg hover:bg-surface-hover focus-visible:outline disabled:opacity-40'
  return (
    <section className="min-w-0 rounded-xl border border-line bg-surface p-4">
      <h3 className="text-sm font-semibold text-fg">
        {zh ? '多头影子验证' : 'Long-side shadow validation'}
      </h3>
      <p className="mt-1 text-xs leading-relaxed text-fg-3">
        {zh
          ? '按信号发布时的账户预算、6 USDT 下单门槛和交易所数量步进估算可成交数量。72 小时净收益计入双边手续费和资金费。保留原币时，策略增量为 0。'
          : 'Simulated quantities use the account budget at publication, a 6 USDT order minimum and exchange lot increments. The 72h net P&L includes entry and exit fees and funding. Keeping the original gives a policy increment of zero.'}
      </p>
      {!signal ? (
        <p className="mt-3 text-sm text-fg-3">
          {zh ? '暂无影子观察记录。' : 'No shadow observations yet.'}
        </p>
      ) : (
        <>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-baseline gap-2 text-xs text-fg-3">
              <span>{zh ? '信号日' : 'Signal date'}</span>
              <strong className="num text-sm text-fg">{signal.as_of}</strong>
              <span>{label(signal.status, language)}</span>
              {signal.cycle && <span>{label(signal.cycle, language)}</span>}
            </div>
            {periods.length > 1 && (
              <nav
                className="flex items-center gap-1"
                aria-label={zh ? '观察期' : 'Observation periods'}
              >
                <button
                  type="button"
                  className={navClass}
                  disabled={index + 1 >= periods.length}
                  onClick={() => setSelected(periods[index + 1].run_id)}
                >
                  <ChevronLeft aria-hidden size={14} />
                  {zh ? '更早一期' : 'Older period'}
                </button>
                <button
                  type="button"
                  className={navClass}
                  disabled={index === 0}
                  onClick={() =>
                    setSelected(index === 1 ? null : periods[index - 1].run_id)
                  }
                >
                  {zh ? '更新一期' : 'Newer period'}
                  <ChevronRight aria-hidden size={14} />
                </button>
              </nav>
            )}
          </div>
          <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs text-fg-3">
            <span>
              {zh ? '发布' : 'Published'}{' '}
              <span className="num">
                {observationTime(signal.published_at, language)}
              </span>
            </span>
            <span>
              {zh ? '72 小时到期' : '72h maturity'}{' '}
              <span className="num">
                {observationTime(signal.due_at, language)}
              </span>
            </span>
          </div>
          {signal.error && (
            <p className="mt-2 break-words text-xs text-warn">{signal.error}</p>
          )}
          <PeriodComparison signal={signal} lang={language} />
          {signal.seats?.length ? (
            <ul className="mt-3 grid gap-3 lg:grid-cols-2">
              {signal.seats.map((s) => (
                <SeatComparison
                  key={s.original}
                  seat={s}
                  lang={language}
                  status={signal.status}
                />
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-sm text-fg-3">
              {zh ? '本期无席位记录。' : 'No seats recorded for this period.'}
            </p>
          )}
        </>
      )}
    </section>
  )
}
