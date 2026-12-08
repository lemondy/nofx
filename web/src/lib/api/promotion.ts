import { API_BASE, getAuthHeaders, handleJSONResponse } from './helpers'
import type { PromotionLifecycleResponse } from '../../types/promotion'

export interface PromotionMutationResponse {
  message: string
  pair?: Record<string, unknown>
  promoted_at?: string
  holdback_until?: string
  rolled_back_at?: string
  backup_path?: string
}

export async function getPromotionLifecycle(): Promise<PromotionLifecycleResponse> {
  const res = await fetch(`${API_BASE}/promotion/lifecycle`, {
    headers: getAuthHeaders(),
  })
  return handleJSONResponse<PromotionLifecycleResponse>(res)
}

export async function approvePromotionPair(
  id: string
): Promise<PromotionMutationResponse> {
  const res = await fetch(
    `${API_BASE}/promotion/pairs/${encodeURIComponent(id)}/approve`,
    {
      method: 'POST',
      headers: getAuthHeaders(),
    }
  )
  return handleJSONResponse<PromotionMutationResponse>(res)
}

export async function rollbackPromotionPair(
  id: string,
  reason?: string
): Promise<PromotionMutationResponse> {
  const trimmed = reason?.trim()
  const res = await fetch(
    `${API_BASE}/promotion/pairs/${encodeURIComponent(id)}/rollback`,
    {
      method: 'POST',
      headers: getAuthHeaders(),
      body: trimmed ? JSON.stringify({ reason: trimmed }) : undefined,
    }
  )
  return handleJSONResponse<PromotionMutationResponse>(res)
}
