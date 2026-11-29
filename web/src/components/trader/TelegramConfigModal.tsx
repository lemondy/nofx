import React, { useState, useEffect } from 'react'
import {
  Check,
  ChevronLeft,
  ExternalLink,
  MessageCircle,
  Unlink,
  ArrowRight,
} from 'lucide-react'
import { toast } from 'sonner'
import { httpClient } from '../../lib/httpClient'
import { api } from '../../lib/api'
import type {
  TelegramConfig,
  TelegramNewsConfig,
  AIModel,
} from '../../types'
import { t, type Language } from '../../i18n/translations'
import { NofxSelect } from '../ui/select'

// Step indicator (reused pattern from ExchangeConfigModal)
function StepIndicator({
  currentStep,
  labels,
}: {
  currentStep: number
  labels: string[]
}) {
  return (
    <div className="flex items-center justify-center gap-2 mb-6">
      {labels.map((label, index) => (
        <React.Fragment key={index}>
          <div className="flex items-center gap-2">
            <div
              className="w-8 h-8 rounded-full flex items-center justify-center text-sm font-bold transition-all"
              style={{
                background:
                  index < currentStep
                    ? 'var(--up)'
                    : index === currentStep
                      ? '#2AABEE'
                      : 'var(--line)',
                color: index <= currentStep ? 'var(--brand-fg)' : 'var(--fg-3)',
              }}
            >
              {index < currentStep ? <Check className="w-4 h-4" /> : index + 1}
            </div>
            <span
              className="text-xs font-medium hidden sm:block"
              style={{
                color: index === currentStep ? 'var(--fg)' : 'var(--fg-3)',
              }}
            >
              {label}
            </span>
          </div>
          {index < labels.length - 1 && (
            <div
              className="w-8 h-0.5 mx-1"
              style={{
                background: index < currentStep ? 'var(--up)' : 'var(--line)',
              }}
            />
          )}
        </React.Fragment>
      ))}
    </div>
  )
}

interface TelegramConfigModalProps {
  onClose: () => void
  language: Language
}

