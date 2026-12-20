import React, { useState } from 'react'
import { afterEach, expect, test, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import type { FactorQuantConfig } from '../../types'
import {
  FactorQuantConfigEditor,
  defaultFactorQuantConfig,
} from './FactorQuantConfigEditor'

afterEach(cleanup)

function Harness({ onChange }: { onChange: (c: FactorQuantConfig) => void }) {
  const [cfg, setCfg] = useState<FactorQuantConfig>(defaultFactorQuantConfig)
  return (
    <FactorQuantConfigEditor
      config={cfg}
      language="zh"
      onChange={(c) => {
        setCfg(c)
        onChange(c)
      }}
    />
  )
}

test('defaults: crypto market, horizon 3, leverage 3, both stops 0.2', () => {
  expect(defaultFactorQuantConfig).toEqual({
    market: 'crypto',
    horizon: 3,
    leverage: 3,
    long_stop_pct: 0.2,
    short_stop_pct: 0.2,
    drawdown_warn_pct: 0.15,
    max_drawdown_pct: 0.25,
    daily_loss_pct: 0.07,
    allow_live: false,
  })
})

test('renders the intro and the crypto numeric fields', () => {
  render(<Harness onChange={() => {}} />)
  expect(screen.getByText('程序化量化交易员')).toBeInTheDocument()
  expect(screen.getByText(/显式开启 allow_live/)).toBeInTheDocument()
  for (const id of [
    'factor-horizon',
    'factor-capital_fraction',
    'factor-leverage',
    'factor-rebalance_band_pct',
    'factor-min_order_usdt',
    'factor-long_stop_pct',
    'factor-short_stop_pct',
    'factor-drawdown_warn_pct',
    'factor-max_drawdown_pct',
    'factor-daily_loss_pct',
    'factor-kill-reset',
    'factor-max_stale_days',
    'factor-flatten_after_days',
    'factor-targets_path',
  ]) {
    expect(screen.getByTestId(id)).toBeInTheDocument()
  }
  expect(screen.getByTestId('factor-horizon')).toHaveAttribute(
    'placeholder',
    expect.stringContaining('3')
  )
  // default max_stale_days = horizon + 2
  expect(screen.getByTestId('factor-max_stale_days')).toHaveAttribute(
    'placeholder',
    expect.stringContaining('5')
  )
})

test('switching market applies per-market defaults and toggles crypto-only fields', () => {
  const onChange = vi.fn()
  render(<Harness onChange={onChange} />)

  // → US stocks: horizon 0 (accept the file's), leverage/both stops hidden
  fireEvent.click(screen.getByTestId('factor-market-us'))
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ market: 'us', horizon: 0 })
  )
  expect(screen.queryByTestId('factor-leverage')).not.toBeInTheDocument()
  expect(screen.queryByTestId('factor-long_stop_pct')).not.toBeInTheDocument()
  expect(screen.queryByTestId('factor-short_stop_pct')).not.toBeInTheDocument()
  // the US-only cost inputs appear
  expect(screen.getByTestId('factor-us_fee_bps')).toHaveAttribute(
    'placeholder',
    expect.stringContaining('10')
  )
  expect(screen.getByTestId('factor-us_slippage_bps')).toHaveAttribute(
    'placeholder',
    expect.stringContaining('3')
  )
  // stale default = horizon 0 + 2
  expect(screen.getByTestId('factor-max_stale_days')).toHaveAttribute(
    'placeholder',
    expect.stringContaining('2')
  )

  expect(screen.getByTestId('factor-flatten_after_days')).toHaveAttribute(
    'placeholder',
    '默认 5'
  )

  // → back to crypto: defaults restored
  fireEvent.click(screen.getByTestId('factor-market-crypto'))
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({
      market: 'crypto',
      horizon: 3,
      leverage: 3,
      long_stop_pct: 0.2,
      short_stop_pct: 0.2,
    })
  )
  expect(screen.getByTestId('factor-leverage')).toBeInTheDocument()
  expect(screen.getByTestId('factor-short_stop_pct')).toBeInTheDocument()
  expect(screen.queryByTestId('factor-us_fee_bps')).not.toBeInTheDocument()
  expect(screen.queryByTestId('factor-us_slippage_bps')).not.toBeInTheDocument()
})

