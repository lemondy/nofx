// 因子挖掘接口数据契约，见 docs/research/factor-mining-design.md「落盘文件」。
// 后端读取 data/factor_mining/ 下的 JSON，zoo 因子经精简后返回；字段可能缺失或为 null。

export type FactorMarket = 'crypto' | 'us' | 'hk'

export type FactorStatus = 'accepted' | 'candidate' | 'redundant' | 'rejected'

export type FactorSource = 'seed' | 'mutation' | 'llm'

export interface FactorMetrics {
  ic?: number | null
  icir?: number | null
  t?: number | null
  ls_ret?: number | null
  ls_sharpe?: number | null
  turnover?: number | null
  n?: number | null
}

export type ForwardVerdict = 'pending' | 'confirmed' | 'inconclusive' | 'failed'

// 前向校验：因子首次 accepted 时预注册，仅用入选前选择过程从未见过的新数据检验。
// 指标均已乘 direction；不足时为 null。仅展示，不参与任何筛选。
export interface FactorForward {
  accepted_at?: string | null
  start?: string | null
  direction?: number | null
  verdict?: ForwardVerdict | string | null
  n_days?: number | null
  min_days?: number | null
  last_date?: string | null
  ic?: number | null
  icir?: number | null
  t?: number | null
  ls_ret?: number | null
  ls_sharpe?: number | null
  turnover?: number | null
  curve?: Array<[string, number | null]> | null
}

export interface FactorEntry {
  id: string
  expr?: string | null
  source?: FactorSource | string | null
  family?: string | null
  horizon?: number | null
  direction?: number | null
  status?: FactorStatus | string | null
  first_seen?: string | null
  run_id?: string | null
  train?: FactorMetrics | null
  val?: FactorMetrics | null
  corr_max?: number | null
  corr_with?: string | null
  ic_monthly?: Array<[string, number | null]> | null
  forward?: FactorForward | null
}

export interface HorizonSummary {
  trials?: number | null
  t_req?: number | null
  accepted?: number | null
  candidate?: number | null
  rejected?: number | null
  redundant?: number | null
  forward?: {
    pending?: number | null
    confirmed?: number | null
    inconclusive?: number | null
    failed?: number | null
  } | null
}

export interface FactorZoo {
  market?: string | null
  generated_at?: string | null
  split?: {
    train?: [string, string] | null
    val?: [string, string] | null
    holdout_sealed?: boolean | null
  } | null
  horizons?: Record<string, HorizonSummary | null> | null
  factors?: FactorEntry[] | null
  factors_total?: number | null
  factors_returned?: number | null
}

export interface EnsembleMetrics {
  ic?: number | null
  icir?: number | null
  ls_sharpe?: number | null
}

export interface EnsembleHorizon {
  factor_ids?: string[] | null
  train?: EnsembleMetrics | null
  val?: EnsembleMetrics | null
  curve?: { val?: Array<[string, number | null]> | null } | null
}

export interface FactorEnsemble {
  horizons?: Record<string, EnsembleHorizon | null> | null
}

export interface MarketCoverage {
  symbols?: number | null
  start?: string | null
  end?: string | null
  bars?: number | null
  universe?: unknown
  data_updated_at?: string | null
}

export interface FactorMiningStatus {
  updated_at?: string | null
  running?: boolean | null
  current?: {
    market?: string | null
    stage?: string | null
    started_at?: string | null
  } | null
  schedule?: string | null
  markets?: Record<string, MarketCoverage | null> | null
}

export interface QlibMetrics {
  rank_ic?: number | null
  icir?: number | null
  nw_t?: number | null
  ls_sharpe?: number | null
  ls_ret?: number | null
  turnover?: number | null
  pos_month_pct?: number | null
  n?: number | null
}

export interface QlibModelSummary {
  name: string
  train_oof?: QlibMetrics | null
  val_raw?: QlibMetrics | null
  val_neutral?: QlibMetrics | null
  val_tradable?: QlibMetrics | null
}

export interface QlibFeatureImportance {
  name: string
  importance: number
}

export interface QlibTopPick {
  symbol: string
  score: number
}

export interface QlibMarketSummary {
  market?: string | null
  horizon?: number | null
  generated_at?: string | null
  qlib_version?: string | null
  engine?: string | null
  universe_mode?: string | null
  train_symbols?: number | null
  eval_symbols?: number | null
  tradable_subset_symbols?: number | null
  feature_count?: number | null
  neutralizers?: string[] | null
  split?: {
    train?: [string, string] | null
    val?: [string, string] | null
    holdout_sealed?: boolean | null
  } | null
  models?: QlibModelSummary[] | null
  top_features?: QlibFeatureImportance[] | null
  topk_dropout?: {
    topk?: number
    n_drop?: number
    latest_as_of?: string | null
    top_long?: QlibTopPick[]
    top_short?: QlibTopPick[]
  } | null
}

export interface FactorMiningOverview {
  status?: FactorMiningStatus | null
  zoo?: Partial<Record<FactorMarket, FactorZoo | null>> | null
  ensemble?: Partial<Record<FactorMarket, FactorEnsemble | null>> | null
  qlib?: Partial<Record<FactorMarket, QlibMarketSummary | null>> | null
}

export interface FactorMiningLLMModel {
  id: string
  name: string
  provider: string
  enabled: boolean
  custom_model_name: string
  custom_api_url: string
  has_api_key: boolean
}

export interface FactorMiningLLMConfig {
  enabled: boolean
  provider: string
  model_id: string
  model_name: string
  custom_model_name: string
  updated_at: string | null
}

export interface FactorMiningLLMConfigResponse {
  config: FactorMiningLLMConfig
  models: FactorMiningLLMModel[]
  errors?: {
    llm_config?: string
  }
}

export interface FactorMiningRun {
  run_id?: string | null
  market?: string | null
  started_at?: string | null
  finished_at?: string | null
  seconds?: number | null
  seed_evaluated?: number | null
  mutation_evaluated?: number | null
  llm_proposed?: number | null
  llm_valid?: number | null
  new_accepted?: number | null
  new_candidate?: number | null
  trials_total?: number | null
  error?: string | null
}