export function TelegramConfigModal({
  onClose,
  language,
}: TelegramConfigModalProps) {
  const [bindCode, setBindCode] = useState('')
  const [step, setStep] = useState(0)
  const [token, setToken] = useState('')
  const [selectedModelId, setSelectedModelId] = useState('')
  const [isSaving, setIsSaving] = useState(false)
  const [config, setConfig] = useState<TelegramConfig | null>(null)
  const [models, setModels] = useState<AIModel[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [isUnbinding, setIsUnbinding] = useState(false)

  useEffect(() => {
    if (step !== 1) return
    let active = true
    httpClient
      .post<{ code: string }>('/api/telegram/bind-code', {})
      .then((result) => {
        if (active && result.success && result.data)
          setBindCode(result.data.code)
      })
      .catch(() => toast.error('Failed to generate binding code'))
    return () => {
      active = false
    }
  }, [step])
  // Load current config and available models
  useEffect(() => {
    Promise.all([
      api.getTelegramConfig().catch(() => null),
      api.getModelConfigs().catch(() => [] as AIModel[]),
    ])
      .then(([cfg, allModels]) => {
        const enabledModels = allModels.filter((m) => m.enabled)
        setModels(enabledModels)

        if (cfg) {
          setConfig(cfg)
          setSelectedModelId(cfg.model_id ?? '')
          if (cfg.is_bound) {
            setStep(2)
          } else if (cfg.token_masked && cfg.token_masked !== '') {
            setStep(1)
          }
        }
      })
      .finally(() => setIsLoading(false))
  }, [])

  const handleSaveToken = async () => {
    if (!token.trim()) return
    if (isSaving) return

    // Basic format validation: looks like "123456789:ABCdef..."
    if (!/^\d+:[A-Za-z0-9_-]{35,}$/.test(token.trim())) {
      toast.error(t('telegram.invalidTokenFormat', language))
      return
    }

    setIsSaving(true)
    try {
      await api.updateTelegramConfig(token.trim(), selectedModelId || undefined)
      toast.success(t('telegram.tokenSaved', language))
      const updated = await api.getTelegramConfig()
      setConfig(updated)
      setToken('')
      setStep(1)
    } catch (err) {
      toast.error(t('telegram.saveFailed', language))
    } finally {
      setIsSaving(false)
    }
  }

  const handleUnbind = async () => {
    if (isUnbinding) return
    setIsUnbinding(true)
    try {
      await api.unbindTelegram()
      toast.success(t('telegram.unbound', language))
      const updated = await api.getTelegramConfig()
      setConfig(updated)
      setStep(updated.token_masked ? 1 : 0)
    } catch {
      toast.error(t('telegram.unbindFailed', language))
    } finally {
      setIsUnbinding(false)
    }
  }

  const stepLabels = [
    t('telegram.createBot', language),
    t('telegram.bindAccount', language),
    t('telegram.done', language),
  ]

  // Model selector shared between steps
  const ModelSelector = () => (
    <div className="space-y-2">
      <label className="text-sm font-semibold" style={{ color: 'var(--fg)' }}>
        {t('telegram.selectAiModel', language)}
      </label>
      {models.length === 0 ? (
        <div
          className="px-4 py-3 rounded-xl text-xs"
          style={{
            background: 'var(--surface-2)',
            border: '1px solid var(--line)',
            color: 'var(--fg-3)',
          }}
        >
          {t('telegram.noEnabledModels', language)}
        </div>
      ) : (
        <NofxSelect
          value={selectedModelId}
          onChange={(val) => setSelectedModelId(val)}
          options={[
            { value: '', label: t('telegram.autoSelect', language) },
            ...models.map((m) => ({
              value: m.id,
              label: `${m.name} (${m.provider}${m.customModelName ? ` · ${m.customModelName}` : ''})`,
            })),
          ]}
          className="w-full px-4 py-3 rounded-xl text-sm"
          style={{
            background: 'var(--surface-2)',
            border: '1px solid var(--line)',
            color: selectedModelId ? 'var(--fg)' : 'var(--fg-3)',
          }}
        />
      )}
      <div className="text-xs" style={{ color: 'var(--fg-3)' }}>
        {t('telegram.autoUseEnabled', language)}
      </div>
    </div>
  )

  return (
    <div className="fixed inset-0 bg-surface-hover flex justify-center z-50 p-4 overflow-y-auto">
      <div
        className="rounded-2xl w-full max-w-lg relative my-auto shadow-2xl"
        style={{
          background:
            'linear-gradient(180deg, var(--surface-hover) 0%, var(--surface-hover) 100%)',
        }}
      >
        {/* Header */}
        <div className="flex items-center justify-between p-6 pb-2">
          <div className="flex items-center gap-3">
            {step > 0 && !config?.is_bound && (
              <button
                type="button"
                onClick={() => setStep(step - 1)}
                className="p-2 rounded-lg hover:bg-fg/10 transition-colors"
              >
                <ChevronLeft
                  className="w-5 h-5"
                  style={{ color: 'var(--fg-3)' }}
                />
              </button>
            )}
            <div className="flex items-center gap-2">
              <MessageCircle className="w-6 h-6" style={{ color: '#2AABEE' }} />
              <h3 className="text-xl font-bold" style={{ color: 'var(--fg)' }}>
                {t('telegram.botSetup', language)}
              </h3>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-2 rounded-lg hover:bg-fg/10 transition-colors"
            style={{ color: 'var(--fg-3)' }}
          >
            ✕
          </button>
        </div>

        {/* Step Indicator */}
        <div className="px-6 pt-4">
          <StepIndicator currentStep={step} labels={stepLabels} />
        </div>

        {/* Content */}
        <div className="px-6 pb-6 space-y-5">
          {isLoading ? (
            <div className="text-center py-8 text-fg-3 text-sm font-mono">
              {t('telegram.loading', language)}
            </div>
          ) : (
            <>
              {/* Step 0: Create bot via BotFather */}
              {step === 0 && (
                <div className="space-y-5">
                  <div
                    className="p-4 rounded-xl space-y-3"
                    style={{
                      background: 'rgba(42, 171, 238, 0.1)',
                      border: '1px solid rgba(42, 171, 238, 0.3)',
                    }}
                  >
                    <div className="flex items-start gap-3">
                      <span className="text-2xl">🤖</span>
                      <div>
                        <div
                          className="font-semibold mb-1"
                          style={{ color: '#2AABEE' }}
                        >
                          {t('telegram.step1Title', language)}
                        </div>
                        <div
                          className="text-xs space-y-1"
                          style={{ color: 'var(--fg-3)' }}
                        >
                          <div>
                            1. {t('telegram.step1Desc1', language)}{' '}
                            <code className="text-info">@BotFather</code>
                          </div>
                          <div>
                            2. {t('telegram.step1Desc2', language)}{' '}
                            <code className="text-info">/newbot</code>{' '}
                            {t('telegram.step1Desc2Suffix', language)}
                          </div>
                          <div>3. {t('telegram.step1Desc3', language)}</div>
                          <div>4. {t('telegram.step1Desc4', language)}</div>
                        </div>
                      </div>
                    </div>
                  </div>

                  <a
                    href="https://t.me/BotFather"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="w-full flex items-center justify-center gap-2 px-4 py-3 rounded-xl font-semibold transition-all hover:scale-[1.02]"
                    style={{ background: '#2AABEE', color: '#000' }}
                  >
                    <ExternalLink className="w-4 h-4" />
                    {t('telegram.openBotFather', language)}
                  </a>

                  <div className="space-y-2">
                    <label
                      className="text-sm font-semibold"
                      style={{ color: 'var(--fg)' }}
                    >
                      {t('telegram.pasteToken', language)}
                    </label>
                    <input
                      type="password"
                      value={token}
                      onChange={(e) => setToken(e.target.value)}
                      placeholder="123456789:ABCdefGHIjklmNOPQRstuvwxYZ"
                      className="w-full px-4 py-3 rounded-xl font-mono text-sm"
                      style={{
                        background: 'var(--surface-2)',
                        border: '1px solid var(--line)',
                        color: 'var(--fg)',
                      }}
                    />
                    <div className="text-xs" style={{ color: 'var(--fg-3)' }}>
                      {t('telegram.tokenFormat', language)}
                    </div>
                  </div>

                  <ModelSelector />

                  <button
                    onClick={handleSaveToken}
                    disabled={isSaving || !token.trim()}
                    className="w-full flex items-center justify-center gap-2 px-4 py-3 rounded-xl text-sm font-bold transition-all hover:scale-[1.02] disabled:opacity-50 disabled:cursor-not-allowed"
                    style={{ background: '#2AABEE', color: '#000' }}
                  >
                    {isSaving ? (
                      t('telegram.savingToken', language)
                    ) : (
                      <>
                        {t('telegram.saveAndContinue', language)}{' '}
                        <ArrowRight className="w-4 h-4" />
                      </>
                    )}
                  </button>
                </div>
              )}

              {/* Step 1: Send /start to activate */}
              {step === 1 && (
                <div className="space-y-5">
                  <div
                    className="p-4 rounded-xl space-y-3"
                    style={{
                      background: 'var(--up-soft)',
                      border:
                        '1px solid color-mix(in srgb, var(--up) 30%, transparent)',
                    }}
                  >
                    <div className="flex items-start gap-3">
                      <span className="text-2xl">📱</span>
                      <div>
                        <div
                          className="font-semibold mb-1"
                          style={{ color: 'var(--up)' }}
                        >
                          {t('telegram.step2Title', language)}
                        </div>
                        <div
                          className="text-xs space-y-1"
                          style={{ color: 'var(--fg-3)' }}
                        >
                          <div>1. {t('telegram.step2Desc1', language)}</div>
                          <div>
                            2. {t('telegram.step2Desc2', language)}{' '}
                            <code className="text-up break-all">
                              /start {bindCode || '...'}
                            </code>
                            <div>
                              {language === 'zh'
                                ? '验证码 5 分钟有效；过期后请重新打开此页面。'
                                : 'Code expires in 5 minutes. Reopen this page to refresh.'}
                            </div>
                          </div>
                          <div>3. {t('telegram.step2Desc3', language)}</div>
                        </div>
                      </div>
                    </div>
                  </div>

                  {config?.token_masked && (
                    <div
                      className="p-3 rounded-xl flex items-center gap-3"
                      style={{
                        background: 'var(--surface-2)',
                        border: '1px solid var(--line)',
                      }}
                    >
                      <div className="w-2 h-2 rounded-full bg-warn animate-pulse flex-shrink-0" />
                      <div>
                        <div
                          className="text-xs font-mono"
                          style={{ color: 'var(--fg-3)' }}
                        >
                          {t('telegram.currentToken', language)}
                        </div>
                        <div
                          className="text-sm font-mono"
                          style={{ color: 'var(--fg)' }}
                        >
                          {config.token_masked}
                        </div>
                      </div>
                    </div>
                  )}

                  <div
                    className="p-3 rounded-xl text-center"
                    style={{
                      background: 'var(--brand-soft)',
                      border:
                        '1px solid color-mix(in srgb, var(--brand) 20%, transparent)',
                    }}
                  >
                    <div className="text-xs" style={{ color: 'var(--brand)' }}>
                      {t('telegram.waitingForStart', language)}
                    </div>
                  </div>

                  <div className="flex gap-3">
                    <button
                      onClick={() => {
                        setStep(0)
                        setToken('')
                      }}
                      className="flex-1 px-4 py-3 rounded-xl text-sm font-semibold transition-all hover:bg-fg/5"
                      style={{
                        background: 'var(--line)',
                        color: 'var(--fg-3)',
                      }}
                    >
                      {t('telegram.reconfigureToken', language)}
                    </button>
                    <button
                      onClick={async () => {
                        try {
                          const updated = await api.getTelegramConfig()
                          setConfig(updated)
                          if (updated.is_bound) {
                            setStep(2)
                            toast.success(t('telegram.bindSuccess', language))
                          } else {
                            toast.info(t('telegram.noStartReceived', language))
                          }
                        } catch {
                          toast.error(t('telegram.checkFailed', language))
                        }
                      }}
                      className="flex-1 flex items-center justify-center gap-2 px-4 py-3 rounded-xl text-sm font-bold transition-all hover:scale-[1.02]"
                      style={{
                        background: 'var(--up)',
                        color: 'var(--brand-fg)',
                      }}
                    >
                      <Check className="w-4 h-4" />
                      {t('telegram.checkStatus', language)}
                    </button>
                  </div>
                </div>
              )}

              {/* Step 2: Bound & active */}
              {step === 2 && (
                <div className="space-y-5">
                  <div
                    className="p-5 rounded-xl text-center space-y-3"
                    style={{
                      background: 'var(--up-soft)',
                      border:
                        '1px solid color-mix(in srgb, var(--up) 30%, transparent)',
                    }}
                  >
                    <div className="text-4xl">🎉</div>
                    <div
                      className="font-bold text-lg"
                      style={{ color: 'var(--up)' }}
                    >
                      {t('telegram.botActive', language)}
                    </div>
                    <div className="text-xs" style={{ color: 'var(--fg-3)' }}>
                      {t('telegram.botActiveDesc', language)}
                    </div>
                  </div>

                  {config?.token_masked && (
                    <div
                      className="p-3 rounded-xl flex items-center gap-3"
                      style={{
                        background: 'var(--surface-2)',
                        border: '1px solid var(--line)',
                      }}
                    >
                      <div className="w-2 h-2 rounded-full bg-up flex-shrink-0" />
                      <div className="min-w-0">
                        <div
                          className="text-xs font-mono"
                          style={{ color: 'var(--fg-3)' }}
                        >
                          Bot Token
                        </div>
                        <div
                          className="text-sm font-mono truncate"
                          style={{ color: 'var(--fg)' }}
                        >
                          {config.token_masked}
                        </div>
                      </div>
                    </div>
                  )}

                  {/* AI Model selector — works on active bot */}
                  <BoundModelSelector
                    language={language}
                    models={models}
                    currentModelId={config?.model_id ?? ''}
                    onSaved={(modelId) => {
                      setConfig((prev) =>
                        prev ? { ...prev, model_id: modelId } : prev
                      )
                    }}
                  />

                  {/* EquationNews newswire alert settings */}
                  <EquationNewsPanel language={language} />

                  {/* What you can do */}
                  <div
                    className="p-4 rounded-xl space-y-2"
                    style={{
                      background: 'var(--surface-2)',
                      border: '1px solid var(--line)',
                    }}
                  >
                    <div
                      className="text-xs font-semibold uppercase tracking-wide mb-2"
                      style={{ color: 'var(--fg-3)' }}
                    >
                      {t('telegram.supportedCommands', language)}
                    </div>
                    {[
                      { cmd: '/help', desc: t('telegram.cmdHelp', language) },
                      {
                        cmd: t('telegram.cmdStatus', language),
                        desc: t('telegram.cmdNaturalLang', language),
                      },
                      {
                        cmd: t('telegram.cmdStartStop', language),
                        desc: t('telegram.cmdControl', language),
                      },
                      {
                        cmd: t('telegram.cmdPositions', language),
                        desc: t('telegram.cmdPositionsDesc', language),
                      },
                      {
                        cmd: t('telegram.cmdStrategy', language),
                        desc: t('telegram.cmdStrategyDesc', language),
                      },
                    ].map((item, i) => (
                      <div key={i} className="flex items-start gap-2 text-xs">
                        <code
                          className="font-mono px-1.5 py-0.5 rounded flex-shrink-0"
                          style={{
                            background: 'var(--surface-hover)',
                            color: '#2AABEE',
                          }}
                        >
                          {item.cmd}
                        </code>
                        <span style={{ color: 'var(--fg-3)' }}>
                          {item.desc}
                        </span>
                      </div>
                    ))}
                  </div>

                  <div className="flex gap-3">
                    <button
                      onClick={handleUnbind}
                      disabled={isUnbinding}
                      className="flex-1 flex items-center justify-center gap-2 px-4 py-3 rounded-xl text-sm font-semibold transition-all hover:bg-fg/5 disabled:opacity-50"
                      style={{
                        background: 'var(--down-soft)',
                        color: 'var(--down)',
                        border:
                          '1px solid color-mix(in srgb, var(--down) 20%, transparent)',
                      }}
                    >
                      <Unlink className="w-4 h-4" />
                      {isUnbinding
                        ? t('telegram.unbinding', language)
                        : t('telegram.unbindAccount', language)}
                    </button>
                    <button
                      onClick={onClose}
                      className="flex-1 px-4 py-3 rounded-xl text-sm font-bold transition-all hover:scale-[1.02]"
                      style={{ background: '#2AABEE', color: '#000' }}
                    >
                      {t('telegram.done', language)}
                    </button>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}

// BoundModelSelector — lets the user change the AI model when the bot is already active.
// It updates the model_id without requiring re-entry of the bot token.
function BoundModelSelector({
  language,
  models,
  currentModelId,
  onSaved,
}: {
  language: Language
  models: AIModel[]
  currentModelId: string
  onSaved: (modelId: string) => void
}) {
  const [modelId, setModelId] = useState(currentModelId)
  const [isSaving, setIsSaving] = useState(false)

  // Keep in sync if parent updates
  useEffect(() => {
    setModelId(currentModelId)
  }, [currentModelId])

  const handleSave = async () => {
    setIsSaving(true)
    try {
      // POST /api/telegram/model — lightweight endpoint for model-only update
      await api.updateTelegramModel(modelId)
      onSaved(modelId)
      toast.success(t('telegram.modelUpdated', language))
    } catch {
      toast.error(t('telegram.modelUpdateFailed', language))
    } finally {
      setIsSaving(false)
    }
  }

  if (models.length === 0) return null

  return (
    <div className="space-y-2">
      <label className="text-sm font-semibold" style={{ color: 'var(--fg)' }}>
        {t('telegram.aiModelLabel', language)}
      </label>
      <div className="flex gap-2">
        <NofxSelect
          value={modelId}
          onChange={(val) => setModelId(val)}
          options={[
            { value: '', label: t('telegram.aiModelAutoSelect', language) },
            ...models.map((m) => ({
              value: m.id,
              label: `${m.name}${m.customModelName ? ` · ${m.customModelName}` : ''}`,
            })),
          ]}
          className="flex-1 px-3 py-2.5 rounded-xl text-sm"
          style={{
            background: 'var(--surface-2)',
            border: '1px solid var(--line)',
            color: modelId ? 'var(--fg)' : 'var(--fg-3)',
          }}
        />
        <button
          onClick={handleSave}
          disabled={isSaving || modelId === currentModelId}
          className="px-4 py-2.5 rounded-xl text-sm font-bold transition-all hover:scale-[1.02] disabled:opacity-40 disabled:cursor-not-allowed"
          style={{
            background: 'var(--brand)',
            color: 'var(--brand-fg)',
            whiteSpace: 'nowrap',
          }}
        >
          {isSaving ? '...' : t('telegram.save', language)}
        </button>
      </div>
    </div>
  )
}

const DEFAULT_CHANNEL_OPTIONS = [
  { key: 'main', label_zh: '方程式新闻', label_en: 'EquationNews' },
  { key: 'tradfi', label_zh: '方程式财经', label_en: 'Equation TradFi' },
  { key: 'binance', label_zh: '币安公告', label_en: 'Binance Monitor' },
  { key: 'major', label_zh: '重大行情', label_en: 'Crypto Big Moves' },
  { key: 'tfmoves', label_zh: '美股异动', label_en: 'US Stock Big Moves' },
  { key: 'pricechange', label_zh: '价格异动', label_en: 'Price Moves' },
  { key: 'oi', label_zh: 'OI异动', label_en: 'OI & Price Moves' },
  { key: 'korea', label_zh: '韩所监控', label_en: 'Korean Exchanges' },
  { key: 'alpha', label_zh: '币安Alpha', label_en: 'Binance Alpha' },
  { key: 'cz', label_zh: 'CZ&何一', label_en: 'CZ & Yi He Watch' },
  { key: 'elon', label_zh: '马斯克', label_en: 'Elon Musk Tweets' },
  { key: 'hl', label_zh: 'Hyperliquid', label_en: 'Hyperliquid' },
  { key: 'tier2', label_zh: '二线交易所', label_en: 'Tier-2 Exchanges' },
  { key: 'tier3', label_zh: '三线交易所', label_en: 'Tier-3 Exchanges' },
  { key: 'earn', label_zh: '理财提醒', label_en: 'Earn Alerts' },
]

function formatIsoTime(raw?: string): string {
  if (!raw) return '-'
  const d = new Date(raw)
  if (Number.isNaN(d.getTime())) return '-'
  return d.toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

function EquationNewsPanel({ language }: { language: Language }) {
  const isZh = language === 'zh'
  const [status, setStatus] = useState<TelegramNewsConfig | null>(null)
  const [loading, setLoading] = useState(true)
  const [enabled, setEnabled] = useState(true)
  const [includeAI, setIncludeAI] = useState(true)
  const [pollSeconds, setPollSeconds] = useState(15)
  const [channels, setChannels] = useState('all')
  const [saving, setSaving] = useState(false)
  const [testing, setTesting] = useState(false)

  const syncFromStatus = (s: TelegramNewsConfig) => {
    setStatus(s)
    setEnabled(s.enabled)
    setIncludeAI(s.include_ai)
    setPollSeconds(s.poll_seconds || 15)
    setChannels(s.channels || 'all')
  }

  const loadStatus = async () => {
    try {
      const s = await api.getTelegramNewsConfig()
      syncFromStatus(s)
    } catch {
      // keep existing UI state if refresh fails transiently
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadStatus()
  }, [])

  const channelOptions =
    status?.available_channels?.length
      ? status.available_channels
      : DEFAULT_CHANNEL_OPTIONS

  const isAllChannels = channels.trim().toLowerCase() === 'all'
  const selectedSet = new Set(
    isAllChannels
      ? []
      : channels
          .split(',')
          .map((c) => c.trim().toLowerCase())
          .filter(Boolean)
  )

  const toggleChannel = (key: string) => {
    if (key === 'all') {
      setChannels('all')
      return
    }
    const next = new Set(selectedSet)
    if (next.has(key)) {
      next.delete(key)
    } else {
      next.add(key)
    }
    if (next.size === 0 || next.size === channelOptions.length) {
      setChannels('all')
    } else {
      setChannels(
        channelOptions
          .map((c) => c.key)
          .filter((k) => next.has(k))
          .join(',')
      )
    }
  }

  const dirty =
    !status ||
    enabled !== status.enabled ||
    includeAI !== status.include_ai ||
    pollSeconds !== status.poll_seconds ||
    channels !== status.channels

  const handleSave = async () => {
    setSaving(true)
    try {
      const updated = await api.updateTelegramNewsConfig({
        enabled,
        channels,
        poll_seconds: pollSeconds,
        include_ai: includeAI,
      })
      syncFromStatus(updated)
      toast.success(
        isZh ? '方程式新闻提醒配置已保存并立即生效' : 'EquationNews alert settings saved'
      )
    } catch (err) {
      toast.error(
        err instanceof Error
          ? err.message
          : isZh
            ? '保存新闻提醒配置失败'
            : 'Failed to save news settings'
      )
    } finally {
      setSaving(false)
    }
  }

  const handleTest = async () => {
    setTesting(true)
    try {
      const res = await api.testTelegramNews()
      toast.success(
        isZh
          ? `已将最新快讯 #${res.no} 推送到你的 Telegram`
          : `Sent test news story #${res.no} to Telegram`
      )
      loadStatus()
    } catch (err) {
      toast.error(
        err instanceof Error
          ? err.message
          : isZh
            ? '发送测试快讯失败'
            : 'Failed to send test news'
      )
    } finally {
      setTesting(false)
    }
  }

  return (
    <div
      className="p-4 rounded-xl space-y-3"
      style={{
        background: 'var(--surface-2)',
        border: '1px solid var(--line)',
      }}
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="text-sm font-semibold" style={{ color: 'var(--fg)' }}>
            📰 {isZh ? '方程式新闻提醒 (eqn.news)' : 'EquationNews Alerts (eqn.news)'}
          </span>
          {status && (
            <span
              className="text-[11px] font-semibold px-2 py-0.5 rounded-full"
              style={{
                background: status.running ? 'var(--up-soft)' : 'var(--surface-hover)',
                color: status.running ? 'var(--up)' : 'var(--fg-3)',
              }}
            >
              {status.running
                ? isZh
                  ? '运行中'
                  : 'Running'
                : isZh
                  ? '已暂停'
                  : 'Paused'}
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={loadStatus}
          className="text-xs px-2 py-1 rounded-lg hover:bg-fg/5 transition-colors"
          style={{ color: 'var(--fg-3)' }}
        >
          {isZh ? '刷新状态' : 'Refresh'}
        </button>
      </div>

      {loading ? (
        <div className="text-xs py-2" style={{ color: 'var(--fg-3)' }}>
          {isZh ? '正在读取新闻推送配置...' : 'Loading news alert status...'}
        </div>
      ) : (
        <>
          {status && (
            <div
              className="grid grid-cols-2 gap-x-3 gap-y-1 text-xs rounded-lg p-2.5"
              style={{ background: 'var(--surface)', color: 'var(--fg-3)' }}
            >
              <div>
                {isZh ? '最新游标' : 'Latest ID'}:{' '}
                <code style={{ color: 'var(--fg)' }}>
                  {status.last_no > 0 ? `#${status.last_no}` : '-'}
                </code>
              </div>
              <div>
                {isZh ? '本次运行已推' : 'Session Sent'}:{' '}
                <code style={{ color: 'var(--fg)' }}>{status.pushed_count}</code>
              </div>
              <div>
                {isZh ? '上次轮询' : 'Last Poll'}:{' '}
                <span style={{ color: 'var(--fg)' }}>
                  {formatIsoTime(status.last_poll_at)}
                </span>
              </div>
              <div>
                {isZh ? '最近推送' : 'Last Push'}:{' '}
                <span style={{ color: 'var(--fg)' }}>
                  {formatIsoTime(status.last_push_at)}
                </span>
              </div>
              {status.last_error && (
                <div className="col-span-2 mt-1" style={{ color: 'var(--down)' }}>
                  {isZh ? '最近异常: ' : 'Last error: '}
                  {status.last_error}
                </div>
              )}
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3">
            <label className="flex items-center gap-2 text-xs cursor-pointer select-none">
              <input
                type="checkbox"
                checked={enabled}
                onChange={(e) => setEnabled(e.target.checked)}
                className="rounded accent-[#2AABEE]"
              />
              <span style={{ color: 'var(--fg)' }}>
                {isZh ? '开启实时快讯推送' : 'Enable live news push'}
              </span>
            </label>

            <label className="flex items-center gap-2 text-xs cursor-pointer select-none">
              <input
                type="checkbox"
                checked={includeAI}
                onChange={(e) => setIncludeAI(e.target.checked)}
                className="rounded accent-[#2AABEE]"
              />
              <span style={{ color: 'var(--fg)' }}>
                {isZh ? '附带 AI 摘要/简评' : 'Include AI summary'}
              </span>
            </label>
          </div>

          <div className="flex items-center justify-between gap-3">
            <span className="text-xs font-medium" style={{ color: 'var(--fg-3)' }}>
              {isZh ? '轮询频率 (ETag 304 省流量)' : 'Poll interval'}
            </span>
            <NofxSelect
              value={String(pollSeconds)}
              onChange={(val) => setPollSeconds(Number(val) || 15)}
              options={[
                { value: '15', label: isZh ? '每 15 秒 (推荐)' : 'Every 15s' },
                { value: '30', label: isZh ? '每 30 秒' : 'Every 30s' },
                { value: '60', label: isZh ? '每 60 秒' : 'Every 60s' },
                { value: '300', label: isZh ? '每 5 分钟' : 'Every 5m' },
              ]}
              className="px-3 py-1.5 rounded-lg text-xs"
              style={{
                background: 'var(--surface)',
                border: '1px solid var(--line)',
                color: 'var(--fg)',
              }}
            />
          </div>

          <div className="space-y-1.5">
            <div className="text-xs font-medium" style={{ color: 'var(--fg-3)' }}>
              {isZh ? '订阅频道（点击多选）' : 'Subscribed channels'}
            </div>
            <div className="flex flex-wrap gap-1.5">
              <button
                type="button"
                onClick={() => toggleChannel('all')}
                className="px-2 py-1 rounded-md text-[11px] font-medium transition-colors"
                style={{
                  background: isAllChannels ? '#2AABEE' : 'var(--surface)',
                  color: isAllChannels ? '#000' : 'var(--fg-3)',
                  border: '1px solid var(--line)',
                }}
              >
                {isZh ? '全部 15 频道 (all)' : 'All (15)'}
              </button>
              {channelOptions.map((ch) => {
                const active = !isAllChannels && selectedSet.has(ch.key)
                return (
                  <button
                    key={ch.key}
                    type="button"
                    onClick={() => toggleChannel(ch.key)}
                    className="px-2 py-1 rounded-md text-[11px] transition-colors"
                    style={{
                      background: active
                        ? 'color-mix(in srgb, #2AABEE 22%, transparent)'
                        : 'var(--surface)',
                      color: active ? '#2AABEE' : 'var(--fg-3)',
                      border: active
                        ? '1px solid #2AABEE'
                        : '1px solid var(--line)',
                    }}
                  >
                    {isZh ? ch.label_zh : ch.label_en}
                  </button>
                )
              })}
            </div>
          </div>

          <div className="flex gap-2 pt-1">
            <button
              type="button"
              onClick={handleSave}
              disabled={saving || !dirty}
              className="flex-1 px-3 py-2 rounded-lg text-xs font-bold transition-all disabled:opacity-40 disabled:cursor-not-allowed"
              style={{
                background: 'var(--brand)',
                color: 'var(--brand-fg)',
              }}
            >
              {saving
                ? isZh
                  ? '保存中...'
                  : 'Saving...'
                : isZh
                  ? '保存新闻配置'
                  : 'Save News Config'}
            </button>
            <button
              type="button"
              onClick={handleTest}
              disabled={testing}
              className="px-3 py-2 rounded-lg text-xs font-semibold transition-all hover:bg-fg/5 disabled:opacity-50"
              style={{
                background: 'var(--surface)',
                color: 'var(--fg)',
                border: '1px solid var(--line)',
              }}
            >
              {testing
                ? isZh
                  ? '发送中...'
                  : 'Sending...'
                : isZh
                  ? '发送测试快讯'
                  : 'Send Test News'}
            </button>
          </div>
        </>
      )}
    </div>
  )
}
