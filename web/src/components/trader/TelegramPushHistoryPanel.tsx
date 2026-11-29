import { useEffect, useState } from 'react'
import { RefreshCw } from 'lucide-react'
import { api } from '../../lib/api'
import type { TelegramPushHistoryItem } from '../../types'
import type { Language } from '../../i18n/translations'

function formatHistoryDateTime(raw?: string): string {
  if (!raw) return '-'
  const d = new Date(raw)
  if (Number.isNaN(d.getTime())) return '-'
  return d.toLocaleString([], {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

function formatKindBadge(kind: string, isZh: boolean): string {
  switch (kind.toUpperCase()) {
    case 'NEWS':
      return isZh ? '📰 快讯' : '📰 News'
    case 'ORDER':
      return isZh ? '📊 订单' : '📊 Order'
    case 'RISK':
      return isZh ? '🛡️ 风控' : '🛡️ Risk'
    case 'ALERT':
      return isZh ? '🚨 告警' : '🚨 Alert'
    case 'COT':
      return isZh ? '💭 思路' : '💭 CoT'
    default:
      return isZh ? '📣 通知' : '📣 Info'
  }
}

export function TelegramPushHistoryPanel({
  language,
}: {
  language: Language
}) {
  const isZh = language === 'zh'
  const [kind, setKind] = useState<'all' | 'news' | 'trading'>('all')
  const [items, setItems] = useState<TelegramPushHistoryItem[]>([])
  const [loading, setLoading] = useState(true)

  const loadHistory = async (
    targetKind: 'all' | 'news' | 'trading' = kind
  ) => {
    setLoading(true)
    try {
      const res = await api.getTelegramHistory({
        days: 7,
        kind: targetKind,
        limit: 100,
      })
      setItems(res.items || [])
    } catch {
      setItems([])
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadHistory(kind)
  }, [kind])

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-fg">
            {isZh
              ? 'Telegram 历史推送记录（最近 7 天）'
              : 'Telegram Push History (Last 7 Days)'}
          </h2>
          <p className="mt-1 text-xs text-fg-3">
            {isZh
              ? '仅保留并展示最近 7 天内已触发的方程式快讯与交易/风控提醒。'
              : 'Retains and displays EquationNews alerts and trading/risk notifications from the last 7 days.'}
          </p>
        </div>
        <button
          type="button"
          onClick={() => loadHistory(kind)}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-surface-2 px-3 py-1.5 text-xs font-medium text-fg-2 transition-colors hover:border-line-strong hover:text-fg disabled:opacity-50"
        >
          <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
          {isZh ? '刷新' : 'Refresh'}
        </button>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex gap-1.5">
          {(
            [
              { key: 'all', label: isZh ? '全部' : 'All' },
              { key: 'news', label: isZh ? '方程式新闻' : 'News' },
              { key: 'trading', label: isZh ? '交易提醒' : 'Trading' },
            ] as const
          ).map((tab) => {
            const active = kind === tab.key
            return (
              <button
                key={tab.key}
                type="button"
                onClick={() => setKind(tab.key)}
                className="px-3 py-1.5 rounded-lg text-xs font-medium transition-colors"
                style={{
                  background: active
                    ? 'color-mix(in srgb, #2AABEE 20%, transparent)'
                    : 'var(--surface-2)',
                  color: active ? '#2AABEE' : 'var(--fg-3)',
                  border: active
                    ? '1px solid #2AABEE'
                    : '1px solid var(--line)',
                }}
              >
                {tab.label}
              </button>
            )
          })}
        </div>
        {!loading && (
          <span className="text-xs text-fg-3">
            {isZh ? `共 ${items.length} 条` : `${items.length} items`}
          </span>
        )}
      </div>

      {loading ? (
        <div className="py-8 text-center text-xs text-fg-3">
          {isZh ? '正在读取最近 7 天推送记录...' : 'Loading push history...'}
        </div>
      ) : items.length === 0 ? (
        <div className="rounded-xl border border-line bg-surface-2 p-6 text-center text-xs text-fg-3">
          {isZh
            ? '暂无记录。后续触发的方程式快讯与交易提醒会自动记录在这里（最多保留最近 7 天）。'
            : 'No push records yet. Future EquationNews & trading alerts will appear here (retained up to 7 days).'}
        </div>
      ) : (
        <div className="space-y-2.5 max-h-[65vh] overflow-y-auto pr-1">
          {items.map((item) => (
            <div
              key={item.id}
              className="rounded-xl border border-line bg-surface-2 p-3 space-y-1.5 text-xs"
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 min-w-0">
                  <span
                    className="px-2 py-0.5 rounded text-[11px] font-semibold flex-shrink-0"
                    style={{
                      background: 'var(--surface-hover)',
                      color: 'var(--fg)',
                    }}
                  >
                    {formatKindBadge(item.kind, isZh)}
                  </span>
                  <span
                    className="font-semibold truncate text-fg"
                    title={item.title}
                  >
                    {item.title || '-'}
                  </span>
                </div>
                <div className="flex items-center gap-2 flex-shrink-0">
                  {item.status === 'failed' && (
                    <span
                      className="px-1.5 py-0.5 rounded text-[10px] font-semibold"
                      style={{
                        background: 'var(--down-soft)',
                        color: 'var(--down)',
                      }}
                    >
                      {isZh ? '失败' : 'Failed'}
                    </span>
                  )}
                  <span className="text-[11px] text-fg-3">
                    {formatHistoryDateTime(item.created_at)}
                  </span>
                </div>
              </div>
              {item.body && (
                <div className="text-xs leading-relaxed whitespace-pre-wrap break-words text-fg-2">
                  {item.body}
                </div>
              )}
              {item.error && (
                <div className="text-[11px]" style={{ color: 'var(--down)' }}>
                  {item.error}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
