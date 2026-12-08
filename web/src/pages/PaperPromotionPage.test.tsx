import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import PaperPromotionPage from './PaperPromotionPage'
import type { PromotionPair, PromotionReport } from '../types/promotion'

const pair: PromotionPair = {
  id: 'ensemble',
  title: '因子组合实验',
  feature: 'enable_factor_ensemble',
  started_at: '2026-10-01T00:00:00Z',
  elapsed_days: 8.5,
  min_days: 7,
  min_trades: 20,
  candidate_trader_id: 'candidate-id',
  control_trader_id: 'control-id',
  candidate: {
    n: 24,
    net_pnl_usdt: 123.45,
    period_return: 0.12,
    max_drawdown: 0.03,
    win_rate: 0.6,
    avg_r: 0.345,
  },
  control: {
    n: 21,
    net_pnl_usdt: 60.12,
    period_return: 0.06,
    max_drawdown: 0.05,
    win_rate: 0.5,
    avg_r: 0.123,
  },
  live: { trader_id: 'live-id', n: 30, net_pnl_usdt: 90 },
  paired_daily: {
    n_days: 10,
    mean_diff: 0.002,
    ci95: [-0.001, 0.005],
    cumulative_return_diff: 0.06,
  },
  weekly_avg_r: {
    n_weeks: 3,
    mean_diff: 0.222,
    ci95: [-0.1, 0.544],
  },
  verdict: 'ready',
  reasons: ['实验判定依据'],
  warnings: ['candidate：1 笔未计入 R 统计'],
  caveats: '一周样本统计功效有限，请人工确认',
}

