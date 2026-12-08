import { cn } from '../../lib/cn'
import { Input } from '../ui'
import { Sigma } from 'lucide-react'
import type { FactorQuantConfig } from '../../types'
import { ts } from '../../i18n/strategy-translations'

interface FactorQuantConfigEditorProps {
  config: FactorQuantConfig
  onChange: (config: FactorQuantConfig) => void
  disabled?: boolean
  language: string
}

// Page-level strings (type-picker button, config-section title and the
// right-panel runtime note) so StrategyStudioPage can render the new type
// without growing the shared translations table. Same {zh,en} shape consumed
// by ts() as the editor texts below.
export const factorQuantTexts = {
  typeLabel: { zh: '因子量化（程序化）', en: 'Factor Quant (programmatic)' },
  typeDesc: {
    zh: '读取因子挖掘的目标权重，程序化自动调仓，不调用大模型',
    en: 'Trades factor-mining target weights programmatically, no LLM',
  },
  sectionTitle: { zh: '因子量化配置', en: 'Factor quant configuration' },
  runtimeNote: {
    zh: '因子量化策略为程序化执行，不使用大模型提示词',
    en: 'Factor-quant strategies run programmatically without LLM prompts',
  },
}

// Editor texts, same {zh,en} shape consumed by ts() as the regime section of
// StockConfigEditor (which also keeps its strings local).
const fq = {
  title: { zh: '程序化量化交易员', en: 'Programmatic quant trader' },
  intro: {
    zh: '程序化量化交易员：读取因子挖掘每晚生成的目标权重（quant_targets.json），按调仓周期在模拟账户自动调仓，不调用大模型。只能绑定模拟账户。美股目前没有通过验证的因子，交易员会保持空仓直到因子出现。',
    en: 'Programmatic quant trader: reads the target weights (quant_targets.json) generated nightly by factor mining and rebalances a paper account on the rebalance horizon — no LLM involved. Paper accounts only. No validated factors exist for US stocks yet, so the trader stays flat until factors appear.',
  },
  marketSection: { zh: '市场', en: 'Market' },
  marketCrypto: { zh: '加密（模拟合约）', en: 'Crypto (paper futures)' },
  marketCryptoDesc: {
    zh: '多空中性：做多因子排名前 20%、做空后 20%，多空均带止损',
    en: 'Market-neutral: long top-20% / short bottom-20% factor ranks, both sides carry stops',
  },
  marketUs: {
    zh: '美股（bStock 模拟账本）',
    en: 'US stocks (bStock paper ledger)',
  },
  marketUsDesc: {
    zh: '默认只做多；可启用模拟做空，没有通过验证的因子时保持空仓',
    en: 'Long only by default; optional paper shorts, stays flat without validated factors',
  },
  marketHk: {
    zh: '港股（模拟合约）',
    en: 'HK equities (paper futures)',
  },
  marketHkDesc: {
    zh: '多空交易币安港股永续合约，horizon=0 跟随文件配置',
    en: 'Long/short Binance HK equity perpetuals, horizon=0 follows file',
  },
  horizon: { zh: '调仓周期 horizon（天）', en: 'Rebalance horizon (days)' },
  horizonDesc: {
    zh: '必须等于 quant_targets.json 的 horizon；美股/港股填 0 表示接受文件给出的值',
    en: 'Must equal the targets file horizon; US/HK 0 = accept whatever the file says',
  },
  capitalFraction: { zh: '资金使用比例', en: 'Capital fraction' },
  capitalFractionDesc: {
    zh: '用多大比例的权益执行目标权重，(0–1]；留空 = 默认 1.0',
    en: 'Fraction of equity to execute with, (0–1]; empty = default 1.0',
  },
  leverage: { zh: '杠杆', en: 'Leverage' },
  leverageDesc: {
    zh: '加密/港股（或启用实盘时）：合约杠杆（1–10），用来保证保证金充足；留空 = 默认 3',
    en: 'Crypto/HK (or live): futures leverage (1–10) for margin headroom; empty = default 3',
  },
  rebalanceBand: { zh: '调仓阈值 %', en: 'Rebalance band %' },
  rebalanceBandDesc: {
    zh: '目标名义与当前持仓之差小于目标的 N% 时不交易，减少手续费；留空 = 默认 10%',
    en: 'Skip a leg when |target − current| < target × N%; empty = default 10%',
  },
  minOrder: { zh: '单笔最小名义 (USDT)', en: 'Min order notional (USDT)' },
  minOrderDesc: {
    zh: '低于该金额的订单不下；留空 = 默认 10',
    en: 'Orders below this notional are skipped; empty = default 10',
  },
  longStop: { zh: '止损（多）比例', en: 'Long stop fraction' },
  longStopDesc: {
    zh: '加密/港股（或启用实盘时）：触发价 = 持仓均价 ×(1−N)；默认 0.2（20%）；填 0 关闭，范围 [0,1)',
    en: 'Crypto/HK (or live): stop at average entry × (1−N); default 0.2 (20%); 0 = disabled, range [0,1)',
  },
  shortStop: { zh: '止损（空）比例', en: 'Short stop fraction' },
  shortStopDesc: {
    zh: '加密/港股（或启用实盘时）：触发价 = 持仓均价 ×(1+N)；默认 0.2（20%）；填 0 关闭，范围 [0,10]',
    en: 'Crypto/HK (or live): stop at average entry × (1+N); default 0.2 (20%); 0 = disabled, range [0,10]',
  },
  drawdownWarn: { zh: '回撤预警（%）', en: 'Drawdown warning (%)' },
  maxDrawdown: { zh: '回撤熔断清仓（%）', en: 'Drawdown kill switch (%)' },
  dailyLoss: { zh: '单日亏损熔断（%）', en: 'Daily loss halt (%)' },
  portfolioRiskDesc: {
    zh: '所有市场均适用；填 0 关闭，留空恢复默认值',
    en: 'Applies to all markets; 0 disables, empty restores the default',
  },
  killReset: { zh: '复位回撤熔断', en: 'Reset drawdown kill switch' },
  killResetHint: {
    zh: '保存后生效：重设权益峰值并解除回撤熔断，不解除当日亏损熔断。',
    en: 'Takes effect after saving: resets the equity peak and drawdown halt; the daily loss halt remains.',
  },
  usFee: { zh: '美股手续费 (bp)', en: 'US fee (bp)' },
  usFeeDesc: {
    zh: '仅美股：每笔成交手续费，基点（10 = 0.1%），从模拟现金扣除；0 = 无手续费；留空 = 默认 10',
    en: 'US only: per-fill fee in basis points (10 = 0.1%) taken from paper cash; 0 = none; empty = default 10',
  },
  usSlippage: { zh: '美股滑点 (bp)', en: 'US slippage (bp)' },
  usSlippageDesc: {
    zh: '仅美股：买入价高于报价、卖出价低于报价的基点数；0 = 无滑点；留空 = 默认 3',
    en: 'US only: basis points a buy fills above / a sell fills below the quote; 0 = none; empty = default 3',
  },
  maxStale: { zh: '目标过期天数', en: 'Max stale days' },
  maxStaleDesc: {
    zh: 'as_of 落后今天（UTC）超过这么多天就不按它调仓并告警；留空 = 默认 horizon+2',
    en: 'Targets with as_of older than this (UTC) are not traded; empty = horizon+2',
  },
  flattenAfter: {
    zh: '目标过期自动清仓（天）',
    en: 'Flatten expired targets (days)',
  },
  flattenAfterDesc: {
    zh: '上次调仓的 as_of 距今超过该天数且无法调仓时清仓；0=默认（horizon+max_stale_days），-1=关闭',
    en: 'Flatten when the last rebalance as_of is older than this and rebalancing is unavailable; 0=default (horizon+max_stale_days), -1=disabled',
  },
  advanced: { zh: '高级', en: 'Advanced' },
  regimeTilt: {
    zh: '市场趋势方向倾斜（牛 20多/10空 · 熊 20空/10多）',
    en: 'Market regime directional tilt (bull 20L/10S · bear 20S/10L)',
  },
  regimeTiltDesc: {
    zh: '默认开启：按基准日线 EMA20/EMA50 判定趋势（加密看 BTCUSDT，美股看 SPY）。牛市最多做多 20 只 / 做空 10 只，熊市最多做空 20 只 / 做多 10 只，名义仓位按比例倾斜；震荡保持对称。关闭则保持原始对称权重。',
    en: 'Enabled by default: classifies daily EMA20/EMA50 regime on BTCUSDT (crypto) or SPY (US). Bull tilts to up to 20 longs / max 10 shorts; bear tilts to up to 20 shorts / max 10 longs; chop stays symmetric. Disable for symmetric weights.',
  },
  rollingExit: {
    zh: '因子衰减提前止盈止损 + 1/H 滚动调仓',
    en: 'Alpha-decay early exit + 1/H rolling replacement',
  },
  rollingExitDesc: {
    zh: '默认开启：在完整调仓周期内，若新日线因子的截面分位衰减越过中位数（多头 pct < 0.50、空头 pct > 0.50）则立即平仓，并按 1/H 预算滚动补入最新头部标的。',
    en: 'Enabled by default: between full rebalances, exits held positions whose daily factor percentile decays past the median (long pct < 0.50, short pct > 0.50) and rolls freed budget (capped at 1/H) into top candidates.',
  },
  volAdaptiveStop: {
    zh: '波动率自适应止损 + 吊灯移动止盈（含空头 1/σ² 配权）',
    en: 'Volatility-adaptive stop + Chandelier trailing stop (with 1/σ² short sizing)',
  },
  volAdaptiveStopDesc: {
    zh: '默认开启：初始止损按 2.5·σ30·√H 自适应缩放（加密 8%–28%，美股 6%–18%）；浮盈达标后按最高价回撤 2×ATR14 单向收紧移动止盈；空头按逆方差 1/σ² 压降妖币权重。',
    en: 'Enabled by default: scales initial stop by 2.5·σ30·√H (crypto 8%–28%, US 6%–18%), ratchets a 2×ATR14 Chandelier trailing stop once in profit, and weights shorts by inverse variance (1/σ²).',
  },
  drawdownScale: {
    zh: '组合回撤阶梯降仓（先降仓后熔断）',
    en: 'Tiered portfolio drawdown scaling',
  },
  drawdownScaleDesc: {
    zh: '默认开启：回撤达 10%/15%/20% 时将目标仓位分别缩减至 70%/40%/25%，在触发硬熔断前平滑控制回撤。',
    en: 'Enabled by default: scales target capital to 70%/40%/25% at 10%/15%/20% portfolio drawdown before the hard kill switch.',
  },
  maxPositionsPerSide: {
    zh: '单侧最大持仓币数（浓缩持仓）',
    en: 'Max positions per side',
  },
  maxPositionsPerSideDesc: {
    zh: '0 = 不限；设 N（如 6–8）只保留多空各前 N 只高排名标的并重分配预算，提升单币名义额，避免小资金被交易所最小下单额踢出 BTC/ETH。',
    en: '0 = unlimited; keeps top N ranked names per leg and rescales leg budgets so small accounts clear venue min notionals.',
  },
  maxShortGrossPct: {
    zh: '空头总敞口上限（%）',
    en: 'Max short gross (%)',
  },
  maxShortGrossPctDesc: {
    zh: '0 = 不限；限制空头最大总敞口占权益百分比（如 50% 可防止熊市趋势倾斜把山寨空头放大到 63%+）。',
    en: '0 = unlimited; caps total short notional % of equity (e.g. 50% keeps bear tilt from overweighting altcoin shorts past 50%).',
  },
  targetsPath: {
    zh: 'quant_targets.json 路径覆盖',
    en: 'quant_targets.json path override',
  },
  targetsPathDesc: {
    zh: '留空使用默认路径 data/factor_mining/{market}/quant_targets.json；一般无需修改，仅供测试',
    en: 'Empty = default data/factor_mining/{market}/quant_targets.json; testing only',
  },
  allowLive: {
    zh: '允许币安合约实盘运行（默认关闭，仅模拟盘）',
    en: 'Allow live Binance Futures execution (off by default; paper only)',
  },
  allowLiveDesc: {
    zh: '支持加密与美股（币安美股永续合约）：开启后可绑定币安实盘合约子账户并真实下单；请确保子账户为双向持仓模式且余额充足（建议 ≥ 500 USDT 以覆盖完整权重组合）。美股默认按 5×23 活跃窗口调仓（避开 20:00–21:00 ET 休市及缓冲），或可切换为仅正盘，止损单 24/7 生效。',
    en: 'Supported for crypto and US (Binance TradFi equity perpetuals): allows binding a live Binance Futures sub-account and placing real orders. Ensure Hedge Mode is enabled and balance is sufficient (recommended ≥ 500 USDT). Live US follows the 5×23 active window by default (excluding 20:00–21:00 ET break and buffers) or optional RTH-only while stops stay active 24/7.',
  },
  usSchedule: { zh: '美股调仓时段', en: 'US rebalance schedule' },
  usSchedule5x23: {
    zh: '5×23 全时段（默认：周日 21:00–周五 20:00 ET）',
    en: '5×23 full sessions (default: Sun 21:00–Fri 20:00 ET)',
  },
  usScheduleRth: {
    zh: '仅正盘（09:45–15:45 ET）',
    en: 'RTH only (09:45–15:45 ET)',
  },
  usScheduleDesc: {
    zh: '默认 5×23 覆盖冬令时周一 10:00–周六 09:00 BJT（每日 09:00–10:00 休市；夏令时整体提前 1 小时），自动跳过 NYSE 假日与开收盘前后 15 分钟缓冲。',
    en: 'Default 5×23 covers Sun 21:00–Fri 20:00 ET (winter Mon 10:00–Sat 09:00 BJT, daily break 09:00–10:00 BJT; summer 1h earlier), skipping NYSE holidays and 15m open/close/break buffers.',
  },
  defaultHint: { zh: '默认', en: 'Default' },
}

