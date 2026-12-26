import { useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import useSWR from 'swr'
import { AnimatePresence, motion } from 'framer-motion'
import {
  AlertCircle,
  AlertTriangle,
  Bell,
  Check,
  CheckCheck,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Info,
  Maximize2,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldAlert,
  Trash2,
  X,
} from 'lucide-react'
import {
  messagesApi,
  type MessageCategory,
  type MessageSeverity,
  type MessagesQuery,
  type SystemMessage,
} from '../../lib/api/messages'
import type { Language } from '../../i18n/translations'

interface MessageCenterBellProps {
  language?: Language
}

type PopoverTab = 'unread' | 'active' | 'errors' | 'all'
type StatusFilter = 'unread' | 'active' | 'resolved' | 'all'

const SEVERITY_META: Record<
  MessageSeverity,
  {
    zh: string
    en: string
    badgeClass: string
    barClass: string
    iconClass: string
  }
> = {
  critical: {
    zh: '严重',
    en: 'Critical',
    badgeClass: 'bg-down/15 text-down border-down/30',
    barClass: 'bg-down',
    iconClass: 'text-down',
  },
  error: {
    zh: '错误',
    en: 'Error',
    badgeClass: 'bg-down-soft text-down border-down/25',
    barClass: 'bg-down',
    iconClass: 'text-down',
  },
  warning: {
    zh: '警告',
    en: 'Warning',
    badgeClass: 'bg-amber-500/15 text-amber-500 border-amber-500/30',
    barClass: 'bg-amber-500',
    iconClass: 'text-amber-500',
  },
  info: {
    zh: '信息',
    en: 'Info',
    badgeClass: 'bg-surface-2 text-fg-3 border-line',
    barClass: 'bg-fg-3/50',
    iconClass: 'text-fg-3',
  },
}

const CATEGORY_LABELS: Record<MessageCategory, { zh: string; en: string }> = {
  data_anomaly: { zh: '数据异常', en: 'Data Anomaly' },
  trader_data: { zh: '交易员拉数', en: 'Trader Data' },
  funding: { zh: '资金费率', en: 'Funding' },
  ai_call: { zh: 'AI 调用', en: 'AI Call' },
  market_source: { zh: '行情源', en: 'Market Feed' },
  factor_mining: { zh: '因子挖掘', en: 'Factor Mining' },
  risk_halt: { zh: '风控熔断', en: 'Risk Halt' },
  system: { zh: '系统', en: 'System' },
}

const CATEGORY_LIST = Object.keys(CATEGORY_LABELS) as MessageCategory[]
const SEVERITY_LIST: MessageSeverity[] = ['critical', 'error', 'warning', 'info']
const DRAWER_PAGE_SIZE = 30

function formatTimeAgo(ms: number, isZh: boolean): string {
  if (!ms) return '-'
  const diffSec = Math.max(0, Math.floor((Date.now() - ms) / 1000))
  if (diffSec < 60) return isZh ? '刚刚' : 'just now'
  const diffMin = Math.floor(diffSec / 60)
  if (diffMin < 60) return isZh ? `${diffMin} 分钟前` : `${diffMin}m ago`
  const diffHr = Math.floor(diffMin / 60)
  if (diffHr < 24) return isZh ? `${diffHr} 小时前` : `${diffHr}h ago`
  const d = new Date(ms)
  const mm = String(d.getMonth() + 1).padStart(2, '0')
  const dd = String(d.getDate()).padStart(2, '0')
  const hh = String(d.getHours()).padStart(2, '0')
  const mi = String(d.getMinutes()).padStart(2, '0')
  return `${mm}-${dd} ${hh}:${mi}`
}

function SeverityIcon({ severity }: { severity: MessageSeverity }) {
  const cls = `h-4 w-4 shrink-0 ${SEVERITY_META[severity].iconClass}`
  switch (severity) {
    case 'critical':
      return <ShieldAlert className={cls} />
    case 'error':
      return <AlertCircle className={cls} />
    case 'warning':
      return <AlertTriangle className={cls} />
    default:
      return <Info className={cls} />
  }
}

function MessageRow({
  item,
  isZh,
  expanded,
  busyId,
  onToggleExpand,
  onMarkRead,
  onToggleResolve,
}: {
  item: SystemMessage
  isZh: boolean
  expanded: boolean
  busyId: number | null
  onToggleExpand: (id: number) => void
  onMarkRead: (id: number) => void
  onToggleResolve: (id: number, resolved: boolean) => void
}) {
  const sev = SEVERITY_META[item.severity] ?? SEVERITY_META.warning
  const catLabel =
    CATEGORY_LABELS[item.category]?.[isZh ? 'zh' : 'en'] ?? item.category
  const isBusy = busyId === item.id

  return (
    <div
      className={`relative border-b border-line px-3.5 py-2.5 transition-colors last:border-b-0 ${
        item.resolved
          ? 'bg-surface opacity-70'
          : item.is_read
            ? 'bg-surface hover:bg-surface-hover/50'
            : 'bg-surface-2/60 hover:bg-surface-hover/70'
      }`}
    >
      {!item.is_read && !item.resolved && (
        <span
          className={`absolute bottom-0 left-0 top-0 w-0.5 ${sev.barClass}`}
          aria-hidden="true"
        />
      )}
      <div className="flex items-start gap-2.5">
        <div className="mt-0.5">
          <SeverityIcon severity={item.severity} />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span
              className={`text-[13px] font-medium leading-snug ${
                item.resolved ? 'text-fg-3 line-through' : 'text-fg'
              }`}
            >
              {item.title}
            </span>
            {item.occurrence_count > 1 && (
              <span className="rounded bg-surface-2 px-1.5 py-0.5 text-[10px] font-semibold tabular-nums text-fg-2">
                ×{item.occurrence_count}
              </span>
            )}
          </div>

          <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-fg-3">
            <span
              className={`rounded border px-1.5 py-px font-medium ${sev.badgeClass}`}
            >
              {isZh ? sev.zh : sev.en}
            </span>
            <span className="rounded bg-surface-2 px-1.5 py-px text-fg-2">
              {catLabel}
            </span>
            {item.trader_name && (
              <span className="max-w-[140px] truncate rounded bg-brand-soft px-1.5 py-px text-brand">
                {item.trader_name}
              </span>
            )}
            {item.symbol && (
              <span className="rounded bg-surface-2 px-1.5 py-px font-mono text-fg-2">
                {item.symbol}
              </span>
            )}
            <span className="ml-auto shrink-0 tabular-nums">
              {formatTimeAgo(item.last_seen_at, isZh)}
            </span>
          </div>

          {item.message && (
            <p className="mt-1.5 line-clamp-2 break-words text-[12px] leading-relaxed text-fg-2">
              {item.message}
            </p>
          )}

          {expanded && (
            <div className="mt-2 space-y-1.5 rounded border border-line bg-surface-2/70 p-2 text-[11px] text-fg-2">
              {item.source && (
                <div className="font-mono text-fg-3">
                  {isZh ? '来源：' : 'Source: '}
                  {item.source}
                </div>
              )}
              <div className="text-fg-3">
                {isZh ? '首次出现：' : 'First seen: '}
                {new Date(item.first_seen_at).toLocaleString()} ·{' '}
                {isZh ? '最近出现：' : 'Last seen: '}
                {new Date(item.last_seen_at).toLocaleString()}
              </div>
              {item.detail && (
                <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-all font-mono text-[11px] text-fg-2">
                  {item.detail}
                </pre>
              )}
            </div>
          )}

          <div className="mt-1.5 flex items-center gap-2 text-[11px]">
            <button
              type="button"
              onClick={() => onToggleExpand(item.id)}
              className="inline-flex items-center gap-0.5 text-fg-3 transition-colors hover:text-fg"
            >
              {expanded ? (
                <>
                  <ChevronUp className="h-3 w-3" />
                  {isZh ? '收起' : 'Collapse'}
                </>
              ) : (
                <>
                  <ChevronDown className="h-3 w-3" />
                  {isZh ? '详情' : 'Details'}
                </>
              )}
            </button>
            {!item.is_read && !item.resolved && (
              <button
                type="button"
                disabled={isBusy}
                onClick={() => onMarkRead(item.id)}
                className="inline-flex items-center gap-0.5 text-brand transition-colors hover:text-brand/80 disabled:opacity-50"
              >
                <Check className="h-3 w-3" />
                {isZh ? '已读' : 'Mark read'}
              </button>
            )}
            <button
              type="button"
              disabled={isBusy}
              onClick={() => onToggleResolve(item.id, !item.resolved)}
              className="inline-flex items-center gap-0.5 text-fg-3 transition-colors hover:text-fg disabled:opacity-50"
            >
              {item.resolved ? (
                <>
                  <RotateCcw className="h-3 w-3" />
                  {isZh ? '重开' : 'Reopen'}
                </>
              ) : (
                <>
                  <CheckCheck className="h-3 w-3" />
                  {isZh ? '标为已解决' : 'Resolve'}
                </>
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}

export function MessageCenterBell({ language = 'zh' }: MessageCenterBellProps) {
  const isZh = language === 'zh'
  const [popoverOpen, setPopoverOpen] = useState(false)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [popoverTab, setPopoverTab] = useState<PopoverTab>('unread')
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('active')
  const [severityFilter, setSeverityFilter] = useState<string>('all')
  const [categoryFilter, setCategoryFilter] = useState<string>('all')
  const [searchInput, setSearchInput] = useState('')
  const [searchQuery, setSearchQuery] = useState('')
  const [offset, setOffset] = useState(0)
  const [expandedId, setExpandedId] = useState<number | null>(null)
  const [busyId, setBusyId] = useState<number | null>(null)
  const [scanning, setScanning] = useState(false)
  const [actionError, setActionError] = useState('')
  const containerRef = useRef<HTMLDivElement>(null)

  // Debounce search text
  useEffect(() => {
    const t = window.setTimeout(() => {
      setSearchQuery(searchInput.trim())
      setOffset(0)
    }, 250)
    return () => window.clearTimeout(t)
  }, [searchInput])

  // Close popover on outside click / Escape; close drawer on Escape.
  useEffect(() => {
    if (!popoverOpen && !drawerOpen) return
    const onMouseDown = (e: MouseEvent) => {
      if (
        popoverOpen &&
        !drawerOpen &&
        containerRef.current &&
        !containerRef.current.contains(e.target as Node)
      ) {
        setPopoverOpen(false)
      }
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (drawerOpen) setDrawerOpen(false)
        else if (popoverOpen) setPopoverOpen(false)
      }
    }
    document.addEventListener('mousedown', onMouseDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onMouseDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [popoverOpen, drawerOpen])

  const { data: summary, mutate: mutateSummary } = useSWR(
    'messages-summary',
    () => messagesApi.getMessagesSummary(),
    {
      refreshInterval: 30000,
      revalidateOnFocus: true,
      shouldRetryOnError: false,
    }
  )

  const popoverQuery = useMemo<MessagesQuery>(() => {
    if (popoverTab === 'unread') return { status: 'unread', limit: 20 }
    if (popoverTab === 'errors') return { status: 'active', severity: 'error', limit: 20 }
    if (popoverTab === 'active') return { status: 'active', limit: 20 }
    return { status: 'all', limit: 20 }
  }, [popoverTab])

  const {
    data: popoverData,
    isLoading: popoverLoading,
    error: popoverErr,
    mutate: mutatePopover,
  } = useSWR(
    popoverOpen ? ['messages-popover', popoverQuery] : null,
    () => messagesApi.getMessages(popoverQuery),
    { revalidateOnFocus: false, shouldRetryOnError: false }
  )

  const drawerQuery = useMemo<MessagesQuery>(
    () => ({
      status: statusFilter,
      severity: severityFilter,
      category: categoryFilter,
      q: searchQuery,
      limit: DRAWER_PAGE_SIZE,
      offset,
    }),
    [statusFilter, severityFilter, categoryFilter, searchQuery, offset]
  )

  const {
    data: drawerData,
    isLoading: drawerLoading,
    error: drawerErr,
    mutate: mutateDrawer,
  } = useSWR(
    drawerOpen ? ['messages-drawer', drawerQuery] : null,
    () => messagesApi.getMessages(drawerQuery),
    { revalidateOnFocus: false, shouldRetryOnError: false }
  )

  const counts =
    drawerData?.counts ?? popoverData?.counts ?? summary?.counts
  const alertCount = counts?.unread_alert ?? 0
  const hasHigh =
    (counts?.unread_critical ?? 0) + (counts?.unread_error ?? 0) > 0
  const lastScanAt =
    drawerData?.last_scan_at || popoverData?.last_scan_at || summary?.last_scan_at

  const refreshAll = async () => {
    await Promise.all([
      mutateSummary(),
      popoverOpen ? mutatePopover() : Promise.resolve(),
      drawerOpen ? mutateDrawer() : Promise.resolve(),
    ])
  }

  const handleScan = async () => {
    setScanning(true)
    setActionError('')
    try {
      await messagesApi.scanMessages()
      await refreshAll()
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e))
    } finally {
      setScanning(false)
    }
  }

  const handleMarkRead = async (id: number) => {
    setBusyId(id)
    setActionError('')
    try {
      await messagesApi.markMessageRead(id)
      await refreshAll()
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusyId(null)
    }
  }

  const handleMarkAllRead = async (scoped?: boolean) => {
    setActionError('')
    try {
      await messagesApi.markAllMessagesRead(
        scoped
          ? {
              category: categoryFilter !== 'all' ? categoryFilter : undefined,
              severity: severityFilter !== 'all' ? severityFilter : undefined,
            }
          : undefined
      )
      await refreshAll()
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e))
    }
  }

  const handleToggleResolve = async (id: number, resolved: boolean) => {
    setBusyId(id)
    setActionError('')
    try {
      await messagesApi.resolveMessage(id, resolved)
      await refreshAll()
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusyId(null)
    }
  }

  const handleDeleteResolved = async () => {
    setActionError('')
    try {
      await messagesApi.deleteResolvedMessages(0)
      setOffset(0)
      await refreshAll()
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e))
    }
  }

  const openFullCenter = () => {
    setPopoverOpen(false)
    setDrawerOpen(true)
  }

  const badgeText = alertCount > 99 ? '99+' : String(alertCount)
  const drawerTotal = drawerData?.total ?? 0
  const drawerItems = drawerData?.items ?? []
  const popoverItems = popoverData?.items ?? []

  return (
    <div className="relative" ref={containerRef}>
      <button
        type="button"
        onClick={() => setPopoverOpen((v) => !v)}
        aria-label={isZh ? '消息中心' : 'Message Center'}
        title={
          isZh
            ? alertCount > 0
              ? `消息中心（${alertCount} 条未读异常）`
              : '消息中心'
            : alertCount > 0
              ? `Message Center (${alertCount} unread alerts)`
              : 'Message Center'
        }
        className="relative inline-flex h-8 w-8 items-center justify-center rounded-md text-fg-2 transition-colors hover:bg-surface-hover hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/50"
      >
        <Bell className="h-[18px] w-[18px]" />
        {alertCount > 0 && (
          <span
            data-testid="message-center-badge"
            className={`absolute -right-0.5 -top-0.5 flex h-4 min-w-[16px] items-center justify-center rounded-full px-1 text-[10px] font-bold leading-none tabular-nums shadow-sm ${
              hasHigh ? 'bg-down text-white' : 'bg-amber-500 text-zinc-950'
            }`}
          >
            {badgeText}
          </span>
        )}
      </button>

      <AnimatePresence>
        {popoverOpen && (
          <motion.div
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.12 }}
            role="dialog"
            aria-label={isZh ? '消息中心' : 'Message Center'}
            className="fixed right-3 top-[54px] z-[70] w-[420px] max-w-[calc(100vw-24px)] overflow-hidden rounded-lg border border-line bg-surface shadow-pop sm:absolute sm:right-0 sm:top-full sm:mt-1.5"
          >
            <div className="flex items-center justify-between border-b border-line px-3.5 py-2.5">
              <div className="flex items-center gap-2">
                <span className="text-[14px] font-semibold text-fg">
                  {isZh ? '消息中心' : 'Message Center'}
                </span>
                {counts && (
                  <span className="rounded bg-surface-2 px-1.5 py-0.5 text-[11px] font-medium tabular-nums text-fg-3">
                    {isZh
                      ? `${counts.unread_alert} 告警未读`
                      : `${counts.unread_alert} unread`}
                  </span>
                )}
              </div>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={handleScan}
                  disabled={scanning}
                  title={isZh ? '立即刷新异常检测' : 'Run health scan'}
                  className="inline-flex h-7 w-7 items-center justify-center rounded text-fg-3 transition-colors hover:bg-surface-hover hover:text-fg disabled:opacity-50"
                >
                  <RefreshCw
                    className={`h-3.5 w-3.5 ${scanning ? 'animate-spin' : ''}`}
                  />
                </button>
                <button
                  type="button"
                  onClick={() => handleMarkAllRead(false)}
                  title={isZh ? '全部标为已读' : 'Mark all read'}
                  className="inline-flex h-7 w-7 items-center justify-center rounded text-fg-3 transition-colors hover:bg-surface-hover hover:text-fg"
                >
                  <CheckCheck className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  onClick={openFullCenter}
                  title={isZh ? '展开完整消息中心' : 'Open full Message Center'}
                  className="inline-flex h-7 w-7 items-center justify-center rounded text-fg-3 transition-colors hover:bg-surface-hover hover:text-fg"
                >
                  <Maximize2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>

            <div className="flex items-center gap-1 border-b border-line bg-surface-2/40 px-3 py-1.5">
              {(
                [
                  { id: 'unread', zh: '未读', en: 'Unread' },
                  { id: 'active', zh: '活跃', en: 'Active' },
                  { id: 'errors', zh: '错误', en: 'Errors' },
                  { id: 'all', zh: '全部', en: 'All' },
                ] as { id: PopoverTab; zh: string; en: string }[]
              ).map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setPopoverTab(tab.id)}
                  className={`rounded px-2 py-1 text-[12px] font-medium transition-colors ${
                    popoverTab === tab.id
                      ? 'bg-surface text-fg shadow-sm'
                      : 'text-fg-3 hover:text-fg'
                  }`}
                >
                  {isZh ? tab.zh : tab.en}
                </button>
              ))}
            </div>

            {actionError && (
              <div className="border-b border-down/30 bg-down-soft px-3.5 py-1.5 text-[11px] text-down">
                {actionError}
              </div>
            )}

            <div className="max-h-[400px] overflow-y-auto">
              {popoverLoading ? (
                <div className="px-4 py-10 text-center text-[13px] text-fg-3">
                  {isZh ? '正在加载消息…' : 'Loading messages…'}
                </div>
              ) : popoverErr ? (
                <div className="px-4 py-10 text-center text-[13px] text-down">
                  {isZh ? '加载失败，请稍后重试' : 'Failed to load messages'}
                </div>
              ) : popoverItems.length === 0 ? (
                <div className="px-4 py-10 text-center">
                  <Bell className="mx-auto mb-2 h-6 w-6 text-fg-disabled" />
                  <p className="text-[13px] text-fg-3">
                    {isZh ? '暂无异常消息，系统运行正常' : 'No anomaly messages'}
                  </p>
                </div>
              ) : (
                popoverItems.map((item) => (
                  <MessageRow
                    key={item.id}
                    item={item}
                    isZh={isZh}
                    expanded={expandedId === item.id}
                    busyId={busyId}
                    onToggleExpand={(id) =>
                      setExpandedId((prev) => (prev === id ? null : id))
                    }
                    onMarkRead={handleMarkRead}
                    onToggleResolve={handleToggleResolve}
                  />
                ))
              )}
            </div>

            <div className="flex items-center justify-between border-t border-line bg-surface-2/40 px-3.5 py-2 text-[11px] text-fg-3">
              <span className="truncate">
                {lastScanAt
                  ? `${isZh ? '最近检测' : 'Scanned'}: ${formatTimeAgo(
                      new Date(lastScanAt).getTime(),
                      isZh
                    )}`
                  : isZh
                    ? '实时监控中'
                    : 'Live monitoring'}
              </span>
              <button
                type="button"
                onClick={openFullCenter}
                className="font-medium text-brand hover:text-brand/80"
              >
                {isZh ? '查看全部消息' : 'View all messages'}
              </button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {typeof document !== 'undefined' &&
        createPortal(
          <AnimatePresence>
            {drawerOpen && (
              <div className="fixed inset-0 z-[90] flex justify-end">
                <motion.div
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  transition={{ duration: 0.15 }}
                  className="absolute inset-0 bg-black/50 backdrop-blur-[1px]"
                  onClick={() => setDrawerOpen(false)}
                />
                <motion.aside
                  initial={{ x: '100%' }}
                  animate={{ x: 0 }}
                  exit={{ x: '100%' }}
                  transition={{ type: 'spring', damping: 32, stiffness: 360 }}
                  role="dialog"
                  aria-label={isZh ? '消息中心面板' : 'Message Center Drawer'}
                  className="relative z-10 flex h-full w-full max-w-2xl flex-col border-l border-line bg-surface shadow-pop"
                >
                  <div className="flex items-center justify-between border-b border-line px-5 py-3.5">
                    <div>
                      <div className="flex items-center gap-2">
                        <h2 className="text-[16px] font-semibold text-fg">
                          {isZh ? '消息中心' : 'Message Center'}
                        </h2>
                        {counts && (
                          <span className="rounded-full bg-surface-2 px-2 py-0.5 text-[11px] font-medium tabular-nums text-fg-2">
                            {isZh
                              ? `${counts.unread_alert} 未读 / ${counts.active_total} 活跃`
                              : `${counts.unread_alert} unread / ${counts.active_total} active`}
                          </span>
                        )}
                      </div>
                      <p className="mt-0.5 text-[12px] text-fg-3">
                        {isZh
                          ? '汇总数据异常、交易员拉数失败、资金费率 403、AI 调用超时与因子挖掘告警'
                          : 'Data anomalies, trader fetch errors, funding failures, AI timeouts & mining alerts'}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => setDrawerOpen(false)}
                      aria-label={isZh ? '关闭消息中心' : 'Close Message Center'}
                      className="inline-flex h-8 w-8 items-center justify-center rounded-md text-fg-3 transition-colors hover:bg-surface-hover hover:text-fg"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  </div>

                  {/* Filters */}
                  <div className="space-y-2.5 border-b border-line bg-surface-2/30 px-5 py-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <div className="relative min-w-[200px] flex-1">
                        <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-fg-3" />
                        <input
                          type="text"
                          value={searchInput}
                          onChange={(e) => setSearchInput(e.target.value)}
                          placeholder={
                            isZh
                              ? '搜索交易员、币种、错误内容…'
                              : 'Search trader, symbol, error…'
                          }
                          className="h-8 w-full rounded-md border border-line bg-surface pl-8 pr-3 text-[12px] text-fg placeholder:text-fg-disabled focus:border-brand focus:outline-none"
                        />
                      </div>

                      <div className="flex rounded-md border border-line bg-surface p-0.5">
                        {(
                          [
                            { id: 'unread', zh: '未读', en: 'Unread' },
                            { id: 'active', zh: '活跃', en: 'Active' },
                            { id: 'resolved', zh: '已解决', en: 'Resolved' },
                            { id: 'all', zh: '全部', en: 'All' },
                          ] as { id: StatusFilter; zh: string; en: string }[]
                        ).map((s) => (
                          <button
                            key={s.id}
                            type="button"
                            onClick={() => {
                              setStatusFilter(s.id)
                              setOffset(0)
                            }}
                            className={`rounded px-2.5 py-1 text-[11px] font-medium transition-colors ${
                              statusFilter === s.id
                                ? 'bg-brand-soft text-brand'
                                : 'text-fg-3 hover:text-fg'
                            }`}
                          >
                            {isZh ? s.zh : s.en}
                          </button>
                        ))}
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="mr-1 text-[11px] text-fg-3">
                        {isZh ? '级别' : 'Severity'}
                      </span>
                      <button
                        type="button"
                        onClick={() => {
                          setSeverityFilter('all')
                          setOffset(0)
                        }}
                        className={`rounded-full border px-2 py-0.5 text-[11px] transition-colors ${
                          severityFilter === 'all'
                            ? 'border-brand bg-brand-soft text-brand'
                            : 'border-line bg-surface text-fg-3 hover:text-fg'
                        }`}
                      >
                        {isZh ? '全部' : 'All'}
                      </button>
                      {SEVERITY_LIST.map((sev) => (
                        <button
                          key={sev}
                          type="button"
                          onClick={() => {
                            setSeverityFilter(sev)
                            setOffset(0)
                          }}
                          className={`rounded-full border px-2 py-0.5 text-[11px] transition-colors ${
                            severityFilter === sev
                              ? 'border-brand bg-brand-soft text-brand'
                              : 'border-line bg-surface text-fg-3 hover:text-fg'
                          }`}
                        >
                          {isZh ? SEVERITY_META[sev].zh : SEVERITY_META[sev].en}
                        </button>
                      ))}
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="mr-1 text-[11px] text-fg-3">
                        {isZh ? '分类' : 'Category'}
                      </span>
                      <button
                        type="button"
                        onClick={() => {
                          setCategoryFilter('all')
                          setOffset(0)
                        }}
                        className={`rounded-full border px-2 py-0.5 text-[11px] transition-colors ${
                          categoryFilter === 'all'
                            ? 'border-brand bg-brand-soft text-brand'
                            : 'border-line bg-surface text-fg-3 hover:text-fg'
                        }`}
                      >
                        {isZh ? '全部' : 'All'}
                      </button>
                      {CATEGORY_LIST.map((cat) => (
                        <button
                          key={cat}
                          type="button"
                          onClick={() => {
                            setCategoryFilter(cat)
                            setOffset(0)
                          }}
                          className={`rounded-full border px-2 py-0.5 text-[11px] transition-colors ${
                            categoryFilter === cat
                              ? 'border-brand bg-brand-soft text-brand'
                              : 'border-line bg-surface text-fg-3 hover:text-fg'
                          }`}
                        >
                          {isZh
                            ? CATEGORY_LABELS[cat].zh
                            : CATEGORY_LABELS[cat].en}
                        </button>
                      ))}
                    </div>
                  </div>

                  {actionError && (
                    <div className="border-b border-down/30 bg-down-soft px-5 py-2 text-[12px] text-down">
                      {actionError}
                    </div>
                  )}

                  {/* Body */}
                  <div className="flex-1 overflow-y-auto">
                    {drawerLoading ? (
                      <div className="px-6 py-16 text-center text-[13px] text-fg-3">
                        {isZh ? '正在加载消息…' : 'Loading messages…'}
                      </div>
                    ) : drawerErr ? (
                      <div className="px-6 py-16 text-center text-[13px] text-down">
                        {isZh
                          ? '加载消息失败，请稍后重试'
                          : 'Failed to load messages'}
                      </div>
                    ) : drawerItems.length === 0 ? (
                      <div className="px-6 py-16 text-center">
                        <Bell className="mx-auto mb-2.5 h-8 w-8 text-fg-disabled" />
                        <p className="text-[14px] text-fg-3">
                          {isZh
                            ? '当前筛选条件下暂无消息'
                            : 'No messages match the current filters'}
                        </p>
                      </div>
                    ) : (
                      drawerItems.map((item) => (
                        <MessageRow
                          key={item.id}
                          item={item}
                          isZh={isZh}
                          expanded={expandedId === item.id}
                          busyId={busyId}
                          onToggleExpand={(id) =>
                            setExpandedId((prev) => (prev === id ? null : id))
                          }
                          onMarkRead={handleMarkRead}
                          onToggleResolve={handleToggleResolve}
                        />
                      ))
                    )}
                  </div>

                  {/* Footer */}
                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line bg-surface-2/30 px-5 py-3 text-[12px]">
                    <div className="flex items-center gap-3 text-fg-3">
                      <span className="tabular-nums">
                        {isZh
                          ? `共 ${drawerTotal} 条`
                          : `${drawerTotal} total`}
                      </span>
                      {lastScanAt && (
                        <span>
                          {isZh ? '最近检测：' : 'Last scan: '}
                          {new Date(lastScanAt).toLocaleTimeString()}
                        </span>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        onClick={handleScan}
                        disabled={scanning}
                        className="inline-flex h-7 items-center gap-1 rounded border border-line bg-surface px-2.5 text-[11px] font-medium text-fg-2 transition-colors hover:bg-surface-hover hover:text-fg disabled:opacity-50"
                      >
                        <RefreshCw
                          className={`h-3 w-3 ${scanning ? 'animate-spin' : ''}`}
                        />
                        {isZh ? '刷新检测' : 'Scan now'}
                      </button>
                      <button
                        type="button"
                        onClick={() => handleMarkAllRead(true)}
                        className="inline-flex h-7 items-center gap-1 rounded border border-line bg-surface px-2.5 text-[11px] font-medium text-fg-2 transition-colors hover:bg-surface-hover hover:text-fg"
                      >
                        <CheckCheck className="h-3 w-3" />
                        {isZh ? '全部已读' : 'Mark read'}
                      </button>
                      <button
                        type="button"
                        onClick={handleDeleteResolved}
                        className="inline-flex h-7 items-center gap-1 rounded border border-line bg-surface px-2.5 text-[11px] font-medium text-fg-3 transition-colors hover:border-down/40 hover:bg-down-soft hover:text-down"
                      >
                        <Trash2 className="h-3 w-3" />
                        {isZh ? '清理已解决' : 'Clear resolved'}
                      </button>
                      <div className="ml-1 flex items-center gap-1">
                        <button
                          type="button"
                          disabled={offset === 0}
                          onClick={() =>
                            setOffset((prev) =>
                              Math.max(0, prev - DRAWER_PAGE_SIZE)
                            )
                          }
                          aria-label={isZh ? '上一页' : 'Previous page'}
                          className="inline-flex h-7 w-7 items-center justify-center rounded border border-line bg-surface text-fg-2 hover:bg-surface-hover disabled:opacity-40"
                        >
                          <ChevronLeft className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          disabled={offset + DRAWER_PAGE_SIZE >= drawerTotal}
                          onClick={() =>
                            setOffset((prev) => prev + DRAWER_PAGE_SIZE)
                          }
                          aria-label={isZh ? '下一页' : 'Next page'}
                          className="inline-flex h-7 w-7 items-center justify-center rounded border border-line bg-surface text-fg-2 hover:bg-surface-hover disabled:opacity-40"
                        >
                          <ChevronRight className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>
                  </div>
                </motion.aside>
              </div>
            )}
          </AnimatePresence>,
          document.body
        )}
    </div>
  )
}
