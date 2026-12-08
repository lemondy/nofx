import React from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { TraderDashboardPage } from './TraderDashboardPage'
import type { TraderInfo } from '../types'

vi.mock('swr', () => ({
  default: () => ({ data: undefined, error: undefined }),
  mutate: vi.fn(),
}))
vi.mock('../components/charts/ChartTabs', () => ({
  ChartTabs: () => null,
}))
vi.mock('../components/trader/DecisionCard', () => ({
  DecisionCard: () => null,
}))
vi.mock('../components/trader/PositionHistory', () => ({
  PositionHistory: () => null,
}))
vi.mock('../components/FQLongShadowPanel', () => ({
  FQLongShadowPanel: () => null,
}))
vi.mock('../components/strategy/GridRiskPanel', () => ({
  GridRiskPanel: () => null,
}))
vi.mock('../components/trader/RiskStatusPanel', () => ({
  RiskStatusPanel: () => null,
}))

const runningTrader: TraderInfo = {
  trader_id: 'run-1',
  trader_name: 'Running Alpha',
  ai_model: 'openai',
  exchange_id: 'ex-1',
  is_running: true,
}

const stoppedTrader: TraderInfo = {
  trader_id: 'stop-1',
  trader_name: 'Stopped Beta',
  ai_model: 'openai',
  exchange_id: 'ex-1',
  is_running: false,
}

afterEach(() => {
  cleanup()
})

describe('TraderDashboardPage trader selector', () => {
  it('excludes stopped traders from the dashboard dropdown options', () => {
    render(
      <TraderDashboardPage
        selectedTrader={runningTrader}
        selectedTraderId={runningTrader.trader_id}
        traders={[runningTrader, stoppedTrader]}
        onTraderSelect={vi.fn()}
        onNavigateToTraders={vi.fn()}
        decisionsLimit={5}
        onDecisionsLimitChange={vi.fn()}
        lastUpdate="12:00:00"
        language="zh"
      />
    )

    const comboboxes = screen.getAllByRole('combobox')
    fireEvent.click(comboboxes[0])

    expect(screen.getAllByText('Running Alpha').length).toBeGreaterThan(0)
    expect(screen.queryByText('Stopped Beta')).toBeNull()
  })

  it('keeps stopped trader name on trigger when viewed from config page while listing only running traders', () => {
    render(
      <TraderDashboardPage
        selectedTrader={stoppedTrader}
        selectedTraderId={stoppedTrader.trader_id}
        traders={[runningTrader, stoppedTrader]}
        onTraderSelect={vi.fn()}
        onNavigateToTraders={vi.fn()}
        decisionsLimit={5}
        onDecisionsLimitChange={vi.fn()}
        lastUpdate="12:00:00"
        language="zh"
      />
    )

    const comboboxes = screen.getAllByRole('combobox')
    expect(comboboxes[0].textContent).toContain('Stopped Beta')
    expect(comboboxes[0].textContent).not.toContain('stop-1')

    fireEvent.click(comboboxes[0])
    expect(screen.getByText('Running Alpha')).toBeTruthy()
  })

  it('keeps header controls top-right anchored and trader selector fixed-width across long names', () => {
    const longTrader: TraderInfo = {
      ...runningTrader,
      trader_name: '港股永续-多空动量（模拟）',
      strategy_name: '港股永续-多空动量（模拟）',
    }
    render(
      <TraderDashboardPage
        selectedTrader={longTrader}
        selectedTraderId={longTrader.trader_id}
        traders={[longTrader]}
        onTraderSelect={vi.fn()}
        onNavigateToTraders={vi.fn()}
        decisionsLimit={5}
        onDecisionsLimitChange={vi.fn()}
        lastUpdate="08:17:01"
        language="zh"
      />
    )

    const header = screen.getByTestId('trader-dashboard-header')
    expect(header.className).toContain('md:flex-row')
    expect(header.className).toContain('md:items-start')
    expect(header.className).toContain('md:justify-between')

    const controls = screen.getByTestId('trader-dashboard-controls')
    expect(controls.className).toContain('shrink-0')
    expect(controls.className).toContain('md:flex-nowrap')

    const selectorWrapper = screen.getAllByRole('combobox')[0].parentElement!
    expect(selectorWrapper.className).toContain('w-56')
    expect(selectorWrapper.className).toContain('sm:w-64')
    expect(selectorWrapper.className).toContain('shrink-0')
    expect(screen.getAllByRole('combobox')[0].getAttribute('title')).toBe(
      '港股永续-多空动量（模拟）'
    )
  })
})