test('US cost inputs: 0 is a real value, empty clears to null (backend default)', () => {
  const onChange = vi.fn()
  render(<Harness onChange={onChange} />)
  fireEvent.click(screen.getByTestId('factor-market-us'))

  fireEvent.change(screen.getByTestId('factor-us_fee_bps'), {
    target: { value: '0' },
  })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ us_fee_bps: 0 })
  )
  fireEvent.change(screen.getByTestId('factor-us_slippage_bps'), {
    target: { value: '7.5' },
  })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ us_slippage_bps: 7.5 })
  )
  fireEvent.change(screen.getByTestId('factor-us_fee_bps'), {
    target: { value: '' },
  })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ us_fee_bps: null })
  )
})

test('numeric and text fields emit updates', () => {
  const onChange = vi.fn()
  render(<Harness onChange={onChange} />)

  fireEvent.change(screen.getByTestId('factor-horizon'), {
    target: { value: '5' },
  })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ horizon: 5 })
  )
  // max_stale_days placeholder follows horizon + 2
  expect(screen.getByTestId('factor-max_stale_days')).toHaveAttribute(
    'placeholder',
    expect.stringContaining('7')
  )

  fireEvent.change(screen.getByTestId('factor-capital_fraction'), {
    target: { value: '0.8' },
  })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ capital_fraction: 0.8 })
  )

  fireEvent.change(screen.getByTestId('factor-leverage'), {
    target: { value: '5' },
  })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ leverage: 5 })
  )

  fireEvent.change(screen.getByTestId('factor-rebalance_band_pct'), {
    target: { value: '20' },
  })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ rebalance_band_pct: 0.2 })
  )

  fireEvent.change(screen.getByTestId('factor-min_order_usdt'), {
    target: { value: '20' },
  })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ min_order_usdt: 20 })
  )

  // 0 on the short stop = disabled
  fireEvent.change(screen.getByTestId('factor-short_stop_pct'), {
    target: { value: '0' },
  })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ short_stop_pct: 0 })
  )

  fireEvent.change(screen.getByTestId('factor-max_stale_days'), {
    target: { value: '4' },
  })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ max_stale_days: 4 })
  )

  // clearing a numeric field stores 0 = backend default
  fireEvent.change(screen.getByTestId('factor-min_order_usdt'), {
    target: { value: '' },
  })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ min_order_usdt: 0 })
  )

  // clearing the path override removes the key entirely
  fireEvent.change(screen.getByTestId('factor-targets_path'), {
    target: { value: '/tmp/qt.json' },
  })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ targets_path: '/tmp/qt.json' })
  )
  fireEvent.change(screen.getByTestId('factor-targets_path'), {
    target: { value: '' },
  })
  expect(onChange.mock.lastCall?.[0].targets_path).toBeUndefined()
})

test('flatten field follows horizon and stale defaults, and accepts explicit days, disabled and default', () => {
  const onChange = vi.fn()
  render(<Harness onChange={onChange} />)
  const input = screen.getByTestId('factor-flatten_after_days')
  expect(screen.getByText('目标过期自动清仓（天）')).toBeInTheDocument()
  expect(
    screen.getByText(/0=默认（horizon\+max_stale_days），-1=关闭/)
  ).toBeInTheDocument()
  expect(input).toHaveAttribute('placeholder', '默认 8')
  expect(input).toHaveAttribute('min', '-1')
  expect(input).toHaveAttribute('max', '60')
  expect(input).toHaveAttribute('step', '1')
  fireEvent.change(screen.getByTestId('factor-horizon'), {
    target: { value: '5' },
  })
  expect(input).toHaveAttribute('placeholder', '默认 12')
  fireEvent.change(screen.getByTestId('factor-max_stale_days'), {
    target: { value: '10' },
  })
  expect(input).toHaveAttribute('placeholder', '默认 15')
  for (const value of ['1', '60', '-1']) {
    fireEvent.change(input, { target: { value } })
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ flatten_after_days: Number(value) })
    )
    expect(input).toHaveValue(Number(value))
  }
  fireEvent.change(input, { target: { value: '' } })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ flatten_after_days: 0 })
  )
})