// Defaults applied when the market switches (crypto: 3-day horizon, 3x paper
// leverage, both stops on; us: horizon 0 = accept the file's horizon; hk:
// horizon 0 + 3x paper leverage + both stops on).
const MARKET_DEFAULTS = {
  crypto: { horizon: 3, leverage: 3, long_stop_pct: 0.2, short_stop_pct: 0.2 },
  us: { horizon: 0 },
  hk: { horizon: 0, leverage: 3, long_stop_pct: 0.2, short_stop_pct: 0.2 },
} as const

// Default config for a newly created factor_quant strategy (crypto, 3-day
// rebalance). Values are explicit (not omitted) because the backend merges
// PUT bodies onto the stored config, so an omitted field would not override
// a previously stored value.
export const defaultFactorQuantConfig: FactorQuantConfig = {
  market: 'crypto',
  horizon: 3,
  leverage: 3,
  long_stop_pct: 0.2,
  short_stop_pct: 0.2,
  drawdown_warn_pct: 0.15,
  max_drawdown_pct: 0.25,
  daily_loss_pct: 0.07,
  allow_live: false,
}

export function FactorQuantConfigEditor({
  config,
  onChange,
  disabled,
  language,
}: FactorQuantConfigEditorProps) {
  const updateField = <K extends keyof FactorQuantConfig>(
    key: K,
    value: FactorQuantConfig[K]
  ) => {
    if (!disabled) {
      onChange({ ...config, [key]: value })
    }
  }

  const market =
    config.market === 'us' ? 'us' : config.market === 'hk' ? 'hk' : 'crypto'

  // Display percentages while persisting the backend's fractional values.
  const riskField = (
    key: 'drawdown_warn_pct' | 'max_drawdown_pct' | 'daily_loss_pct',
    label: string,
    defaultPct: number
  ) => (
    <div className="p-3 rounded-lg bg-surface-2 border border-line">
      <label className="block text-[13px] mb-1 text-fg-2">{label}</label>
      <p className="text-xs mb-2 text-fg-3">
        {ts(fq.portfolioRiskDesc, language)}
      </p>
      <Input
        type="number"
        data-testid={`factor-${key}`}
        value={Number(((config[key] ?? defaultPct / 100) * 100).toFixed(8))}
        placeholder={`${ts(fq.defaultHint, language)} ${defaultPct}%`}
        onChange={(e) => {
          const n = parseFloat(e.target.value)
          updateField(key, Number.isFinite(n) ? n / 100 : defaultPct / 100)
        }}
        disabled={disabled}
        min={0}
        max={99.99}
        step={0.1}
        className="w-full px-3 bg-surface-2 border border-line text-fg num text-right"
      />
    </div>
  )

  // Market switch applies that market's defaults (see MARKET_DEFAULTS) and
  // always resets allow_live to false so switching markets never carries live
  // execution over unintentionally.
  const switchMarket = (next: FactorQuantConfig['market']) => {
    if (disabled || next === market) return
    onChange({
      ...config,
      market: next,
      ...MARKET_DEFAULTS[next],
      allow_live: false,
      ...(next !== 'us'
        ? {
            us_short_mode: '' as const,
            us_short_fee_bps: null,
            us_rebalance_schedule: '' as const,
          }
        : {}),
    })
  }

  // Numeric input: empty restores the default; stop defaults are explicit
  // because 0 disables protection and omitted fields survive merged PUTs.
  const numField = (
    key:
      | 'horizon'
      | 'capital_fraction'
      | 'leverage'
      | 'rebalance_band_pct'
      | 'min_order_usdt'
      | 'long_stop_pct'
      | 'short_stop_pct'
      | 'max_stale_days'
      | 'flatten_after_days'
      | 'max_mid_small_exposure_pct'
      | 'max_positions_per_side'
      | 'max_short_gross_pct',
    label: string,
    defaultValue: number,
    opts: {
      step?: number
      min?: number
      max?: number
      integer?: boolean
      stop?: boolean
      desc?: string
    }
  ) => {
    const value = config[key]
    return (
      <div className="p-3 rounded-lg bg-surface-2 border border-line">
        <label className="block text-[13px] mb-1 text-fg-2">{label}</label>
        {opts.desc && <p className="text-xs mb-2 text-fg-3">{opts.desc}</p>}
        <Input
          type="number"
          data-testid={`factor-${key}`}
          value={
            key === 'rebalance_band_pct'
              ? (value ?? 0.1) * 100
              : opts.stop
                ? (value ?? '')
                : value || ''
          }
          placeholder={`${ts(fq.defaultHint, language)} ${defaultValue}`}
          onChange={(e) => {
            const raw = e.target.value
            if (raw === '' || raw === '-') {
              updateField(
                key,
                key === 'rebalance_band_pct'
                  ? undefined
                  : opts.stop
                    ? defaultValue
                    : 0
              )
              return
            }
            const n = opts.integer ? parseInt(raw, 10) : parseFloat(raw)
            updateField(
              key,
              Number.isFinite(n)
                ? key === 'rebalance_band_pct'
                  ? n / 100
                  : n
                : 0
            )
          }}
          disabled={disabled}
          min={opts.min}
          max={opts.max}
          step={opts.step ?? 1}
          className="w-full px-3 bg-surface-2 border border-line text-fg num text-right"
        />
      </div>
    )
  }

  // Basis-point input where 0 is a real value (no cost) and empty means the
  // backend default: empty clears the field to null so a merged PUT drops any
  // stored value.
  const bpsField = (
    key: 'us_fee_bps' | 'us_slippage_bps',
    label: string,
    defaultValue: number,
    desc: string
  ) => {
    const value = config[key]
    return (
      <div className="p-3 rounded-lg bg-surface-2 border border-line">
        <label className="block text-[13px] mb-1 text-fg-2">{label}</label>
        <p className="text-xs mb-2 text-fg-3">{desc}</p>
        <Input
          type="number"
          data-testid={`factor-${key}`}
          value={value ?? ''}
          placeholder={`${ts(fq.defaultHint, language)} ${defaultValue}`}
          onChange={(e) => {
            const raw = e.target.value
            const n = parseFloat(raw)
            updateField(key, raw === '' || !Number.isFinite(n) ? null : n)
          }}
          disabled={disabled}
          min={0}
          max={100}
          step={0.5}
          className="w-full px-3 bg-surface-2 border border-line text-fg num text-right"
        />
      </div>
    )
  }

  // Default max_stale_days = horizon + 2 (the backend resolver).
  const effectiveHorizon = config.horizon || MARKET_DEFAULTS[market].horizon
  const staleDefault = effectiveHorizon + 2
  const flattenDefault =
    (effectiveHorizon || 3) + (config.max_stale_days || staleDefault)

  return (
    <div className="space-y-4" data-testid="factor-config-editor">
      {/* What this trader does */}
      <div>
        <div className="flex items-center gap-2 mb-4">
          <Sigma className="w-5 h-5 text-brand" />
          <h3 className="font-medium text-fg">{ts(fq.title, language)}</h3>
        </div>
        <p className="text-xs mb-4 p-3 rounded-lg bg-surface-2 border border-line text-fg-3">
          {ts(fq.intro, language)}
        </p>

        <p className="text-[13px] mb-2 text-fg-2">
          {ts(fq.marketSection, language)}
        </p>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {(
            [
              ['crypto', fq.marketCrypto, fq.marketCryptoDesc],
              ['us', fq.marketUs, fq.marketUsDesc],
              ['hk', fq.marketHk, fq.marketHkDesc],
            ] as const
          ).map(([value, label, desc]) => (
            <label
              key={value}
              data-testid={`factor-market-${value}`}
              className={cn(
                'p-3 rounded-lg cursor-pointer',
                'bg-surface-2',
                market === value ? 'border border-brand' : 'border border-line',
                'text-fg-2'
              )}
            >
              <div className="flex items-center gap-2 mb-1">
                <input
                  type="radio"
                  name="factor-market"
                  checked={market === value}
                  disabled={disabled}
                  onChange={() => switchMarket(value)}
                  className="accent-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 disabled:opacity-50"
                />
                <span className="text-sm font-medium text-fg">
                  {ts(label, language)}
                </span>
              </div>
              <p className="text-xs text-fg-3">{ts(desc, language)}</p>
            </label>
          ))}
        </div>
        <div className="mt-4 grid grid-cols-1 md:grid-cols-2 gap-3">
          {(
            [
              ['regime_tilt', fq.regimeTilt, fq.regimeTiltDesc],
              ['rolling_exit', fq.rollingExit, fq.rollingExitDesc],
              ['vol_adaptive_stop', fq.volAdaptiveStop, fq.volAdaptiveStopDesc],
              ['drawdown_scale', fq.drawdownScale, fq.drawdownScaleDesc],
            ] as const
          ).map(([key, label, desc]) => (
            <label
              key={key}
              className="flex items-start gap-3 p-3 rounded-lg bg-surface-2 border border-line cursor-pointer"
            >
              <input
                type="checkbox"
                data-testid={`factor-${key}`}
                checked={config[key] ?? true}
                disabled={disabled}
                onChange={(e) => updateField(key, e.target.checked)}
                className="mt-0.5 accent-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 disabled:opacity-50"
              />
              <div>
                <span className="block text-sm font-medium text-fg">
                  {ts(label, language)}
                </span>
                <p className="text-xs mt-1 text-fg-3">{ts(desc, language)}</p>
              </div>
            </label>
          ))}
        </div>
        <label
          className={cn(
            'mt-3 flex items-start gap-3 p-3 rounded-lg bg-surface-2 border cursor-pointer',
            config.allow_live ? 'border-down/60' : 'border-line'
          )}
        >
          <input
            type="checkbox"
            data-testid="factor-allow_live"
            checked={Boolean(config.allow_live)}
            disabled={disabled}
            onChange={(e) => updateField('allow_live', e.target.checked)}
            className="mt-0.5 accent-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 disabled:opacity-50"
          />
          <div>
            <span className="block text-sm font-medium text-fg">
              {ts(fq.allowLive, language)}
            </span>
            <p className="text-xs mt-1 text-fg-3">
              {ts(fq.allowLiveDesc, language)}
            </p>
          </div>
        </label>
      </div>

      {/* Execution parameters */}
      <div>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {numField(
            'horizon',
            ts(fq.horizon, language),
            MARKET_DEFAULTS[market].horizon,
            {
              step: 1,
              min: 0,
              max: 30,
              integer: true,
              desc: ts(fq.horizonDesc, language),
            }
          )}
          {numField('capital_fraction', ts(fq.capitalFraction, language), 1, {
            step: 0.05,
            min: 0.01,
            max: 1,
            desc: ts(fq.capitalFractionDesc, language),
          })}
          {(market === 'crypto' ||
            market === 'hk' ||
            Boolean(config.allow_live)) &&
            numField(
              'leverage',
              ts(fq.leverage, language),
              MARKET_DEFAULTS[market === 'hk' ? 'hk' : 'crypto'].leverage,
              {
                step: 1,
                min: 1,
                max: 10,
                integer: true,
                desc: ts(fq.leverageDesc, language),
              }
            )}
          {numField('rebalance_band_pct', ts(fq.rebalanceBand, language), 10, {
            step: 0.5,
            min: 0,
            max: 100,
            desc: ts(fq.rebalanceBandDesc, language),
          })}
          {numField('min_order_usdt', ts(fq.minOrder, language), 10, {
            step: 1,
            min: 0,
            desc: ts(fq.minOrderDesc, language),
          })}
          {numField(
            'max_positions_per_side',
            ts(fq.maxPositionsPerSide, language),
            0,
            {
              step: 1,
              min: 0,
              max: 50,
              integer: true,
              desc: ts(fq.maxPositionsPerSideDesc, language),
            }
          )}
          {numField(
            'max_short_gross_pct',
            ts(fq.maxShortGrossPct, language),
            0,
            {
              step: 1,
              min: 0,
              max: 100,
              desc: ts(fq.maxShortGrossPctDesc, language),
            }
          )}
          {(market === 'crypto' ||
            market === 'hk' ||
            Boolean(config.allow_live)) &&
            numField(
              'long_stop_pct',
              ts(fq.longStop, language),
              MARKET_DEFAULTS[market === 'hk' ? 'hk' : 'crypto'].long_stop_pct,
              {
                stop: true,
                step: 0.01,
                min: 0,
                max: 0.99,
                desc: ts(fq.longStopDesc, language),
              }
            )}
          {(market === 'crypto' ||
            market === 'hk' ||
            Boolean(config.allow_live)) &&
            numField(
              'short_stop_pct',
              ts(fq.shortStop, language),
              MARKET_DEFAULTS[market === 'hk' ? 'hk' : 'crypto'].short_stop_pct,
              {
                stop: true,
                step: 0.01,
                min: 0,
                max: 10,
                desc: ts(fq.shortStopDesc, language),
              }
            )}
          {market === 'us' && (
            <>
              <label>
                {language === 'zh' ? '美股做空模式' : 'US short mode'}
                <select
                  aria-label="US short mode"
                  data-testid="factor-us_short_mode"
                  value={config.us_short_mode || 'off'}
                  disabled={disabled}
                  onChange={(e) =>
                    updateField(
                      'us_short_mode',
                      e.target.value as 'off' | 'paper'
                    )
                  }
                >
                  <option value="off">Off</option>
                  <option value="paper">Paper</option>
                </select>
              </label>
              <div className="p-3 rounded-lg bg-surface-2 border border-line">
                <label className="block text-[13px] mb-1 text-fg-2">
                  {ts(fq.usSchedule, language)}
                </label>
                <p className="text-xs mb-2 text-fg-3">
                  {ts(fq.usScheduleDesc, language)}
                </p>
                <select
                  aria-label={ts(fq.usSchedule, language)}
                  data-testid="factor-us_rebalance_schedule"
                  value={config.us_rebalance_schedule || '5x23'}
                  disabled={disabled}
                  onChange={(e) =>
                    updateField(
                      'us_rebalance_schedule',
                      e.target.value as '5x23' | 'rth_only'
                    )
                  }
                  className="w-full px-3 py-2 rounded bg-surface-2 border border-line text-fg text-sm"
                >
                  <option value="5x23">{ts(fq.usSchedule5x23, language)}</option>
                  <option value="rth_only">{ts(fq.usScheduleRth, language)}</option>
                </select>
              </div>
              <label>
                {language === 'zh' ? '规模分层' : 'Size tier'}
                <select
                  aria-label="Size tier"
                  data-testid="factor-size_tier"
                  value={config.size_tier || 'all'}
                  disabled={disabled}
                  onChange={(e) =>
                    updateField(
                      'size_tier',
                      e.target.value as FactorQuantConfig['size_tier']
                    )
                  }
                >
                  <option value="all">All</option>
                  <option value="mega_large">Mega / Large</option>
                  <option value="mid_small">Mid / Small</option>
                </select>
              </label>
              {numField(
                'max_mid_small_exposure_pct',
                language === 'zh'
                  ? '中小盘最大敞口 %'
                  : 'Max mid/small exposure %',
                0,
                { min: 0, max: 100, step: 0.5 }
              )}
            </>
          )}
          {riskField('drawdown_warn_pct', ts(fq.drawdownWarn, language), 15)}
          {riskField('max_drawdown_pct', ts(fq.maxDrawdown, language), 25)}
          {riskField('daily_loss_pct', ts(fq.dailyLoss, language), 7)}
          {market === 'us' &&
            bpsField(
              'us_fee_bps',
              ts(fq.usFee, language),
              10,
              ts(fq.usFeeDesc, language)
            )}
          {market === 'us' &&
            bpsField(
              'us_slippage_bps',
              ts(fq.usSlippage, language),
              3,
              ts(fq.usSlippageDesc, language)
            )}
          {numField('max_stale_days', ts(fq.maxStale, language), staleDefault, {
            step: 1,
            min: 0,
            integer: true,
            desc: ts(fq.maxStaleDesc, language),
          })}
          {numField(
            'flatten_after_days',
            ts(fq.flattenAfter, language),
            flattenDefault,
            {
              step: 1,
              min: -1,
              max: 60,
              integer: true,
              desc: ts(fq.flattenAfterDesc, language),
            }
          )}
        </div>
      </div>

      {/* Advanced */}
      <div className="p-3 rounded-lg bg-surface-2 border border-line">
        <button
          type="button"
          data-testid="factor-kill-reset"
          disabled={disabled}
          onClick={() => updateField('kill_reset_id', new Date().toISOString())}
          className="text-sm text-brand disabled:opacity-50"
        >
          {ts(fq.killReset, language)}
        </button>
        <p className="text-xs mt-2 text-fg-3">
          {ts(fq.killResetHint, language)}
        </p>
      </div>
      <div>
        <div className="flex items-center gap-2 mb-4">
          <h3 className="font-medium text-fg">{ts(fq.advanced, language)}</h3>
        </div>
        <div className="p-3 rounded-lg bg-surface-2 border border-line">
          <label className="block text-[13px] mb-1 text-fg-2">
            {ts(fq.targetsPath, language)}
          </label>
          <p className="text-xs mb-2 text-fg-3">
            {ts(fq.targetsPathDesc, language)}
          </p>
          <Input
            type="text"
            data-testid="factor-targets_path"
            value={config.targets_path || ''}
            onChange={(e) => {
              const v = e.target.value
              updateField('targets_path', v.length > 0 ? v : undefined)
            }}
            disabled={disabled}
            placeholder={`data/factor_mining/${market}/quant_targets.json`}
            className="w-full px-3 num bg-surface-2 border border-line text-fg"
          />
        </div>
      </div>
    </div>
  )
}
