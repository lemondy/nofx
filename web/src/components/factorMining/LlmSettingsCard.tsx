import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Badge,
  Button,
  Card,
  CardHeader,
  NofxSelect,
  type SelectOption,
} from '../ui'
import { getAuthHeaders } from '../../lib/api/helpers'
import type {
  FactorMiningLLMConfig,
  FactorMiningLLMConfigResponse,
  FactorMiningLLMModel,
} from '../../types/factorMining'
import { L } from './format'

const DEFAULT_CONFIG: FactorMiningLLMConfig = {
  enabled: true,
  provider: 'openai',
  model_id: '',
  model_name: '',
  custom_model_name: '',
  updated_at: null,
}

function isLLMConfigResponse(
  raw: unknown
): raw is Partial<FactorMiningLLMConfigResponse> & {
  config: FactorMiningLLMConfig
} {
  return (
    typeof raw === 'object' &&
    raw !== null &&
    'config' in raw &&
    typeof (raw as { config?: unknown }).config === 'object' &&
    (raw as { config?: unknown }).config !== null
  )
}

export default function LlmSettingsCard({ language }: { language: string }) {
  const [open, setOpen] = useState(true)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [savedConfig, setSavedConfig] =
    useState<FactorMiningLLMConfig>(DEFAULT_CONFIG)
  const [models, setModels] = useState<FactorMiningLLMModel[]>([])
  const [enabled, setEnabled] = useState(DEFAULT_CONFIG.enabled)
  const [provider, setProvider] = useState(DEFAULT_CONFIG.provider)
  const [modelId, setModelId] = useState(DEFAULT_CONFIG.model_id)
  const [loadError, setLoadError] = useState<{ zh: string; en: string } | null>(
    null
  )
  const [configCorrupt, setConfigCorrupt] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [savedMsg, setSavedMsg] = useState<string | null>(null)
  const aliveRef = useRef(true)

  useEffect(() => {
    aliveRef.current = true
    const loadConfig = async () => {
      try {
        const res = await fetch('/api/factor-mining/llm-config', {
          headers: getAuthHeaders(),
        })
        if (!aliveRef.current) return
        if (!res.ok) {
          setLoadError({
            zh: `加载 LLM 配置失败（HTTP ${res.status}）`,
            en: `Failed to load LLM config (HTTP ${res.status})`,
          })
          setLoading(false)
          return
        }
        const raw: unknown = await res.json().catch(() => null)
        if (!aliveRef.current) return
        if (isLLMConfigResponse(raw)) {
          const cfg: FactorMiningLLMConfig = {
            ...DEFAULT_CONFIG,
            ...raw.config,
          }
          const list = Array.isArray(raw.models) ? raw.models : []
          setSavedConfig(cfg)
          setModels(list)
          setEnabled(Boolean(cfg.enabled))
          setProvider(cfg.provider || '')
          setModelId(cfg.model_id || '')
          setConfigCorrupt(Boolean(raw.errors?.llm_config))
        }
        setLoadError(null)
      } catch {
        if (!aliveRef.current) return
        setLoadError({
          zh: '加载 LLM 配置失败，将使用默认设置',
          en: 'Failed to load LLM config; using defaults',
        })
      } finally {
        if (aliveRef.current) setLoading(false)
      }
    }
    void loadConfig()
    return () => {
      aliveRef.current = false
    }
  }, [])

  const selectedModel = useMemo(
    () => models.find((m) => m.id === modelId) ?? null,
    [models, modelId]
  )

  const selectOptions = useMemo<SelectOption[]>(() => {
    const fallbackLabel = provider
      ? L(
          `默认 provider (${provider})`,
          `Default provider (${provider})`,
          language
        )
      : L('未指定模型', 'No model selected', language)
    const opts: SelectOption[] = [
      { value: '', label: fallbackLabel },
      ...models.map((m) => {
        const flags: string[] = []
        if (!m.enabled) flags.push(L('未启用', 'disabled', language))
        if (!m.has_api_key) flags.push(L('缺 Key', 'no key', language))
        const detail = m.custom_model_name ? ` · ${m.custom_model_name}` : ''
        const tag = flags.length > 0 ? ` [${flags.join(', ')}]` : ''
        return {
          value: m.id,
          label: `${m.name} (${m.provider}${detail})${tag}`,
        }
      }),
    ]
    if (modelId && !models.some((m) => m.id === modelId)) {
      opts.push({
        value: modelId,
        label: `${savedConfig.model_name || modelId} (${savedConfig.provider || 'unknown'})`,
      })
    }
    return opts
  }, [models, modelId, provider, savedConfig, language])

  const handleSave = async () => {
    setSaving(true)
    setSaveError(null)
    setSavedMsg(null)
    try {
      const res = await fetch('/api/factor-mining/llm-config', {
        method: 'PUT',
        headers: getAuthHeaders(),
        body: JSON.stringify({
          enabled,
          provider: selectedModel ? selectedModel.provider : provider,
          model_id: modelId,
        }),
      })
      const text = await res.text()
      let payload: Partial<FactorMiningLLMConfigResponse> & {
        error?: string
      } = {}
      if (text) {
        try {
          payload = JSON.parse(text) as typeof payload
        } catch {
          payload = {}
        }
      }
      if (!aliveRef.current) return
      if (!res.ok) {
        setSaveError(
          payload.error ||
            L(
              `保存失败（HTTP ${res.status}）`,
              `Save failed (HTTP ${res.status})`,
              language
            )
        )
        return
      }
      if (payload.config) {
        const cfg: FactorMiningLLMConfig = {
          ...DEFAULT_CONFIG,
          ...payload.config,
        }
        setSavedConfig(cfg)
        setEnabled(Boolean(cfg.enabled))
        setProvider(cfg.provider || '')
        setModelId(cfg.model_id || '')
      }
      if (Array.isArray(payload.models)) {
        setModels(payload.models)
      }
      setConfigCorrupt(false)
      setLoadError(null)
      setSavedMsg(L('配置已保存', 'Settings saved', language))
    } catch {
      if (!aliveRef.current) return
      setSaveError(L('网络错误，保存失败', 'Network error while saving', language))
    } finally {
      if (aliveRef.current) setSaving(false)
    }
  }

  const activeSummary = savedConfig.model_name
    ? `${savedConfig.model_name} (${savedConfig.provider}${savedConfig.custom_model_name ? ` · ${savedConfig.custom_model_name}` : ''})`
    : savedConfig.provider || '—'

  return (
    <Card className="mb-4" dense data-testid="llm-settings-card">
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2">
            <span>
              {L('LLM 提案模型配置', 'LLM Proposal Model', language)}
            </span>
            <Badge variant={savedConfig.enabled ? 'up' : 'neutral'} size="xs">
              {savedConfig.enabled
                ? L('已启用', 'Enabled', language)
                : L('已禁用', 'Disabled', language)}
            </Badge>
            <span className="text-xs font-normal text-fg-3">
              {activeSummary}
            </span>
          </span>
        }
        actions={
          <div className="flex items-center gap-2">
            {savedConfig.updated_at && (
              <span className="hidden text-xs text-fg-3 sm:inline">
                {L('更新于', 'Updated', language)} {savedConfig.updated_at}
              </span>
            )}
            <button
              type="button"
              aria-expanded={open}
              aria-label={L(
                '展开或收起 LLM 配置',
                'Toggle LLM configuration',
                language
              )}
              onClick={() => setOpen((prev) => !prev)}
              className="rounded px-2 py-0.5 text-xs text-fg-3 hover:bg-surface-hover hover:text-fg"
            >
              {open
                ? L('收起', 'Collapse', language)
                : L('展开', 'Expand', language)}
            </button>
          </div>
        }
      />
      {open && (
        <div className="space-y-2 p-3">
          <div className="flex flex-wrap items-center gap-3">
            <label
              htmlFor="fm-llm-enabled"
              className="inline-flex cursor-pointer items-center gap-2 text-[13px] text-fg select-none"
            >
              <input
                id="fm-llm-enabled"
                type="checkbox"
                checked={enabled}
                disabled={loading || saving}
                onChange={(e) => {
                  setEnabled(e.target.checked)
                  setSavedMsg(null)
                  setSaveError(null)
                }}
                className="h-4 w-4 rounded border-line bg-surface-2 accent-brand"
              />
              <span>
                {L('启用 LLM 因子提案', 'Enable LLM proposals', language)}
              </span>
            </label>

            <div className="flex min-w-[240px] flex-1 flex-wrap items-center gap-2">
              <span className="text-xs text-fg-3">
                {L('提案模型', 'Model', language)}
              </span>
              <NofxSelect
                value={modelId}
                disabled={loading || saving}
                aria-label={L(
                  '选择 LLM 提案模型',
                  'Select LLM proposal model',
                  language
                )}
                options={selectOptions}
                onChange={(val) => {
                  setModelId(val)
                  const picked = models.find((m) => m.id === val)
                  if (picked) {
                    setProvider(picked.provider)
                  } else if (!provider) {
                    setProvider('openai')
                  }
                  setSavedMsg(null)
                  setSaveError(null)
                }}
                className="h-8 min-w-[240px] max-w-md flex-1 rounded-md border border-line bg-surface-2 px-3 text-[13px] text-fg"
              />
              {selectedModel && !selectedModel.enabled && (
                <Badge variant="warn" size="xs">
                  {L('未启用', 'Disabled', language)}
                </Badge>
              )}
              {selectedModel && !selectedModel.has_api_key && (
                <Badge variant="down" size="xs">
                  {L('缺 API Key', 'No API key', language)}
                </Badge>
              )}
              {selectedModel &&
                selectedModel.enabled &&
                selectedModel.has_api_key && (
                  <Badge variant="up" size="xs">
                    {L('已就绪', 'Ready', language)}
                  </Badge>
                )}
            </div>

            <Button
              variant="primary"
              size="md"
              loading={saving}
              disabled={loading || saving}
              onClick={handleSave}
            >
              {L('保存配置', 'Save config', language)}
            </Button>
          </div>

          {(saveError || loadError || savedMsg || configCorrupt || (!loading && models.length === 0)) && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
              {savedMsg && (
                <span role="status" className="text-up">
                  {savedMsg}
                </span>
              )}
              {(saveError || loadError) && (
                <span role="alert" className="text-down">
                  {saveError ??
                    (loadError ? L(loadError.zh, loadError.en, language) : null)}
                </span>
              )}
              {configCorrupt && (
                <span role="status" className="text-warn">
                  {L(
                    '配置文件内容损坏，当前展示默认配置',
                    'Config file unreadable; showing default values',
                    language
                  )}
                </span>
              )}
              {!loading && models.length === 0 && !loadError && (
                <span className="text-fg-3">
                  {L(
                    '暂无已配置的数据库 AI 模型，将按 provider 回退；可在 AI 模型设置中添加并启用带 Key 的模型。',
                    'No DB AI models configured yet; falling back to provider. Add an enabled model with an API key in AI Model Settings.',
                    language
                  )}
                </span>
              )}
            </div>
          )}
        </div>
      )}
    </Card>
  )
}