test('flatten field renders English and respects disabled', () => {
  const onChange = vi.fn()
  render(
    <FactorQuantConfigEditor
      config={{ market: 'crypto', horizon: 0, flatten_after_days: -1 }}
      language="en"
      disabled
      onChange={onChange}
    />
  )
  expect(screen.getByText('Flatten expired targets (days)')).toBeInTheDocument()
  expect(screen.getByText(/-1=disabled/)).toBeInTheDocument()
  const input = screen.getByTestId('factor-flatten_after_days')
  expect(input).toBeDisabled()
  expect(input).toHaveValue(-1)
  expect(input).toHaveAttribute('placeholder', 'Default 8')
  fireEvent.change(input, { target: { value: '12' } })
  expect(onChange).not.toHaveBeenCalled()
})

test('both stop inputs preserve zero, show 20% defaults and restore defaults when cleared', () => {
  const onChange = vi.fn()
  render(<Harness onChange={onChange} />)
  for (const key of ['long_stop_pct', 'short_stop_pct'] as const) {
    const input = screen.getByTestId(`factor-${key}`)
    expect(input).toHaveValue(0.2)
    expect(input).toHaveAttribute('placeholder', '默认 0.2')
    fireEvent.change(input, { target: { value: '0' } })
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ [key]: 0 })
    )
    expect(input).toHaveValue(0)
    fireEvent.change(input, { target: { value: '' } })
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ [key]: 0.2 })
    )
    expect(input).toHaveValue(0.2)
    fireEvent.change(input, { target: { value: '0.15' } })
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ [key]: 0.15 })
    )
  }
  expect(screen.getAllByText(/默认 0.2（20%）/)).toHaveLength(2)
})

test('stop inputs show English defaults and respect disabled', () => {
  const onChange = vi.fn()
  render(
    <FactorQuantConfigEditor
      config={{ market: 'crypto' }}
      language="en"
      disabled
      onChange={onChange}
    />
  )
  expect(screen.getAllByText(/default 0.2 \(20%\)/)).toHaveLength(2)
  for (const key of ['long_stop_pct', 'short_stop_pct']) {
    const input = screen.getByTestId(`factor-${key}`)
    expect(input).toBeDisabled()
    expect(input).toHaveAttribute('placeholder', 'Default 0.2')
    fireEvent.change(input, { target: { value: '0' } })
  }
  expect(onChange).not.toHaveBeenCalled()
})

test('portfolio risk percentages show defaults in all markets and preserve zero', () => {
  const onChange = vi.fn()
  render(<Harness onChange={onChange} />)
  for (const market of ['crypto', 'us', 'hk'] as const) {
    fireEvent.click(screen.getByTestId(`factor-market-${market}`))
    for (const [key, defaultPct] of [
      ['drawdown_warn_pct', 15],
      ['max_drawdown_pct', 25],
      ['daily_loss_pct', 7],
    ] as const) {
      const input = screen.getByTestId(`factor-${key}`)
      expect(input).toHaveValue(defaultPct)
      expect(input).toHaveAttribute('placeholder', `默认 ${defaultPct}%`)
      fireEvent.change(input, { target: { value: '0' } })
      expect(input).toHaveValue(0)
      expect(onChange).toHaveBeenLastCalledWith(
        expect.objectContaining({ [key]: 0 })
      )
      fireEvent.change(input, { target: { value: '12.5' } })
      expect(onChange).toHaveBeenLastCalledWith(
        expect.objectContaining({ [key]: 0.125 })
      )
      fireEvent.change(input, { target: { value: '' } })
      expect(input).toHaveValue(defaultPct)
      expect(onChange).toHaveBeenLastCalledWith(
        expect.objectContaining({ [key]: defaultPct / 100 })
      )
    }
  }
})

