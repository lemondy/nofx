import { Badge, Card, CardHeader, EmptyState } from '../ui'
import type { QlibMarketSummary, QlibModelSummary } from '../../types/factorMining'
import { L, fmtIC, fmtInt, fmtT, fmtText, isNum } from './format'

const TH_CLS =
  'h-8 bg-surface-2 px-3 py-0 text-left text-xs font-medium text-fg-3 whitespace-nowrap'
const TH_GROUP_CLS =
  'h-7 border-b border-line bg-surface-2 px-3 py-0 text-center text-[11px] font-semibold text-fg-2 whitespace-nowrap'
const TD_CLS = 'px-3 py-1.5 whitespace-nowrap'

function fmtFeatureImp(v: number): string {
  if (!isNum(v)) return '—'
  return Math.abs(v) >= 10 ? v.toFixed(1) : v.toFixed(3)
}

function fmtScore(v: number): string {
  return isNum(v) ? v.toFixed(4) : '—'
}

export default function QlibCard({
  qlib,
  language,
}: {
  qlib: QlibMarketSummary | null
  language: string
}) {
  const title = L('Qlib 多因子模型概览', 'Qlib Multi-Factor Overview', language)
  const subtitle = L(
    '跨截面中性化与可交易子集验证结果，包含线性、GBDT 与集成模型',
    'Cross-sectional neutralized & tradable-subset validation across linear, GBDT and ensemble models',
    language
  )

  if (!qlib) {
    return (
      <Card className="mb-4" data-testid="qlib-card">
        <CardHeader title={title} subtitle={subtitle} />
        <EmptyState
          title={L(
            '暂无 Qlib 多因子模型结果',
            'No Qlib multi-factor results yet',
            language
          )}
        />
      </Card>
    )
  }

  const versionLabel = qlib.qlib_version
    ? `Qlib ${qlib.qlib_version}`
    : 'Qlib'
  const dayUnit = L('天', 'd', language)
  const neutralizers = (qlib.neutralizers ?? []).filter(
    (n): n is string => typeof n === 'string' && n !== ''
  )
  const models = (qlib.models ?? []).filter(
    (m): m is QlibModelSummary => Boolean(m && m.name)
  )
  const topFeatures = (qlib.top_features ?? []).filter(
    (f) => f && typeof f.name === 'string'
  )
  const topkDropout = qlib.topk_dropout ?? null
  const topLong = topkDropout?.top_long ?? []
  const topShort = topkDropout?.top_short ?? []

  return (
    <Card className="mb-4" data-testid="qlib-card">
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2">
            <span>{title}</span>
            <Badge variant="ai" size="xs">
              {versionLabel}
            </Badge>
            {isNum(qlib.horizon) && (
              <Badge variant="neutral" size="xs">
                {`${Math.round(qlib.horizon)}${dayUnit}`}
              </Badge>
            )}
            {qlib.universe_mode && (
              <Badge variant="info" size="xs">
                {qlib.universe_mode}
              </Badge>
            )}
            {qlib.split?.holdout_sealed && (
              <Badge variant="neutral" size="xs">
                {L('holdout 已封存', 'Holdout sealed', language)}
              </Badge>
            )}
          </span>
        }
        subtitle={subtitle}
        actions={
          qlib.generated_at ? (
            <span className="text-xs text-fg-3">
              {L('生成于', 'Generated', language)} {qlib.generated_at}
            </span>
          ) : undefined
        }
      />

      <div className="space-y-3 p-3">
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-fg-2">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <span>
              {L('训练 / 验证 / 可交易标的', 'Train / Eval / Tradable', language)}：
              <span className="num font-medium text-fg">
                {fmtInt(qlib.train_symbols)} / {fmtInt(qlib.eval_symbols)} /{' '}
                {fmtInt(qlib.tradable_subset_symbols)}
              </span>
            </span>
            {isNum(qlib.feature_count) && (
              <span>
                {L('特征数', 'Features', language)}：
                <span className="num font-medium text-fg">
                  {fmtInt(qlib.feature_count)}
                </span>
              </span>
            )}
            {(qlib.split?.train || qlib.split?.val) && (
              <span className="text-fg-3">
                {qlib.split.train &&
                  `train ${fmtText(qlib.split.train[0])}~${fmtText(qlib.split.train[1])}`}
                {qlib.split.train && qlib.split.val ? ' · ' : ''}
                {qlib.split.val &&
                  `val ${fmtText(qlib.split.val[0])}~${fmtText(qlib.split.val[1])}`}
              </span>
            )}
          </div>

          {neutralizers.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-fg-3">
                {L('中性化', 'Neutralizers', language)}：
              </span>
              {neutralizers.map((n) => (
                <Badge key={n} variant="neutral" size="xs">
                  {n}
                </Badge>
              ))}
            </div>
          )}
        </div>

        {models.length === 0 ? (
          <div className="rounded border border-line bg-surface-2 px-3 py-4 text-center text-xs text-fg-3">
            {L('暂无模型评估指标', 'No model metrics available', language)}
          </div>
        ) : (
          <div className="overflow-x-auto rounded border border-line">
            <table className="w-full border-collapse text-[12.5px]">
              <thead>
                <tr>
                  <th rowSpan={2} className={`${TH_CLS} border-b border-line`}>
                    {L('模型', 'Model', language)}
                  </th>
                  <th colSpan={2} className={TH_GROUP_CLS}>
                    val_raw
                  </th>
                  <th colSpan={3} className={TH_GROUP_CLS}>
                    val_neutral
                  </th>
                  <th colSpan={2} className={TH_GROUP_CLS}>
                    val_tradable
                  </th>
                </tr>
                <tr className="border-b border-line">
                  <th className={TH_CLS}>RankIC</th>
                  <th className={TH_CLS}>NW-t</th>
                  <th className={TH_CLS}>RankIC</th>
                  <th className={TH_CLS}>NW-t</th>
                  <th className={TH_CLS}>L/S Sharpe</th>
                  <th className={TH_CLS}>RankIC</th>
                  <th className={TH_CLS}>NW-t</th>
                </tr>
              </thead>
              <tbody>
                {models.map((m) => {
                  const isEnsemble = m.name.toLowerCase() === 'ensemble'
                  return (
                    <tr
                      key={m.name}
                      data-testid={`qlib-model-${m.name}`}
                      className={`border-b border-line last:border-b-0 hover:bg-surface-hover ${isEnsemble ? 'bg-surface-2/60 font-semibold' : ''}`}
                    >
                      <td className={`${TD_CLS} font-mono text-fg`}>{m.name}</td>
                      <td className={`${TD_CLS} num`}>
                        {fmtIC(m.val_raw?.rank_ic)}
                      </td>
                      <td className={`${TD_CLS} num`}>
                        {fmtT(m.val_raw?.nw_t)}
                      </td>
                      <td className={`${TD_CLS} num`}>
                        {fmtIC(m.val_neutral?.rank_ic)}
                      </td>
                      <td className={`${TD_CLS} num`}>
                        {fmtT(m.val_neutral?.nw_t)}
                      </td>
                      <td className={`${TD_CLS} num`}>
                        {fmtT(m.val_neutral?.ls_sharpe)}
                      </td>
                      <td className={`${TD_CLS} num`}>
                        {fmtIC(m.val_tradable?.rank_ic)}
                      </td>
                      <td className={`${TD_CLS} num`}>
                        {fmtT(m.val_tradable?.nw_t)}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}

        {(topFeatures.length > 0 || topkDropout) && (
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            {topFeatures.length > 0 && (
              <div className="rounded border border-line bg-surface-2/40 p-2.5">
                <div className="mb-1.5 text-xs font-medium text-fg-2">
                  {L('重要特征 (Top Features)', 'Top Features', language)}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {topFeatures.map((f) => (
                    <span
                      key={f.name}
                      className="inline-flex items-center gap-1 rounded border border-line bg-surface px-2 py-0.5 text-xs"
                    >
                      <span className="font-mono text-fg">{f.name}</span>
                      <span className="num text-fg-3">
                        {fmtFeatureImp(f.importance)}
                      </span>
                    </span>
                  ))}
                </div>
              </div>
            )}

            {topkDropout && (
              <div className="rounded border border-line bg-surface-2/40 p-2.5">
                <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-xs">
                  <span className="font-medium text-fg-2">
                    {L('TopkDropout 最新持仓预览', 'TopkDropout Latest Preview', language)}
                  </span>
                  <span className="text-fg-3">
                    {isNum(topkDropout.topk) && `Top-${topkDropout.topk}`}
                    {isNum(topkDropout.topk) && isNum(topkDropout.n_drop)
                      ? ' / '
                      : ''}
                    {isNum(topkDropout.n_drop) && `Drop-${topkDropout.n_drop}`}
                    {topkDropout.latest_as_of
                      ? ` · ${topkDropout.latest_as_of}`
                      : ''}
                  </span>
                </div>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  <div>
                    <div className="mb-1 text-[11px] font-medium text-up">
                      {L('做多靠前 (Top Long)', 'Top Long', language)}
                    </div>
                    {topLong.length === 0 ? (
                      <span className="text-xs text-fg-3">—</span>
                    ) : (
                      <div className="flex flex-wrap gap-1">
                        {topLong.map((pick) => (
                          <Badge key={`long-${pick.symbol}`} variant="up" size="xs">
                            <span className="font-mono">{pick.symbol}</span>
                            <span className="num">{fmtScore(pick.score)}</span>
                          </Badge>
                        ))}
                      </div>
                    )}
                  </div>
                  <div>
                    <div className="mb-1 text-[11px] font-medium text-down">
                      {L('做空靠前 (Top Short)', 'Top Short', language)}
                    </div>
                    {topShort.length === 0 ? (
                      <span className="text-xs text-fg-3">—</span>
                    ) : (
                      <div className="flex flex-wrap gap-1">
                        {topShort.map((pick) => (
                          <Badge
                            key={`short-${pick.symbol}`}
                            variant="down"
                            size="xs"
                          >
                            <span className="font-mono">{pick.symbol}</span>
                            <span className="num">{fmtScore(pick.score)}</span>
                          </Badge>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </Card>
  )
}
