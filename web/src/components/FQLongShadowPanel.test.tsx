import { afterEach, expect, test } from 'vitest'
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react'
import { FQLongShadowPanel } from './FQLongShadowPanel'
import type { FQLongShadowSignal } from '../types/fqLongShadow'

afterEach(cleanup)

const signal: FQLongShadowSignal = {
  as_of: '2026-11-29',
  run_id: 'new',
  published_at: 1795968000,
  due_at: 1796227200,
  status: 'closed',
  cycle: 'full_due',
  seats: [
    {
      original: 'ETHUSDT',
      alternate: 'XLMUSDT',
      replace: false,
      reason: 'keep',
      budget_usdt: 15,
      legs: {
        original: { entry: { status: 'filled', qty: 0.003 } },
        alternate: { entry: { status: 'filled', qty: 100 } },
      },
      original_net_usdt: 0,
      alternate_net_usdt: 1.25,
      policy_delta_usdt: 0,
    },
  ],
}

test('distinguishes realized pair difference from retained policy outcome', () => {
  render(<FQLongShadowPanel signals={[signal]} language="zh" />)
  expect(screen.getByRole('heading', { name: '多头影子验证' })).toBeVisible()
  expect(screen.getAllByText('模拟入场数量')).toHaveLength(2)
  expect(screen.getByText(/6 USDT.*数量步进/)).toBeVisible()
  expect(screen.getByText(/双边手续费和资金费/)).toBeVisible()
  expect(screen.getByText('ETHUSDT')).toBeVisible()
  expect(screen.getByText('XLMUSDT')).toBeVisible()
  expect(screen.getByText('0.003')).toBeVisible()
  expect(screen.getByText('100')).toBeVisible()
  expect(
    within(
      screen.getByText('72 小时净收益差（替补 − 原币）').parentElement!
    ).getByText('+1.25 USDT')
  ).toBeVisible()
  expect(
    within(screen.getByText('策略增量').parentElement!).getByText('0.00 USDT')
  ).toBeVisible()
})

test('shows the same publication in Beijing time or UTC', () => {
  const publication = {
    ...signal,
    published_at: Date.UTC(2026, 10, 28, 18, 55) / 1000,
  }
  const { rerender } = render(
    <FQLongShadowPanel signals={[publication]} language="zh" />
  )
  expect(screen.getByText('2026-11-29 02:55 北京时间')).toBeVisible()
  rerender(<FQLongShadowPanel signals={[publication]} language="en" />)
  expect(screen.getByText('2026-11-28 18:55 UTC')).toBeVisible()
})

test('newest period opens first and earlier missed observation is readable', () => {
  const older = {
    ...signal,
    run_id: 'old',
    as_of: '2026-11-26',
    status: 'missed_entry',
    seats: [],
  }
  render(<FQLongShadowPanel signals={[older, signal]} language="en" />)
  expect(screen.getByText('2026-11-29')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Older period' }))
  expect(screen.getByText('2026-11-26')).toBeVisible()
  expect(screen.getByText('Entry quote window missed')).toBeVisible()
  expect(screen.getByText('No seats recorded for this period.')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Newer period' }))
  expect(screen.getByText('ETHUSDT')).toBeVisible()
})

test('preserves missing net values, blocked reasons and unpaired seats', () => {
  const seat = {
    ...signal.seats[0],
    alternate: null,
    reason: 'no_alternate',
    legs: {
      original: {
        entry: { status: 'blocked', qty: 0, reason: 'minimum_notional' },
      },
    },
    original_net_usdt: null,
    alternate_net_usdt: null,
    policy_delta_usdt: null,
    exit_state: 'missed',
  }
  render(
    <FQLongShadowPanel
      signals={[{ ...signal, status: 'incomplete', seats: [seat] }]}
      language="en"
    />
  )
  expect(screen.getByText('No eligible alternate')).toBeVisible()
  expect(screen.getByText('Below minimum notional')).toBeVisible()
  expect(screen.getByText('Exit quote window missed')).toBeVisible()
  expect(screen.queryByText('0.00 USDT')).not.toBeInTheDocument()
})

test('renders an empty publication history', () => {
  render(<FQLongShadowPanel signals={[]} language="zh" />)
  expect(screen.getByText('暂无影子观察记录。')).toBeVisible()
})

const secondSeat = {
  ...signal.seats[0],
  original: 'BTCUSDT',
  alternate: 'BNBUSDT',
  original_net_usdt: 0.9,
  alternate_net_usdt: 0.4,
}
const noPair = {
  ...signal.seats[0],
  original: 'SOLUSDT',
  alternate: null,
  original_net_usdt: 8,
  alternate_net_usdt: null,
}

test('sums settled pair differences across the period and excludes unpaired seats', () => {
  render(
    <FQLongShadowPanel
      signals={[{ ...signal, seats: [...signal.seats, secondSeat, noPair] }]}
      language="en"
    />
  )
  const summary = within(
    screen.getByRole('group', { name: 'Period comparison' })
  )
  expect(summary.getByText('+0.75 USDT')).toBeVisible()
  expect(summary.getByText('2 / 3')).toBeVisible()
})

test.each([
  ['closed', [noPair], '无配对', '0 / 1'],
  ['open', [signal.seats[0], secondSeat], '等待整期结算', '2 / 2'],
  [
    'incomplete',
    [signal.seats[0], { ...secondSeat, alternate_net_usdt: null }],
    '结算数据不完整',
    '1 / 2',
  ],
  [
    'closed',
    [signal.seats[0], { ...secondSeat, original_net_usdt: null }],
    '结算数据不完整',
    '1 / 2',
  ],
  [
    'closed',
    [{ ...secondSeat, original_net_usdt: 0.4 }, noPair],
    '0.00 USDT',
    '1 / 2',
  ],
] as const)('handles period %s / %s', (status, seats, expected, count) => {
  render(
    <FQLongShadowPanel
      signals={[{ ...signal, status, seats: [...seats] }]}
      language="zh"
    />
  )
  const summary = within(screen.getByRole('group', { name: '本期配对比较' }))
  expect(summary.getByText(expected)).toBeVisible()
  expect(summary.getByText(count)).toBeVisible()
  if (expected !== '0.00 USDT')
    expect(summary.queryByText('0.00 USDT')).not.toBeInTheDocument()
})