test('reset emits a new ISO ID and explains that saving is required', () => {
  const onChange = vi.fn()
  const now = new Date('2026-11-02T03:04:05.000Z')
  const clock = vi
    .spyOn(Date.prototype, 'toISOString')
    .mockReturnValue(now.toISOString())
  try {
    render(<Harness onChange={onChange} />)
    expect(screen.getByText(/保存后生效/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '复位回撤熔断' }))
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ kill_reset_id: '2026-11-02T03:04:05.000Z' })
    )
  } finally {
    clock.mockRestore()
  }
})

test('optimization switches default to true and toggle boolean values', () => {
  const onChange = vi.fn()
  render(<Harness onChange={onChange} />)
  for (const key of [
    'regime_tilt',
    'rolling_exit',
    'vol_adaptive_stop',
    'drawdown_scale',
  ] as const) {
    const checkbox = screen.getByTestId(`factor-${key}`)
    expect(checkbox).toBeChecked()
    fireEvent.click(checkbox)
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ [key]: false })
    )
    expect(checkbox).not.toBeChecked()
    fireEvent.click(checkbox)
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ [key]: true })
    )
    expect(checkbox).toBeChecked()
  }
})

test('portfolio risk fields show English defaults and respect disabled', () => {
  const onChange = vi.fn()
  render(
    <FactorQuantConfigEditor
      config={{ market: 'us' }}
      language="en"
      disabled
      onChange={onChange}
    />
  )
  for (const [key, pct] of [
    ['drawdown_warn_pct', 15],
    ['max_drawdown_pct', 25],
    ['daily_loss_pct', 7],
  ] as const) {
    const input = screen.getByTestId(`factor-${key}`)
    expect(input).toBeDisabled()
    expect(input).toHaveValue(pct)
    expect(input).toHaveAttribute('placeholder', `Default ${pct}%`)
    fireEvent.change(input, { target: { value: '0' } })
  }
  const reset = screen.getByRole('button', {
    name: 'Reset drawdown kill switch',
  })
  expect(reset).toBeDisabled()
  fireEvent.click(reset)
  expect(onChange).not.toHaveBeenCalled()
})

test('regime_tilt toggle defaults to checked, updates config, and respects disabled', () => {
  const onChange = vi.fn()
  render(<Harness onChange={onChange} />)
  const toggle = screen.getByTestId('factor-regime_tilt')
  expect(toggle).toBeChecked()
  fireEvent.click(toggle)
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ regime_tilt: false })
  )
  expect(toggle).not.toBeChecked()
  fireEvent.click(toggle)
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ regime_tilt: true })
  )
  expect(toggle).toBeChecked()

  cleanup()
  const onChangeDisabled = vi.fn()
  render(
    <FactorQuantConfigEditor
      config={{ market: 'us', regime_tilt: false }}
      language="en"
      disabled
      onChange={onChangeDisabled}
    />
  )
  const disabledToggle = screen.getByTestId('factor-regime_tilt')
  expect(disabledToggle).toBeDisabled()
  expect(disabledToggle).not.toBeChecked()
  fireEvent.click(disabledToggle)
  expect(onChangeDisabled).not.toHaveBeenCalled()
})

test('rebalance percentages preserve zero and clear to default', () => {
  const onChange = vi.fn()
  render(<Harness onChange={onChange} />)
  const input = screen.getByTestId('factor-rebalance_band_pct')
  expect(input).toHaveValue(10)
  fireEvent.change(input, { target: { value: '0' } })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ rebalance_band_pct: 0 })
  )
  fireEvent.change(input, { target: { value: '' } })
  expect(onChange.mock.lastCall?.[0].rebalance_band_pct).toBeUndefined()
  expect(input).toHaveValue(10)
})