function response(pairs: PromotionPair[] = [pair]) {
  const report: PromotionReport = {
    generated_at: '2026-10-20T02:30:00Z',
    pairs,
  }
  return { ok: true, json: async () => report } as Response
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('PaperPromotionPage', () => {
  it.each([
    ['ready', 'text-up'],
    ['hold', 'text-warn'],
    ['insufficient', 'text-fg-2'],
  ] as const)(
    'renders %s with the corresponding badge and report metrics',
    async (verdict, color) => {
      localStorage.setItem('auth_token', 'test-token')
      const fetchMock = vi
        .fn()
        .mockResolvedValue(response([{ ...pair, verdict }]))
      vi.stubGlobal('fetch', fetchMock)
      render(<PaperPromotionPage language="zh" />)

      const card = await screen.findByRole('article', { name: '因子组合实验' })
      const content = within(card)
      expect(content.getByText(verdict)).toHaveClass(color)
      expect(screen.getByText(/模拟盘 ≥7 天仍为正向/)).toHaveTextContent(
        'S2 报告本身只读提示'
      )
      expect(
        content.getByText('feature: enable_factor_ensemble')
      ).toBeInTheDocument()
      expect(content.getByText('8.50 / 7')).toBeInTheDocument()
      expect(content.getByText('24 / 20')).toBeInTheDocument()
      expect(content.getByText('21 / 20')).toBeInTheDocument()
      expect(
        content
          .getAllByRole('progressbar')
          .every(
            (bar) =>
              bar.getAttribute('aria-valuenow') ===
              bar.getAttribute('aria-valuemax')
          )
      ).toBe(true)
      const table = content.getByRole('table', { name: '候选与对照指标' })
      expect(within(table).getByText('candidate-id')).toBeInTheDocument()
      expect(within(table).getByText('control-id')).toBeInTheDocument()
      for (const metric of [
        '123.45',
        '60.12',
        '12.00%',
        '6.00%',
        '3.00%',
        '5.00%',
        '60.00%',
        '50.00%',
        '0.345',
        '0.123',
      ]) {
        expect(within(table).getByText(metric)).toBeInTheDocument()
      }
      expect(content.getByText(/正式参照（不参与判定）/)).toHaveTextContent(
        'live-id'
      )
      expect(content.getByText('0.20 pp · 10 配对日')).toBeInTheDocument()
      expect(
        content.getByText('95% CI [-0.10 pp, 0.50 pp]')
      ).toBeInTheDocument()
      expect(content.getByText('95% CI [-0.100, 0.544]')).toBeInTheDocument()
      expect(content.getByText('实验判定依据')).toBeInTheDocument()
      expect(content.getByText(/未计入 R 统计/).closest('ul')).toHaveClass(
        'text-warn'
      )
      expect(content.getByText('一周样本统计功效有限，请人工确认')).toHaveClass(
        'text-fg-3'
      )
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/promotion/report',
        expect.objectContaining({
          headers: expect.objectContaining({
            Authorization: 'Bearer test-token',
          }),
        })
      )
      expect(
        screen.queryByRole('button', { name: /上线|promote/i })
      ).not.toBeInTheDocument()
    }
  )

  it('shows loading, then pair creation guidance for an empty report', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({ pairs: [], generated_at: null }),
      })
    )
    render(<PaperPromotionPage language="zh" />)
    expect(screen.getByRole('status')).toHaveTextContent('加载中…')
    expect(await screen.findByText('暂无候选 / 对照实验')).toBeInTheDocument()
    expect(
      screen.getByText('scripts/promotion/create_pair.py …')
    ).toBeInTheDocument()
    expect(screen.getByText(/data\/promotion\/pairs.json/)).toBeInTheDocument()
    expect(screen.queryByRole('article')).not.toBeInTheDocument()
  })

  it.each(['HTTP', 'network'])(
    'shows an error after an %s failure and supports retry',
    async (kind) => {
      const fetchMock = vi.fn()
      if (kind === 'HTTP')
        fetchMock.mockResolvedValueOnce({ ok: false, status: 500 })
      else fetchMock.mockRejectedValueOnce(new Error('offline'))
      fetchMock.mockResolvedValue(response())
      vi.stubGlobal('fetch', fetchMock)
      render(<PaperPromotionPage language="zh" />)
      expect(await screen.findByRole('alert')).toHaveTextContent('接口请求失败')
      expect(screen.queryByText('暂无候选 / 对照实验')).not.toBeInTheDocument()
      fireEvent.click(screen.getByRole('button', { name: '刷新' }))
      expect(await screen.findByRole('article')).toBeInTheDocument()
      expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    }
  )

  it('retains the last successful report when a refresh fails', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(response())
      .mockRejectedValue(new Error('offline'))
    vi.stubGlobal('fetch', fetchMock)
    render(<PaperPromotionPage language="zh" />)
    await screen.findByRole('article')
    fireEvent.click(screen.getByRole('button', { name: '刷新' }))
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(screen.getByRole('article')).toBeInTheDocument()
  })

  it('renders null statistics and unavailable confidence intervals without a live reference', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        response([
          {
            id: 'new-pair',
            verdict: 'insufficient',
            elapsed_days: 1.5,
            min_days: 7.5,
            min_trades: 5,
            candidate: { n: 2 },
            control: null,
            paired_daily: {
              mean_diff: null,
              ci95: null,
              ci_note: '完整配对日不足 10 日',
            },
            weekly_avg_r: { note: '退出周不足 3 周', ci95: null },
            reasons: ['候选笔数不足'],
          },
        ])
      )
    )
    render(<PaperPromotionPage language="en" />)
    const card = await screen.findByRole('article', { name: 'new-pair' })
    expect(within(card).getAllByText('—').length).toBeGreaterThan(0)
    expect(screen.getByText('完整配对日不足 10 日')).toBeInTheDocument()
    expect(screen.getByText('退出周不足 3 周')).toBeInTheDocument()
    expect(screen.queryByText(/95% CI/)).not.toBeInTheDocument()
    expect(screen.queryByText(/Live reference/)).not.toBeInTheDocument()
    expect(screen.getByText('1.50 / 7.50')).toBeInTheDocument()
    expect(screen.getByText('2 / 5')).toBeInTheDocument()
    expect(
      within(card).getByRole('progressbar', { name: 'Elapsed days / minimum' })
    ).toHaveAttribute('aria-valuenow', '1.5')
  })

  it('renders an ended pair with its end time and reason', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        response([
          {
            id: 'early-trim',
            title: '提前减仓实验',
            started_at: '2026-10-24T09:49:29Z',
            ended_at: '2026-11-09T14:46:01Z',
            end_reason: '离线 S1 fail，提前结束',
            verdict: 'ended',
            elapsed_days: 16.2,
            min_days: 30,
            min_trades: 50,
            reasons: ['离线 S1 fail，提前结束'],
            warnings: [],
          },
        ])
      )
    )
    render(<PaperPromotionPage language="zh" />)
    const card = await screen.findByRole('article', { name: '提前减仓实验' })
    const content = within(card)
    expect(content.getByText('ended')).toHaveClass('text-fg-2')
    expect(
      content.getByText(/已结束于 2026-11-09T14:46:01Z/)
    ).toBeInTheDocument()
    expect(content.getByText('离线 S1 fail，提前结束')).toBeInTheDocument()
  })

  it('refreshes when the page becomes visible', async () => {
    const fetchMock = vi.fn().mockResolvedValue(response())
    vi.stubGlobal('fetch', fetchMock)
    render(<PaperPromotionPage language="zh" />)
    await screen.findByRole('article')
    fireEvent(document, new Event('visibilitychange'))
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2))
  })

  it('renders the closed-loop lifecycle banner and merges fq_report pairs', async () => {
    const reportWithLifecycle: PromotionReport = {
      generated_at: '2026-12-06T03:00:00Z',
      pairs: [],
      lifecycle_status: {
        updated_at: '2026-12-06T03:15:00Z',
        ready_count: 1,
        markets: {
          crypto: {
            market: 'crypto',
            stage: 'paper_validation',
            s1_passed: true,
            as_of: '2026-12-05',
            candidate_targets_path: 'data/factor_mining/crypto/quant_targets_candidate.json',
            reason: 's1_passed',
          },
          us: {
            market: 'us',
            stage: 's1_rejected',
            s1_passed: false,
            as_of: '2026-12-05',
            reason: 'rank_ic <= 0',
          },
        },
      },
      fq_report: {
        generated_at: '2026-12-06T03:15:00Z',
        pairs: [
          {
            id: 'fq-us-cand',
            title: '美股因子闭环候选',
            mode: 'pair',
            stage: 'S2',
            verdict: 'pass',
            start_as_of: '2026-11-01',
            n_days: 130,
            common_rebalances: 7,
            thresholds: { min_days: 126, min_rebalances: 6 },
            candidate_targets: 'data/factor_mining/us/quant_targets_candidate.json',
            live_trader_id: 'trader-fq-live',
            candidate: {
              trader_id: 'fq-cand',
              n_days: 130,
              sharpe: 1.85,
              cum_return: 0.142,
              max_drawdown: 0.041,
              mean_daily_return: 0.0012,
              rebalances: 7,
              kill_fired: false,
            },
            control: {
              trader_id: 'fq-ctrl',
              n_days: 130,
              sharpe: 1.12,
              cum_return: 0.085,
              max_drawdown: 0.068,
              mean_daily_return: 0.0007,
              rebalances: 7,
              kill_fired: false,
            },
          },
          {
            id: 'fq-crypto-unlinked',
            title: '加密因子自动追踪候选',
            stage: 'S2',
            verdict: 'pass',
            start: '2026-11-15T00:00:00Z',
            n_days: 140,
            rebalances: 10,
            cum_return: 0.195,
            max_drawdown: 0.055,
            nw_z: 2.15,
            mean_daily_return: 0.0014,
            thresholds: { min_days: 126, min_rebalances: 6 },
          },
        ],
      },
    }
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => reportWithLifecycle,
      } as Response)
    )

    render(<PaperPromotionPage language="zh" />)
    const banner = await screen.findByRole('region', { name: '因子闭环生命周期' })
    expect(banner).toHaveTextContent('每日挖掘 → S1 筛选 → 模拟盘验证 → 实盘审批')
    expect(banner).toHaveTextContent('1 个待审批')
    expect(banner).toHaveTextContent('模拟盘验证中')
    expect(banner).toHaveTextContent('S1 未通过')
    expect(banner).toHaveTextContent('2026-12-05')

    const fqCard = await screen.findByRole('article', { name: '美股因子闭环候选' })
    const fqScope = within(fqCard)
    expect(fqScope.getByText('pass')).toHaveClass('text-up')
    expect(fqScope.getByRole('button', { name: '应用到实盘' })).toBeInTheDocument()
    expect(fqScope.getByText('130 / 126')).toBeInTheDocument()
    expect(fqScope.getByText('7 / 6')).toBeInTheDocument()
    expect(fqScope.getByText('14.20%')).toBeInTheDocument()
    expect(fqScope.getByText('1.85')).toBeInTheDocument()

    // Eligible FQ pair without live_trader_id shows status badge instead of broken Approve button
    const unlinkedCard = await screen.findByRole('article', { name: '加密因子自动追踪候选' })
    const unlinkedScope = within(unlinkedCard)
    expect(unlinkedScope.getByText('未绑定实盘交易员，仅在模拟观测')).toBeInTheDocument()
    expect(unlinkedScope.queryByRole('button', { name: '应用到实盘' })).not.toBeInTheDocument()
    expect(unlinkedScope.getByText('19.50%')).toBeInTheDocument()
    expect(unlinkedScope.getByText('2.15')).toBeInTheDocument()
  })

  it('approves an eligible pair after confirmation and refreshes report', async () => {
    localStorage.setItem('auth_token', 'test-token')
    const promotedPair: PromotionPair = {
      ...pair,
      verdict: 'holdback_ok',
      promoted_at: '2026-12-06T10:00:00Z',
      holdback_until: '2027-01-03T10:00:00Z',
    }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(response([{ ...pair, live_trader_id: 'live-id', feature_value: true, verdict: 'promote' }]))
      .mockResolvedValueOnce({
        ok: true,
        text: async () => JSON.stringify({ message: 'promoted' }),
      } as Response)
      .mockResolvedValueOnce(response([promotedPair]))

    vi.stubGlobal('fetch', fetchMock)
    render(<PaperPromotionPage language="zh" />)

    const card = await screen.findByRole('article', { name: '因子组合实验' })
    fireEvent.click(within(card).getByRole('button', { name: '应用到实盘' }))

    const dialog = within(card).getByRole('dialog', { name: '确认应用到实盘' })
    expect(dialog).toHaveTextContent('28 天保留对照观察期')
    fireEvent.click(within(dialog).getByRole('button', { name: '确认应用到实盘' }))

    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/promotion/pairs/ensemble/approve',
        expect.objectContaining({ method: 'POST' })
      )
    )
    expect(await screen.findByText(/已上线: 2026-12-06T10:00:00Z/)).toBeInTheDocument()
    expect(screen.getByText(/保留对照至: 2027-01-03T10:00:00Z/)).toBeInTheDocument()
  })

  it('rolls back a promoted pair with reason and displays rollback error when rejected', async () => {
    localStorage.setItem('auth_token', 'test-token')
    const suggestedPair: PromotionPair = {
      ...pair,
      verdict: 'rollback_suggested',
      promoted_at: '2026-12-01T00:00:00Z',
      holdback_until: '2026-12-29T00:00:00Z',
    }
    const rolledBackPair: PromotionPair = {
      ...suggestedPair,
      rolled_back_at: '2026-12-06T12:00:00Z',
    }

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(response([suggestedPair]))
      .mockResolvedValueOnce({
        ok: false,
        status: 409,
        text: async () => JSON.stringify({ error: 'conflict test' }),
      } as Response)
      .mockResolvedValueOnce({
        ok: true,
        text: async () => JSON.stringify({ message: 'rolled_back' }),
      } as Response)
      .mockResolvedValueOnce(response([rolledBackPair]))

    vi.stubGlobal('fetch', fetchMock)
    render(<PaperPromotionPage language="zh" />)

    const card = await screen.findByRole('article', { name: '因子组合实验' })
    expect(within(card).getByText('rollback_suggested')).toHaveClass('text-down')
    fireEvent.click(within(card).getByRole('button', { name: '回滚实盘' }))

    const dialog = within(card).getByRole('dialog', { name: '确认回滚实盘' })
    fireEvent.change(within(dialog).getByLabelText('回滚原因（可选）'), {
      target: { value: 'drawdown > 2SE' },
    })
    fireEvent.click(within(dialog).getByRole('button', { name: '确认回滚' }))

    expect(await within(dialog).findByRole('alert')).toHaveTextContent('conflict test')

    fireEvent.click(within(dialog).getByRole('button', { name: '确认回滚' }))
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/promotion/pairs/ensemble/rollback',
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({ reason: 'drawdown > 2SE' }),
        })
      )
    )
    expect(await screen.findByText(/已回滚: 2026-12-06T12:00:00Z/)).toBeInTheDocument()
  })
})
