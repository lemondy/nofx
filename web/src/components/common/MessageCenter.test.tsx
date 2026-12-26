import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { SWRConfig } from 'swr'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { MessageCenterBell } from './MessageCenter'
import { messagesApi, type SystemMessage } from '../../lib/api/messages'

vi.mock('../../lib/api/messages', () => ({
  messagesApi: {
    getMessagesSummary: vi.fn(),
    getMessages: vi.fn(),
    markMessageRead: vi.fn(),
    markAllMessagesRead: vi.fn(),
    resolveMessage: vi.fn(),
    scanMessages: vi.fn(),
    deleteResolvedMessages: vi.fn(),
  },
}))

const sampleMsg: SystemMessage = {
  id: 1,
  dedupe_key: 'runtime:funding:403:COINBUSDT',
  user_id: 'u1',
  category: 'funding',
  severity: 'error',
  title: '资金费率拉取失败 (403)：COINBUSDT',
  message: '拉取 Binance /fapi/v1/fundingRate 历史资金费率失败',
  detail: 'binance fundingRate api returned status 403',
  source: 'trader/auto_trader_stock_protect.go:106',
  trader_id: 'fea04bed',
  trader_name: '美股做空模拟-候选',
  symbol: 'COINBUSDT',
  occurrence_count: 5,
  first_seen_at: Date.now() - 600_000,
  last_seen_at: Date.now() - 60_000,
  is_read: false,
  resolved: false,
  resolved_at: 0,
  origin: 'runtime',
}

const baseCounts = {
  unread_total: 2,
  unread_alert: 1,
  unread_critical: 0,
  unread_error: 1,
  unread_warning: 0,
  unread_info: 1,
  active_total: 2,
}

function renderBell() {
  return render(
    <SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0 }}>
      <MessageCenterBell language="zh" />
    </SWRConfig>
  )
}

describe('MessageCenterBell', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(messagesApi.getMessagesSummary).mockResolvedValue({
      counts: baseCounts,
      last_scan_at: new Date().toISOString(),
    })
    vi.mocked(messagesApi.getMessages).mockResolvedValue({
      items: [sampleMsg],
      total: 1,
      counts: baseCounts,
      last_scan_at: new Date().toISOString(),
    })
    vi.mocked(messagesApi.markMessageRead).mockResolvedValue({
      ok: true,
      counts: { ...baseCounts, unread_alert: 0, unread_error: 0 },
    })
    vi.mocked(messagesApi.resolveMessage).mockResolvedValue({
      ok: true,
      resolved: true,
      counts: { ...baseCounts, unread_alert: 0, unread_error: 0, active_total: 1 },
    })
  })

  it('shows unread alert badge and opens popover with anomaly details', async () => {
    renderBell()
    const badge = await screen.findByTestId('message-center-badge')
    expect(badge).toHaveTextContent('1')

    fireEvent.click(screen.getByRole('button', { name: '消息中心' }))
    expect(
      await screen.findByText('资金费率拉取失败 (403)：COINBUSDT')
    ).toBeInTheDocument()
    expect(screen.getByText('×5')).toBeInTheDocument()
    expect(screen.getByText('美股做空模拟-候选')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '详情' }))
    expect(
      screen.getByText(/binance fundingRate api returned status 403/)
    ).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '已读' }))
    await waitFor(() =>
      expect(messagesApi.markMessageRead).toHaveBeenCalledWith(1)
    )
  })

  it('opens the full drawer and supports search and resolve actions', async () => {
    renderBell()
    fireEvent.click(screen.getByRole('button', { name: '消息中心' }))
    await screen.findByText('资金费率拉取失败 (403)：COINBUSDT')

    fireEvent.click(screen.getByRole('button', { name: '查看全部消息' }))
    expect(
      await screen.findByRole('dialog', { name: '消息中心面板' })
    ).toBeInTheDocument()

    const search = screen.getByPlaceholderText('搜索交易员、币种、错误内容…')
    fireEvent.change(search, { target: { value: 'COINBUSDT' } })
    await waitFor(() =>
      expect(messagesApi.getMessages).toHaveBeenCalledWith(
        expect.objectContaining({ q: 'COINBUSDT' })
      )
    )

    fireEvent.click(screen.getByRole('button', { name: '标为已解决' }))
    await waitFor(() =>
      expect(messagesApi.resolveMessage).toHaveBeenCalledWith(1, true)
    )
  })
})
