import { API_BASE, httpClient } from './helpers'

export type MessageSeverity = 'critical' | 'error' | 'warning' | 'info'

export type MessageCategory =
  | 'data_anomaly'
  | 'trader_data'
  | 'funding'
  | 'ai_call'
  | 'market_source'
  | 'factor_mining'
  | 'risk_halt'
  | 'system'

export interface SystemMessage {
  id: number
  dedupe_key: string
  user_id: string
  category: MessageCategory
  severity: MessageSeverity
  title: string
  message: string
  detail: string
  source: string
  trader_id: string
  trader_name: string
  symbol: string
  occurrence_count: number
  first_seen_at: number
  last_seen_at: number
  is_read: boolean
  resolved: boolean
  resolved_at: number
  origin: string
}

export interface SystemMessageCounts {
  unread_total: number
  unread_alert: number
  unread_critical: number
  unread_error: number
  unread_warning: number
  unread_info: number
  active_total: number
}

export interface MessagesSummaryResponse {
  counts: SystemMessageCounts
  last_scan_at: string
}

export interface MessagesListResponse {
  items: SystemMessage[]
  total: number
  counts: SystemMessageCounts
  last_scan_at: string
}

export interface MessagesQuery {
  severity?: string
  category?: string
  status?: 'all' | 'unread' | 'active' | 'resolved'
  trader_id?: string
  q?: string
  limit?: number
  offset?: number
}

function buildMessagesURL(query: MessagesQuery = {}): string {
  const params = new URLSearchParams()
  if (query.severity && query.severity !== 'all')
    params.set('severity', query.severity)
  if (query.category && query.category !== 'all')
    params.set('category', query.category)
  if (query.status && query.status !== 'all') params.set('status', query.status)
  if (query.trader_id) params.set('trader_id', query.trader_id)
  if (query.q && query.q.trim()) params.set('q', query.q.trim())
  if (query.limit) params.set('limit', String(query.limit))
  if (query.offset) params.set('offset', String(query.offset))
  const qs = params.toString()
  return qs ? `${API_BASE}/messages?${qs}` : `${API_BASE}/messages`
}

export const messagesApi = {
  async getMessagesSummary(): Promise<MessagesSummaryResponse> {
    const result = await httpClient.request<MessagesSummaryResponse>(
      `${API_BASE}/messages/summary`,
      { silent: true }
    )
    if (!result.success || !result.data) {
      throw new Error(result.message || 'Failed to fetch message summary')
    }
    return result.data
  },

  async getMessages(query: MessagesQuery = {}): Promise<MessagesListResponse> {
    const result = await httpClient.request<MessagesListResponse>(
      buildMessagesURL(query)
    )
    if (!result.success || !result.data) {
      throw new Error(result.message || 'Failed to fetch messages')
    }
    return result.data
  },

  async markMessageRead(
    id: number
  ): Promise<{ ok: boolean; counts: SystemMessageCounts }> {
    const result = await httpClient.request<{
      ok: boolean
      counts: SystemMessageCounts
    }>(`${API_BASE}/messages/${id}/read`, { method: 'POST' })
    if (!result.success || !result.data) {
      throw new Error(result.message || 'Failed to mark message read')
    }
    return result.data
  },

  async markAllMessagesRead(filter?: {
    category?: string
    severity?: string
  }): Promise<{ ok: boolean; updated: number; counts: SystemMessageCounts }> {
    const result = await httpClient.request<{
      ok: boolean
      updated: number
      counts: SystemMessageCounts
    }>(`${API_BASE}/messages/read-all`, {
      method: 'POST',
      data: filter ?? {},
    })
    if (!result.success || !result.data) {
      throw new Error(result.message || 'Failed to mark messages read')
    }
    return result.data
  },

  async resolveMessage(
    id: number,
    resolved: boolean
  ): Promise<{ ok: boolean; resolved: boolean; counts: SystemMessageCounts }> {
    const result = await httpClient.request<{
      ok: boolean
      resolved: boolean
      counts: SystemMessageCounts
    }>(`${API_BASE}/messages/${id}/resolve`, {
      method: 'POST',
      data: { resolved },
    })
    if (!result.success || !result.data) {
      throw new Error(result.message || 'Failed to update message status')
    }
    return result.data
  },

  async scanMessages(): Promise<{
    ok: boolean
    emitted: number
    last_scan_at: string
    counts: SystemMessageCounts
  }> {
    const result = await httpClient.request<{
      ok: boolean
      emitted: number
      last_scan_at: string
      counts: SystemMessageCounts
    }>(`${API_BASE}/messages/scan`, { method: 'POST' })
    if (!result.success || !result.data) {
      throw new Error(result.message || 'Failed to trigger health scan')
    }
    return result.data
  },

  async deleteResolvedMessages(olderThanDays = 0): Promise<{
    ok: boolean
    deleted: number
    counts: SystemMessageCounts
  }> {
    const qs = olderThanDays > 0 ? `?older_than_days=${olderThanDays}` : ''
    const result = await httpClient.request<{
      ok: boolean
      deleted: number
      counts: SystemMessageCounts
    }>(`${API_BASE}/messages/resolved${qs}`, { method: 'DELETE' })
    if (!result.success || !result.data) {
      throw new Error(result.message || 'Failed to delete resolved messages')
    }
    return result.data
  },
}