test('US controls persist values and crypto clears hidden short configuration', () => {
  const onChange = vi.fn()
  render(<Harness onChange={onChange} />)
  fireEvent.click(screen.getByTestId('factor-market-us'))
  fireEvent.change(screen.getByTestId('factor-us_short_mode'), {
    target: { value: 'paper' },
  })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ us_short_mode: 'paper' })
  )
  fireEvent.change(screen.getByTestId('factor-size_tier'), {
    target: { value: 'mid_small' },
  })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ size_tier: 'mid_small' })
  )
  fireEvent.change(screen.getByTestId('factor-max_mid_small_exposure_pct'), {
    target: { value: '25' },
  })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ max_mid_small_exposure_pct: 25 })
  )
  fireEvent.change(screen.getByTestId('factor-max_positions_per_side'), {
    target: { value: '6' },
  })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ max_positions_per_side: 6 })
  )
  fireEvent.change(screen.getByTestId('factor-max_short_gross_pct'), {
    target: { value: '50' },
  })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ max_short_gross_pct: 50 })
  )
  fireEvent.click(screen.getByTestId('factor-market-crypto'))
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ us_short_mode: '', us_short_fee_bps: null })
  )
})

test('allow_live works for crypto and US, resets on market switch, and reveals US futures fields', () => {
  const onChange = vi.fn()
  render(<Harness onChange={onChange} />)

  // Crypto: allow_live defaults to unchecked and can be enabled.
  const allowLive = screen.getByTestId('factor-allow_live')
  expect(allowLive).not.toBeChecked()
  fireEvent.click(allowLive)
  expect(allowLive).toBeChecked()
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ allow_live: true })
  )

  // Switching to US resets allow_live to false and hides crypto-only leverage/stops until enabled.
  fireEvent.click(screen.getByTestId('factor-market-us'))
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ market: 'us', allow_live: false })
  )
  expect(screen.getByTestId('factor-allow_live')).not.toBeChecked()
  expect(screen.queryByTestId('factor-leverage')).not.toBeInTheDocument()
  expect(screen.queryByTestId('factor-long_stop_pct')).not.toBeInTheDocument()
  expect(screen.queryByTestId('factor-short_stop_pct')).not.toBeInTheDocument()

  // Enabling allow_live on US reveals leverage and stop inputs.
  fireEvent.click(screen.getByTestId('factor-allow_live'))
  expect(screen.getByTestId('factor-allow_live')).toBeChecked()
  expect(screen.getByTestId('factor-leverage')).toBeInTheDocument()
  expect(screen.getByTestId('factor-long_stop_pct')).toBeInTheDocument()
  expect(screen.getByTestId('factor-short_stop_pct')).toBeInTheDocument()

  // Switching back to crypto also resets allow_live to false.
  fireEvent.click(screen.getByTestId('factor-market-crypto'))
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ market: 'crypto', allow_live: false })
  )
  expect(screen.getByTestId('factor-allow_live')).not.toBeChecked()
})

test('US rebalance schedule defaults to 5x23, switches to rth_only, and clears on crypto switch', () => {
  const onChange = vi.fn()
  render(<Harness onChange={onChange} />)

  expect(
    screen.queryByTestId('factor-us_rebalance_schedule')
  ).not.toBeInTheDocument()

  fireEvent.click(screen.getByTestId('factor-market-us'))
  const sel = screen.getByTestId(
    'factor-us_rebalance_schedule'
  ) as HTMLSelectElement
  expect(sel.value).toBe('5x23')
  expect(screen.getByText(/冬令时周一 10:00/)).toBeInTheDocument()

  fireEvent.change(sel, { target: { value: 'rth_only' } })
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({ us_rebalance_schedule: 'rth_only' })
  )
  expect(sel.value).toBe('rth_only')

  fireEvent.click(screen.getByTestId('factor-market-crypto'))
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({
      market: 'crypto',
      us_rebalance_schedule: '',
    })
  )
  expect(
    screen.queryByTestId('factor-us_rebalance_schedule')
  ).not.toBeInTheDocument()
})

