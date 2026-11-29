import type {
  TelegramConfig,
  TelegramNewsConfig,
  TelegramPushHistoryResponse,
} from '../../types'
import { API_BASE, httpClient } from './helpers'

export const telegramApi = {
  async getTelegramConfig(): Promise<TelegramConfig> {
    const result = await httpClient.get<TelegramConfig>(`${API_BASE}/telegram`)
    if (!result.success) throw new Error('Failed to fetch Telegram config')
    return result.data!
  },

  async updateTelegramConfig(token: string, modelId?: string): Promise<void> {
    const result = await httpClient.post(`${API_BASE}/telegram`, {
      bot_token: token,
      model_id: modelId ?? '',
    })
    if (!result.success) throw new Error('Failed to save Telegram config')
  },

  async unbindTelegram(): Promise<void> {
    const result = await httpClient.delete(`${API_BASE}/telegram/binding`)
    if (!result.success) throw new Error('Failed to unbind Telegram')
  },

  async updateTelegramModel(modelId: string): Promise<void> {
    const result = await httpClient.post(`${API_BASE}/telegram/model`, {
      model_id: modelId,
    })
    if (!result.success) throw new Error('Failed to update Telegram model')
  },

  async getTelegramNewsConfig(): Promise<TelegramNewsConfig> {
    const result = await httpClient.get<TelegramNewsConfig>(
      `${API_BASE}/telegram/news`
    )
    if (!result.success) throw new Error('Failed to fetch news alert config')
    return result.data!
  },

  async updateTelegramNewsConfig(payload: {
    enabled: boolean
    channels: string
    poll_seconds: number
    include_ai: boolean
  }): Promise<TelegramNewsConfig> {
    const result = await httpClient.post<TelegramNewsConfig>(
      `${API_BASE}/telegram/news`,
      payload
    )
    if (!result.success) throw new Error('Failed to save news alert config')
    return result.data!
  },

  async testTelegramNews(): Promise<{ success: boolean; no: number }> {
    const result = await httpClient.post<{ success: boolean; no: number }>(
      `${API_BASE}/telegram/news/test`,
      {}
    )
    if (!result.success) {
      throw new Error(result.message || 'Failed to send test news')
    }
    return result.data!
  },

  async getTelegramHistory(params?: {
    days?: number
    kind?: 'all' | 'news' | 'trading'
    limit?: number
  }): Promise<TelegramPushHistoryResponse> {
    const result = await httpClient.get<TelegramPushHistoryResponse>(
      `${API_BASE}/telegram/history`,
      {
        days: params?.days ?? 7,
        kind: params?.kind ?? 'all',
        limit: params?.limit ?? 50,
      }
    )
    if (!result.success) throw new Error('Failed to fetch push history')
    return result.data!
  },
}
