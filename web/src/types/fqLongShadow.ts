interface FQLongShadowQuote {
  status: string
  reason?: string
  qty: number
}

export interface FQLongShadowLeg {
  entry?: FQLongShadowQuote
  exit?: FQLongShadowQuote
}

export interface FQLongShadowSeat {
  original: string
  alternate: string | null
  replace: boolean
  reason?: string
  entry_state?: string
  exit_state?: string
  error?: string
  budget_usdt: number
  legs: { original?: FQLongShadowLeg; alternate?: FQLongShadowLeg }
  original_net_usdt?: number | null
  alternate_net_usdt?: number | null
  policy_delta_usdt?: number | null
}

export interface FQLongShadowSignal {
  as_of: string
  run_id: string
  published_at: number
  due_at: number
  status: string
  cycle?: string
  error?: string
  seats: FQLongShadowSeat[]
}

export interface FQLongShadowReport {
  available: boolean
  signals: FQLongShadowSignal[]
}
