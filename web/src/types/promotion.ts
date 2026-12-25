// Read-only scripts/promotion/report.py and fq_us_s2_report.py outputs. Rates are fractions (0.01 = 1%).
export type PromotionVerdict =
  | 'insufficient'
  | 'ready'
  | 'hold'
  | 'ended'
  | 'promote'
  | 'pass'
  | 'fail'
  | 'pending'
  | 'inconclusive'
  | 'rollback_suggested'
  | 'holdback_ok'
  | 'holdback_done'
  | 'harm_stop'
  | 'reject'
  | 'fewer_trades'

export interface PromotionStats {
  trader_id?: string | null
  n?: number | null
  n_days?: number | null
  net_pnl_usdt?: number | null
  period_return?: number | null
  cum_return?: number | null
  max_drawdown?: number | null
  win_rate?: number | null
  avg_r?: number | null
  sharpe?: number | null
  mean_daily_return?: number | null
  rebalances?: number | null
  kill_fired?: boolean | null
}

export interface PromotionComparison {
  mean_diff?: number | null
  cluster_se?: number | null
  ci95?: [number | null, number | null] | null
}

export interface PromotionPair {
  id: string
  title?: string | null
  feature?: string | null
  feature_value?: unknown
  candidate_targets?: string | null
  source?: 'report' | 'fq_report'
  mode?: string | null
  stage?: string | null
  sample_stage?: string | null
  candidate_trader_id?: string | null
  control_trader_id?: string | null
  live_trader_id?: string | null
  started_at?: string | null
  start?: string | null
  start_as_of?: string | null
  /** Set when the pair was ended early; the report then skips scoring. */
  ended_at?: string | null
  end_reason?: string | null
  promoted_at?: string | null
  holdback_until?: string | null
  rolled_back_at?: string | null
  rollback_reason?: string | null
  elapsed_days?: number | null
  min_days?: number | null
  min_trades?: number | null
  n_days?: number | null
  rebalances?: number | null
  common_rebalances?: number | null
  cum_return?: number | null
  max_drawdown?: number | null
  nw_z?: number | null
  mean_daily_return?: number | null
  kill_fired?: boolean | null
  thresholds?: {
    min_days?: number | null
    min_rebalances?: number | null
  } | null
  candidate?: PromotionStats | null
  control?: PromotionStats | null
  live?: PromotionStats | null
  paired_daily?:
    | (PromotionComparison & {
        n_days?: number | null
        cumulative_return_diff?: number | null
        ci_note?: string | null
      })
    | null
  weekly_avg_r?:
    | (PromotionComparison & {
        n_weeks?: number | null
        note?: string | null
      })
    | null
  verdict?: PromotionVerdict | null
  reasons?: string[] | null
  warnings?: string[] | null
  caveats?: string | null
}

export interface LifecycleMarketStatus {
  market: string
  stage: string
  s1_passed?: boolean
  reason?: string | null
  as_of?: string | null
  run_id?: string | null
  candidate_targets_path?: string | null
  metrics?: Record<string, number | null> | null
  updated_at?: string | null
}

export interface LifecycleReadyPair {
  id: string
  title?: string | null
  source?: string
  verdict?: string
  promoted_at?: string | null
}

export interface LifecycleStatus {
  schema_version?: number
  updated_at?: string | null
  markets?: Record<string, LifecycleMarketStatus>
  ready_for_approval?: LifecycleReadyPair[]
  ready_count?: number
}

export interface PromotionLifecycleResponse {
  lifecycle_status?: LifecycleStatus | null
  fq_report?: {
    generated_at?: string | null
    pairs?: PromotionPair[]
  } | null
  fq_pairs?: {
    pairs?: PromotionPair[]
  } | null
}

export interface BeatsLiveItem {
  id: string
  name: string
  market: string
  trader_name?: string | null
  venue: string
  s1_k?: number | null
  s1_verdict?: string | null
  s1_beats_live?: boolean | null
  s1_summary?: string | null
  s1_return_pct?: number | null
  s1_sharpe?: number | null
  s1_max_dd?: number | null
  s1_z_week?: number | null
  paper_equity?: number | null
  paper_return_pct?: number | null
  live_return_pct?: number | null
  s2_delta_vs_live_pct?: number | null
  s2_beats_live?: boolean | null
  note?: string | null
}

export interface BeatsLiveStatus {
  generated_at?: string | null
  live_baseline?: {
    us_name?: string | null
    us_equity?: number | null
    us_return_pct?: number | null
    us_is_running?: boolean
    us_rule?: string | null
    crypto_name?: string | null
    crypto_equity?: number | null
    crypto_return_pct?: number | null
  } | null
  s1_beats_live_count?: number
  s2_beats_live_count?: number
  items: BeatsLiveItem[]
}

export interface PromotionReport {
  generated_at: string | null
  pairs: PromotionPair[]
  caveats?: string | null
  lifecycle?: LifecycleStatus | null
  lifecycle_status?: LifecycleStatus | null
  beats_live?: BeatsLiveStatus | null
  fq_report?: {
    generated_at?: string | null
    pairs?: PromotionPair[]
  } | null
}