test('switching to HK applies HK defaults, reveals futures controls, and hides US-only options', () => {
  const onChange = vi.fn()
  render(<Harness onChange={onChange} />)

  // First select US and populate US-only fields + allow_live so we also verify
  // switching from US -> HK clears US-only configuration and resets allow_live.
  fireEvent.click(screen.getByTestId('factor-market-us'))
  fireEvent.click(screen.getByTestId('factor-allow_live'))
  fireEvent.change(screen.getByTestId('factor-us_short_mode'), {
    target: { value: 'paper' },
  })
  fireEvent.change(screen.getByTestId('factor-us_rebalance_schedule'), {
    target: { value: 'rth_only' },
  })

  // Switch to HK
  fireEvent.click(screen.getByTestId('factor-market-hk'))
  expect(onChange).toHaveBeenLastCalledWith(
    expect.objectContaining({
      market: 'hk',
      horizon: 0,
      leverage: 3,
      long_stop_pct: 0.2,
      short_stop_pct: 0.2,
      allow_live: false,
      us_short_mode: '',
      us_short_fee_bps: null,
      us_rebalance_schedule: '',
    })
  )

  const hkRadio = screen
    .getByTestId('factor-market-hk')
    .querySelector('input[type="radio"]') as HTMLInputElement
  expect(hkRadio).toBeChecked()
  expect(screen.getByText('港股（模拟合约）')).toBeInTheDocument()
  expect(screen.getByTestId('factor-allow_live')).not.toBeChecked()

  // Futures controls are rendered for HK even when allow_live is false
  expect(screen.getByTestId('factor-leverage')).toHaveValue(3)
  expect(screen.getByTestId('factor-long_stop_pct')).toHaveValue(0.2)
  expect(screen.getByTestId('factor-short_stop_pct')).toHaveValue(0.2)
  expect(screen.getByTestId('factor-horizon')).toHaveAttribute(
    'placeholder',
    '默认 0'
  )
  expect(screen.getByTestId('factor-max_stale_days')).toHaveAttribute(
    'placeholder',
    '默认 2'
  )
  expect(screen.getByTestId('factor-flatten_after_days')).toHaveAttribute(
    'placeholder',
    '默认 5'
  )
  expect(screen.getByTestId('factor-targets_path')).toHaveAttribute(
    'placeholder',
    'data/factor_mining/hk/quant_targets.json'
  )

  // US-only controls stay hidden
  for (const usId of [
    'factor-us_short_mode',
    'factor-us_rebalance_schedule',
    'factor-size_tier',
    'factor-max_mid_small_exposure_pct',
    'factor-us_fee_bps',
    'factor-us_slippage_bps',
  ]) {
    expect(screen.queryByTestId(usId)).not.toBeInTheDocument()
  }
})

test('preserves HK market on initial render and renders English HK copy and futures controls', () => {
  const onChange = vi.fn()
  render(
    <FactorQuantConfigEditor
      config={{ market: 'hk' }}
      language="en"
      onChange={onChange}
    />
  )

  const hkRadio = screen
    .getByTestId('factor-market-hk')
    .querySelector('input[type="radio"]') as HTMLInputElement
  expect(hkRadio).toBeChecked()
  expect(screen.getByText('HK equities (paper futures)')).toBeInTheDocument()
  expect(
    screen.getByText(/Long\/short Binance HK equity perpetuals/)
  ).toBeInTheDocument()
  expect(
    screen.getByText(/US\/HK 0 = accept whatever the file says/)
  ).toBeInTheDocument()
  expect(screen.getByTestId('factor-horizon')).toHaveAttribute(
    'placeholder',
    'Default 0'
  )
  expect(screen.getByTestId('factor-leverage')).toBeInTheDocument()
  expect(screen.getByTestId('factor-long_stop_pct')).toBeInTheDocument()
  expect(screen.getByTestId('factor-short_stop_pct')).toBeInTheDocument()
  expect(screen.queryByTestId('factor-us_short_mode')).not.toBeInTheDocument()
  expect(
    screen.queryByTestId('factor-us_rebalance_schedule')
  ).not.toBeInTheDocument()
})
