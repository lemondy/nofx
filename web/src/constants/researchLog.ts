// 量化研究记录：已尝试 / 回测 / 验证过的思路。新增研究时在数组最前面追加一条即可。
// 来源与原始报告见各条 source；同步的静态版本：docs/research/quant-research-log.html。

export type ResearchVerdict = 'none' | 'partial' | 'adopted' | 'running'

export interface ResearchTable {
  head: string[]
  rows: string[][]
}

export interface ResearchEntry {
  id: string
  date: string
  title: string
  domain: string
  verdict: ResearchVerdict
  verdictText: string
  /** 思路 / 起因 */
  idea: string
  /** 方法与要点 */
  paragraphs?: string[]
  bullets?: string[]
  table?: ResearchTable
  conclusion?: string
  source: string
}

export const RESEARCH_METHOD_NOTE =
  '2026-11-16 起所有新研究、组合回测与风险收益指标统一走 scripts/backtest/nt_engine.py（NautilusTrader 1.222.0 + QuantStats 0.0.86，--engine nautilus 默认；此前的历史冻结 PREREG_SHA256 研究沿用 Backtrader）。加密货币费用 0.05%/边 + 0.03% 滑点，同币同向单仓（重叠过滤），并配时间错位的随机对照；统计推断按周聚类 SE。R = 以初始止损距离为 1 的盈亏倍数。“未发现优势”≠“已证伪”：多数样本只有 4–12 个月，且处于偏空行情，结论仅对该样本有效。'

export const RESEARCH_LOG: ResearchEntry[] = [
  {
    id: 'fq-us-cross-asset-tsmom-voltarget-2026-12-20',
    date: '2026-12-20',
    title: '方案 2：跨资产 TSMOM + 波动率目标（9 资产宏观+加密）与 60/40 全天候组合（fq_us K=50-52）',
    domain: '跨资产 | fq_us | S1 组合配置（K=50, 51, 52）',
    verdict: 'adopted',
    verdictText:
      'BLEND_60_40_LONG100_TSMOM（K=52）7/7 门控 screen_pass（+410.14% / CAGR +12.93% / SR 1.072 / DD -20.80% / Calmar 0.622，较 SPY 回撤浅 12.92pp、较实盘 z=+4.45）；两条独立 TSMOM（K=50, 51）均 5/6 partial（2022 熊市均正收益，唯循环移位安慰剂 p=0.238/0.191 未过 0.10）',
    idea: '承接方案 1（LONG100_UNGATED 13.4 年 +777.8% / SR 1.005 但 MaxDD -30.89%），借鉴 awesome-systematic-trading 的 TSMOM（Moskowitz-Ooi-Pedersen 2012）、210d-SMA 多头趋势与目标波动率仓位，在冻结预注册 PREREG_SHA256 5a16c873... 下以 9 类低相关跨资产（SPY, EFA, IEF, TLT, GLD, DBC, UUP + 252 日预热后的 BTC/ETH）在 NautilusTrader 1.222.0 下跑 2013-01-02..2026-06-08（3,378 交易日，holdout 2026-06-18+ 密封），并与线上实盘基线 LIVE_EXACT、LONG100_UNGATED、SPY_BH 正面比较（含 7 传统宏观去加密消融及各 20 轮循环移位安慰剂）。',
    bullets: [
      '全天候 60/40 组合通过全部 7/7 预注册门控（K=52 screen_pass）：60% LONG100_UNGATED + 40% TSMOM_BI_VOL15 实现 +410.14% / CAGR +12.93% / SR 1.072 / MaxDD -20.80% / Calmar 0.622（vs 实盘 LIVE_EXACT +5.36 bps/d z=+4.45；MaxDD 较 SPY -33.72% 浅 12.92pp、较纯 LONG100 -30.89% 浅 10.09pp；Calmar 0.622 超越 LONG100 0.570 与 SPY 0.439）。2022 股债双杀单年 SPY -18.65%、LONG100 -6.74%，60/40 仅 -1.27% / DD -10.1%。',
      '去加密消融证实分散化并非全靠 BTC：BLEND_60_40_EX_CRYPTO（7 只 TradFi ETF）仍达 +380.80% / SR 1.030 / MaxDD -20.17% / Calmar 0.616；2022 熊市单年 TSMOM_EX_CRYPTO_VOL15 反而录得 +5.80%（高于含加密版 +5.71%）。',
      '两条独立跨资产臂诚实判 partial（5/6 过，仅循环移位安慰剂未过 p<=0.10）：（1）TSMOM_BI_VOL15（K=50）+102.30% / SR 0.745 / DD -13.93%（2022 年 +5.71%，3/3 子周期正收益），但因 SPY 89.4%/BTC 74.7% 长期偏多，循环移位安慰剂中位数 SR 0.423（p=0.2381）；（2）TSMOM_LONG_CASH_VOL15（K=51，无杠杆不做空）录得 +141.30% / CAGR +6.79% / 波动 5.23% / SR 1.284 / MaxDD -6.99% / Calmar 0.972（3/3 子周期 SR 1.23/1.35/1.29），但其安慰剂中位数 SR 亦达 1.022（p=0.1905），说明高夏普主因是波动率目标跨资产风险平价，SMA210 叠加贡献约 +0.26 SR 并将 2022 回撤压至 -2.5%。',
      '低相关性得到证实：TSMOM_BI_VOL15 与 LONG100_UNGATED 日收益相关系数仅 +0.360，与 SPY_BH 仅 +0.259；若保留现行实盘不动仅叠 40% TSMOM（BLEND_60_40_LIVE_TSMOM），虽从 -9.16% 扭亏至 +26.29% / SR 0.402 / DD -10.09%，仍远逊于替换高损耗空腿。',
      '与方案 1 ckpt3 对账零误差：LIVE_EXACT / LONG100_UNGATED 的完整 nt_total_return 精确复现 -0.086834 / +8.056649（截断对齐 2026-06-08 后为 -9.16% / +777.78%）。',
    ],
    table: {
      head: ['策略 (2013-01..2026-06H1)', '累计 / CAGR', 'Sharpe / Calmar', 'MaxDD', '2022 单年 / DD', 'vs 实盘 (z_w)', '结论'],
      rows: [
        ['LIVE_EXACT (实盘 50/50 + DD)', '-9.16% / -0.71%', '-0.133 / -0.032', '-22.40%', '-0.01% / -2.5%', 'baseline', '实盘基线'],
        ['LONG100_UNGATED (us_broad 541)', '+777.78% / +17.60%', '1.005 / 0.570', '-30.89%', '-6.74% / -18.8%', 'scheme1', '高收益引擎'],
        ['TSMOM_BI_VOL15 (K=50, 9资产)', '+102.30% / +5.40%', '0.745 / 0.388', '-13.93%', '+5.71% / -6.2%', '+2.44 (z=+3.12)', 'partial (p=0.238)'],
        ['TSMOM_LONG_CASH_VOL15 (K=51)', '+141.30% / +6.79%', '1.284 / 0.972', '-6.99%', '+0.90% / -2.5%', '+2.91 (z=+4.33)', 'partial (p=0.191)'],
        ['TSMOM_EX_CRYPTO_VOL15 (7 ETF)', '+74.39% / +4.24%', '0.576 / 0.252', '-16.81%', '+5.80% / -8.3%', '+2.01 (z=+2.59)', '去加密消融'],
        ['BLEND_60_40_LONG100_TSMOM (K=52)', '+410.14% / +12.93%', '1.072 / 0.622', '-20.80%', '-1.27% / -10.1%', '+5.36 (z=+4.45)', 'screen_pass'],
        ['BLEND_60_40_EX_CRYPTO (7 ETF)', '+380.80% / +12.43%', '1.030 / 0.616', '-20.17%', '-1.23% / -10.6%', 'diag', '无加密稳健'],
        ['BLEND_60_40_LIVE_TSMOM', '+26.29% / +1.76%', '0.402 / 0.174', '-10.09%', '+2.30% / -3.4%', '+0.98 (z=+3.12)', '保实盘过渡'],
        ['SPY_BH (买入持有)', '+535.66% / +14.80%', '0.905 / 0.439', '-33.72%', '-18.65% / -24.5%', 'diag', '市场基准'],
      ],
    },
    conclusion:
      '未来 10 年最稳健的复利架构已通过 S1 验证：以低幸存者偏差美股动量多头（LONG100_UNGATED）作为长期复利主引擎，叠加 40% 正交跨资产 TSMOM+VolTarget 作为危机缓冲（K=52 screen_pass，13.4y 年化 +12.93%、夏普 1.072、MaxDD -20.80%、2022 年仅 -1.27%）。同时 TSMOM_LONG_CASH_VOL15 以无杠杆 0.77x 敞口取得 SR 1.284 / DD -6.99% 极佳风控表现，可另立预注册测试其与 LONG100 的无杠杆组合；本轮研究不改动任何线上实盘配置。',
    source:
      'docs/research/2026-12-20-cross-asset-tsmom-voltarget-prereg.md | docs/research/2026-12-20-cross-asset-tsmom-voltarget-report.md | docs/research/2026-12-20-cross-asset-tsmom-voltarget-results.json',
  },
  {
    id: 'fq-us-beta-trend-s1-2026-12-19',
    date: '2026-12-19',
    title: '美股方案 1：趋势门控净多动量（100/0 & 70/30 + SMA210）vs 线上实盘 mom_ls_invvol_v1（fq_us K=48-49）',
    domain: '美股 | fq_us | S1 仓位结构（K=48, 49）',
    verdict: 'partial',
    verdictText:
      '2/2 partial（显著碾压实盘 LIVE_EXACT z=+2.69/+2.72，动量多头选股击败 20/20 随机股 p=0.0476；但 SMA210 月度择时未过随机择时安慰剂 p=1.0，真正起效的是“去掉高损耗空腿、保留 Beta + 动量多头选股”）',
    idea: '基于 awesome-systematic-trading 4,843 篇论文实证（剔除 Beta 后中位数 IR 仅 0.21）与 asset-class-trend-following.py（210 日均线择时），在冻结预注册 PREREG_SHA256 0da46ed5... 下以线上实盘 LIVE_EXACT（mom_ls_invvol_v1 0.5/0.5, ±20% 止损, drawdown_scale=true）为严格基线，在等总杠杆 1.00x gross 下对比 H1 LONG100_TREND210（100/0）与 H2 NETLONG_70_30_TREND210（70/30）。主判定池采用低幸存者偏差标普 500 宽池（541 只，2018-01..2026-06，holdout 密封），并配齐 bStock 88 池对账、13.4 年跨周期压力窗（2013–2026H1）、SPY_TREND210/SPY_BH 基准与各 20 轮随机择时/随机选股安慰剂。',
    bullets: [
      '核心突破——去掉 50% 空腿大幅碾压实盘 LIVE_EXACT：标普 500 宽池（2018–2026H1）LIVE_EXACT 仅 -0.69% / SR 0.020 / DD -20.07%，而 H1 (100/0+SMA210) 达 +240.65% / SR 0.887 / DD -28.69% / Calmar 0.546（+6.39 bps/d, z=+2.69，亦优于 SPY_TREND210 +139.52% / SR 0.761 / DD -33.71%）；H2 (70/30+SMA210) 达 +79.24% / SR 0.696 / DD -17.08%（+2.93 bps/d, z=+2.72，回撤全场最低）。',
      '13.4 年跨周期压力窗（2013–2026H1，us_broad）结论更清晰：LIVE_EXACT -8.68% / SR -0.124；H1 +666.66% / CAGR +16.38% / SR 0.988 / DD -28.59%；LONG100_UNGATED（不加择时）+805.66% / CAGR +17.84% / SR 1.015 / DD -30.89%；H1+DD 缩放 +278.68% / SR 0.799 / DD -20.56%；H2 +138.34% / SR 0.718 / DD -15.22%；SPY_TREND210 +371.39% / SR 1.016 / DD -23.30%；SPY_BH +535.66% / SR 0.905 / DD -33.72%。',
      '安慰剂精准拆解归因（严格判 partial 的原因）：（1）random_stock_h1 中位数 SR 0.628，H1 (0.887) 击败 20/20 随机多头选股（p=0.0476），证实 12-1m 动量多头腿本身有真 Alpha；（2）但 random_timing_h1/h2 中位数 SR 0.958/0.754（p=1.0/0.952），且 LONG100_UNGATED (+317.52% / SR 0.965) 优于 H1 (+240.65% / SR 0.887)，证实在 2018–2026H1 快跌快弹 V 型市里，月度 SMA210 滞后择时反而拖累收益。',
      'bStock 88 池同口径对账（含幸存者偏差，仅供参考方向）：LIVE_EXACT +84.47% / SR 0.668，H2 +597.27% / SR 1.153，H1 +2564.49% / SR 1.282，H1+DD缩放 +572.51% / SR 1.065 / DD -25.50%。',
    ],
    table: {
      head: ['策略 (us_broad 541, 1.0x总敞口)', '2018–26H1 收益/SR/DD', '2013–26H1 收益/SR/DD', 'Calmar (18–26)', 'vs 实盘 (z_w)', '结论'],
      rows: [
        ['LIVE_EXACT (实盘 50/50 + DD)', '-0.69% / 0.020 / -20.07%', '-8.68% / -0.124 / -22.40%', '-0.004', 'baseline', '实盘基线'],
        ['H1 LONG100_TREND210 (K=48)', '+240.65% / 0.887 / -28.69%', '+666.66% / 0.988 / -28.59%', '0.546', '+6.39 (z=+2.69)', 'partial'],
        ['H1_DD (100/0+SMA210+DD缩放)', '+130.69% / 0.740 / -19.42%', '+278.68% / 0.799 / -20.56%', '0.537', 'diag', '回撤<=20%'],
        ['H2 NETLONG_70_30_TREND (K=49)', '+79.24% / 0.696 / -17.08%', '+138.34% / 0.718 / -15.22%', '0.420', '+2.93 (z=+2.72)', 'partial'],
        ['LONG100_UNGATED (100/0 无择时)', '+317.52% / 0.965 / -28.99%', '+805.66% / 1.015 / -30.89%', '0.637', 'diag (最强)', '选股p=0.048'],
        ['SPY_TREND210 (被动指数择时)', '+139.52% / 0.761 / -33.71%', '+371.39% / 1.016 / -23.30%', '0.324', 'diag', '13y DD降10pp'],
        ['SPY_BH (买入持有)', '+212.48% / 0.802 / -33.72%', '+535.66% / 0.905 / -33.72%', '0.431', 'diag', '市场基准'],
      ],
    },
    conclusion:
      '数据非常明确：现行美股实盘 0.5/0.5 多空把长期盈利的核心引擎（动量多头选股 p=0.0476 + 美股 Beta）用高损耗空腿对冲掉了；但月度 SMA210 择时未过随机择时安慰剂（p=1.0），故按预注册严格判 partial、不自动改实盘。下一步最有价值的是先立项纯模拟盘 S2 配对观测：在 mom_ls_invvol_v1 基线旁边并行挂“LONG100_UNGATED（或 70/30 + DD 缩放低回撤版）”做前向验证（并同步评估方案 2 跨资产 TSMOM+VolTarget 解决大熊市尾部）。',
    source:
      'docs/research/2026-12-19-fq-us-beta-trend-s1-prereg.md | docs/research/2026-12-19-fq-us-beta-trend-s1-report.md | docs/research/2026-12-19-fq-us-beta-trend-s1-results.json',
  },
  {
    id: 'fq-us-live-vs-qlib-2018-2026h1-2026-12-19',
    date: '2026-12-19',
    title: '美股线上实盘基线（mom_ls_invvol_v1）vs Qlib 多因子模拟盘（base_180）8.5 年同口径横评（fq_us K=46-47）',
    domain: '美股 | fq_us | S1 实盘选型（K=46, 47）',
    verdict: 'none',
    verdictText:
      'Qlib base_180 相对线上实盘 2/2 fail（LIVE_EXACT +84.47% / SR 0.668 / DD -22.12% 全面碾压 H1 +8.05% / SR 0.145 / DD -51.59% 与 H2 -10.14% / SR -0.172, z=-2.26）；标普 500 宽池同样大幅胜出；维持实盘 mom_ls_invvol_v1 不变',
    idea: '按用户明确要求（“以后基线全部以线上实盘的策略为准”，已固化至 AGENTS.md），在完全相同的 2018-01-02..2026-06-08 窗口（2,119 交易日，holdout 2026-06-18+ 严格密封）、相同标的池、相同成本（5bp/3bp, next_open）与 NautilusTrader 1.222.0 引擎下，直接横评线上实盘（因子量化-美股（实盘）03e23a06: mom_ls_invvol_v1, 20td 调仓, ±20% 止损, drawdown_scale=true）与模拟盘候选（base_180: ON/ID+risk4, h=5, MVO），并配齐关 DD 缩放纯信号对照、去 MVO InvVol 对照、50/50 混搭、标普 500 宽池低幸存者偏差复检与 20 轮随机对照。',
    bullets: [
      '线上实盘基线全面完胜（H1/H2 双双 fail）：LIVE_EXACT +84.47% / SR 0.668 / DD -22.12%（90 池对账 +100.13% / SR 0.723），显著击败 H1_QLIB_PAPER_EXACT（+8.05% / SR 0.145 / DD -51.59%，-2.04 bps/d, z=-0.68, 2/8 折）及匹配风控后的 H2_QLIB_MATCHED_RISK（-10.14% / SR -0.172 / DD -30.19%，-3.59 bps/d, z=-2.26, 95% CI [-6.71,-0.47], 安慰剂 p=0.1905）。',
      '关掉回撤缩放与去掉 MVO 差异后差距更大：LIVE_NO_DD +166.56% / SR 0.766 / DD -27.78%（换手 0.073），vs QLIB_MVO_NO_DD -10.42% / SR 0.030 / DD -59.18%（-4.97 bps/d），vs QLIB_INVVOL_NO_DD -6.22% / SR 0.015（换手 0.676 为实盘 9 倍！）。',
      '低幸存者偏差标普 500 宽池（541 只股票）方向完全一致：LIVE_BROAD_NO_DD +9.01% / SR 0.154 / DD -27.61%（开 DD -0.69% / SR 0.020），vs QLIB_BROAD_INVVOL_NO_DD -47.10% / SR -0.537 / DD -59.83%（换手 0.825 吞噬微弱截面 IC）。',
      '相关性与混搭诊断：虽然日收益相关性低（+0.13~+0.17），但因 Qlib 腿长期偏弱，50/50 混搭（+30.64% / SR 0.477）仍远差于纯实盘（+84.47% / SR 0.668）；同期 SPY 买入持有为 +212.48% / SR 0.802 / DD -33.72%，提示 bStock 池存在显著幸存者/赢家选股偏差。',
    ],
    table: {
      head: ['策略 / 口径', '累计收益', '年化 / 波动', 'Sharpe', 'MaxDD', '均换手', '配对 vs 实盘 (z_w)'],
      rows: [
        ['LIVE_EXACT (实盘 mom28 + DD缩放)', '+84.47%', '+7.54% / 11.94%', '0.668', '-22.12%', '0.073', 'LIVE BASELINE'],
        ['LIVE_NO_DD (实盘 mom28 关DD)', '+166.56%', '+12.34% / 17.10%', '0.766', '-27.78%', '0.073', '纯信号对照'],
        ['H1 QLIB_PAPER (base_180 MVO)', '+8.05%', '+0.92% / 19.58%', '0.145', '-51.59%', '0.090', '-2.04 (z=-0.68) fail'],
        ['H2 QLIB_MATCHED (匹配实盘风控)', '-10.14%', '-1.26% / 6.25%', '-0.172', '-30.19%', '0.090', '-3.59 (z=-2.26) fail'],
        ['QLIB_MVO_NO_DD (关DD)', '-10.42%', '-1.30% / 19.44%', '0.030', '-59.18%', '0.090', '-4.97 (z=-1.51) vs NO_DD'],
        ['QLIB_INVVOL_NO_DD (去MVO)', '-6.22%', '-0.76% / 13.91%', '0.015', '-33.21%', '0.676', '-5.12 (z=-1.85) vs NO_DD'],
        ['LIVE_BROAD_NO_DD (S&P500 541)', '+9.01%', '+1.03% / 9.81%', '0.154', '-27.61%', '0.074', '宽池基准'],
        ['QLIB_BROAD_INVVOL_NO_DD', '-47.10%', '-7.28% / 12.59%', '-0.537', '-59.83%', '0.825', '-3.28 (z=-1.48) vs 宽池'],
        ['SPY Buy & Hold (同期参考)', '+212.48%', '—', '0.802', '-33.72%', '—', '市场基准'],
      ],
    },
    conclusion:
      '结论明确：当前线上实盘继续跑 mom_ls_invvol_v1 是正确的，绝不切换到 Qlib base_180，也不做 50/50 混搭。后续所有美股改进实验均以 mom_ls_invvol_v1（LIVE_EXACT）为默认基线，并已缓存 base_180 8.5 年 OOS 分数供离线复用。正式交易配置零改动。',
    source:
      'docs/research/2026-12-19-fq-us-live-vs-qlib-prereg.md | docs/research/2026-12-19-fq-us-live-vs-qlib-report.md | docs/research/2026-12-19-fq-us-live-vs-qlib-results.json',
  },
  {
    id: 'us-sue4-walkforward-2018-2026h1-2026-12-18',
    date: '2026-12-18',
    title: '美股 us_sue4 2018–2026H1 8 折年度滚动 Walk-Forward 复检（fq_us K=44）',
    domain: '美股 | fq_us | S1 Walk-Forward（K=44）',
    verdict: 'none',
    verdictText:
      'fail（8.5 年拼接 MVO +11.21%→+7.20%, SR 0.162→0.140, MaxDD -50.59%→-58.59%, -0.17 bps/d z=-0.17, 仅 2/8 折 MVO 超额为正；2025–2026H1 单年亮眼未能跨周期泛化）',
    idea: '针对单年 val 中 AP-US1 (us_sue4) 全指标正改善但 z=+1.01 检验功效不足的问题，在冻结预注册 PREREG_SHA256 5f4fa46e... 下将验证窗口扩展 8.5 倍至 2018-01-02..2026-06-08（2,119 交易日、424 次周调仓，holdout 2026-06-18+ 严格密封），通过 NAS MariaDB us_daily 补齐 2014–2020 SPY 与可交易标的，按 8 个无重叠年度滚动折（每折严格前 3 年训练 + 5 日隔离期）对比 base_180（ON/ID+risk4）与 sue4_184，并在 NautilusTrader 1.222.0 上跑完整 8.5 年 MVO（含 20 轮随机对照）与 InvVol 诊断。',
    bullets: [
      '8.5 年全周期结论（fail）：虽然 Broad RankIC 均值略升（+0.00365→+0.00454，5/8 折改善），但落到真实可交易组合后全线退化——MVO 累计收益由 +11.21% 降至 +7.20%（SR 0.162→0.140，MaxDD -50.59%→-58.59%，配对 -0.17 bps/d, z=-0.17），InvVol 诊断同步恶化（-4.65%→-9.38%，SR 0.030→-0.015，-0.25 bps/d）。',
      '跨周期一致性证伪：8 折中仅 2/8 折（2020 与 2025-2026H1）MVO 配对超额为正，其余 6 年（2018/2019/2021/2022/2023/2024）全为负；无论 2022 前（-0.33 bps/d）还是 2022 后（-0.11 bps/d）均无正超额，证实单年 S1 中 us_sue4 的亮眼表现属于 2025–2026H1 特定高离散年份的阶段性效应，不能跨周期泛化。',
      '顺带暴露的重要基线现实（高价值风控提醒）：即便不含 SUE4，现行 base_180（ON/ID+risk4）在 2018–2026H1 全 8.5 年的滚动 OOS MVO 仅 +11.21%（SR 0.162，MaxDD -50.59%），盈利高度集中于 2021（+19.15%）与 2025-2026H1（+47.05%），而在 2018（-17.78%）、2019（-12.51%）、2023（-20.29%）均出现明显回撤——说明单年 SR 2.2+ 不可外推为长期稳态夏普，实盘必须严守仓位与回撤风控。',
    ],
    table: {
      head: ['折 / 区间', 'Base→SUE4 Broad IC', 'Base→SUE4 Trad IC', 'Base→SUE4 MVO Ret', 'Base→SUE4 MVO SR', '配对 bps/d (z_w)'],
      rows: [
        ['全 8.5 年 MVO (2018–2026H1)', '+0.00365→+0.00454', '-0.00212→-0.00106', '+11.21%→+7.20%', '0.162→0.140', '-0.17 (z=-0.17)'],
        ['2018', '+0.0105→+0.0089', '-0.0054→+0.0033', '-17.78%→-19.20%', '-1.579→-1.765', '-0.71 (z=-0.36)'],
        ['2019', '+0.0179→+0.0195', '-0.0166→-0.0209', '-12.51%→-13.51%', '-1.352→-1.437', '-0.45 (z=-0.25)'],
        ['2020', '+0.0074→+0.0087', '-0.0124→-0.0141', '+0.29%→+2.49%', '0.103→0.228', '+0.87 (z=+0.42)'],
        ['2021', '+0.0028→+0.0025', '+0.0063→+0.0046', '+19.15%→+16.03%', '1.207→1.048', '-1.07 (z=-0.46)'],
        ['2022', '-0.0132→-0.0128', '-0.0015→-0.0021', '+1.36%→+0.25%', '0.168→0.113', '-0.47 (z=-0.17)'],
        ['2023', '-0.0031→-0.0020', '-0.0264→-0.0246', '-20.29%→-24.49%', '-1.097→-1.486', '-2.26 (z=-0.77)'],
        ['2024', '-0.0163→-0.0163', '+0.0075→+0.0076', '+8.02%→+2.86%', '0.426→0.241', '-1.89 (z=-0.69)'],
        ['2025-2026H1', '+0.0232→+0.0278', '+0.0315→+0.0377', '+47.05%→+62.21%', '1.200→1.449', '+2.81 (z=+0.72)'],
      ],
    },
    conclusion:
      '8.5 年多周期 Walk-Forward 严格判 fail（仅 2/8 折 MVO 为正），成功避免了对 2025–2026H1 单年行情的过拟合。保持 DEFAULT_AP_EVENTS["us"]=False，不接入每晚生产打分，正式交易配置零改动。同时本轮 8.5 年基线透视表明，5 日截面线性模型在 2018–2026 存在显著年份周期性，后续研究应优先引入多年 Walk-Forward 作为所有美股 S1 变更的标准验真门槛。',
    source:
      'docs/research/2026-12-18-us-sue4-walkforward-prereg.md | docs/research/2026-12-18-us-sue4-walkforward-report.md | docs/research/2026-12-18-us-sue4-walkforward-results.json',
  },
  {
    id: 'alphapilot-orthogonal-s1-2026-12-18',
    date: '2026-12-18',
    title: 'AlphaPilot 正交数据集 S1 验证：美股财报超预期/内部人事件（fq_us K=42-43）与加密 OI/现期流量（fq_crypto K=47-48）',
    domain: '美股 & 加密 | fq_us K=42-43 / fq_crypto K=47-48 | S1',
    verdict: 'partial',
    verdictText:
      '美股 AP-US1 (us_sue4) 全指标正改善但 z=+1.01 判 partial（IC 0.0186→0.0217, MVO +79.70%→+92.89%, SR 2.220→2.484, DD -19.05%→-14.37%, p=0.0476）| AP-US2 partial（稀释 SUE）| 加密 OI/Spot 2/2 fail',
    idea: '通过已授权的 AlphaPilot MCP data_urls 免费下载（0 积分消耗）美股 PIT 事件表（events/1d/us 2015–2026、earnings/us、index_members/us，498/498 us_broad 全覆盖，实测按 release_date+1d UTC 00:00 打戳）及加密 6 年小时级持仓量与现货表（oi/1h/crypto 77 个月、spot/1h/crypto 60 个月，聚合为严格因果日频并修正 1000PEPE/1000SHIB 千倍合约缩放）。在冻结预注册 PREREG_SHA256 b95f477a... 下统一走 NautilusTrader 1.222.0 + 20 轮随机对照（holdout 严格密封）检验 4 组假设。',
    bullets: [
      '美股 AP-US1 (us_sue4，fq_us K=42，180→184f，partial)：仅加 4 维盈利超预期与 PEAD 衰减特征，在 MVO 与 InvVol 双组合及双 IC 上全线改善——val_neutral RankIC +0.0186→+0.0217（+16.7%）、val_tradable IC +0.04087→+0.04347；MVO 收益 +79.70%→+92.89%（+13.19 pp）、Sharpe 2.220→2.484、MaxDD 由 -19.05% 收窄至 -14.37%（-4.68 pp）、击败 20/20 随机对照（p=0.0476）；InvVol 诊断同步升至 +60.12% / SR 2.893 / DD -7.83%。唯一未达 screen_pass 的条件为 49 周配对 z_week=+1.01 < 1.65，严格按预注册判 partial。',
      '美股 AP-US2 (us_events7，fq_us K=43，180→187f，partial)：在 SUE4 基础上叠加 90 天内部人买卖与股息率后，截面 IC 反而由 +0.0217 稀释至 +0.0120，MVO 收益回落至 +85.93%（SR 2.293, DD -16.34%, z=+0.57），说明真正有效的是纯盈利预期差（SUE/PEAD），而非静态内部人/股息比率。',
      '美股幸存者偏差诊断（index_members/us，非 K 诊断）：val 期间活跃的 526 只 S&P 500 成分股中，本地面板覆盖 490 只（93.2%），缺失 36 只退市/被收购或调出标的（如 ANSS-202507、HES、ENPH、EPAM 等），存在约 6.8% 的历史成分缺口。',
      '加密 AP-CR1 (crypto_oi7，fq_crypto K=47，fail) 与 AP-CR2 (crypto_oi_spot11，fq_crypto K=48，fail)：线性接入 OI 变化、大户/散户多空比背离及现期基差/现货主买后，RankIC 分别降至 +0.0182 / +0.0210，OOS 净收益由 -20.20% 恶化至 -27.38% / -25.21%（z=-0.96 / -0.59），双双明确判 fail。',
    ],
    table: {
      head: ['试验 / 基线', '新增特征', 'val_neutral IC', 'NT Ret / SR / DD', '配对 vs 基线', '安慰剂 p', '结论'],
      rows: [
        ['US Base (ON/ID+risk4, MVO)', '0 (180f)', '+0.0186', '+79.70% / 2.220 / -19.05%', 'baseline', '-', '基线'],
        ['AP-US1 (us_sue4: SUE/PEAD)', '+4 (184f)', '+0.0217', '+92.89% / 2.484 / -14.37%', '+2.82 bps/d (z=+1.01)', '0.0476', 'partial'],
        ['AP-US2 (us_events7: +Insider/Div)', '+7 (187f)', '+0.0120', '+85.93% / 2.293 / -16.34%', '+1.44 bps/d (z=+0.57)', '0.0476', 'partial'],
        ['Crypto Base (OHLCV+Fund/Prem)', '0 (164f)', '+0.0224', '-20.20% / -1.397 / -', 'baseline', '-', '基线'],
        ['AP-CR1 (crypto_oi7: OI+多空比)', '+7 (171f)', '+0.0182', '-27.38% / -2.079 / -32.46%', '-2.64 bps/d (z=-0.96)', '0.5238', 'fail'],
        ['AP-CR2 (crypto_oi_spot11: +现货)', '+11 (175f)', '+0.0210', '-25.21% / -1.829 / -31.09%', '-1.80 bps/d (z=-0.59)', '0.4286', 'fail'],
      ],
    },
    conclusion:
      'AlphaPilot 美股盈利超预期/PEAD（us_sue4）是本次最有价值的正交增量（全指标同步改善且同时在 MVO 与 InvVol 生效），但因 1 年窗口配对 z=+1.01 未过 1.65 硬门槛，按纪律保持 DEFAULT_AP_EVENTS["us"]=False；后续可用 2018–2026 多年滚动窗口复检 SUE4 稳健性或纳入美股 S2 模拟对照。加密 OI/多空比/现期流量在线性截面模型下明确 fail，保持 DEFAULT_AP_CRYPTO["crypto"]=False，不投入进一步复杂化。正式交易配置零改动。',
    source:
      'docs/research/2026-12-18-alphapilot-orthogonal-s1-prereg.md | docs/research/2026-12-18-alphapilot-orthogonal-s1-report.md | docs/research/2026-12-18-alphapilot-orthogonal-s1-results.json',
  },
  {
    id: 'crypto-microstructure-s1-2026-12-17',
    date: '2026-12-17',
    title: '加密主动买入量与成交笔数微结构特征 S1 消融（micro12 / ofi7 / activity5，fq_crypto K=43-45）',
    domain: '加密 | fq_crypto | S1（K=43, 44, 45）',
    verdict: 'partial',
    verdictText:
      '3/3 partial（全部显著减亏，H2 ofi7 减亏 +10.83 pp、SR -1.190→-0.372、+3.39 bps/d z=+1.62，但绝对收益仍负且未过安慰剂 p=0.476）',
    idea: '审计 AlphaPilot 数据目录后发现本地 NAS MariaDB crypto_klines 已存有 100/100 加密标的 2020-01 至 2026-11-18 的 taker_buy_volume、taker_buy_quote_volume 与 trade_count（99.67% 非零覆盖），但此前未接入 Qlib 特征集。在冻结预注册 PREREG_SHA256 abfaa34a... 下构造 12 维严格因果微结构特征并分 3 组消融：H1 micro12（全部 12 维）、H2 ofi7（7 维主动买入不平衡/主买占比/量价相关性）、H3 activity5（5 维成交笔数与笔均成交额变化），统一走 NautilusTrader 1.222.0（h=3, InvVol+20% 止损, 5bp/3bp + 历史资金费, holdout 密封）+ 20 轮随机对照。',
    bullets: [
      '工程落地：新增 scripts/factor_mining/microstructure_data.py 从 NAS 导出 100 标的（135,358 行）至 data/factor_mining/crypto/alt_daily/；qlib_kernel.py 新增 compute_crypto_microstructure_features 与 --include-microstructure 开关，因果单测 2/2 通过。',
      'H2 ofi7（fq_crypto K=44，+7f，partial）：OOS 净收益由基线 -16.92% 显著收窄至 -6.09%（+10.83 pp），Sharpe 由 -1.190 升至 -0.372，MaxDD 收窄至 -12.68%，配对超额 +3.39 bps/d（z_week=+1.62，贴近 1.65 门槛），但 val_neutral RankIC 略降（0.0234→0.0225）且绝对收益仍为负、未击败随机对照（placebo_p=0.4762）。',
      'H1 micro12（K=43，+12f，partial）与 H3 activity5（K=45，+5f，partial）：均略提 RankIC（0.0234→0.0239）并改善收益（-10.53% / -12.12%），但均未达 screen_pass。',
    ],
    table: {
      head: ['试验 / 基线', '新增特征', 'val_neutral IC', 'NT Ret / SR / DD', '配对 vs 基线', '安慰剂 p', '结论'],
      rows: [
        ['Base (OHLCV + Funding/Prem)', '0', '+0.0234', '-16.92% / -1.190 / -', 'baseline', '-', '基线'],
        ['H1 (micro12: 全部微结构)', '+12', '+0.0239', '-10.53% / -0.704 / -17.98%', '+2.05 bps/d (z=+0.97)', '0.5714', 'partial'],
        ['H2 (ofi7: 主动买流不平衡)', '+7', '+0.0225', '-6.09% / -0.372 / -12.68%', '+3.39 bps/d (z=+1.62)', '0.4762', 'partial'],
        ['H3 (activity5: 笔数/笔均额)', '+5', '+0.0239', '-12.12% / -0.837 / -15.20%', '+1.55 bps/d (z=+1.12)', '0.5714', 'partial'],
      ],
    },
    conclusion:
      '主动买流不平衡（ofi7）在 2025-06..2026-06 加密验证期相对纯价量基线减亏超 10 个百分点，说明微结构订单流有真实增量信息；但仅靠日频 K 线衍生微结构仍不足以将加密截面策略扭负为正（未过安慰剂检验），故维持 DEFAULT_CRYPTO_MICROSTRUCTURE["crypto"]=False，不改动生产配置。下一步真正正交的高价值缺口在于长期 OI/大户多空比（oi/1h/crypto）与现货/永续流量差（spot/1h/crypto）。',
    source:
      'docs/research/2026-12-17-crypto-microstructure-prereg.md | docs/research/2026-12-17-crypto-microstructure-report.md | docs/research/2026-12-17-crypto-microstructure-results.json',
  },
  {
    id: 'us-macro-subset-ablation-s1-2026-12-15',
    date: '2026-12-15',
    title: '美股日频高信噪比宏观子集消融 S1 检验（rates4 / risk4 / core6，fq_us K=36-38）',
    domain: '美股 | fq_us | S1（K=36, 37, 38）',
    verdict: 'adopted',
    verdictText:
      'A2 risk4（VIX Beta/Shock5 + 信用/美元 Beta，180f）通过 screen_pass（MVO +52.09% / SR 1.691 / DD -14.95%, +3.44 bps/d z=+1.70, p=0.0476）| A3 core6 partial | A1 rates4 fail',
    idea: '针对前日 20 维全量宏观特征稀释 Ridge 截面 IC 的问题，在冻结预注册 PREREG_SHA256 7833f940... 下剔除月/周低频阶梯交互项与共线利率项，对比 3 组纯日频高信噪比子集：A1 rates4（10Y/2Y 利率 Beta 与 Shock）、A2 risk4（VIX Beta/Shock5 + HYG/LQD 信用利差 Beta + UUP 美元 Beta）、A3 core6（6 维跨资产核心），统一在 NautilusTrader 1.222.0 + Convex MVO（next_open, 5bp/3bp, holdout 密封）+ 20 轮随机对照下配对检验。',
    bullets: [
      'A2 risk4（fq_us K=37，176->180f，screen_pass）：val_neutral RankIC 由 0.01868 升至 0.01971（+5.5%）；MVO 净收益由 +39.62% 跃升至 +52.09%，Sharpe 由 1.377 升至 1.691（+0.314），MaxDD 由 -16.14% 改善至 -14.95%，配对超额 +3.44 bps/d（z_week=+1.70 >= 1.65），击败 20/20 随机对照（placebo_p=0.0476），全部指标通过 S1 准入。',
      'A3 core6（fq_us K=38，176->182f，partial）：叠加 RATE10/OIL 后 MVO 仍改善至 +48.45% / SR 1.575 / DD -15.49%（+2.52 bps/d, z=+0.78, p=0.0476），但 val_neutral IC 略降至 0.01740，证实加入利率与原油稀释了 risk4 的纯净信号。',
      'A1 rates4（fq_us K=36，176->180f，fail）：纯美债利率 4 维在 MVO 上退化（+33.02% / SR 1.178 / DD -18.60%, -1.88 bps/d, z=-0.45, val_neutral IC 0.01431）；诊断注记：无 MVO 的 InvVol 组合上 A1 反而较高（+58.36% / SR 1.685），而 A2 为 +37.47% / SR 1.251，说明 risk4 的优势高度依赖低换手 MVO 风险优化器。',
    ],
    table: {
      head: ['试验 / 基线', '特征数', 'val_neutral / tradable IC', 'MVO Ret / SR / DD', '配对 vs 基线', '安慰剂 p', '结论'],
      rows: [
        ['Base (ON/ID + MVO)', '176', '0.01868 / 0.04362', '+39.62% / 1.377 / -16.14%', 'baseline', '-', '基线'],
        ['A1 (rates4: 10Y/2Y)', '180', '0.01431 / 0.03922', '+33.02% / 1.178 / -18.60%', '-1.88 bps/d (z=-0.45)', '0.0952', 'fail'],
        ['A2 (risk4: VIX/Credit/DXY)', '180', '0.01971 / 0.04233', '+52.09% / 1.691 / -14.95%', '+3.44 bps/d (z=+1.70)', '0.0476', 'screen_pass'],
        ['A3 (core6: 跨资产6维)', '182', '0.01740 / 0.04111', '+48.45% / 1.575 / -15.49%', '+2.52 bps/d (z=+0.78)', '0.0476', 'partial'],
      ],
    },
    conclusion:
      '剔除低频月度宏观与共线利率后，4 维纯日频风险/信用/美元子集 A2 (risk4) 以显著超额与更低回撤通过 S1（screen_pass）。已将 qlib_kernel.py 美股默认配置更新为 DEFAULT_US_MACRO["us"]=True、DEFAULT_US_MACRO_SUBSET="risk4"（仅影响每晚 Qlib 离线打分，正式交易配置零改动）；下一步可推进 S2 在线配对模拟观测。',
    source:
      'docs/research/2026-12-15-us-macro-subset-ablation-prereg.md | docs/research/2026-12-15-us-macro-subset-ablation-report.md | docs/research/2026-12-15-us-macro-subset-ablation-results.json',
  },
  {
    id: 'us-macro-features-s1-2026-12-14',
    date: '2026-12-14',
    title: '美股宏观与跨资产因子（加息/美债/就业/失业/VIX/信用/美元/原油/黄金）+ 宏观压力缩放 S1 检验（fq_us K=34-35）',
    domain: '美股 | fq_us | S1（K=34, 35）',
    verdict: 'partial',
    verdictText:
      'H1 partial（MVO +42.66% / SR 1.407 vs 基线 +39.85% / SR 1.383, placebo p=0.0476, 但 RankIC 稀释 0.01867->0.01637 且 z=+0.15）| H2 fail（压力缩放无增益）',
    idea: '为每日美股因子挖掘接入 18 个严格 PIT 发布日滞后对齐的宏观与跨资产序列（FRED: DFF/DGS2/DGS10/T10Y2Y/DFII10/T10YIE/VIXCLS/BAMLH0A0HYM2/UNRATE/EMRATIO/PAYEMS/ICSA/CPIAUCSL；Yahoo: UUP/HYG/LQD/WTI/GOLD），在冻结预注册 PREREG_SHA256 cb639eb4... 下检验两条机制：H1 构造 20 个“个股×宏观”滚动 Beta 与状态交互特征（176->196f）接入 Qlib LinearModel；H2 构造因果宏观压力仓位缩放器叠加于 C_onid_mvo。全部走 NautilusTrader 1.222.0（next_open, 5bp/3bp, holdout 严格密封）+ 各 20 轮随机对照。',
    bullets: [
      '工程落地：新增 scripts/factor_mining/macro_data.py（支持日频 FRED +1d、周度 ICSA +6d、月度就业次月 ≥10 日、月度 CPI 次月 ≥18 日的严格 PIT 因果对齐），已接入 run_nightly.sh 每晚自动刷新至 data/factor_mining/us/macro/；qlib_kernel.py 新增 compute_us_macro_features（20 维）与 --include-macro 开关，因果单测全部通过。',
      'H1 20 维宏观敏感度/交互特征（fq_us K=34）：在 MVO 组合上净收益由 +39.85% 升至 +42.66%、Sharpe 由 1.383 升至 1.407（配对 +0.93 bps/d, z=+0.15），InvVol 诊断同样微升（+46.15% -> +49.94%, SR 1.442 -> 1.458, DD -15.39% -> -14.93%），并击败 20/20 随机对照（placebo_p=0.0476）。但一次性加入 20 维特征略稀释 Ridge 截面 RankIC（val_neutral 0.01867 -> 0.01637, val_tradable 0.04358 -> 0.03638）且 MVO MaxDD 略加深（-16.07% -> -20.26%），未达 z>=1.65 门槛，严格判 partial。',
      'H2 因果宏观压力缩放器（fq_us K=35）：2025-06..2026-06 验证期仅 10.2% 调仓日触发轻度缩仓（均值 0.991），叠加后组合曲线与基线完全持平（+39.85% / SR 1.383, placebo_p=1.0），判 fail。',
    ],
    table: {
      head: ['试验 / 基线', '特征数', 'val_neutral / tradable IC', 'MVO Ret / SR / DD', '配对 vs 基线', '安慰剂 p', '结论'],
      rows: [
        ['Base (ON/ID + MVO)', '176', '0.01867 / 0.04358', '+39.85% / 1.383 / -16.07%', 'baseline', '-', '基线'],
        ['H1 (+20 宏观特征 + MVO)', '196', '0.01637 / 0.03638', '+42.66% / 1.407 / -20.26%', '+0.93 bps/d (z=+0.15)', '0.0476', 'partial'],
        ['H2 (Base + 压力缩放)', '176', '0.01867 / 0.04358', '+39.85% / 1.383 / -16.07%', '+0.00 bps/d (z=n/a)', '1.0000', 'fail'],
      ],
    },
    conclusion:
      '美股宏观与跨资产 PIT 数据管道及 20 维特征已完成工程落地并接入每晚自动拉取；因 H1 判 partial、H2 判 fail，生产 Qlib 维持默认 DEFAULT_US_MACRO["us"]=False（支持 --include-macro 按需启用），正式交易配置零改动。后续可针对高信噪比子集（如仅日频利率/VIX/信用 Beta 6–8 维）或拉长含加息周期的验证窗口做精简消融。',
    source:
      'docs/research/2026-12-14-us-macro-features-prereg.md | docs/research/2026-12-14-us-macro-features-report.md | docs/research/2026-12-14-us-macro-features-results.json',
  },
  {
    id: 'crypto-ema6-60-cta-s1-2026-12-12',
    date: '2026-12-12',
    title: '独立双向 EMA6/EMA60 CTA 策略 2021–2026 全周期 + 20% 波动率目标 S1 检验（fq_crypto K=39-40）',
    domain: '加密 | fq_crypto | S1（K=39, 40）',
    verdict: 'partial',
    verdictText:
      '2/2 partial（强趋势 convexity 但年度波动显著）| 6 年 H2 Vol20 +278.1% (SR 1.004, PRE_VAL 安慰剂 p=0.0476) | H1 1.0x +616.9% (DD -69.75%)',
    idea: '基于上一轮 D2 诊断表现，在冻结预注册 PREREG_SHA256 e8fbb96f... 下对 10 大主流永续合约双向 EMA6/EMA60 CTA（H1 1.0x 原版 vs H2 因果 20% 年化波动率目标缩放 [0.25x..1.0x]）开展未检验过的 4.4 年历史盲测（PRE_VAL 2021-01..2025-05）、VAL（2025-05..2026-05）、HOLDOUT（2026-05..2026-12）与 2021–2026 逐年拆解，全部走 NautilusTrader 1.222.0 + 5bp/3bp + 历史资金费 + PRE_VAL/VAL 各 20 次循环移位独立安慰剂。',
    bullets: [
      'H1 双向 EMA6/60 CTA 1.0x（fq_crypto K=39）：6 年全样本（2021-01..2026-12）累计 +616.92%（SR 0.853, MaxDD -69.75%）；PRE_VAL +290.47% (SR 0.806)、VAL +16.52% (SR 0.562)、HOLDOUT +65.24% (SR 2.230, MaxDD -13.77%)。但逐年拆解显示利润高度集中于单边大年（2021 +448.3%, 2026 +68.1%），2022–2025 连续四年近乎横盘磨耗（-16.9% / -2.1% / +0.5% / -4.9%），且独立安慰剂 PRE_VAL p=0.1429、VAL p=0.1905，判 partial。',
      'H2 因果 20% 年化波动率目标版（fq_crypto K=40）：6 年 Sharpe 升至 1.004（+278.09%）、MaxDD 减半至 -38.70%，其中盲测 PRE_VAL 达 +171.28% (SR 0.994) 且击败 20/20 随机移位（placebo_p=0.0476），并在 2024 年赚 +24.0%（vs H1 +0.5%）；但 VAL 受缩仓影响仅 +3.33%（SR 0.260, p=0.2857），HOLDOUT 再反弹至 +38.05%（SR 2.276, MaxDD -12.75%），按预注册双门控门槛严格判 partial。',
      '组合协同：6 年期间与现行截面基线 B_cs_ls（PRE_VAL -8.67% / VAL +2.15% / HOLDOUT -21.36%）近乎独立，50/50 融合将 PRE_VAL Sharpe 由 0.048 推至 0.732 (H1) / 0.688 (H2)。当前暂不自动写库上线，先呈交模拟盘观测确认。',
    ],
    table: {
      head: ['策略 / 对照', 'K', 'PRE_VAL 4.4y (Ret / SR / DD)', 'VAL 1y (Ret / SR / DD)', 'HOLDOUT 6m (Ret / SR / DD)', '安慰剂 p (PRE / VAL)', '结论'],
      rows: [
        ['B_cs_ls 线上截面基线', '-', '-8.67% / 0.048 / -53.31%', '+2.15% / 0.208 / -15.69%', '-21.36% / -1.923 / -21.36%', '-', '基线'],
        ['EW10_BH 等权持有 10 主流', '-', '+1018.64% / 1.095 / -74.40%', '-50.27% / -0.810 / -68.58%', '-29.04% / -0.920 / -49.20%', '-', '基准对照'],
        ['H1 EMA6/60 CTA (1.0x)', '39', '+290.47% / 0.806 / -69.75%', '+16.52% / 0.562 / -31.73%', '+65.24% / 2.230 / -13.77%', '0.1429 / 0.1905', 'partial'],
        ['H2 EMA6/60 Vol20 目标', '40', '+171.28% / 0.994 / -38.70%', '+3.33% / 0.260 / -17.32%', '+38.05% / 2.276 / -12.75%', '0.0476 / 0.2857', 'partial'],
      ],
    },
    conclusion:
      '双向 EMA6/60 CTA 在 2021 与 2026 大趋势期与熊市暴跌中显著跑赢 B&H 与现行截面策略，H2 Vol20 显著压低全周期回撤并通过 4.4 年 blind PRE_VAL 安慰剂（p=0.0476），但震荡年份仍存在 1–3 年横盘/回撤。两项均判 partial；按用户确认于同日为 H2 Vol20 新增每晚脚本导出 quant_targets_ema_cta.json 及独立纯虚拟盘观测交易员（因子量化-加密-EMA6_60-Vol20（模拟），已创建为停止状态、零实盘改动）。',
    source:
      'docs/research/2026-12-12-crypto-ema6-60-cta-s1-prereg.md | docs/research/2026-12-12-crypto-ema6-60-cta-report.md | docs/research/2026-12-12-crypto-ema6-60-cta-results.json',
  },
  {
    id: 'crypto-weekend-gate-s1-2026-12-12',
    date: '2026-12-12',
    title: '加密截面基线 B_cs_ls 周末减仓/空仓门控 S1 证伪检验（fq_crypto K=37-38）',
    domain: '加密 | fq_crypto | S1（K=37, 38）',
    verdict: 'none',
    verdictText:
      '2/2 fail — 周末门控显著恶化 PRE_VAL 与 VAL 绩效（placebo p=0.62..0.76）| D1 周末流血随因子轮换消失，长期周末反为正贡献',
    idea: '针对上一轮 D1 诊断在单次 f_c97742fc 快照上观察到的“周末净亏”，按冻结预注册 PREREG_SHA256 d13ab35d... 在当前线上 h=3 因子（[f_25a5a0db, f_1f2a9b89]）上，精确对齐 NautilusTrader next_open 因果时序（Fri 收盘降仓对应 Sat 00:00 开盘、Sun 收盘恢复对应 Mon 00:00 开盘），检验周末 0% 空仓（H1）与 50% 减仓（H2）在未检 PRE_VAL（2022–2025）、VAL（2025–2026）与 HOLDOUT（2026）上的效果，并配全部 6 组非周末连续 2 日窗口 + 14 组随机 2 日/周等曝光安慰剂（N=20）。',
    bullets: [
      '分周日归因揭示历史反转：在长达 3 年的盲测 PRE_VAL（2022-05..2025-05, 1,089 日）上，B_cs_ls 工作日年化赔 -4.05 bps/d（累计 -31.04%, SR -0.545），而周末周六日反而赚 +5.97 bps/d（累计 +18.53%, SR +0.605, 胜率 55.31%）；在 VAL 上周末同样优于工作日（+2.34 vs +0.87 bps/d），仅 HOLDOUT（2026-05..12）周末亏 -19.57 bps/d（但工作日同样亏 -8.65 bps/d）。',
      'H1 周末 0% 空仓（fq_crypto K=37）：强行回避周末在 PRE_VAL 令净收益由 -18.27% 恶化至 -37.57%（SR -0.198 -> -0.726, -2.63 bps/d, z=-1.84），在 VAL 由 +2.15% 恶化至 -10.65%（SR 0.208 -> -0.484, -3.90 bps/d, z=-1.18），且把日均换手率从 0.041 推高至 0.317，在 20 次等曝光 2 日/周安慰剂中仅居 placebo_p=0.6190（劣于周四五降仓 shift_4_5 +0.270），严格判 fail。',
      'H2 周末 50% 减仓（fq_crypto K=38）：同样恶化 PRE_VAL（-18.27% -> -32.19%, z=-1.99）与 VAL（+2.15% -> -4.66%, SR -0.134, placebo_p=0.7619），甚至劣于静态全年 5/7 等比例降杠杆 B_static_5_7（VAL +2.61%, SR 0.242），严格判 fail。',
    ],
    table: {
      head: ['试验 / 基线', 'K', 'PRE_VAL 22-25 (Ret / SR)', 'VAL 25-26 (Ret / SR)', 'HOLDOUT 26 (Ret / SR)', '配对 VAL / 安慰剂 p', '结论'],
      rows: [
        ['B_cs_ls 线上基线', '-', '-18.27% / -0.198', '+2.15% / 0.208', '-21.36% / -1.923', 'baseline', '保留全天候'],
        ['B_static_5_7 (VAL 对照)', '-', '-', '+2.61% / 0.242', '-', '-0.22 bps/d (-0.15)', '诊断参考'],
        ['H1 周末 0% 空仓门控', '37', '-37.57% / -0.726', '-10.65% / -0.484', '-13.67% / -1.282', '-3.90 (-1.18) / p=0.619', 'fail'],
        ['H2 周末 50% 减仓门控', '38', '-32.19% / -0.534', '-4.66% / -0.134', '-20.28% / -1.994', '-2.05 (-1.04) / p=0.762', 'fail'],
      ],
    },
    conclusion:
      '彻底证伪“加密截面多空策略应该在周末减仓或空仓”。多周期样本证明先前 D1 仅是旧单因子与单段熊市的样本波动；加门控既丢掉长期周末正超额又制造大量周五/周日换手滑点。维持现有 7×24 全天候调度不变。',
    source:
      'docs/research/2026-12-12-crypto-weekend-gate-s1-prereg.md | docs/research/2026-12-12-crypto-weekend-gate-report.md | docs/research/2026-12-12-crypto-weekend-gate-results.json',
  },
  {
    id: 'crypto-multi-engine-weekend-s1-2026-12-12',
    date: '2026-12-12',
    title: '加密多引擎分散 + 双向 EMA6/60 CTA + 周末 38h 1h 均值回归 S1 检验（fq_crypto K=33-35）',
    domain: '加密 | fq_crypto | S1（K=33, 34, 35）',
    verdict: 'partial',
    verdictText:
      '3/3 partial（未达 z>=1.65 门槛）| H1 EMA6/60 双向 CTA 全区间翻正且过安慰剂 p=0.0476 | D1 暴露现有截面策略周末系统性流血',
    idea: '针对多引擎加密期权策略图中可迁移至永续合约的核心思路——（1）无相关低相关性多引擎组合分散；（2）双向 EMA6/60 中期趋势 CTA 替换已失效的纯多头 30d TSMOM（K=19）；（3）1h 级别周末 38h 均值回归（UTC 周六 00:00 入、周日 13:00 强制平仓）——按冻结预注册 PREREG_SHA256 ca768f78... 统一走 NautilusTrader 1.222.0 + QuantStats 0.0.86（next_open + 5bp/3bp + 历史资金费率 + Top10 1h NAS 实盘级滑点口径 + 20 次循环移位随机对照）开展配对 S1 检验（VAL 2025-05-30..2026-05-24，HO 2026-05-30..2026-11-17）。',
    bullets: [
      'H1（fq_crypto K=33，50% 截面多空 B_cs_ls + 50% 双向 EMA6/EMA60 CTA）：VAL 从 -35.40%（SR -2.082, MaxDD -42.02%）大幅收窄至 -10.30%（SR -0.261, MaxDD -25.34%），HO 从 +2.91%（SR 0.380, MaxDD -16.38%）跃升至 +21.99%（SR 1.759, Calmar 5.403, MaxDD -9.78%）；配对日差 VAL +9.62 bps/d（z_week=+1.428）、HO +10.16 bps/d（z_week=+1.110），击败 20/20 次循环移位安慰剂（placebo_p=0.0476），因 z_week 未达 1.65 判 partial。',
      'H2（fq_crypto K=34，50% B_cs_ls + 50% Weekend 38h 1h MR）：VAL -23.13%（SR -1.722, MaxDD -27.76%，+4.58 bps/d, z=+0.954）、HO +18.30%（SR 2.063, Calmar 9.518, MaxDD -4.53%，+7.89 bps/d, z=+1.212），但未能击败循环移位对照（placebo_p=0.6190），独立 Weekend 38h 在 VAL 为 -10.52%（SR -0.409）、HO +34.91%（SR 3.029），受市场微观结构切换影响大，判 partial。',
      'H3（fq_crypto K=35，0.40 B_cs_ls + 0.35 CTA + 0.25 Weekend 38h 三引擎融合）：VAL -10.81%（SR -0.445, MaxDD -20.88%，+9.02 bps/d, z=+1.397）、HO +24.57%（SR 2.348, Calmar 9.280, MaxDD -6.45%，+11.05 bps/d, z=+1.349），placebo_p=0.0952，判 partial。VAL 期间三引擎日收益相关系数仅 corr(B_cs_ls, CTA)=0.0977、corr(B_cs_ls, Weekend38h)=-0.0052、corr(CTA, Weekend38h)=0.1191。',
      '非 K 机制归因诊断（D1 / D2）：（a）独立双向 EMA6/60 CTA（D2）在 VAL（+16.52%, SR 0.562）与 HO（+41.13%, SR 1.911）双正；（b）现有截面基线 B_cs_ls 在周末系统性流血（D1）：VAL 周末 -16.05 bps/d（cum -15.74%, SR -1.838）vs 工作日 -9.78 bps/d；HO 工作日净赚 +14.97%（+12.25 bps/d, SR +1.546, 胜率 55.74%），周末净亏 -10.49%（-22.16 bps/d, SR -2.412, 胜率 38.78%）。',
    ],
    table: {
      head: ['试验 / 诊断引擎', 'K', 'VAL (Ret / SR / MaxDD)', 'HOLDOUT (Ret / SR / MaxDD)', '配对日差 VAL / HO (z)', '安慰剂 p', '结论'],
      rows: [
        ['B_cs_ls 截面基线', '-', '-35.40% / -2.082 / -42.02%', '+2.91% / 0.380 / -16.38%', 'baseline', '-', '基准'],
        ['H1 50% Base + 50% EMA6/60', '33', '-10.30% / -0.261 / -25.34%', '+21.99% / 1.759 / -9.78%', '+9.62 (+1.43) / +10.16 (+1.11)', '0.0476', 'partial'],
        ['H2 50% Base + 50% Weekend38h', '34', '-23.13% / -1.722 / -27.76%', '+18.30% / 2.063 / -4.53%', '+4.58 (+0.95) / +7.89 (+1.21)', '0.6190', 'partial'],
        ['H3 三引擎融合 (40/35/25)', '35', '-10.81% / -0.445 / -20.88%', '+24.57% / 2.348 / -6.45%', '+9.02 (+1.40) / +11.05 (+1.35)', '0.0952', 'partial'],
        ['D2 独立 EMA6/60 CTA (诊断)', '-', '+16.52% / 0.562 / -31.73%', '+41.13% / 1.911 / -13.77%', '独立非基线', '-', '强候选信号'],
        ['D3 独立 Weekend 38h 1h (诊断)', '-', '-10.52% / -0.408 / -25.44%', '+34.91% / 3.029 / -6.61%', '独立非基线', '-', '结构切换敏感'],
      ],
    },
    conclusion:
      '三项预注册试验均严格记为 partial，暂不动线上与模拟配置。验证最有价值的两点后续路径：（1）独立双向 EMA6/60 趋势引擎（VAL +16.52% / HO +41.13%，零相关 r=0.098 且 placebo_p=0.0476）可单独预注册立项或作模拟候选；（2）D1 发现 B_cs_ls 在周六日持续亏损，下一步应优先以单独预注册检验“截面策略周末降杠杆/避险门控”。',
    source:
      'docs/research/2026-12-12-crypto-multi-engine-weekend-s1-prereg.md | docs/research/2026-12-12-crypto-multi-engine-weekend-report.md | docs/research/2026-12-12-crypto-multi-engine-weekend-results.json',
  },
  {
    id: 'us-onid-convex-mvo-s1-2026-12-09',
    date: '2026-12-09',
    title: '美股 Qlib 隔夜/日内收益拆解 + 凸优化 Beta 中性 L1 换手组合联合 S1 检验（fq_us K=29）',
    domain: '美股 | fq_us | S1（K=29）',
    verdict: 'adopted',
    verdictText: 'screen_pass — 净收益 +7.90%→+50.74%，Sharpe 0.528→1.657，换手率 -85.7%，z=+1.72，p=0.0476（已接入模拟候选）',
    idea: '将 P1-H1（Alpha158 叠加 18 个严格因果隔夜/日内收益拆解特征，158→176 维）与 P0-H2（基于 cvxpy/SLSQP 的单因子+特异方差风险模型、|β^T w|<=0.05 Beta 中性与 L1 换手惩罚 λ=1.0, γ=0.25）按固定参数组合（零调参），在冻结预注册 PREREG_SHA256 9e1667f5... 下以现行美股 Qlib 基线（158 维 Alpha158 + 无状态 invvol + H2 非对称止损 0%/20%）为对照，通过 NautilusTrader 1.222.0 + 20 次随机得分置换检验（holdout 严格封存）。',
    bullets: [
      '信号层提升：val_neutral RankIC 由 0.01819（nw_t=2.404）升至 0.02042（nw_t=2.775），可交易 87 只美股 val_tradable RankIC 由 0.03667 跳升至 0.04516（nw_t=3.023, ls_ret +16.70%→+29.19%）。',
      '组合层对比：隔夜/日内 + 无状态 invvol 净收益 +41.82% / Sharpe 1.163 / 换手 0.740；叠加凸优化 Beta 中性 MVO 后净收益进一步升至 +50.74%、Sharpe 1.657、Calmar 3.283、MaxDD -15.60%、平均换手暴降 85.7% 至 0.111，平均净 |Beta| 仅 0.0409。',
      '统计检验：相对现行美股基线日超额 +14.24 bps/d（周聚类 z_week=+1.7213 ≥ 1.65），击败全部 20 次 MVO 匹配随机对照（placebo_p = 0.0476 ≤ 0.10），判 screen_pass。',
      '已按 S1 门禁落地至 qlib_kernel.py（美股默认开启 include_overnight_intraday=True）及 pipeline_lifecycle.py（美股模拟候选 fq-us-candidate 使用 convex_mvo 求解+幂等 mvo_state.json），正式实盘配置零改动。',
    ],
    table: {
      head: ['组合变体', '特征维', 'val_neutral / val_tradable IC', '净收益', 'Sharpe', 'MaxDD', '换手率', '配对 bps/d (z)', '安慰剂 p', '结论'],
      rows: [
        ['B_prod_us（Alpha158 + InvVol）', '158', '0.01819 / 0.03667', '+7.90%', '0.528', '-12.20%', '0.776', '基线', '-', '-'],
        ['Diag_onid_invvol（ON/ID + InvVol）', '176', '0.02042 / 0.04516', '+41.82%', '1.163', '-15.85%', '0.740', '诊断', '-', '-'],
        ['C_onid_mvo（ON/ID + Convex MVO）', '176', '0.02042 / 0.04516', '+50.74%', '1.657', '-15.60%', '0.111', '+14.24 (+1.72)', '0.0476', 'screen_pass'],
      ],
    },
    conclusion:
      '美股隔夜/日内信号分解与凸优化 Beta 中性低换手组合形成清晰正向协同，正式通过 S1 筛选，已接入美股 Qlib 模拟候选盘（S2 配对观测），实盘保持不动。',
    source:
      'docs/research/2026-12-09-p2-us-combined-s1-prereg.md | docs/research/2026-12-09-p2-us-combined-s1-report.md | docs/research/2026-12-09-p2-us-combined-s1-results.json',
  },
  {
    id: 'p1-orthogonal-features-s1-2026-12-09',
    date: '2026-12-09',
    title: 'P1 正交非 OHLCV 与微观结构特征 S1 检验：美港股隔夜/日内拆解、港股 ADR 传导与加密 Carry 增强（K=28, 8-9, 31）',
    domain: '美股 & 港股 & 加密 | fq_us / fq_hk / fq_crypto | S1',
    verdict: 'partial',
    verdictText: 'P1-H1 美股隔夜/日内 partial（+41.82%, SR 1.163, p=0.0476）| P1-H4 加密 Carry partial（IC +0.023）| 港股两项 fail',
    idea: '按冻结预注册 PREREG_SHA256 659102fe... 在不增加外部付费数据的前提下检验 4 组正交特征升级（统一走 NautilusTrader 1.222.0 + 20 次随机对照，holdout 封存）：美/港股隔夜 log(O/C_{-1}) 与日内 log(C/O) 拆解（+18 特征）、港股因果美股中概 ADR（BABA/PDD）与科技龙头（NVDA/TSM）隔夜 Beta 传导（us_date < hk_date，+8 特征）、加密多周期资金费率累计/Z值/基差反转与拥挤度交互（+10 特征）。',
    bullets: [
      'P1-H1 美股隔夜/日内拆解（fq_us K=28，158→176）：val_neutral RankIC 0.01819→0.02042，val_tradable RankIC 0.03667→0.04516，NautilusTrader 收益 +7.90%→+41.82%（Sharpe 0.528→1.163, +12.48 bps/d, z=+1.52, placebo_p=0.0476），因单周聚类 z 略低于 1.65 门槛判 partial，随后在 K=29 与 Convex MVO 联合通过 S1。',
      'P1-H4 加密 Carry/基差增强（fq_crypto K=31，164→174）：抬升 val_neutral RankIC（0.02057→0.02298）与 val_tradable RankIC（0.01033→0.01302），NT 回测由 -25.70% 改善至 -23.81%（+0.71 bps/d, z=+0.46, placebo_p=0.4286），判 partial，暂不更改加密默认特征集合。',
      'P1-H2/H3 港股隔夜/日内（K=8）与美股 ADR 隔夜传导（K=9）：在 20 交易日长持有期 + 13 标的窄可交易池下短周期隔夜/ADR 信号迅速衰减，val_tradable RankIC 仍负（-0.100/-0.077），NT 收益跌至 -24.39% / -28.99%，双双判 fail 并保持关闭。',
    ],
    table: {
      head: ['假设 / 轨道', '特征维', 'val_neutral IC (tradable IC)', '基线 NT (Ret / SR)', '候选 NT (Ret / SR)', '配对 bps/d (z)', '安慰剂 p', '结论'],
      rows: [
        ['P1-H1 美股隔夜/日内 (fq_us K=28)', '158→176', '0.018→0.020 (0.037→0.045)', '+7.90% / 0.528', '+41.82% / 1.163', '+12.48 (+1.52)', '0.0476', 'partial'],
        ['P1-H2 港股隔夜/日内 (fq_hk K=8)', '158→176', '0.014→0.014 (-0.093→-0.100)', '+5.85% / 0.346', '-24.39% / -0.733', '-12.81 (-1.08)', '0.6667', 'fail'],
        ['P1-H3 港股 ADR 传导 (fq_hk K=9)', '158→166', '0.014→0.012 (-0.093→-0.077)', '+5.85% / 0.346', '-28.99% / -0.935', '-15.33 (-1.43)', '0.8095', 'fail'],
        ['P1-H4 加密 Carry 增强 (fq_crypto K=31)', '164→174', '0.021→0.023 (0.010→0.013)', '-25.70% / -1.851', '-23.81% / -1.664', '+0.71 (+0.46)', '0.4286', 'partial'],
      ],
    },
    conclusion:
      '美股隔夜与日内收益拆解对 Qlib Ridge 模型带来显著且非随机的增量 alpha；港股 20 日周期与 13 标的窄池不适配隔夜/ADR 日频因子，加密货币单靠静态特征增强尚不足以逆转空头逼空凸性损耗。',
    source:
      'docs/research/2026-12-09-p1-orthogonal-features-prereg.md | docs/research/2026-12-09-p1-orthogonal-features-report.md | docs/research/2026-12-09-p1-orthogonal-features-results.json',
  },
  {
    id: 'p0-qlib-rank-mvo-s1-2026-12-09',
    date: '2026-12-09',
    title: 'P0 Qlib 排序目标与组合优化 S1 检验：LambdaRank、线性融合与凸优化 Beta 中性 MVO（K=25-27, 28-30, 5-7）',
    domain: '美股 & 港股 & 加密 | fq_us / fq_hk / fq_crypto | S1',
    verdict: 'partial',
    verdictText: '美股 Convex MVO partial（+25.53%, SR 0.992, 换手 -87%）| LambdaRank 全线 fail | 加密/港股 MVO fail',
    idea: '按冻结预注册 PREREG_SHA256 caec165f... 在零新外部数据条件下检验两项 P0 升级（3 市场 × 3 试验 = 9 组预注册，NautilusTrader 1.222.0 + 20 次匹配随机对照，holdout 封存）：(H1a/b) 用跨截面十分位排序目标 LGBMRanker(lambdarank) 及 50/50 线性融合替代 MSE 树模型；(H2) 用无洗盘符号分区的凸优化 MVO（|β^T w|<=0.05 + L1 换手惩罚 γ=0.25 + 单因子/特异风险 λ=1.0）替代无状态 Top/Bottom 20% invvol。',
    bullets: [
      'LambdaRank（H1a & H1b）在美/加/港三市场全线 fail：虽然美股 Blend 使宽池 val_neutral RankIC 微升（0.01819→0.01956），但非线性树切分跨市场迁移至 87 只 bStock 时 Sharpe 反而跌至 -0.549（-15.96%）；港股 H1a 虽偶发正收益但 val_neutral RankIC 为负（-0.00686），证伪树模型替代 Ridge。',
      '美股 Convex MVO（H2，fq_us K=27）：在完全相同的 LinearModel 得分下将平均换手从 0.776 压缩 87% 至 0.102，平均净 |Beta| 锁在 0.0428，净收益由 +7.90% 升至 +25.53%（Sharpe 0.528→0.992, +6.86 bps/d, z=+0.98, placebo_p=0.1905），独立判 partial（并于随后 K=29 联合隔夜/日内通过 S1）。',
      '加密与港股 Convex MVO（fq_crypto K=30 / fq_hk K=7）：加密因 Qlib 模型本身未中性化短周期存在强凸性拖累，降换手延长持有反而使亏损由 -25.70% 扩至 -46.03%（z=-1.68）；港股因仅 12 次低频调仓与 13 只窄池受限于持仓集中度，+4.89% 略低于基线 +5.85%，双双判 fail。',
    ],
    table: {
      head: ['市场 / 试验', 'K', 'RankIC 变化', '基线 NT (Ret / SR / Turn)', '候选 NT (Ret / SR / Turn)', '配对 bps/d (z)', '安慰剂 p', '结论'],
      rows: [
        ['US H1a LambdaRank', '25', '0.0182→0.0078', '+7.90% / 0.528 / 0.776', '+1.54% / 0.187 / 0.636', '-2.73 (-0.34)', '0.381', 'fail'],
        ['US H1b Linear+Rank Blend', '26', '0.0182→0.0196', '+7.90% / 0.528 / 0.776', '-15.96% / -0.549 / 0.748', '-9.18 (-1.05)', '0.476', 'fail'],
        ['US H2 Convex MVO', '27', '0.0182 (同信号)', '+7.90% / 0.528 / 0.776', '+25.53% / 0.992 / 0.102', '+6.86 (+0.98)', '0.191', 'partial'],
        ['Crypto H1a/H1b/H2', '28-30', '0.0206→0.002/0.012', '-25.70% / -1.851 / 0.073', '-36.04% / -43.25% / -46.03%', '-4.11..-8.48', '0.905-1.0', 'fail'],
        ['HK H1a/H1b/H2', '5-7', '0.0143→-0.007/0.003', '+5.85% / 0.346 / 0.455', '+34.87% / -19.62% / +4.89%', '+8.82..-11.00', '0.095-0.714', 'fail'],
      ],
    },
    conclusion:
      '生产模型维持线性 Ridge，不启用 LambdaRank；凸优化 Beta 中性 MVO 在美股显著压低换手磨耗，结合隔夜/日内信号后最终在 K=29 通过筛选，加密与港股维持现行保护规则。',
    source:
      'docs/research/2026-12-09-p0-qlib-rank-mvo-prereg.md | docs/research/2026-12-09-p0-qlib-rank-mvo-report.md | docs/research/2026-12-09-p0-qlib-rank-mvo-results.json',
  },
  {
    id: 'ls-selection-upgrade-s1-2026-12-08',
    date: '2026-12-08',
    title: '多空选股与组合构造升级 S1 检验：TopkDropout 换手缓冲、美股非对称止损与加密空头递补（fq_us K=22-23, fq_hk K=4, fq_crypto K=26）',
    domain: '美股 & 港股 & 加密 | fq_us / fq_hk / fq_crypto | S1（K=22, 23, 4, 26）',
    verdict: 'partial',
    verdictText:
      'H2 美股 Qlib 非对称止损（0%多/20%空）screen_pass（z=+1.69, SR 0.80→1.09）| H1-HK partial | H1-US 与 H3 加密空头递补 fail',
    idea: '完成 Step 1 工程选池 Bug 修复（美股 TopShort 过滤 Shortable、LLM mixed 按信号分排序、港股 13 标的解除 0.40 敞口锁死、小账户滚动替补按 pct 选币）后，按冻结预注册 PREREG_SHA256 acd5672b... 统一走 NautilusTrader 1.222.0 + QuantStats 0.0.86（next_open + 5bp/3bp + 加密真实资金费率 + 20 次匹配随机对照，美港股 holdout 封存）验证 3 组未重复历史失败方向的单因素假设。',
    bullets: [
      'H2 美股 Qlib h=5 非对称止损（fq_us K=23，同入场配对，0%多/20%空 vs 对称 20%/20%）：净收益 +12.74% -> +19.22%（+6.48pp），Sharpe 0.7966 -> 1.0867，Calmar 1.0654 -> 1.6200，MaxDD -12.06% -> -11.97%，周聚类配对 +2.29 bps/d（z_week=+1.6863 ≥ 1.65），判 screen_pass。对比无止损 0%/0%（+20.62%, z=-0.22）确认损耗主要来自多头洗盘止损，保留空头 20% 逼空保护几乎零成本。',
      'H1-HK 港股 11-13 永续子集 TopkDropout(3,1)（fq_hk K=4）：净收益 +6.17% -> +24.43%，Sharpe 0.3513 -> 1.0598，MaxDD -25.75% -> -15.45%（+5.77 bps/d），但仅 12 次调仓样本不足（z_week=+0.9690, placebo_p=0.381），严格判 partial。',
      'H1-US 美股 Qlib h=5 TopkDropout(10,3)（fq_us K=22）：虽将换手砍半（77.1%->36.6%）且 MaxDD 从 -14.93% 降至 -10.80%，但 5 天短周期信号衰减使滞留旧仓拖累净收益（+22.86% -> +20.62%）与 Sharpe（1.3620 -> 1.1714，-0.65 bps/d, z=-0.1304），判 fail；维持现行无缓冲 invvol 生成器不变。',
      'H3 加密空头剔除后次优递补（fq_crypto K=26，pct<=0.35）：在 VAL（+7.28%->+3.86%, SR 0.42->0.28, z=-0.4354）与 HOLDOUT（-3.59%->-5.03%, SR -0.17->-0.35, z=-0.2352）双双变差，placebo_p=0.3333，判 fail。证实强行用中低信念山寨币补齐空头席位会放大凸性拖累，保持“剔除不递补”最优。',
    ],
    table: {
      head: ['假设 / 轨道', 'K', '基线 NT 收益 / SR / MaxDD', '候选 NT 收益 / SR / MaxDD', '配对日差 (z_week)', '随机对照 p', '结论'],
      rows: [
        ['H2 美股 Qlib 0%多/20%空止损', '23', '+12.74% / 0.797 / -12.06%', '+19.22% / 1.087 / -11.97%', '+2.29 bps/d (+1.686)', '同入场', 'screen_pass'],
        ['H1-HK 港股 TopkDropout(3,1)', '4', '+6.17% / 0.351 / -25.75%', '+24.43% / 1.060 / -15.45%', '+5.77 bps/d (+0.969)', '0.381', 'partial'],
        ['H1-US 美股 TopkDropout(10,3)', '22', '+22.86% / 1.362 / -14.93%', '+20.62% / 1.171 / -10.80%', '-0.65 bps/d (-0.130)', '0.095', 'fail'],
        ['H3 加密空头顺序递补 (VAL/HO)', '26', '+7.28%/-3.59% (SR 0.42/-0.17)', '+3.86%/-5.03% (SR 0.28/-0.35)', '-1.00/-1.02 bps/d (-0.44/-0.24)', '0.333', 'fail'],
      ],
    },
    conclusion:
      '4 组预注册试验全部写入账本并保留失败结果。结论明确：仅 H2（美股 Qlib 非对称 0%多/20%空止损）通过 S1 筛选，值得在模拟盘验证；美股维持无缓冲 invvol、加密维持空头剔除不递补，实盘配置零改动。',
    source:
      'docs/research/2026-12-08-ls-selection-upgrade-prereg.md | docs/research/2026-12-08-ls-selection-upgrade-report.md',
  },
  {
    id: 'hk-us-qlib-linear-ablation-2026-12-07',
    date: '2026-12-07',
    title: '港股/美股 Qlib 纯线性模型 + 周期/去基本面消融检验（fq_hk K=2, fq_us K=20）',
    domain: '港股 & 美股 | fq_hk / fq_us | S1 消融（K=2, 20）',
    verdict: 'partial',
    verdictText:
      '显著优于默认 3 模型集成且跑正 | 两路均判 partial（hk h=20 +31.42% SR 1.643 placebo 94%; us h=5 纯量价 +32.81% SR 1.440 MaxDD -10.98% placebo 95.5% p=0.045）',
    idea: '针对 2026-12-06 S1 中 3 模型 ensemble 拖垮线性信号、以及美股非 S&P500 bStock 缺 SEC 基本面导致 Fillna(0) 坍塌的问题，按预注册 PREREG_SHA256 cd1ffe51... 走 NautilusTrader 1.222.0（next_open + 5bp/3bp 成本 + 200 次置换对照）检验纯 LinearModel 在 h∈{5,10,20} 与去基本面（ohlcv_only）下的改善幅度（holdout 严格封存）。',
    bullets: [
      '港股 fq_hk（K=2，3 组消融，241 股 + 13 只 Binance HK 永续子集）：剔除过拟合 GBDT 并把调仓周期从 h=5 拉长到 h=20 降换手（1,268 笔->305 笔）后，LinearModel 在 NT 下从 -0.89% 跃升至 +31.42%（Sharpe +1.643, MaxDD -9.69%），不仅跑赢同周期 ensemble（-0.94%, SR -0.01）+11.59 bps/d，也超过 mom20 基线（+28.14%, SR +1.563），13 只港股永续子集亦达 +25.67%（SR +1.345 vs ensemble -17.15%），跑赢 94.0% 安慰剂（p=0.060，差 1 个百分点未到 0.05 判 partial）。',
      '美股 fq_us（K=20，6 组消融，S&P500 训练 -> 86 只净 bStock 迁移）：剔除 FUND_* 基本面（改用纯 158 维 Alpha158 ohlcv_only）直接挽救了美股迁移——h=5 LinearModel 从含基本面的 -14.67% 翻升至 +32.81%（Sharpe +1.440, MaxDD -10.98%，回撤仅为 mom12_1 -38.53% 的 1/3.5），bStock RankIC +0.0391 (NW-t +2.682)，跑赢 95.5% 随机置换（p=0.045）；h=20 纯量价 LinearModel 更达 +47.69%（SR +1.408, bStock RankIC +0.0735 t=+3.820, placebo 92.5%）。因未以 z≥1.65 显著超额压倒高波动 mom12_1（+34.37%）及考虑 6 组多重检验，严格判为 partial。',
      '结论与建议：已证实「纯 LinearModel + 去基本面 ohlcv_only + 港股 h=20」彻底解决昨日无候选可用问题；当前研究阶段不改实盘，下一步若用户确认，可按最小方案在 qlib_kernel / pipeline_lifecycle 中为港股/美股切换使用纯量价 LinearModel 导出模拟盘候选（quant_targets_candidate.json）进入 S2 实盘前观测。',
    ],
    source: 'docs/research/2026-12-07-hk-us-qlib-linear-ablation-report.md',
  },
  {
    id: 'hk-us-qlib-neutral-s1-2026-12-06',
    date: '2026-12-06',
    title: '港股/美股因子挖掘修复与 Microsoft Qlib 多因子中性化内核 S1 检验（fq_hk K=1, fq_us K=19）',
    domain: '港股 & 美股 | fq_hk / fq_us | S1（K=1, 19）',
    verdict: 'none',
    verdictText:
      '工程修复与 Qlib 内核落地 | 两路 3 模型等权组合 S1 均 fail（fq_hk z=-2.486 / placebo 6%; fq_us z=-1.970 / placebo 14%）| 线性 Ridge 显正信号',
    idea: '针对美股/港股夜间挖因产出为 0 的三重死锁（evaluate.py 窄块重叠 + 累计 Bonferroni、1,092 根港股零成交 K 线与美股 45 只杠杆/行业 ETF 污染、mutate() 生成 $open-$open 退化变体与 openai 超时），完成数据与遗传变异修复、自定义 LLM 选择器，并在隔离 .venv-qlib 直接复用 Microsoft Qlib 0.9.7（DataHandlerLP + RobustZScoreNorm + CSZScoreNorm + LinearModel/LGBModel/DEnsembleModel + Beta/Size/Vol/Liq OLS 中性化），按预注册 PREREG_SHA256 43f69f7e... 走 NautilusTrader next_open + 200 次置换安慰剂检验 h=5 多空组合。',
    bullets: [
      '工程交付：港股股票池扩至 244 只高流动性主板股并清除 1,092 根零成交异常棒线（245/245 更新 0 失败）；美股剔除 45 只 ETF/杠杆 ETP 与 19 个无效/短命标的并映射 BRKB->BRK-B；修复 miner.mutate() 自消与高次幂克隆，并在网页端提供 AI 模型配置选择器（llm_config.json）。',
      '港股 fq_hk（K=1，val 2025-05-23..2026-05-27，241 股）：Qlib LinearModel（Ridge α=5000）取得显著截面信号 val_raw RankIC +0.0159（NW-t +2.034）、val_neutral RankIC +0.0182（NW-t +2.088，正月份 76.9%/61.5%）；但 LGBModel（+0.0039）与 DEnsembleModel（-0.0138）过拟合拉低 3 模型集成，NautilusTrader 实盘净值 -22.54%（SR -1.873），显著弱于 mom20 基线 +42.58%（SR +2.022, MaxDD -7.15%, z_week=-2.486, placebo 6%），Binance 13 只 HK 永续子集 -24.81%（SR -1.406）。',
      '美股 fq_us（K=19，S&P500 us_broad 498 股+SEC PIT 基本面训练 -> 86 只净美股永续迁移，val 2025-06-05..2026-05-27）：LinearModel 迁移有效（val_tradable RankIC +0.0194, NW-t +1.400, 宽池 L/S +15.85% / SR +0.965），但树模型因非 S&P500 标的缺少 SEC 基本面被 Fillna(0) 归入同叶节点，导致 ensemble 在 NT 下回测 -36.48%（SR -1.442），弱于 mom12_1 基线 +34.37%（SR +1.038, z_week=-1.970, placebo 14%）。',
    ],
    table: {
      head: ['轨道 / 策略', 'K', 'val_raw / val_neutral RankIC (NW-t)', 'NT 净收益 / SR / MaxDD', '配对日差 (z_week) / 安慰剂', '结论'],
      rows: [
        ['fq_hk Qlib ensemble', '1', '+0.0088 (+1.20) / +0.0102 (+1.23)', '-22.54% / -1.873 / -25.87%', '-24.74 bps/d (-2.486) / 6.0%', 'fail'],
        ['fq_hk Qlib LinearModel', '-', '+0.0159 (+2.03) / +0.0182 (+2.09)', '+1.44% / +0.145 (中性面板)', '单模型信号达标', '待单模型验证'],
        ['fq_hk mom20 基线', '-', '-', '+42.58% / +2.022 / -7.15%', '基线（胜 95%+ 随机）', '基准对照'],
        ['fq_us Qlib ensemble', '19', '-0.0033 (-0.36) / -0.0085 (-0.87)', '-36.48% / -1.442 / -46.99%', '-30.69 bps/d (-1.970) / 14.0%', 'fail'],
        ['fq_us LinearModel (bStock 迁移)', '-', 'val_tradable +0.0194 (+1.40)', '+15.85% / +0.965 (宽池 L/S)', '纯线性正向迁移', '待无基本面树对比'],
        ['fq_us mom12_1 基线', '-', '-', '+34.37% / +1.038 / -38.53%', '基线', '基准对照'],
      ],
    },
    conclusion:
      '完整记录两项 S1 检验至账本（fq_hk K=1 fail, fq_us K=19 fail），不改线上配置与冻结 evaluate.py。实验证实：扩池去噪后 LinearModel 截面中性化有效，而 GBDT/DoubleEnsemble 在短窗口和跨池缺失基本面下易过拟合；后续研究应围绕“纯 Ridge/低换手 Qlib 线性 + HK mom20 组合”与“剥离缺项基本面的无泄漏纯价量树迁移”立项。',
    source:
      'docs/research/2026-12-06-hk-us-qlib-s1-prereg.md | docs/research/2026-12-06-hk-us-qlib-s1-report.md',
  },
  {
    id: 'fq-crypto-arith-decoupled-s1-2026-12-05',
    date: '2026-12-05',
    title: '加密因子量化实盘结构优化 S1 检验：集中持仓/熊市去空、动量多腿解耦与纯训练期算术选因',
    domain: '加密 | fq_crypto | S1（K=23, 24, 25）',
    verdict: 'none',
    verdictText:
      '三臂 S1 均 fail（H1 z=-0.324 / placebo 51%; H2 z=-0.947 / 25.5%; H3 z=-1.471 / 17.0%）| 仅交付代码风控滞回与审计修复，零线上因子/配置改动',
    idea: '针对实盘诊断暴露的集中暴露与因子选优痛点，冻结预注册 PREREG_SHA256 f0b09e56... 并严格走 NautilusTrader 1.222.0 + QuantStats 0.0.86，在 val(360d)+holdout(180d) 538 个配对交易日 + 每臂 200 次随机对照下检验三项假设：H1(K=23) Top-8 集中持仓+熊市空头上限<=50%；H2(K=24) 保留 B 空腿、多腿解耦为 ADV20>=中位数之 r21 动量 Top-8；H3(K=25) 不改冻结 evaluate.py，用纯训练期算术 NetSharpe>=0.50/Sortino>=0.60/CVaR5>=-0.12 与月相关<0.50 去重选因替换基线 f_065224d7。',
    bullets: [
      '基线 B（f_065224d7 3日多空 + regime_tilt）：val -5.12%（SR -0.075），holdout +2.28%（SR +0.308），合并 -2.95%（SR +0.050, MaxDD -26.47%, 5,474 fills, 285 stops）。',
      'H1（K=23，Top-8/侧 + 熊市空头 ≤50%）：val +4.29%（+2.42 bps/d）且全期成交降至 3,577（stops 221），但 holdout 反转 -11.62%（-8.04 bps/d），合并 -7.83%（日差 -1.06 bps/d, z_week=-0.3237, placebo 51.0%），判 fail。可选参数 max_positions_per_side / max_short_gross_pct 保持默认 0 关闭。',
      'H2（K=24，ADV20+r21 多腿解耦）：val -20.02%（-4.27 bps/d），holdout -13.41%（-8.54 bps/d），合并 -30.74%（MaxDD -41.74%, z_week=-0.9466, placebo 25.5%），证伪简单 21d 动量追高替代多腿。',
      'H3（K=25，纯训练期算术选因）：Top-200 候选池经月相关 <0.50 去重后仅余 1 个训练期冠军因子 f_a1ba2f99（Sortino 1.9704 / NetSharpe 1.2657），样本外 val 暴跌 -35.87%（-11.27 bps/d），合并 -33.33%（z_week=-1.4706, placebo 17.0%），揭示 h=3 矿池高共线性与纯训练选因过拟合风险。',
    ],
    table: {
      head: ['假设 / 组合', 'K', 'val 收益 / SR', 'holdout 收益 / SR', '合并收益 / SR / MaxDD', '配对日差 (z_week) / 安慰剂(N=200)', '结论'],
      rows: [
        ['B 基线 (f_065224d7)', '-', '-5.12% / -0.075', '+2.28% / +0.308', '-2.95% / +0.050 / -26.47%', '基线', '保持运行'],
        ['H1 集中+熊市≤50%', '23', '+4.29% / +0.301', '-11.62% / -0.805', '-7.83% / -0.107 / -25.46%', '-1.06 bps/d (-0.324) / 51.0%', 'fail'],
        ['H2 r21 动量多腿', '24', '-20.02% / -0.546', '-13.41% / -0.684', '-30.74% / -0.594 / -41.74%', '-5.69 bps/d (-0.947) / 25.5%', 'fail'],
        ['H3 纯训练算术选因', '25', '-35.87% / -2.127', '+3.96% / +0.542', '-33.33% / -1.322 / -46.25%', '-7.37 bps/d (-1.471) / 17.0%', 'fail'],
      ],
    },
    conclusion:
      '三条组合/选因改进假说均未通过 S1（K=23..25 已完整写入 ledger.jsonl 并全部判 fail），线上因子仍维持 f_065224d7 且不动 live data.db 配置。已落地的实盘级收益护城河为：P0 回撤缩仓 5pp 滞回+周期锁定防连环砍仓、回撤缩仓决策审计入库、可选集中持仓/熊市空头上限配置项（默认关闭），以及夜间挖掘默认开启 FM_IC_DEDUP=1 与非阻断 FM_DSR_WARN=1。',
    source:
      'docs/research/2026-12-05-fq-crypto-arith-decoupled-s1-prereg.md | docs/research/2026-12-05-fq-crypto-arith-decoupled-s1-report.md',
  },
  {
    id: 'fq-crypto-side-confirm-2026-11-29',
    date: '2026-11-29',
    title: '加密因子多空选币：用一日因子确认三日排名的边缘席位',
    domain: '加密 | fq_crypto | S1（K=21、22）',
    verdict: 'partial',
    verdictText: '多头通过探索性筛选，空头未通过',
    idea: '分别替换原多头或空头最后三个席位中的部分币，与同日、同数量的随机替换比较。',
    conclusion: '536 个配对收益日，多头净增量 +1.31 bp/日，两段均正，周聚类 z=1.45，胜 20/20 随机对照。空头 −0.57 bp/日，胜 4/20。已为加密实盘交易员启用多头影子验证，按实际发布时间与账户资金记录成交能力和净收益。',
    source: 'docs/research/2026-11-29-fq-crypto-side-confirm-study.md',
  },
  {
    id: 'fq-us-1388-yaml-s1-2026-11-28',
    date: '2026-11-28',
    title: '外部洁净美股 1,388 份 YAML 全量审计、pre-D3 初筛与 fq_us K=16..18 S1 检验',
    domain: '美股 | fq_us | 1,388 YAML 深审 / pre-D3 筛查 / S1 (K=16, 17, 18)',
    verdict: 'none',
    verdictText:
      '1,388/1,388 深审 + 51 组 pre-D3 初筛 | Top-3 S1 均 fail（H1 z=+0.666; H2 z=+0.047; H3 z=+1.650）| 零代码/S2 改动',
    idea: '对 4,214 份 YAML 语料剩余的 1,388 份洁净新颖美股/通用股票 YAML 完成全量 Phase A 审计（117 项可执行、30 项抽检平反与 22 份原始 YAML 二次核查），严格零接触 D1/D2/D3 在 pre-D3 离线盘（1998-01-01..2012-10-31，461 标的）上用 NautilusTrader next_open 初筛 28 个个股组与 23 个美股 ETF 组，随后冻结预注册（PREREG_SHA256 0e38dad7...）检验正交 Top-3：K=16（DRvol0 最大分散度权重叠加 VS_S20）、K=17（-BBM 21 日符号失衡反转）、K=18（Closed-Loop 闭环反馈波动率控制）。',
    bullets: [
      'Phase A 全量审计（1,388/1,388）：S0.5 确定性剔除 730 项明确不适用条目；658 项分 14 片由并发子代理审计并通过 schema 校验，30 项抽检平反 1 项（arxiv/2609.07946 纯 OHLCV 动态股债金子策略），合计 117 项可执行（P1=11, P2=49, P3=57）；原始 YAML 对照复核剔除前视插值（2103.14506）、过长预热（2402.05272）、周频换手吞噬毛利（7374320）与公式缺失（7576338/2611.04826）等 11 项，核准 11 项进入 pre-D3。',
      'Pre-D3 初筛与复权偏差发现（2000-02-11..2012-10-02，445 股 159 期）：BASE_B_S20 -54.4%（SR -0.575），BASE_VS_S20 -46.1%（SR -0.519）；H4b_DRvol0_VS 获 -20.6%（SR -0.178, vs B z=+2.23 / vs VS z=+1.91），H2a_negBBM_S20 获 -11.3%（SR -0.147, vs B +38.3 bps），H9_ClosedLoop_S20 获 -36.8%（SR -0.381, vs B z=+2.03 / vs VS z=+1.66）；同时用纯 -close 对照（+92.7% / SR +1.022）证伪了 ssrn/7498983 delta(close,1)（+71.7% vs 百分比收益版本 -26.2%）源自向后拆股复权名义低价泄漏。',
      'K=16（H1_DRvol0_VS，arxiv/2312.09707）：D3（498 股 175 期）+5.68% / SR +0.095 / MDD -23.30%（vs B_S20 +7.66 bps, z=+0.666 < z_16=2.9552；vs VS_S20 -0.55 bps），被同股池 40 次 Dirichlet 随机权重安慰剂（均值 +7.82 bps）反超（40.0% 分位）；虽在 D2 +153.95%（SR +1.100, 安慰剂 100%）与 D1 -10.66% 表现优异，D3 主线仍判 fail。',
      'K=17（H2_negBBM_S20，ssrn/7460480）：D3 -4.58% / SR -0.037（vs B_S20 +0.98 bps, 下半段 -3.13 bps, z=+0.047 < z_17=2.9738, 佣金 $28,585 达基线 2.5 倍），且在 D2 跌 -50.10% / SR -1.279 / MDD -52.00%（vs B_S20 -226.99 bps, 安慰剂 0.0% 分位）触发部署否决，判 fail。',
      'K=18（H3_ClosedLoop_S20，arxiv/2603.01298）：D3 +14.80% / SR +0.197 / MDD -17.78%（全组最高收益与夏普，h1=+5.73 / h2=+18.05 bps，vs B_S20 +11.93 bps, z=+1.650；vs VS_S20 +3.72 bps, z=+0.827，D3 击败 40/40 时序置换安慰剂 100.0% 分位），D2 +97.49% / SR +0.884 亦略胜 VS_S20（+92.61% / +0.836）；但 z=+1.650 低于 K=18 严谨多重检验门槛（z_18=2.9913），诚实判 fail。',
    ],
    table: {
      head: ['假设 / 组合', 'K', '类型', 'D3 收益 / SR / MaxDD', 'D3 配对 vs B / vs VS (z)', 'D2 收益 / SR (安慰剂)', '结论'],
      rows: [
        ['B_S20 基线', '-', '-', '-8.55% / -0.035 / -32.22%', '-', '+86.87% / +0.723', '基线'],
        ['VS_S20 在研 S2', '-', '-', '+7.46% / +0.117 / -17.06%', '+8.2 bps (+1.45) / 基线', '+92.61% / +0.836', 'S2 对照'],
        ['H1_DRvol0_VS', '16', 'E', '+5.68% / +0.095 / -23.30%', '+7.66 bps (+0.666) / -0.55 (-0.059)', '+153.95% / +1.100 (100%)', 'fail (D3 40%)'],
        ['H2_negBBM_S20', '17', 'E', '-4.58% / -0.037 / -16.44%', '+0.98 bps (+0.047) / -7.22 (-0.425)', '-50.10% / -1.279 (0%)', 'fail (D2 否决)'],
        ['H3_ClosedLoop_S20', '18', 'C', '+14.80% / +0.197 / -17.78%', '+11.93 bps (+1.650) / +3.72 (+0.827)', '+97.49% / +0.884 (82%)', 'fail (z<2.9913)'],
      ],
    },
    conclusion:
      '至此 1,388 份洁净美股/通用股票 YAML（及此前 108 份加密 YAML）已全部完成全链路零泄露筛查与 S1 闭环验证。K=16..18 已诚实写入账本并全部判 fail，严守零生产/模拟盘代码与 S2 在跑配对（B_base vs B_volscale）改动；K=18 闭环反馈波动率控制作为全三段均定向略胜开环 VS_S20 的唯一线索仅作档案备案。',
    source:
      'docs/research/2026-11-28-us-1388-yaml-deep-audit.md | docs/research/2026-11-28-fq-us-1388-winners-s1-prereg.md | docs/research/2026-11-28-fq-us-1388-s1-report.md',
  },
  {
    id: 'crypto-108-yaml-s1-2026-11-27',
    date: '2026-11-27',
    title: '外部洁净加密货币 108 份 YAML 全量深审、train 预筛与 fq_crypto K=19/20 S1 检验',
    domain: '加密货币 | fq_crypto | 108 YAML 深审 / train 预筛 / S1 (K=19, K=20)',
    verdict: 'none',
    verdictText:
      '108/108 深审 + 12 组 train 预筛 | Top-2 S1 均 fail（H1 z=-0.360 / placebo 99.5%; H2 z=-0.200 / placebo 59.5%）| 零生产改动',
    idea: '完成 NAS 论文库 108 份新颖洁净加密货币 YAML 逐篇深审（筛出 6 份仅依赖 OHLCV + 8h 资金费的可执行策略 C1..C6），在严格零接触 val/holdout 的 train 窗口（2022-05-31 .. 2025-05-24，1,090 日 + NAS 26,160 条 1h K 线）批量预筛 12 个变体，并仅将正交 Top-2 冻结预注册（PREREG_SHA256 f1f055c6...）推进至 val+holdout S1 检验（fq_crypto K=19: C1 Majors-7 30d TSMOM; K=20: C6 1h BTC-EG Copula 配对）。',
    bullets: [
      'Phase A 深审（108/108 篇）：仅 6 篇可纯粹用交易所 OHLCV + 资金费复现（ssrn/7115459, arxiv/2303.02613, 1904.00890, 2604.00415, 2408.11739, 2305.06961）；其余 45 篇依赖链上/盘口/外数，30 篇缺关键公式，15 篇非交易策略，11 篇重复或作者自证失效，1 篇已在 K=12 测试。',
      'Phase B1 train 预筛（12 变体，NT 1.222.0，B_S20 [f_25a5a0db, f_0ce8b2ee] -8.12% / SR -0.027）：T03_C1_tsmom30_majors7 获 +57.53%（SR +0.835, MaxDD -32.74%, zw=+0.940），T11_C6_copula_1h_eg（26,160h）获 +51.07%（日频 SR +0.688 / 小时 SR +0.933, MaxDD -11.47%, zw=+0.944）；T01（98.6% 调仓日固定半仓）与 T02（被 T03 严格支配）剔除，C2/C3/C4/C5 及 KSS 变体全数零收益或负收益（0.00% 至 -64.29%）。',
      'fq_crypto H1（K=19，Majors-7 30d TSMOM + 回撤减半，val+holdout 537 天）：基线 B_S20 合计 +3.45%（Sharpe +0.215, MaxDD -21.10%），H1 合计 -8.37%（Sharpe -0.277, MaxDD -27.05%），配对日差 -2.54 bps/d（val -3.43 / holdout -0.76），z=-0.360 / z_week=-0.345 / z_nw3=-0.362（vs z_19=3.008），50/50 混合 -0.87%（Sharpe +0.006, MaxDD -16.21%），判 fail。200 次周期循环移位安慰剂均值 -6.20 bps/d（H1 分位 99.5%），且同窗口静态买入持有 Majors-7 暴跌 -62.26%（无止损 -54.02%），证明 H1 在多头 Beta 内部减亏 +53.9pp 但不构成市场中性基线的正向增量。',
      'fq_crypto H2（K=20，1h BTC-EG Copula 配对，val 16/52 周 + holdout 12/25 周活跃，对齐 530 天 / 12,768 小时）：H2 合计 -5.75%（val -12.30%, holdout +6.36%, 日频 Sharpe -0.003 / 小时 -0.076, MaxDD -35.55%），对照同日期 B_S20 为 +4.87%（Sharpe +0.259），配对日差 -1.58 bps/d（val -1.82 / holdout -1.08），z=-0.200 / z_week=-0.191（vs z_20=3.023），200 次同活跃周随机配对与方向翻转安慰剂分位仅 59.5%，判 fail。三腿等权（B_S20 + H1 + H2）虽将 MaxDD 压至 -12.80%（两两相关 -0.309 / -0.011 / +0.006），但全期收益降为 -0.54%（SR +0.028）。',
    ],
    table: {
      head: ['阶段 / 假设', 'K', '类型', '收益 / Sharpe / MaxDD', '配对增量 / z 值', '安慰剂分位 (n=200)', '结论'],
      rows: [
        ['B_S20 基线 (val+ho 537d)', '-', '-', '+3.45% / +0.215 / -21.10%', '-', '-', '基线'],
        ['H1 Majors-7 TSMOM (fq_crypto)', '19', 'E', '-8.37% / -0.277 / -27.05% (50/50 SR +0.006)', '-2.54 bps/d, z=-0.360 (z_w=-0.345)', '99.5% (均值 -6.20 bps/d)', 'fail'],
        ['H2 1h EG Copula (fq_crypto)', '20', 'E', '-5.75% / -0.003 / -35.55% (50/50 SR +0.163)', '-1.58 bps/d, z=-0.200 (z_w=-0.191)', '59.5% (均值 -2.37 bps/d)', 'fail'],
      ],
    },
    conclusion:
      '截至 K=20（fq_crypto），108/108 洁净新颖加密货币策略 YAML 已全部排查并完成闭环检验，无一候选通过增量 S1 门槛，严格零代码落地、不修改任何线上配置、data/data.db 或 fq_us S2 对照组。研究结论诚实归档为：108 份加密 YAML 中没有值得接入当前策略层的候选（1,388 份洁净美股候选保留至 fq_us S2 结束后独立评估）。',
    source:
      'docs/research/2026-11-27-crypto-108-yaml-deep-audit.md | docs/research/2026-11-27-fq-crypto-108-winners-s1-prereg.md | docs/research/2026-11-27-fq-crypto-108-s1-report.md',
  },
  {
    id: 'crypto-yaml-corpus-s1-2026-11-26',
    date: '2026-11-26',
    title: '4,214 篇外部 YAML 语料分诊与加密货币双轨（fq_crypto K=17/18 + crypto_llm K=12）S1 检验',
    domain: '加密货币 | fq_crypto & crypto_llm | YAML 语料分诊 / S1',
    verdict: 'none',
    verdictText:
      '4,214 YAML 盘点完毕 | 三项正交 S1 均 fail（H1 z=+0.546 / placebo 15.5%; H2 z=-0.468 / placebo 48.5%; H3 z=+0.180 / placebo 42.1%）| 失败零污染不改生产代码',
    idea: '对 NAS 外部论文管线产出的 4,214 份策略 YAML 进行全量可复现性筛选与去重（122 份洁净加密货币纯 OHLCV/资金费策略中筛选 108 份新颖候选；1,388 份洁净美股候选保留不动以保护在跑 fq_us S2 对照组 B_base vs B_volscale），严格零前瞻冻结三项正交单因子 S1 预注册：fq_crypto H1（K=17，ssrn/7301919 自身历史 364d TS-Rank 混合）、fq_crypto H2（K=18，ssrn/7115197 三日等权重叠仓）、crypto_llm H3（K=12，ssrn/7270348 严格闭合 1h 线量价操纵可信度 P20 闸门）。',
    bullets: [
      'S0 全库分诊（4,214 份 YAML）：100% 含显式规则，检出 122 份仅依赖交易所 OHLCV + 资金费率的加密货币策略（108 份未与现有账本重复）与 1,388 份洁净美股策略（本轮不启动，避免干扰 12-01 启动的 fq_us S2）。',
      'fq_crypto H1（K=17，TS-Rank w=364, min_history=182，NautilusTrader 1.222.0 537 日 / 79 周）：基线 B_S20 合计 -21.17%（Sharpe -0.542, MaxDD -40.72%, Funding $9,211），H1 合计 -6.46%（Sharpe -0.155, MaxDD -24.17%, Funding $2,923），配对增量 +2.84 bps/日（val -1.56 / holdout +11.71 bps/日），z_stat=+0.546 / z_week=+0.493 / z_nw3=+0.543（远低于 z_17=2.974）。200 次匹配秩差置换安慰剂均值高达 +5.19 bps/日（中位 +5.11 bps），H1 仅排第 15.5% 分位，说明表面减亏源自稀释原高资金费拥挤 Leg 与排除次新币而非真实时序排名 Alpha；在 ALL4_live_paper（-20.47% vs -14.22%）与 ALL4_minus_vol_adaptive（-24.65% vs -8.54%）叠加下均明显跑输 B_S20，判 fail。',
      'fq_crypto H2（K=18，三日重叠 Tranches，零自由参数）：合计 -26.14%（Sharpe -0.709, MaxDD -37.96%），成交笔数从 4,705 暴增至 15,086（3.2 倍），止损从 255 升至 407 次，配对增量 -1.19 bps/日（z_stat=-0.468 / z_week=-0.445 vs z_18=2.991），200 次安慰剂分位 48.5%，判 fail。Phase 0/1/2 三相位均值 -26.15%（Sharpe -0.729, 极差 10.60pp）几乎与 H2 -26.14% 重合，证明叠仓只去除了起始锚点离散度而无净 Alpha。',
      'crypto_llm H3（K=12，P20 量价可信度入场闸门，NAS binance_um 1h 覆盖率 100.0% / 0 缺失，n=666）：剔除 128 笔（19.22%），总 R 变动 -2.97R；all_avg_r=+0.0444R → kept +0.0495R（被拒均 R +0.0232R，95% CI [-0.1651, +0.2114]），配对增量 +0.0051R（dev +0.0319R / holdout -0.0178R），z=+0.180（vs z_12=2.865），2,000 次安慰剂分位 42.1%，判 fail。分样本 mac-nofx（n=242, z=+0.933, placebo 91.2%, +6.70R）与 pooled_6_paper（n=424, z=-1.774, placebo 4.15%, -9.66R，被拒单均值 +0.1401R）呈反向分化，不足以推广。',
    ],
    table: {
      head: ['假设 / Track', 'K', '变化类型', '收益 / R 对比', '配对增量 / z 值', '安慰剂分位', '结论'],
      rows: [
        ['H1 自排名 TS-Rank (fq_crypto)', '17', 'E', '-6.46% vs -21.17% (Sharpe -0.155 vs -0.542)', '+2.84 bps/d, z=+0.546 (z_w=+0.493)', '15.5% (n=200)', 'fail'],
        ['H2 三日重叠 Tranche (fq_crypto)', '18', 'C', '-26.14% vs -21.17% (Sharpe -0.709 vs -0.542)', '-1.19 bps/d, z=-0.468 (z_w=-0.445)', '48.5% (n=200)', 'fail'],
        ['H3 P20 操纵可信度闸门 (crypto_llm)', '12', 'B', '+0.0495R vs +0.0444R (n=666, -2.97R)', '+0.0051R, z=+0.180 (z_12=2.865)', '42.1% (n=2000)', 'fail'],
      ],
    },
    conclusion:
      'K=17/18（fq_crypto）与 K=12（crypto_llm）全部诚实记录至 data/evolution/ledger.jsonl 并判 fail。三项研究严格止步于 S1，零代码接入生产或模拟盘系统，现有线上配置、data/data.db 与 fq_us S2 对照组完全不动。洁净加密货币 YAML 库其余高优先独立线索（如 ssrn/7115459 崩溃态风险管理时序动量、ssrn/7157403 HRP 组合去噪）留待后续独立预注册评估。',
    source:
      'docs/research/2026-11-26-yaml-corpus-triage.md | docs/research/2026-11-26-fq-crypto-yaml-s1-report.md | docs/research/2026-11-26-crypto-llm-credibility-gate-s1-report.md',
  },
  {
    id: 'fq-us-stop-exit-s1',
    date: '2026-11-21',
    title: 'fq_us 单仓止损口径（K=14 无止损 / K=15 ±30% 宽止损）与出场开关 S1 检验',
    domain: '美股 · factor_quant · 止损口径 / 出场机制 S1',
    verdict: 'partial',
    verdictText:
      'S1 K=14/15 均 fail（D3 z=+0.249 / -0.475）· 证实 vol_adaptive_stop（D3 z=-3.072）与 rolling_exit 均有害 · 发现显著多空止损不对称性（仅空头 30% 止损三池占优）',
    idea: '针对线上美股模拟盘（14 笔已平仓中 12 笔由默认 ±20% 止损触发）的问题，在严格预注册（PREREG_SHA256 e7ee60f5...）与统一 NautilusTrader 1.222.0（next_open 盘中原生 STOP_MARKET + US carry 10bp）下，于 D3（S&P 500 498，175 期）、D2（bStock 90，62 期）与 D1（2006–2011 崩盘期，69 期）上对比基线 B_S20（±20% 止损）与 H1（K=14 关闭单仓止损）、H2（K=15 放宽至 ±30%），配 D3 n=40 / D2 n=100 匹配退出率随机止损安慰剂，并做非-K 阈值扫描、vol_adaptive_stop / rolling_exit 消融及 B_volscale 交叉复核。',
    bullets: [
      'S1 主检验（D3 175 期，next_open + STOP_MARKET）：B_S20 总收益 -8.55%（Sharpe -0.035, MaxDD -32.22%, 1,660 次止损）；H1（K=14，0%/0%）总收益 -7.46%（MaxDD -30.75%），配对期均差 +0.84 bp/期（half1 +0.69 / half2 +0.98），z=+0.249（远低于 z_14=2.9137），判 fail；H2（K=15，±30%）总收益 -10.20%（708 次止损），配对期均差 -0.97 bp/期，z=-0.475（vs z_15=2.9352），判 fail。',
      'D2（bStock 90 可部署池，62 期）与安慰剂归因：H1 总收益从 +86.87% 升至 +131.63%（Sharpe 0.723 → 0.896, MaxDD -30.28% → -26.20%, +32.93 bp/期, z=+1.842），H2 升至 +106.79%（+15.86 bp/期）；但 100 次匹配退出率随机止损安慰剂显示，B_S20 每期约 3.77 笔止损让释放现金闲置至月底，随机取消同等退出即已贡献 +24.42 bp/期（约占 H1 增量的 74%），H1 / H2 安慰剂分位仅 82.0% / 60.0%（均 <90%）。',
      '非-K 出场开关消融（铁证保持关闭）：vol_adaptive_stop 在 D3 上造成显著伤害（-8.55% → -17.10%，-5.72 bp/期，z=-3.072，止损从 1,660 暴增至 3,810 次），在 D2 亦拖累 -13.8pp；rolling_exit 令成交笔数暴增 5 倍并在三池均拖累 B_S20（D3 -1.24 / D2 -4.68 / D1 -1.02 bp/期）。',
      '核心结构发现（强烈多空不对称性）：多头止损在三池均为纯洗盘——B_S20 多头止损后至月底平均反弹 +3.00%（D3，56.8% 反弹）、+5.51%（D2）与 +5.04%（D1，67.8% 反弹），30% 多头止损后更是反弹 +7.32%（D3）/+7.95%（D1）；相反，空头止损在崩盘期提供真实尾部保护（D1 止损后空头继续轧空 -1.43% / -2.54%）。非-K 对照 S_short30_only（多单 0% / 空单 30%）在 D1 崩盘期同时为 B_base（-28.67% vs -32.53%, MaxDD -33.31%）与 B_volscale（-14.94% vs -19.11%, z=+2.335）全场第一，并在 D2/D3 均跑赢 B_S20 与 H2_S30。',
    ],
    conclusion:
      'H1（K=14）与 H2（K=15）已诚实落账 ledger.jsonl 判 fail；严格不中途修改现行冻结的 fq_us S2 对照组（B_base vs B_volscale），且继续保持 vol_adaptive_stop=false 与 rolling_exit=false。工程侧已同步补齐美股模拟盘止损价持久化（stock_paper_positions.stop/initial_stop）与 /api/positions 展示透出。待本轮 S2 结束后，建议将非对称「多单无止损 + 空单 30% 止损」（long_stop_pct=0, short_stop_pct=0.30）作为独立 K=16 候选预注册检验。',
    source:
      'docs/research/2026-11-21-fq-us-stop-exit-s1-report.md · docs/research/2026-11-21-fq-us-stop-exit-s1-prereg.md · scripts/backtest/fq_us_stop_exit_study.py',
  },
  {
    id: 'fq-us-resmom-decrowd-s1',
    date: '2026-11-20',
    title: 'fq_us 残差动量（K=12）与相关性去拥挤加权（K=13）S1 检验及 B_volscale 独立复核',
    domain: '美股 · factor_quant · 截面动量 / 去拥挤 S1',
    verdict: 'none',
    verdictText:
      'S1 K=12/13 均 fail（H1 z=-0.045, placebo 0.0%, D2 暴跌 -40.61%；H2 z=-0.400, placebo 50.0%）· 独立 NT 回放再次确认现行 S2 候选 B_volscale 三池占优',
    idea: '针对美股 12-1 截面多空动量基线 mom_ls_invvol_v1 的 Beta 崩盘与板块拥挤问题，在严格预注册（PREREG_SHA256 4955dd20...）与统一 NautilusTrader 1.222.0 + US carry 引擎下（同期修复 NT 默认 RiskEngine 100/s 限速导致 S&P 500 调仓静默拒单的缺陷），在 D3（S&P 500 498，主集）、D2（bStock 90，可部署池）与 D1（2006–2011 崩盘压力池）上检验 H1（K=12，Blitz 2011 残差动量）与 H2（K=13，60d 正相关惩罚去拥挤），并交叉复核冻结中的 B_volscale。',
    bullets: [
      'D3 主集（175 个 20 交易日调仓期，2012-11 至 2026-10）：B_base -6.39%（Sharpe -0.012, MaxDD -30.30%, 手续费 $10,819）；H1（K=12）总收益 -5.57%（Sharpe -0.043, MaxDD -23.26%），但换手/手续费暴增近 3 倍（$29,627, 51,890 笔），配对期均差 -0.87 bps/期（half1 +8.97 / half2 -10.60），z=-0.045（vs z_12=2.865），30 次随机置换 Beta 安慰剂均值 +6.35 bps/期，实际 H1 仅 0.0% 分位（0/30），判 fail。',
      'H2（K=13，60d 相关性去拥挤）：多/空 N_eff 仅温和提升 3.35/3.67 → 3.62/3.90，总收益 -7.01%（Sharpe -0.021, MaxDD -29.95%），配对期均差 -0.54 bps/期（half1 -1.10 / half2 +0.01），z=-0.400（vs z_13=2.891），30 次随机重排惩罚系数安慰剂均值 -0.62 bps/期，实际 H2 处于 50.0% 分位（与噪声无异），判 fail（因两者主门 z<1.0 已确定性锁定 fail，安慰剂在 n=30 无效早停并在账本如实披露 prereg_placebo_n=200）。',
      'D2（bStock 90 可部署池，62 期）与 D1（2006–2011，69 期）：H1 剔除 SPY Beta 在现代高 Beta 成长主线主导的 D2 上灾难性失效（-40.61%, Sharpe -0.691, MaxDD -47.35%, z=-2.792），虽在 D1 2009 崩盘期将 MaxDD 从 -35.75% 压至 -13.74% 但手续费近 3 倍（$10,834 vs $4,103）；H2 在 D2（+129.40% vs +130.97%）与 D1（-32.13% vs -31.76%）均微弱拖累。',
      'B_volscale（现冻结 S2 候选 490f8b28...）在独立 NautilusTrader 1.222.0 回放中全面占优：D3 唯一正收益 +9.68%（Sharpe +0.141, MaxDD 减半至 -15.77%, +7.94 bps/期, z=+1.316）；D2 +124.06%（Sharpe 0.960 / Calmar 0.878 全场第一，MaxDD -20.28%）；D1 崩盘期 MaxDD -21.22%（+26.44 bps/期, z=+1.436）且手续费更低（$3,624）。',
    ],
    conclusion:
      'H1（K=12）与 H2（K=13）均已诚实落账 data/evolution/ledger.jsonl 判 fail，不修改 quant_targets.py；严格保留冻结中的 fq_us S2 对照组（1025e717 B_base vs 490f8b28 B_volscale，2026-12-01 启动）。同步修复的 Go 美股随动文件 horizon=0 止损缩放 Bug 与 nt_engine 100/s 限速缺陷均已通过竞态/单测验证。',
    source:
      'docs/research/2026-11-20-fq-us-resmom-decrowd-s1-report.md · docs/research/2026-11-20-fq-us-resmom-decrowd-s1-prereg.md · scripts/backtest/fq_us_resmom_decrowd_study.py',
  },
  {
    id: 'fq-crypto-squeeze-cooldown-s1',
    date: '2026-11-20',
    title: 'fq_crypto PR #121 四开关消融与 K=16 空头防轧空保护包（1/σ² + 轧空禁空 + 10日冷却）',
    domain: '加密 · factor_quant · 风控开关消融 & 空头防轧空 S1',
    verdict: 'partial',
    verdictText:
      'S1 K=16 fail（z=-0.270, placebo 68.0%，10日冷却 -4.33 bps/d 反伤）· 但四开关消融发现关闭 vol_adaptive_stop 后合并收益翻倍（+5.40% → +10.97%）、Calmar 翻倍（0.193 → 0.389）',
    idea: '基于 2026-11-19 对 fq_crypto 的高 ROI 诊断，在 scripts/backtest/nt_engine.py（NautilusTrader 1.222.0 + 8h 真实币安资金费率 + 原生 STOP_MARKET 盘中止损）上并行完成：(1) 非-K 描述性诊断：PR #121 四开关（regime_tilt、rolling_exit、vol_adaptive_stop、drawdown_scale）的单加与留一消融；(2) 严格预注册 S1（fq_crypto K=16，PREREG_SHA256 c4d5478e...）：检验空头防轧空三件套 C1（全状态 1/σ² 空头加权 + ret3≥P90 或 vol5/vol30≥2x 禁空 + 10日同向止损冷却）相对固定 ±20% 止损基线的增量，配 200 次匹配随机安慰剂。',
    bullets: [
      'PR #121 四开关消融（val 360d + holdout 176d = 534d 合并）：无止损 B0 -27.21%（MaxDD -42.94%）；固定 ±20% 止损 B_S20 -9.13%（Sharpe -0.096, MaxDD -31.65%）；当前线上四开 ALL4_live_paper +5.40%（Sharpe +0.270, MaxDD -18.95%, Calmar 0.193, 380次止损）。',
      '留一消融定位正负贡献：regime_tilt 是第一保护项（去掉后跌至 -16.27%, Sharpe -0.490）；rolling_exit 是第二正贡献（去掉后跌至 -5.33%, Sharpe -0.044，仅增 $627 手续费却增厚 +$10,730 净利，推翻高换手磨损担忧）；drawdown_scale 压缩 MaxDD 7.33pp（-26.28% → -18.95%）；唯一净拖累项是 vol_adaptive_stop —— 关闭它（ALL4_minus_vol_adaptive）后合并收益从 +5.40% 翻倍至 +10.97%，Sharpe +0.270 → +0.416，Calmar 0.193 → 0.389（全场最高），holdout +14.75%（Sharpe +1.168, 胜率 55.43%），MaxDD 几乎不变（-18.97%），止损减少 105 次（380 → 275）。',
      'S1 K=16（C1 vs B_S20，z_16=2.955）：合并收益 -13.41% vs -9.13%，配对日均差 -0.783 bps/d（val -0.033 / holdout -2.322 bps/d），z=-0.270，200 次匹配随机安慰剂 68.0% 分位，判 fail 并记账 ledger K=16。',
      '组件归因：10日止损冷却 C1c 是主要负贡献（-4.334 bps/d, z=-1.764, 合并 -28.70%, MaxDD -43.42%）—— 山寨币轧空打止损后常立即均值回归下跌，强制禁空 10 天错失最佳回落段；C1a（1/σ²）中性（+0.018 bps/d, z=0.016）；C1b（轧空过滤）在 holdout 反转失效（val +1.722 / holdout -1.993 bps/d）。',
    ],
    conclusion:
      '明确否决 C1 三件套（10日冷却、全状态 1/σ²、ret3/vol5 禁空过滤）不落代码、不改实盘。同时四开关消融给出清晰的高 ROI 配置建议（待用户审批）：关闭 fq_crypto 模拟盘的 vol_adaptive_stop（回退固定 20% 保护止损），保留 regime_tilt + rolling_exit + drawdown_scale；并已在 factor_mining/ensemble.py 落地 opt-in 的 FM_IC_DEDUP（训练期月度 IC 相关 <0.50 去重）与 FM_DSR_GATE（DSR(N_eff)≥0.95 门控）。',
    source:
      'docs/research/2026-11-20-fq-crypto-squeeze-cooldown-s1-report.md · docs/research/2026-11-20-fq-crypto-squeeze-cooldown-s1-prereg.md · scripts/backtest/fq_crypto_squeeze_cooldown_study.py',
  },
  {
    id: 'crypto-llm-cost-gating-s1',
    date: '2026-11-18',
    title: 'crypto_llm AI 调用降频与事件门控省费机制（G1 全阻断跳过 / G2 15m 静默，K=10..11）',
    domain: '加密 · crypto_llm · AI 推理成本门控 & 账务审计',
    verdict: 'none',
    verdictText:
      'S1 判 fewer_trades（crypto_llm K=10..11，placebo_pct=50.7% / 51.6% < 90%）· G1 跳过 48.63% 调用且 0/410 误杀开仓，但含 213 次 ai_close 延后边界 · 发现 Go ai_charges 虚计 4,729 次幽灵调用',
    idea: '承接 AlphaIllusion P5 审计结论（mac-nofx 真实 AI 调用成本吞噬大量费后净利），在严格预注册（PREREG_SHA256 6bed6419...）下检验两项因果门控：G1（K=10，candidate_verdicts 全 blocked 时跳过 LLM，省 $0.01/次）与 G2（K=11，G1 + 15m 低波 BTCUSDT 1h 静默冷却）；对照组为各交易员内部 2,000 次同跳过率随机抽取。',
    bullets: [
      '主队列 pooled-6-paper（8,670 次真实 LLM 周期，410 笔匹配交易，coverage_error=0.0049，25 UTC 日 / 5 周）：基线交易净利 +$16.11，真实 AI 成本 -$86.70，扣 AI 费真实净收益 -$70.59。',
      'G1（K=10，全候选 blocked 跳过）：跳过 4,216/8,670（48.63%）调用省 +$42.16，误杀 0/410（0.0%）开仓（mac-nofx post-10/10 同样 0/96 误杀，省 $6.76），总净增量 +$1.6864 ± $0.3513/天（z=4.8009，dev +1.1708 / holdout +2.1623）；因随机跳过 48.63% 同样省 $42.16 且基线单笔净利近零，安慰剂均值 $1.6863/天（placebo_pct=50.7% < 90%）判 fewer_trades；同时跳过周期涵盖 213/380 次 ai_close 主动平仓。',
      'G2（K=11，G1 + 15m 静默降频）：跳过 6,094/8,670（70.29%）调用省 +$60.94，但错失 110/410（26.83%）开仓（-$17.02），z=0.3853（SE=$4.5594/天），holdout=-$5.8397/天（placebo_pct=51.6%），判 fewer_trades 淘汰。',
      '系统级 Bug 定位：trader/auto_trader_loop.go:223-227 在 aiDecision != nil 时无条件写 ai_charges，将 kernel/engine_analysis.go:215 零耗时 Regime skip 一并计费；mac-nofx 7,863 次真实 LLM 调用却被记账 12,592 笔（$121.524），虚增约 4,729 次幽灵成本。',
    ],
    conclusion:
      'G2 明确淘汰；G1 虽能零误伤开仓地砍掉近半数“全 blocked 巡检调用”，但当前样本期基线平均交易净利近零导致随机减半同样省费，且跳过 213 次 ai_close 的平仓时序未做盘口价格重放，不直接改实盘或上 S2。先期可直接修复 Go 端 ai_charges 未过滤 ai_request_duration_ms > 0 的记账失真；另外已同步将 dsr_audit.py 接入 scripts/factor_mining/run_nightly.sh 作为只读夜间过拟合质检门控。',
    source:
      'docs/research/2026-11-18-crypto-llm-cost-gating-s1-study.md · docs/research/2026-11-18-crypto-llm-cost-gating-s1-prereg.md · scripts/backtest/crypto_llm_cost_gating_study.py',
  },
  {
    id: 'ltw-crypto-factors-s1',
    date: '2026-11-18',
    title: 'Common Risk Factors in Cryptocurrency（Liu, Tsyvinski & Wu 2022, NBER w25882）样本外复现与 fq_crypto 增量 S1 检验',
    domain: '加密 · factor_quant + 外部论文 · 横截面动量 / 三因子定价',
    verdict: 'none',
    verdictText:
      'S1 fail（fq_crypto K=15, z=0.7102 < 1.0, z_K=2.9352）· 安慰剂 95.0%（非稀释幻觉），回撤与前向波动率改善但 78 周统计功效不足 · 不开 S2、不改实盘',
    idea: 'LTW (2022) 提出加密货币截面存在 9 个显著异象，且 (CMKT, CSMB, CMOM) 三因子定价模型中的 3 周动量 r21（CMOM）在大市值池表现稳健。严格预注册（PREREG_SHA256 4eb43cf0...）在 NAS MariaDB crypto_klines（100 个永续日线，2020–2026）与 NautilusTrader 1.222.0 上完成：(A) 9 异象样本外复现；(B1) 现行 h=3 7 因子基线对 LTW 三因子的 HAC 跨越回归；(B2) E 类增量：50% 现行 7 因子 + 50% r21 等权混合（K=15）对比基线，并配 200 次 r21 随机截面置换安慰剂。',
    bullets: [
      'Part A（2020–2026 严格样本外，每周调仓 next_open 5bp+3bp，2,437 天）：SIZE_EW（−ADV20）Sharpe 1.066（t=2.75，2020–2022 1.401 → 2023–2026 0.742）、PRC_EW 0.953、MAXDPRC_21_EW 0.977；短期动量 r7 失效（Sharpe 0.147），而 3 周动量 r21 在大流动性半池（above_median_ADV20，年化 +21.38%，Sharpe 0.694）大幅跑赢小流动性半池（+0.94%，Sharpe 0.229），复现出 LTW 的市值异质性。',
      'Part B1（1,630 天跨越检验，NW HAC 7 滞后）：现行 fq_crypto h=3 7 因子基线 B 对 LTW 三因子回归年化 α=+20.78%（t=1.744），R²=0.2485，β_CMKT=−0.2392（t=−13.57），β_CSMB=−0.0116（t=−0.19），β_CMOM=−0.1105（t=−1.89），证实 r21 与现行 7 因子信息正交互补。',
      'Part B2（S1 fq_crypto K=15，E 类，z_K=2.9352）：val（365d）C1 总收益 +43.30% / Sharpe 1.365 / MaxDD −14.63%（vs B +30.06% / 1.017 / −19.72%）；holdout（180d）C1 −12.39% / MaxDD −19.51% / 波动 24.81%（vs B −18.79% / −27.69% / 40.57%）。虽然 200 次随机截面置换安慰剂达 95.0% 分位（安慰剂均差 −0.0000964 vs C1 +0.0002675/日），但周聚类 Δ=+0.0002675 ± 0.0003767，z=0.7102 < 1.0，按冻结规则判 fail 并记录至 evolution ledger K=15。',
    ],
    conclusion:
      'LTW (2022) 的规模效应与“大流动性币动量更强”结构在 2020–2026 永续池仍可复现；r21 与现有 7 因子混合能在两个窗口同步压缩回撤（MaxDD 收窄 5–8 pp）并击败 95% 随机置换，但受限于 78 周样本高波动差 SE（≈13.8%/yr），统计显著性仅 z=0.7102 未过预注册门槛，已诚实记账 fail 淘汰，不开设 S2 亦不改动实盘。',
    source:
      'docs/research/2026-11-18-ltw-crypto-factors-s1-study.md · docs/research/2026-11-18-ltw-crypto-factors-s1-prereg.md · scripts/backtest/ltw_crypto_study.py',
  },
  {
    id: 'deflated-sharpe-ratio-audit',
    date: '2026-11-18',
    title: 'Deflated Sharpe Ratio（Bailey & López de Prado 2014）与 `nofx` 因子库多重检验审计',
    domain: '加密 + 美股 · 外部论文 · 多重检验 / 研究可靠性',
    verdict: 'none',
    verdictText:
      '方法复现成立（quantjourney 误差 0.0）· 暴露 zoo 挖掘前端无 DSR 门控：加密 h=3 NT 验证+前向 DSR=0.0067（N_eff=5341.7）· 仅诊断不改实盘',
    idea: 'Bailey & López de Prado (2014) 提出结合有效独立试次数 N_eff = ρ̂ + (1−ρ̂)M、截面 Sharpe 方差与非正态偏度/峰度惩罚的 Deflated Sharpe Ratio（DSR）。对照审计 quantjourney.py:deflated_sharpe、history.jsonl 真实总评估试次 M（加密 20,125/周期、美股 21,003/周期）与留存 crypto/us zoo（13,733 / 233 因子）、ledger.jsonl S1 门槛，并用 NAS MariaDB crypto_klines + NautilusTrader 1.222.0（含 8h 永续资金费率）重放现行生产 fq_crypto h=3 与 h=7 主链。',
    bullets: [
      '代码对账：quantjourney.deflated_sharpe 与论文 Eq.(1)–(2) 误差为 0.0，但 factor_mining/evaluate.py 与 ensemble.py 从未调用它，也未计算真实总试次 M、N_eff 或验证期 SR 方差。',
      '全量挖掘真实自由度（Eq. 8–9，history.jsonl 原始评估试次 + 留存月度 IC 相关均值）：加密 h=1（M=20,125 [留存 9,117], ρ̂=0.4045 → N_eff=11,985.7, val DSR=0.0011）、h=3（M=20,125 [留存 4,425], ρ̂=0.7346 → N_eff=5,341.7, val SR=0.02975 vs SR₀=0.1978, val DSR=0.0334）、h=7（M=20,125 [留存 191], ρ̂=0.7523 → N_eff=4,985.1, val DSR=0.0016）；美股 h=5（M=21,003 [留存 192], ρ̂=0.8829 → N_eff=2,459.5, mean val SR=−0.195）、h=10（M=21,003 [留存 41], ρ̂=0.8864 → N_eff=2,386.4, mean val SR=−0.375），印证美股纯量价公式库高度同质与枯竭。',
      'NAS MariaDB + NautilusTrader 重放（val+holdout 542 天，next_open，5bp 费 + 3bp 滑点 + 8h 永续资金费率）：现行 h=3（7 因子）总收益 −2.39%（QuantStats Sharpe 0.123, MaxDD −40.58%, 期峰度 3.88 / 日峰度 7.41，累计资金费支出 $7,251.2），单次尝试 DSR=0.5663，计入 N_eff=5,341.7 后 DSR=0.0067（z=−2.47）；h=7（f_8dd9bbca）总收益 −6.36%（Sharpe −0.066, MaxDD −42.32%），DSR(N_eff)=0.0000（z=−4.61）。',
      '账本对比：ledger.jsonl 当前 S1 Bonferroni z_K（fq_crypto K=15 为 2.9352）严于独立 EVT 极值门槛（1.7707），系统真正漏洞在 S0/挖掘准入前端累计 20,000+/周期的无惩罚搜索。',
    ],
    conclusion:
      '定位当前 fq_crypto 模拟/样本外表现平庸的核心原因：挖掘前端缺少基于真实总试次 N_eff、永续资金费率与非正态峰度的 DSR 质检门控。已将 dsr_audit.py 接入 run_nightly.sh 作为 ensemble 产出后的强制只读质检（要求 DSR(N_eff) ≥ 0.95 才视为统计过线），实盘与冻结 evaluate.py 不做自动修改。',
    source:
      'docs/research/2026-11-18-deflated-sharpe-ratio-assessment.md · scripts/backtest/dsr_audit.py · scripts/backtest/tests/test_dsr_audit.py',
  },
  {
    id: 'alpha-illusion-audit',
    date: '2026-11-18',
    title: 'AlphaIllusion（Ye 等 2026, arXiv:2605.16895）LLM 交易幻觉评估与 `nofx` 实盘路径审计',
    domain: '加密 + 美股 · 外部论文 · LLM 校准与推理成本审计',
    verdict: 'none',
    verdictText:
      '审计实证成立（不改实盘）· data.db 515 笔决策 ECE=0.2462（自报胜率与真实 R 近零相关）· 手续费吞噬全库 67.9% 毛利、AI 成本再侵蚀净利',
    idea: 'AlphaIllusion 指出 LLM 交易面临六大部署陷阱（P1 记忆泄露、P2 标的池错配、P3 反事实空档、P4 认知过度自信、P5 Token/交易费吞噬收益、P6 Lo 2002 短期夏普标准误）。使用只读审计脚本直接检验 data/data.db（945 笔已平仓按 net_pnl = realized_pnl - fee 真实扣费口径、双键 (trader_id, entry_order_id) 匹配决策与 ai_charges）及 Go 内核 MinConfidence 硬门控。',
    bullets: [
      'P4 认知过度自信验证：Go 端当前用自报 confidence 做开仓硬门控（加密 min_confidence≥70–75；美股 kernel/stockengine/validate.go 硬编码 MinEntryConfidence=80）。515 笔匹配平仓实证 ECE(10-bin)=0.2462，平均自报胜率 73.36% vs 真实扣费胜率 48.74%（高估 +24.6 pp），Spearman 相关近零（ρ(conf, win)=+0.0262, ρ(conf, R)=+0.0231）；主力 [70, 75) 403 笔扣费净亏 −$46.98，confidence≥80 的 14 笔胜率仅 35.71%、净亏 −$27.98，劣于 [75, 80) 档（51.61%, +$97.92）。',
      'P5 费与推理成本拖累 + P6 Lo(2002) 窗口标准误：全库 945 笔毛利 +$410.75，扣交易所手续费 $278.73 后净利仅剩 +$132.02；mac-nofx（82 天，464 笔）毛利 +$201.85 → 扣交易所费 $26.98 净利 +$174.87 → 再扣账面 AI 费 $121.99 后真净利仅剩 +$52.87（吞噬 69.8% 费后净利；剔除 Regime skip 幽灵记账后真实 LLM 调用仍耗约 45%）；日历日年化 SR=4.229 ± 2.135（95% CI [0.044, 8.415]）。S2 因子 ensemble 对照费后净利 +$25.02 扣 AI 费 $62.60 变 −$37.58，候选 −$89.63 扣 $68.03 变为 −$157.66；16–29 天模拟盘 SE(SR)=3.5–4.8，CI 全跨 0。',
      'P2 标的池拆解（945 笔）与 P3 漏斗：crypto_alt 853 笔扣费净赚 +$665.09（mac-nofx 423 笔 avgR +0.1230），crypto_major 61 笔 −$431.16，tokenized_us_etf 31 笔扣费胜率 22.58%、avgR −0.2481、净亏 −$102.31；全库决策动作中 wait+hold 占 98.6%，大量 AI Token 消耗在无效轮询。',
    ],
    conclusion:
      '审计证实 P2/P4/P5/P6 均在 nofx 真实存在。后续建议在 crypto_llm/us_llm 另立 S1 试验：(1) 事件/波动门控降频砍掉无效 wait 轮询（省 P5 Token 费）；(2) 消融或用经验胜率替代未经校准的 MinConfidence=80 硬截断。本轮零修改实盘与策略配置。',
    source:
      'docs/research/2026-11-18-alpha-illusion-assessment.md · scripts/backtest/alpha_illusion_audit.py · scripts/backtest/tests/test_alpha_illusion_audit.py',
  },
  {
    id: 'size-tier-split-s1-audit',
    date: '2026-11-15',
    title: '全线交易员/数据源大小盘拆分可行性审计与增量 S1 检验（crypto_llm / fq_crypto / fq_us）',
    domain: '加密 + 美股 · LLM + factor_quant · 池分层与双袖套拆分',
    verdict: 'none',
    verdictText:
      '8 组 S1 全判 fail / fewer_trades（crypto_llm K=7..9 · fq_crypto K=13..14 · fq_us K=9..11）· 全部未跑赢现行线上基线，不拆分、不融合',
    idea: '审计当前全部 12 个运行中交易员与本地数据源拆分大盘/超大盘股（mega_large）vs 中小盘股（mid_small）的工程可行性，并严格以“相对现行线上系统增量 Δ（不设单独正收益门槛）”为判准，完成三线预注册离线 S1 检验。',
    bullets: [
      '工程与数据源拆分可行性（12 个 is_running=1 交易员）：美股 factor_quant（1025e717 / 490f8b28）底层 D3（498 股，176/176 期双层均 ≥16 股）与 bStock90（63/63 期 mega_large≥27、63/63 期 mid_small≥10）可干净拆分，当前仅 quant_targets._build_us_targets 未暴露 tier 参数；美股 LLM（us-stock / 美股大师 / 美股做空模拟-候选/对照）Go 端 ScanSizeTier 与 stockengine.ClassifySizeTier 已就绪，但仅 6 笔已平仓（5 mega_large + 1 mid_small，stock_theses 近 14 条 100% mega_large），远低于 min_n=100 统计门槛；加密 factor_quant（ae795edd）Python/Go 分层代码与 crypto/daily（60 核 = 21 mega_large + 39 mid_small）均已就绪；加密 LLM（mac-nofx 与两对对照/候选）当前共用 CoinSourceConfig（ai500 + piggy_dash + short_scan, min_oi=5），混入 34.5% mega_large、42.0% mid_small 与 23.5% 代币化美股/ETF/小币，且 Go 端 CoinSourceConfig 尚未加 SizeTier。',
      'crypto_llm（C1/C2/C3，K=7..9，z_K(9)=2.7729，n=226 mac-nofx 实盘 + pooled-5 n=508 交叉检查，2000 次随机安慰剂）：现行全池基线 avgR=+0.1285R；C1（剔除无 20d 日线历史币，保留 173/226）Δ=−0.1380R（z=−1.58，安慰剂 16.0%，fail）；C2（仅保留 100 币池，106/226）Δ=−0.1480R（z=−0.87，fewer_trades）；C3（仅保留 mega_large ADV20≥$100M，78/226）Δ=−0.0974R（z=−0.44，fewer_trades）。分层拆解中 mega_large（+0.0311R）vs mid_small（−0.0428R）差额微弱（pooled-5 仅差 +0.020R，SE≈0.043），主要正 R 来自代币化/高波异构组（+0.5791R）。',
      'fq_crypto（S2_mid / S1_split，K=13..14，z_K(14)=2.9137，Backtrader + S20h，200 次随机拆池安慰剂）：现行 7 因子 B=all 在 val +26.51%（SR 0.962）/ forward −6.79%（SR −0.359）。拆为纯中小盘多空 S2_mid 后两段全面大亏（val −28.96% SR −1.450，forward −21.96% SR −1.436，Δ=−0.001398，z=−2.62，安慰剂 14.5%，fail）；50% M3_mega + 50% S2_mid 双袖套 S1_split 两段均劣于 B（val −9.73% / forward −6.34%，Δ=−0.000649，z=−1.69，fail）。机制证实 B 的 2025 收益依赖跨层级多空（多头部空中小盘资金费率 +47.47）。',
      'fq_us（U1/U2/U3，K=9..11，z_K(11)=2.8376，Backtrader 原生双腿；D2 B 独立基准复现 +387.8078% 误差 0）：在 D3（n=175）上，U1（mega_large）累计 +10.53% / SR 0.1206（vs B −3.36% / SR 0.0149，期差 Δ=+0.1031%, z=+0.66，dev=−0.0659%, 安慰剂 96.0%，fail），U2（mid_small）亏 −12.75% / SR −0.0809（Δ=−0.0608%, z=−1.80，fail），U3（50/50 双袖套）−0.57% / SR 0.0451（Δ=+0.0212%, z=+0.31，fail）；在现行实盘池 D2（n=62）上，B（+133.72% / SR 0.8974）全面跑赢 U1（+105.81% / SR 0.7376, z=−0.45）、U2（+109.36% / SR 0.7083, z=−0.22）与 U3（+116.76% / SR 0.9022, z=−0.47）。叠加现行线上 490f8b28 的 Volscale 规则后，V(B) 在 D3（+12.43% / SR 0.1707 / MaxDD 14.62%）与 D2（+127.00% / SR 0.9756 / MaxDD 20.11%）上同时全面优于 V(U1)/V(U2)/V(U3)。',
    ],
    conclusion:
      '在严格“对比现行线上系统有增益即可融合”的增量判准下，加密 LLM、加密 factor_quant（h=3）、美股 factor_quant 的大小盘拆分或过滤共 8 组预注册臂全部判 fail 或 fewer_trades；美股 LLM 交易样本过少（n=6）尚不具可检验性。全部保持现行线上默认（不拆分池子、不限制分层、不开启 S2、不改实盘/模拟盘配置）。若后续探索加密纯大盘趋势策略，须用独立大盘重挖的 h=7 因子单独研发并重新立项 S1，而非拆解现有 h=3 混合池系统。',
    source:
      'docs/research/2026-11-15-crypto-llm-tier-filter-s1-study.md · docs/research/2026-11-15-fq-crypto-split-sleeve-s1-study.md · docs/research/2026-11-15-fq-us-size-tier-split-s1-study.md · scripts/backtest/{crypto_llm_tier_split_study,fq_crypto_split_sleeve_study,fq_us_size_tier_split_study}.py',
  },
  {
    id: 'fq-crypto-size-tier-s1',
    date: '2026-11-15',
    title: 'fq_crypto 分层护栏（M1 限仓 / M2 过滤 / M3 重选）S1 与 LLM 大盘挖掘对照',
    domain: '加密 · factor_quant + 因子挖掘 · 市值/流动性分层',
    verdict: 'none',
    verdictText:
      'S1 fail（M1/M2/M3，fq_crypto K=10/11/12）· 护栏牺牲 2025 资金费/离散度换取 2026 抗逼空，两段符号反转 z≈0，不开 S2、不改线上；LLM 大盘重挖 h=7 产出前向 confirmed 因子',
    idea: '承接 Hidden Sharpe 分层研究：线上 crypto/quant_targets（h=3, 7 因子）中小盘（ADV20<$100M）占 61.22% 暴露、空头占 84.9%。预注册检验在现行 7 因子规则（ls_invvol_protected_v1 + S20h）上加入 Go/Python 分层护栏的净增量：M1（max_mid_small_exposure_pct=25，B 类，K=10）、M2（size_tier="mega_large" 执行过滤，B 类，K=11）、M3（build_targets(tier="mega_large") 重选，E 类，K=12），均配独立等暴露 B_x 与 200 次同数量随机安慰剂；同时在隔离沙盒对比含 LLM 的 mega_large vs all 因子挖掘（seed=20261116, llm=20, mutations=100）。',
    bullets: [
      'Backtrader S1 主检验（snapshot_20261108 + 小时线 11225/11225 完整，z_K(12)=2.8653）：M1/M2/M3 拼接 Δ=−0.000005 / −0.000032 / +0.000108，周聚类 z=−0.0189 / −0.0691 / +0.2375，vs B_x Δ=+0.000077 / +0.000153 / +0.000143，安慰剂分位 0.265 / 0.610 / 0.895（全 <0.90），三组全判 fail。',
      '机制拆解（前后两段反向）：forward（2026-05..11 逼空期）B 亏 −6.79%（SR −0.359，MaxDD 27.21%，止损 101 次），M1/M2/M3 全部翻正为 +2.11% / +6.72% / +9.87%（SR +0.311 / +0.908 / +0.767，M2 止损降至 31 次、MaxDD 8.32%）；但 val（2025-05..2026-04）B 赚 +26.51%（SR 0.962，空头资金费收入 +47.47），M1/M2/M3 降至 +18.61% / +13.51% / +11.90%（且 M1/M2 在 val 跑输等暴露 B_x 的 +20.63% / +14.10%）。单因子 f_0ce8b2ee 次要对照呈完全相同反向结构（z=+0.04 / −0.39 / −0.01）。',
      '含 LLM 挖掘对照（tier_ab_20261115，seed=20261116，--llm 20 --mutations 100）：mega_large 在提示词约束下产出 13 条低换手趋势/量价 LLM 因子（0 语法失败），h=7 新增 2 条 accepted，其中 Max($high,20)/$open 验证 SR 1.14、前向 confirmed（fwd_ic=0.1363, fwd_sr=+0.5314）；同参数 all 对照虽在 h=3 接受 2 条因子但前向全部大亏（fwd_sr=−1.53 / −2.23），h=7 为 0 accepted。',
      '美股策略审计（只读 data/data.db）：running 美股策略 scan_size_tier 均为未限制（None）；us-stock 已平仓 6 笔中 5 笔 mega_large 合计 +3.51、1 笔 mid_small（AMC）亏 −1.50；stock_theses 最近 14 条记录全部位于 mega_large。',
    ],
    conclusion:
      '对现行 h=3 混合池因子机械限仓/过滤中小盘不能无条件增厚全期收益，M1/M2/M3 全部 S1 fail（K=10/11/12 写入账本）。维持线上与模拟盘 factor_quant 默认配置（size_tier="all", max_mid_small_exposure_pct=0）不变，不开 S2；若后续考虑加密大盘独立运行，应以大盘池独立挖出的 h=7 趋势因子重新设计并单独立项，而不是直接截尾 h=3 混合池因子。',
    source:
      'docs/research/2026-11-15-fq-crypto-size-tier-s1-prereg.md · docs/research/2026-11-15-fq-crypto-size-tier-s1-study.md · scripts/backtest/fq_crypto_size_tier_study.py · data/factor_mining/fq_size_tier_s1/v1/',
  },
  {
    id: 'hidden-sharpe-ratio-assessment',
    date: '2026-11-15',
    title: '高阶去偏最大夏普比估计（The Hidden Sharpe Ratio, SSRN 7679420）评估与跨市场诊断',
    domain: '加密 + 美股 · 外部论文 · 组合构建 / S0 前沿与过拟合诊断',
    verdict: 'none',
    verdictText:
      '理论与诊断复核成立 · 落地 S0 去偏前沿诊断工具；不改线上交易策略（Prop 4 证明岭组合样本外上限折损，真实截面去偏 H₁ᴸ≈0）',
    idea: 'Chernov, Kelly, Malamud & Schwab (2026, SSRN 7679420) 提出：大特征值主成分占 50% 方差却几乎无风险溢价，大量夏普比沉淀在小特征值中；传统去偏 GRS 估计量因有效惩罚 Ẑ*(z)=z(1+ξ̂(z)) 压制小特征值而下偏。作者通过对 z 解析求导与 Bell 多项式递推恢复高阶项 B_j，给出总体最大平方夏普比无条件几何下界 H₁ᴸ 与 a-次对角上界 H₁ᵁ，同时在 Proposition 4 / Lemma 2 中证明：任何样本岭马科维茨组合权重 π̂_T(z) 的样本外平方夏普比存在不可消除的乘性上限折损 1/Ẑ*′(z)（当 c=P/T>1 时 Ẑ*′(0)≥c/(c−1)>1）。按 AGENTS.md 流程完成全文精读、闭式复现、nofx 真实数据诊断与组合层反事实检验。',
    bullets: [
      '公式与合成 DGP 复现（scripts/backtest/hidden_sharpe_check.py Part A，P=300, T=180, c=1.67，真实年化 R*=2.449）：朴素插值 GRS 虚高至 3.737；0 阶去偏 Θ̂₀=0.2003（总体 B₀=0.2366），1 阶去偏 Θ̂₁=0.0987（总体 B₁=0.0949）；1 阶下界 √H₁ᴸ=2.289、上界 √H₁ᵁ=4.214 准确夹逼真值；岭组合样本外夏普 1.134 严格受限于 Prop 4 上界 2.089（Ẑ*′=1.200）；反事实 1 阶 Neumann 谱恢复组合权重 [(zI+Σ̂)⁻¹+z(zI+Σ̂)⁻²]R̄ 样本外夏普降至 1.096（放大特征向量旋转噪声）。',
      'nofx 加密数据诊断（Part B1/B2）：15 条管理腿训练段朴素夏普 2.66，去偏后 √H₁ᴸ=1.73（SE 2.35，不显著），验证段去偏 Θ̂₀=Θ̂₁=0、√H₁ᴸ=0.24（Prop 4 样本外上限仅 0.23）；45 特征扩展到 P=500 / 2000 个 ReLU 随机特征管理组合时，朴素夏普高达 8.98 / 10.57，但 Stieltjes 去偏后 Θ̂₀=Θ̂₁=0、H₁ᴸ=0.00，证实表观高夏普 100% 来自高维均值噪声 ξ̂(z)。',
      'nofx 美股数据诊断（Part B3）：bStock（90 只大盘/超大盘股）10 特征线性组合去偏 √H₁ᴸ=1.12（Θ̂₁=0，信号全在 0 阶主成分），扩展到 P=500 个 ReLU 随机特征后学习极限乘子 Ẑ*′=1.84、去偏下界归零（0.00）；标普 500 宽池（498 只）线性组合 √H₁ᴸ=1.03，RFF-500 仅微升至 1.10（Prop 4 岭上限 1.02→1.07）。完全印证论文 Section 5.4 Figure 5“超大盘股中非线性随机特征无增量 MSR”的实证结论。',
      '组合层反事实走步检验（Part C，加密 15 腿）：1 阶 Neumann 去偏恢复岭组合在 z∈{0.01, 0.1, 1.0} 下训练段 SR 1.91~2.99，但前向段全部亏损（SR −0.96 ~ −1.06，累计 −5.0% ~ −7.9%），与标准岭 MSRR 一同跑输简单等权基线（前向 SR +0.87，累计 +19.5%）。',
      '大盘 vs 中小盘分层工程落地与试点验证（tier_ab_20261115，seed=20261115，--no-llm --mutations 50）：加密 mega_large（ADV20≥$100M，21 币）去偏 θ̂₀ 与 H₁ᴸ（2.45/2.53/1.39）为混跑池与 mid_small（< $100M，39 币）的 2–4 倍，且在 h=7 产出可转化正夏普的 accepted 因子 Max($high,20)/$close（val_ic=0.1218, val_ls_sharpe=1.62），而 mid_small 全期限 0 accepted（h=7 0 候选）、all 混跑 h=3 val_ls_sharpe 仅 0.10；审计线上 quant_targets（2026-11-13）发现加密当前中小盘总敞口达 61.22%（空头 42.44%/50%，extended 均值 z=−0.81），美股则 86.58% 集中于 mega_large。已在 Go 交易端与 Python 挖掘端接入默认兼容的分层过滤、中小盘敞口上限与 S0 诊断门。',
    ],
    conclusion:
      '论文从理论上完整解释了此前 fq-crypto-msrr-ridge-v1 (K=4)、fq-crypto-ml-ridge/rff (K=5,6)、fq-us-ml-ridge/rff (K=6,7) 的失败机制。不把高阶 GRS 标量估计器强行改为交易策略，不发起新 S1/S2，K 不变；将闭式估计器保留为 S0 前置“有效前沿与噪声过拟合诊断门禁”（scripts/backtest/hidden_sharpe_check.py 与 scripts/factor_mining/s0_diagnostics.py），并已将大盘/超大盘 vs 中小盘分层护栏接入挖掘端与交易端（默认配置保持行为一致，未改线上配置与下单）。',
    source:
      'docs/research/2026-11-15-hidden-sharpe-ratio-assessment.md · scripts/backtest/hidden_sharpe_check.py · scripts/factor_mining/s0_diagnostics.py · scripts/factor_mining/tiers.py · ~/Downloads/ssrn-7679420.pdf',
  },
  {
    id: 'limit-band-entry-s1',
    date: '2026-11-13',
    title: 'LLM 加密限价入场按带宽方程定挂单深度 S1（C1）',
    domain: '加密 · LLM 交易员 · 执行层（入场）',
    verdict: 'partial',
    verdictText:
      'S1 strong · Δ +0.0215R/笔，z 4.96，两半为正（crypto_llm K=6）；收益只来自空头，且对成交假设敏感，S2 待用户决定',
    idea: '微观结构带宽论文评估的 C1，由用户要求启动。取 2026-10-13 至 11-12 的 400 笔市价入场 LLM 交易（实盘 + 4 个模拟盘），反事实为：在入场价外侧 θ*=½(φ+√(φ²+4s_G²)) 处挂限价（φ=8bp，s_G 用入场前 24h 的 1m Roll 估计），按 1m K 线严格穿价成交，挂单费 2bp；30 分钟未成交转市价（加 3bp 滑点）；若出场早于窗口结束则不入场。两臂都按实际出场价平仓，经 Backtrader 撮合，与算术参考逐笔核对。',
    bullets: [
      '主检验：Δ +0.0215R（95% CI +0.013 至 +0.030），周聚类 z 4.96（5 周），按日 z 3.89；前后两半 +0.024 / +0.019；missed 2.75%。基线 −0.0045R，候选 +0.0170R。',
      '机制：86% 限价成交，Δ +0.044R；11% 转市价，Δ −0.156R；逆向选择明显，成交组基线 −0.017R、未成交组 +0.072R。θ* 中位 8.4bp，几乎等于 φ，带宽方程没有带来额外信息；s_G 中位 1.8bp，γ 中位 4.4。',
      '敏感性：挂单费按 5bp 计 +0.012（z 3.0）；固定 4bp +0.015（z 3.6）；15bp 时 z 2.05、30bp 时 z 1.30，挂单越深越弱，与 10-15“ATR 尺度挂单约持平”一致。按方向：多头 −0.0004、空头 +0.028。',
      '事后检查（未预注册）：要求穿价 ≥ 2bp 才算成交，Δ +0.017（z 4.4）；≥ 5bp 时 Δ +0.005（z 1.1），后半段约为 0。',
    ],
    conclusion:
      '按预注册判 strong，但收益很脆弱：只来自空头、只有一个月样本、对排队成交假设敏感。进入 S2 前需要新增“30 分钟未成交转市价”的代码，并核对现行限价路径的额外闸门，再建一对只差入场执行方式的模拟盘。是否进行由用户决定。本次未改交易配置和代码，未下单。',
    source:
      'docs/research/2026-11-13-limit-band-entry-s1-prereg.md · docs/research/2026-11-13-limit-band-entry-s1-study.md · scripts/backtest/limit_band_entry_study.py · data/limit_band_c1/s1_v1/',
  },
  {
    id: 'microstructure-ou-band-assessment',
    date: '2026-11-13',
    title: '微观结构均值回归的最优交易带（arXiv 2608.00885）评估',
    domain: '加密 + 美股 · 外部论文 · 执行层 / 调仓阈值',
    verdict: 'none',
    verdictText:
      '证据不足 · 无可接入内容；公式在替代模型层面复核正确；C1 应用户要求已运行 S1，结果 strong（见 limit-band-entry-s1）',
    idea: 'Amaral 2026 预印本（单一作者，纯理论）：大 tick 资产中，中间价相对布朗有效价格的 gap G 在秒级精确均值回归（条件均值等同于 OU）。一个只吃单的小交易者，在 gap 达到 ±θ 时翻转持仓；最优带宽满足 θ*(θ*−φ)=s_G²，收益率 R*=α s_G √(2/π) e^{−u*²/2}。gap 一覆盖价差就交易的“急躁规则”收益为零，全部利润来自等待的期权价值。按 AGENTS.md 外部资料流程评估，本轮只做理解与方案。',
    bullets: [
      '证据：全文没有真实数据或校准（图 2、图 5 写明 nothing is calibrated），只有模型内的蒙特卡洛。翻转带在跳跃过程上的最优性是猜想，替代模型的时间误差是启发式结论；gap 被假设为可观测。',
      '公式复核（scripts/backtest/ou_band_formula_check.py，只用公式、不用市场数据）：γ≥0.4 时阈值差最大 5.8%，收益损失最大 2.30%（γ≈1.66）；R(u_D)=√(2/π)e^{−u_D²/2} 精确成立；急躁规则收益为 0；替代模型蒙特卡洛 0.3608，公式值 0.3587。与论文声称一致。',
      '对 nofx 的推算：手续费并入 φ 后，币安永续每边约 5bp，而 s_G 约为 1–20 tick（0.1–2bp，假设），γ≈2.5–50，R*/(αs_G) 在 0.014 到 10⁻²³ 之间，而且 α 是秒级的。LLM 路径（分钟级）和 factor_quant（日频）都用不上。与 lob-imbalance（PR #112）、物理类评估中“冷却 = OU”（PR #117）、orderflow（PR #59）的结论一致。',
      '候选（均不建议启动）：C1 限价入场按带宽方程决定挂单深度：分钟级 gap 不可观测，存在逆向选择，盘口执行层 H1 已被否决。C2 fq 调仓无交易带：没有付钱方，只省成本；msrr 研究显示手续费只占亏损约 1/10，Kelly-Xiu 的 H2 已判为先验很低。C3 资金费率带宽择时：carry 已判 weak，近一年约为 0，论文没有提供新证据。',
    ],
    conclusion:
      '没有值得接入的内容。只作为知识保留两点：“达到盈亏平衡就交易，收益为零”为现有的 RR 闸门和 10% 调仓阈值提供了理论依据；1m 收盘价含有买卖价反弹噪声，今后做 1m 级反转研究要用中间价或聚合到 ≥5m。没有 S1，不写账本，K 不变；没有改交易配置，没有下单。',
    source:
      'docs/research/2026-11-13-microstructure-ou-band-assessment.md · scripts/backtest/ou_band_formula_check.py · ~/Downloads/2608.00885v1.pdf',
  },
  {
    id: 'physical-momentum-s1',
    date: '2026-11-12',
    title: 'fq_us 成交量加权“物理动量” S1（H1）',
    domain: '美股 · factor_quant · 截面信号（12-1 动量变体）',
    verdict: 'none',
    verdictText:
      'S1 fail · z −0.50，安慰剂分位 0.15，D2 为负，不进入 S2，不接入（fq_us K=8）',
    idea: '物理类方法评估的 H1：把 Choi 2014 的 p(2)=Σm·v/Σm 用到 12-1 窗口，v 为日对数收益、质量 m 为成交量，替换 mom_ls_invvol_v1 的排序信号，其他全部不变。D3 标普宽池 2012–2026 为主检验，D2 bStock 做方向检查，配 20 次成交量循环平移安慰剂。全部经 Backtrader 两腿执行。',
    bullets: [
      'D3：n=175，mean Δ −0.038%/20 日，z −0.50；前半 +0.005%、后半 −0.080%；安慰剂分位 0.15（20 次只胜 3 次）。C 累计 −7.5%，B −3.4%（B 复现冻结值，误差 0）；回退 0.02%。',
      'D2：mean Δ −0.45%，z −1.12；C 累计 +80%，B +134%。四个门槛全部不满足。',
      '描述：多头组重合 66%、空头组 64%，秩相关中位 0.76；D3 多头腿 Δ +0.06%、空头腿 −0.13%；15 年中 6 年为正。真实成交量的加权并不比随机错位的成交量更好，“放量的价格变动更有持续性”不成立。',
      '首跑在安慰剂第 14 次因 HUBB 2021-06-09 的 30 日波动率缺失崩溃，未写报告和账本、未见 C 结果；修正为三臂统一剔除波动率未定义的股票-日期（D3 仅 1 个），B 入选与权重逐期不变。',
    ],
    conclusion:
      'H1 关闭，成交量加权动量不接入 fq_us，同族变体（换手、成交额、1/σ 作质量）无新证据不再提议。账本写入 1 行（fq-us-physical-momentum-v1，fail，K=8）。未改交易配置、S2 配对，未下单。',
    source:
      'docs/research/2026-11-12-physical-momentum-s1-study.md · scripts/backtest/fq_us_physmom_study.py',
  },
  {
    id: 'physics-trading-assessment',
    date: '2026-11-11',
    title: '物理类交易方法评估（动量、冷却定律、波浪、econophysics）',
    domain: '美股 + 加密 · 外部说法 · 信号层 / 风险层',
    verdict: 'none',
    verdictText:
      '证据不足 · 无可接入内容；H1 物理动量 S1 已运行：fail（见 physical-momentum-s1）',
    idea: '用户转述好友的说法：用物理学方法（动量、牛顿冷却定律、波浪理论等）交易，“获利很多”，但没有规则、代码或成交记录。按 AGENTS.md 外部资料流程，把每个隐喻翻译成可证伪规则（动量 p=m·v、冷却 = OU 指数回归、Elliott/谐波、傅里叶/Hilbert 周期、Hurst/分形、熵、临界减速、LPPL），检索公开证据，并对照 nofx 已结束的研究。',
    bullets: [
      '公开证据（约 40 个来源）：没有一篇同时满足“物理方法 + 样本外 + 扣成本 + 加密 1h–7d 或美股日线”。证据扎实的只有价格动量（MOP 2012，期货月频，毛 Sharpe > 1）。Choi 2014 的“物理动量”用于周度反转，不扣成本、无样本外；直接用冷却方程的 Chiang-Lin 2022 输给随机游走；加密 15 分钟反转存在，但毛边际约 1.3bp，不够 5bp 成本（Kitron 2026）。',
      '波浪与周期：斐波那契比例不超过偶然（Batchelor-Ramyar）；Elliott 没有严格检验；FFT 周期“基本失败”（Stádník 2016）；Ehlers/Hilbert 没有同行评审。Econophysics：Hurst/熵只是描述性研究，或只用于风险预测；百年股指里没有发现临界减速（Guttal 2016）；LPPL 的支持证据多为 Sornette 组自评，tc 参数松弛（Brée 等）。技术规则整体扣成本、做样本外后失效（STW 1999、B&S 2012）。',
      'nofx 已覆盖：美股 12-1 动量（S2 在跑；宽池 2012–26 累计 −3.4%）、反转排序 fail（PR #79）、加密 4–24h 反转被成本吃掉（PR #59）、stretch/acceleration/convexity/Hurst/VR/ρ1 无效（regime-statistics、概率研究 222 个 VR 检验 0 显著）、三推/Fib+FVG+BOS/Wyckoff/Kell 全部无效。Kronos 研究中“顺延伸方向的交易事后更好”是事后观察，样本已污染。',
      '真正没测过的：熵、LPPL、傅里叶/Hilbert 周期、成交量加权“物理动量”。前三项证据弱，或者是已测特征的近亲，不提出 S1；LPPL 只作为 H2 记录，不预注册。',
      'H1：p2_vol = Σ volume·r / Σ volume（12-1 窗口，日对数收益），替换 mom_ls_invvol_v1 的信号，其余不变。D3 标普 500 宽池为主检验，D2 bStock 做方向一致性检查，配 20 次成交量时间平移安慰剂。screen_pass 需同时满足 z ≥ 1、两半为正、安慰剂分位 ≥ 0.9、D2 均值 ≥ 0。先验偏低：基线在宽池上约为 0，原论文是反转，不是动量。',
    ],
    conclusion:
      '没有可接入的物理类方法。“物理”只是名称，规则落在趋势、反转、形态、周期和风险预警五个族里，nofx 都测过且无增量。好友的说法无法评估，需要他的成交记录。H1 获批运行后 fail（fq_us K=8），不接入；未改交易配置、提示词，未下单。',
    source:
      'docs/research/2026-11-11-physics-trading-assessment.md · docs/research/2026-11-11-physical-momentum-s1-prereg.md',
  },
  {
    id: 'kronos-entry-veto-s1',
    date: '2026-11-11',
    title: 'Kronos 零样本开仓否决 S1（H1）',
    domain: '加密 · LLM 交易员 · 开仓过滤（K 线预测）',
    verdict: 'none',
    verdictText:
      'S1 fewer_trades · z −2.66，方向相反，不进入 S2，不接入（crypto_llm K=5）',
    idea: '开仓前用 Kronos-small 零样本从入场前 512 根 5m K 线生成 16 条 5 小时路径；16 条中至少 12 条对持仓不利就否决开仓。在 439 笔冻结的 LLM 交易（做空 309 / 做多 130，2026-09-29 至 11-08）上做 B 类 S1，对照同剔除笔数的窗口 z 分数代理。CPU 只运行一次。',
    bullets: [
      'S0 闸门全过：复现 10/10 一致；无预测 0/439；50 条无漂移 GBM 平均 p_up 0.509；剔除 292 笔。',
      '剔除 292/439（66.5%），超过 0.5 上限，判 fewer_trades。方向也相反：被剔除的平均 +0.025R，保留的平均 −0.158R，ΔavgR −0.122，z −2.66，安慰剂分位 0.003；前后两半都为负（−0.062 / −0.187）。',
      '零成本代理（按 side·窗口 z 分数剔除同样 292 笔，与 Kronos 重合 266 笔）ΔavgR −0.205，同样为负；s2_eligible=false。',
      '描述：p_adverse 两端占 63%（16/16 有 220 笔，0/16 有 55 笔）；方向命中率 0.476；side·z_last 与 p_adverse 的 ρ 为 0.75。真实交易上 Kronos 的读数也是“区间位置反转”，而顺延伸方向的交易事后更好，与动量延续的旧结论一致。阈值 11/16、13/16 和 baseline.r 口径都同向。',
      '反向规则未经预注册，不能当作发现；如要检验需另写预注册，并作为新的 K 计入。',
    ],
    conclusion:
      'H1 关闭，Kronos 不接入 nofx。账本写入 1 行（kronos-entry-veto-v1，verdict fewer_trades，K=5）。H2/H3 备选不建议启动。未改交易配置，未下单。',
    source: 'docs/research/2026-11-11-kronos-entry-veto-s1-study.md',
  },
  {
    id: 'kronos-kit-assessment',
    date: '2026-11-10',
    title: 'Kronos 与 KiT（K 线基础模型）评估',
    domain: '美股 + 加密 · 外部资料 · 信号层（K 线预测）',
    verdict: 'none',
    verdictText:
      '证据不足 · 不接入；H1 开仓否决 S1 已运行：fewer_trades（见 kronos-entry-veto-s1）',
    idea: '用户要求深入分析两个开源 K 线基础模型：Kronos（arXiv 2508.02739，AAAI 2026；分层离散 token + 自回归 Transformer，45 个交易所的 120 亿根 K 线，预训练截止 2024-06，MIT 许可，safetensors 权重）和 KiT（arXiv 2609.34507；flow matching 扩散 Transformer，五维对数比 K 线编码，A 股 3914 只 / 美股 888 只 / 加密 28 个，AGPL 许可）。核对宣称指标、切分、偏差和成本，判断能否接入 nofx 的两个市场和两条路径。',
    bullets: [
      'Kronos：时间切分干净（测试从 2024-07 开始），推理代码无前视。收益 RankIC 主要来自 A 股（XSHG 0.064、XNAS 0.060、加密 0.033），线性模型 DLinear 已接近 Kronos。A 股回测超额 0.21 中，很多非预训练模型也为正，有规模暴露混入。',
      'KiT：论文回测 2025.05–2026.04 年化 +65%，但其中 8 个月落在验证期，按发布权重口径甚至在训练期；训练截止日在论文、权重说明、配置三处不一致。标的看起来只含当前仍在交易的，测试窗只有 3.3 个月（日线 3–5 个锚点），没有标准误。美股 RankIC 约为 0，加密只有 28 个币。波动率基线 GARCH 未拟合。权重需 torch.load(weights_only=False) 加载 pickle，有安全风险，未下载。',
      '对照 nofx：两者评价的都是截面排序，LLM 交易员需要的是单币方向和路径风险；fq 截面打分已有 ML 多特征失败的教训（RankIC 高而 P&L 差）；DVOL 研究已表明预测更准不等于决策更好。美股不提假设。',
      '唯一的低成本检验 H1：开仓前用 Kronos-small 零样本从 512 根 5m K 线生成 16 条 5 小时路径，不利路径 ≥ 12 条时否决开仓（B 类，crypto_llm K=5，439 笔冻结交易）。先验偏低，预注册 docs/research/2026-11-11-kronos-entry-veto-s1-prereg.md；2026-11-11 已运行，S1 fewer_trades。',
      '合成数据冒烟测试（不计 K）：CPU 每次预测约 30 秒，同种子可复现。但在 50 条无漂移随机游走上，82% 的序列 16 条路径几乎同向，预测偏移中位 2.5σ（应约为 0），与窗口 z 分数相关 −0.78，12% 的 K 线不合法。模型读数近似“区间位置反转”，所以预注册加了同剔除笔数的窗口 z 分数代理对照，Kronos 必须胜过代理才进入 S2。',
    ],
    conclusion:
      '两个模型都不能直接接入 nofx（美股、加密，LLM 与 factor_quant 均是）。KiT 的收益宣称不可信，不推荐接入；Kronos 只值得做一次 H1 S1，是否运行由用户决定。本次未改任何交易配置，未用真实价格计算任何收益或 IC。',
    source: 'docs/research/2026-11-10-kronos-kit-assessment.md',
  },
  {
    id: 'quantbot-h2-h3-risk-report',
    date: '2026-11-10',
    title: '峰值回撤熔断选项与蒙特卡洛回撤分位（quantbot H2、H3 落地）',
    domain: '加密 + 美股 · 风险层 · 熔断与报告口径',
    verdict: 'partial',
    verdictText: '工程落地 · 默认关闭 / 仅描述，不计 K',
    idea: 'quantbot 评估留下的两项低成本改动。H2：LLM 交易员的账户熔断只按初始资金计算，账户先盈利后回吐时很晚才触发；新增可选口径 account_drawdown_basis=peak（账户级持久化高水位，默认关闭）。H3：配对报告只给单条路径的最大回撤，新增日收益重排 1000 次的 MaxDD 分位，只作描述。',
    bullets: [
      '历史权益描述性重放（只读）：因子 ensemble 候选初始口径最大回撤 15.6%、峰值口径 20.5%，阈值 20% 时峰值口径会在 11-08 停止开仓，初始口径不触发；对照为 11.0% 与 18.5%。',
      '实盘账户的峰值回撤被入金和手动交易放大（us-stock 初始口径 0.08%、峰值口径 12.5%），所以峰值口径默认关闭，只建议用于模拟盘或独立账户。',
      '重排分位示例：因子 ensemble 候选实际 MaxDD 17.3%，重排中位数 21.8%、第 95 百分位 29.2%，实际路径只排在第 15 百分位，说明单条路径回撤偏乐观。',
    ],
    conclusion:
      '两项都不改变现有交易行为：峰值口径需在策略里显式设为 peak 才启用，并需重新部署后端；回撤分位不参与配对判定。是否对某个模拟盘启用峰值口径由用户决定。',
    source: 'docs/research/2026-11-09-quantbot-math-assessment.md',
  },
  {
    id: 'corr-state-scaler-s1',
    date: '2026-11-10',
    title: '币种间相关性状态用于山寨币组合仓位缩放 S1',
    domain: '加密 · 风险与仓位层 · 仓位缩放',
    verdict: 'none',
    verdictText: 'S1 fail · 相关性不能提前预示风险，不接入',
    idea: '用户问题：很多币和 BTC、ETH 走势趋同，相关性是否有价值？现行止损风险上限已按相关性为 1 相加，所以只检验"相关性高时提前减仓"。每天按 20 日成交额取前 20 个山寨币（时点口径，含下架币）组成等权组合，比较 HAR（B）与 HAR + ln 分散化因子 D（C，D 由平均两两相关 ρ̄ 算出）驱动的只减不加缩放；TOP10、TOP50 为稳健性载体。训练 2021–2022，评估 2023-01 至 2026-10（1395 天）。crypto_llm K=4。',
    bullets: [
      '判定：TOP20 周超额风险损失配对 t = −0.18（前半为负），R1 不成立；ES C 0.13444 vs B 0.13452，几乎相同；TOP50 上 C 的 ES 还高于 B。判 fail。运行前修正了一处预注册矛盾：TOP10 成员不足 15，相关性门槛改为 min(15, ⌈0.75N⌉)。',
      '方向与直觉相反：47 次月度拟合中 ln D 的系数在三个载体上全部为负。也就是说，已知历史波动后，相关性越高，之后波动反而越低（暴跌后相关性升高、波动回落）。按 ρ̄ 五分位看，之后 7 日回撤和波动都不单调；2025-10-10 跌 −22.8% 的前一天 ρ̄ 为 0.50，接近中位数。',
      '描述：ρ̄ 均值 0.44，5 个同向山寨币仓位约等于 1.8 个独立仓位（N_eff 中位数），组合波动约为相关性为 1 时的 74%，所以现行按相关性为 1 计算的上限并不过度保守。HAR 缩放 ES 比不缩放低 0.7%–1.7%，与 DVOL 仓位 S1 一致。',
    ],
    conclusion:
      '币种间相关性确实很高，但现行风控已按最坏情况计算，相关性状态也不能提前预示风险，风险层没有增量；收益层此前的 BTC 对冲 S1 和风格中性化 S1 也已失败。按预注册不接入，不调参重跑。本次未改任何交易配置。',
    source: 'docs/research/2026-11-10-corr-state-scaler-s1-study.md',
  },
  {
    id: 'lob-imbalance-paper',
    date: '2026-11-10',
    title: '订单簿不平衡预测下一次中间价变动（VisualHFT 论文）评估',
    domain: '美股 + 加密 · 外部资料 · 执行与微观结构',
    verdict: 'none',
    verdictText: '证据不足 · 毫秒级信号，与 nofx 时间尺度不匹配',
    idea: '用户给出 VisualHFT Research 工作论文（2026-11-09 第 2 版，作者为被测软件厂商）：Nasdaq TotalView-ITCH 逐笔数据，每天最活跃的 100 只股票，按距最优价加权的前 10 档不平衡，预测下一次中间价变动的方向；回放前提交预分析计划，4 个留出日。按外部资料流程对照 nofx 的盘口数据、执行层和历史研究。',
    bullets: [
      '论文结果：留出日命中率 55.1%，基准 50.0%（z 16.9）；1 tick 价差时斜率 0.413，宽价差时 0.134；控制上一次变动和最近 1 秒主动成交量后仍保留 89%。但中位预测时长只有 2.46 毫秒，按方向计的平均变动 0.186 tick，平均半价差 5.73 tick（比值 0.032）。作者自评中档 MECHANISM：机制成立，跨价差交易不划算。',
      '对照 nofx：LLM 交易员是分钟级周期，factor_quant 为日频，与论文差 4–6 个数量级；系统只在点差门里取前 5 档 REST 快照，不存盘口历史；美股 LLM 交易员走币安的股票代币和永续，不是 Nasdaq 簿。订单流/VWAP 研究（PR #59）已显示主动成交量在分钟和小时级没有增量。',
      '唯一可借鉴：限价入场的执行层（Balanced、Aggressive、做空三个策略启用了 limit_entry）。H1：下单时和成交时只记录盘口不平衡，攒满 200 笔成交后检验它能否预测成交后 1、5、15 分钟的逆向选择。需要改实盘进程，先验偏低，由用户决定是否做。',
    ],
    conclusion:
      '论文的机制结论可信，但时间尺度、数据和成本都与 nofx 不匹配，没有可直接接入的内容（美股、加密都一样）。不建议把盘口不平衡作为方向信号写进 LLM 提示词。本次只读资料并只读查询配置，未改任何交易配置。',
    source: 'docs/research/2026-11-10-lob-imbalance-assessment.md',
  },
  {
    id: 'dvol-sizing-s1',
    date: '2026-11-10',
    title: '含 DVOL 的波动预测用于仓位缩放 S1',
    domain: '加密 · 风险与仓位层 · 仓位缩放',
    verdict: 'none',
    verdictText: 'S1 fail · 校准成功但缩放不如 HAR，不接入',
    idea: 'DVOL 波动预测 S1 通过后的仓位检验：校准后（加 s²/2）的 HAR + DVOL 与 HAR 各自驱动只减不加的缩放 k = min(1, σ_ref/σ̂)，在 BTC、ETH（各用自身 DVOL）与 SOL/BNB/XRP/DOGE 等权（借用 BTC DVOL）上，按平均敞口归一化后比较与方向无关的尾部风险（2023-01 至 2026-10，1400 天）。crypto_llm K=3。',
    bullets: [
      '校准成功：校准后 C 的 QLIKE 在 BTC 0.436→0.401、ETH 0.482→0.437，且 4 个山寨币中 3 个更好（XRP 例外）。',
      '风险结果反向：周超额风险损失配对 t（正为 C 更好）BTC −1.67、ETH −1.84、ALT4 −2.61；最差 2.5% 交易日 ES，C 都高于 B（BTC 0.0820 vs 0.0812、ETH 0.1143 vs 0.1101、ALT4 0.1063 vs 0.1046），判 fail。',
      '原因：DVOL 平滑、反应慢，C 触发减仓的天数少（BTC 6% vs B 17%），BTC 最大 5 次单日跌幅前有 4 次 C 是满仓。描述：只看历史波动的 HAR 缩放 B 比不缩放 ES 低约 3%–6%，非检验假设；LLM 近期交易期间 k 全为 1，叠加无效果。',
    ],
    conclusion:
      '预测更准不等于缩放更好：含 DVOL 的波动预测不接入仓位层，按预注册记录在案，不调参重跑。HAR 缩放的轻微改善只是描述，接入需另行预注册且优先级低。本次未改任何交易配置。',
    source: 'docs/research/2026-11-10-dvol-sizing-s1-study.md',
  },
  {
    id: 'dvol-vol-forecast',
    date: '2026-11-10',
    title: 'DVOL 对永续未来 7 日波动的增量预测 S1',
    domain: '加密 · 风险与仓位层 · 波动预测',
    verdict: 'partial',
    verdictText: 'S1 pass（风险层）· 水平需校准，未接入',
    idea: '来自《A Practical Guide to Quantitative Volatility Trading》评估的 H1：隐含波动率是未来已实现波动的前瞻性定价。BTC、ETH 上比较 HAR（Parkinson 日/周/月方差）与 HAR + Deribit DVOL 对未来 7 日已实现方差的样本外预测（2023-01 至 2026-10，扩展窗口每月重估，1400 天），不计 K。',
    bullets: [
      '对数口径样本外 R²：BTC 0.234 → 0.294（+6.0 个百分点），ETH 0.236 → 0.311（+7.5）；不重叠 7 日样本配对 t 2.46 / 2.68；前后两半都为正，判 pass。只用 DVOL 一个变量也有 0.300 / 0.332，单独就好于 HAR。',
      '反向信号：按方差水平计算的 QLIKE 加入 DVOL 后变差（BTC +0.034、ETH +0.007）。对数模型未做偏差修正会低估方差水平，所以不能直接用于仓位缩放，必须先校准。',
      '描述：隐含方差高于之后 7 日实际方差的时间 BTC 74%、ETH 69%（波动率风险溢价为正）；能事先算出的 DVOL − RV30 五分位与未来 7 日回撤、收益都没有单调关系，没有择时信号。',
    ],
    conclusion:
      'DVOL 能改善永续未来波动的预测（风险层增量筛选通过），但水平校准变差。接入前需另做预注册：用校准后、含 DVOL 的波动预测给永续仓位做缩放（LLM 的 vol_target 或 factor_quant 的 1/σ），与现行做法配对比较。本次未改任何交易配置。',
    source: 'docs/research/2026-11-10-dvol-vol-forecast-s1-study.md',
  },
  {
    id: 'vol-trading-book',
    date: '2026-11-10',
    title:
      '《A Practical Guide to Quantitative Volatility Trading》评估（Bloch 2016，327 页）',
    domain: '加密 + 美股 · 外部资料 · 期权与波动率',
    verdict: 'none',
    verdictText: '证据不足 · 期权教材，无可直接接入的策略',
    idea: '用户给出 SSRN 2715517（Daniel Bloch，2016）：期权定价、隐含波动率曲面、多重分形市场、MixVol 参数化模型、方差互换与离散度交易。按外部资料流程通读全书，并按“能否借鉴到永续交易”逐项对照 nofx。',
    bullets: [
      '全书没有任何回测或收益统计；唯一实证是 MixVol 在 BMW 期权上的校准。5.4 的策略（波动率套利、偏斜、日历价差、离散度交易）全部是期权组合，nofx 无法执行。',
      '可迁移到永续的两条：期权市场的前瞻信息（隐含波动率、波动率风险溢价）用于风险与仓位，即 H1，已预注册；截面平均相关性作为组合风险状态，即 H2，先验偏低，暂不做。',
      '已覆盖或无效：波动聚集与厚尾（regime-statistics 中波动特征有小幅增量），局部 Hurst / 多重分形择时（regime-statistics 无效）。',
    ],
    conclusion:
      '期权教材，没有可直接接入的策略；可借鉴的是把期权市场信息用在永续的风控与仓位上，先检验 DVOL 能否改进波动预测。',
    source:
      'docs/research/2026-11-10-quant-volatility-trading-book-assessment.md',
  },
  {
    id: 'crypto-funding-carry',
    date: '2026-11-09',
    title: '资金费 carry（现货多 + 永续空）离线 S1',
    domain: '加密 · 市场中性 · 新策略',
    verdict: 'partial',
    verdictText: 'S1 weak · 机制成立但近一年无收益，不接入',
    idea: '来自《The Math Inside a Trading Bot》评估的 H1。BTC、ETH 各半资本，过去 7 天年化资金费 ≥10% 时在次日开盘开仓（买现货、等量做空永续，3 倍保证金），<2% 时平仓；现货 0.10%、永续 0.05% taker 费加 0.03% 滑点。2020-01-01 至 2026-11-06，新 track crypto_carry，K=1；Backtrader 双数据源，与算术实现逐日核对误差 6e-15。',
    bullets: [
      '结果：年化 3.8%、z 0.99、前后两半 +4.2% / +3.4%、近一年 −0.06%、MaxDD 25.8%，判 weak（只满足两半为正）。',
      'MaxDD 几乎全部来自 2020-03-13 ETH 永续成交价插针（最高 323，而现货 139.7、标记价格 139.3）：预注册按成交价最高价判保证金击穿，交易所实际按标记价格强平，不会触发。事后只修正这一天（仅描述）：年化 7.7%、MaxDD 0.6%，但近一年仍为 −0.08%，判定不变。',
      '收益集中在牛市：2021 年约 +25%、2024 年约 +8%；2022 年以来除 2024 外接近 0。近一年接近 0 是因为资金费长期低于门槛、多数时间空仓。始终持有、零成本、门槛敏感性及 XRP、DOGE、BNB 单币版本的近一年也都接近 0。',
      '数据：Binance fundingRate 把 startTime=0 当作未传，只返回最近 500 条；已改为从 2019-09-01 分页并加回归测试，正式运行用完整历史。',
    ],
    conclusion:
      '资金费 carry 的机制真实，牛市阶段有可观收益，但近两年资金费被压缩，扣成本后接近 0，不值得为它给加密模拟盘补现货腿。等资金费重新长期处于高位时，再用新的样本外数据另行预注册。方法教训：涉及强平的回测应使用标记价格。',
    source: 'docs/research/2026-11-09-crypto-funding-carry-s1-study.md',
  },
  {
    id: 'quantbot-math-sheet',
    date: '2026-11-09',
    title: '《The Math Inside a Trading Bot》网页评估（48 张公式卡）',
    domain: '加密 + 美股 · 外部资料 · 知识速查',
    verdict: 'none',
    verdictText: '证据不足 · 无可直接接入的策略',
    idea: '用户给出网页 quantbot-math.netlify.app（@qwinsi0x）：交易机器人的 8 个阶段（数据、信号、过滤、优势、仓位、执行、风险、验证）各 6 张公式卡，每张有用途和常见致命误用。按外部资料流程逐张对照 nofx 代码和历史研究；与 11-07 评估的《一页纸量化理论》大量重叠。',
    bullets: [
      '48 张中 38 张 nofx 已实现、已检验或不适用（Z 分数回归、Hurst、波动状态切换、RSI、VWAP、凯利等都已检验无效），8 张部分覆盖，2 张未覆盖：资金费 carry（2.6）与蒙特卡洛回撤（8.6）。',
      '描述性核对（"亏钱的机器人先查执行"）：9-29 起实盘 AI 单 131 笔，未扣费 E[R] −0.017、手续费 0.027R；LLM 模拟盘 323 笔，未扣费 +0.023、手续费 0.039R。费用与优势同量级，但未扣费优势与 0 无法区分，问题仍在入场。',
      '假设：H1 资金费 carry（现货多 + 永续空，按资金费门槛持有）作为独立市场中性策略做 S1，数据已在因子面板 alt_daily；H2 LLM 交易员账户熔断改为按峰值计算（现按初始资金）；H3 模拟盘报告加蒙特卡洛回撤分位。',
      '不提：贝叶斯胜率替换 POOR_HISTORY 闸门方向合理，但影子样本只有 27 笔，无法检验；盘口不平衡、微观价格缺 L2 历史。',
    ],
    conclusion:
      '入门速查表，没有可直接接入的策略。唯一的新收益来源是资金费 carry，值得预注册离线 S1；峰值熔断和蒙特卡洛回撤是低成本的风险与报告改进。均需用户同意后再做，本次未改任何配置。',
    source: 'docs/research/2026-11-09-quantbot-math-assessment.md',
  },
  {
    id: 'early-trim-offline',
    date: '2026-11-09',
    title: '提前减仓 0.8R（vs 1.2R）离线复核 S1',
    domain: '加密 · LLM 交易 · 出场规则',
    verdict: 'none',
    verdictText: 'S1 fail · 两档差值≈0，建议结束线上配对',
    idea: '线上配对 early-trim-0p8r 跑了 16 天，avgR 差 −0.033R，但 SE 0.060R，按推演到 44 天也几乎不可能通过。减仓只改出场、不改入场，所以预注册离线复核：取 9-29 至 11-08 的 439 笔真实交易（实盘 AI 单 + 4 个 LLM 模拟盘），按 1m K 线收盘价模拟 0.8R 与 1.2R 两档减 1/3，残余仓位两臂都按实际出场价平仓，Backtrader 撮合并与算术实现逐笔核对。crypto_llm K=2。',
    bullets: [
      'Δ（0.8R − 1.2R）= −0.0004R/笔，周聚类 SE 0.0063、z −0.06，95% CI [−0.013, +0.012]R；前后两半 +0.011 / −0.012，判 fail。离线 SE 比线上配对小一个数量级，已排除 0.03R 量级的差别。',
      '抵消结构：MFE 在 0.8–1.2R 的 69 笔，0.8R 档多锁利 +0.123R；MFE ≥1.2R 的 78 笔，0.8R 档少赚 −0.110R；其余 292 笔两档相同。0.8R 触发后残余仓位平均再回落 0.08R，冲高与回落约各半。',
      '校验：439 笔全部有完整 1m K 线，入场价匹配 99.8%；用模型预测触发与 4 个模拟盘的 tp_trim_done 对比，一致率 93.5%。触及即成交、10bp 滑点两个敏感性版本 Δ 也都约为 0。',
      '描述项（未预注册、不作结论）：1.2R 减仓相对完全不减仓 +0.014R，z 2.66。',
    ],
    conclusion:
      '0.8R 和 1.2R 两个减仓档位的差别可以忽略，线上配对继续跑也给不出更多信息。建议提前结束 early-trim-0p8r 配对（需用户同意，尚未执行）；线上配置不变，仍为 1.2R。',
    source: 'docs/research/2026-11-09-early-trim-offline-s1-study.md',
  },
  {
    id: 'fq-shortexit-funding',
    date: '2026-11-08',
    title: 'fq_crypto 空头腿：浮盈回吐出场（G）与负资金费率排除（F）S1',
    domain: '加密 · 因子量化 · 出场规则 / 过滤器',
    verdict: 'none',
    verdictText: 'S1 两条均 fail · 线上不改',
    idea: '因子量化-加密模拟盘从峰值 +7.6% 回落到 +0.7%。按小时重算发现主因是 AKE、ERA、ICNT 三个空头被逼空（合计 −649 USDT），加上大盘下跌拖累多头腿（−272）和资金费（−49），并不是缺少止盈。据此预注册两条只针对空头腿的改动，在 val（2025-05 至 2026-04）和 forward（2026-05 至 2026-11）上用 Backtrader 加小时路径，与现行规则（f_0ce8b2ee 因子，20% 止损）配对比较。',
    bullets: [
      'G 空头浮盈 20% 后回吐一半即平仓（K=7）：z 0.31，val +0.55 bp/日、forward −0.40 bp/日，判 fail；次要因子组 z −1.53。79 次回吐出场锁住约 12% 浮盈，但离场后价格走向的中位数约为 0，回吐并不预示被逼空。',
      'F 排除 7 日资金费率均值低于 −0.01%/8h 的空头（K=8）：z −1.07，两段都为负，安慰剂分位 0.69，判 fail。val 段空头资金费从 75.7 降到 12.5，但净收益从 +26.7% 掉到 +13.0%：负资金费率的币往往还在下跌，排除它们削弱了因子本身“资金费率越低越做空”的部分。',
      '小时线校验：11935 个被持有的（币, 日）全部有完整小时线，与日线收盘价 100% 吻合。固定 20% 止损按小时路径与按日线路径结果逐日相同，所以 PR #61 关于固定止损的结论不受日线口径影响。',
      '基线本身 forward −5.7%（Sharpe −0.47）：模拟盘回吐的根源仍是入场没有优势加空头凸性，不是出场规则。fq_crypto 累计 8 个 S1，全部 fail。',
    ],
    conclusion:
      '两条空头腿改动都没有通过 S1，线上不做任何改动。在 val、forward 两段上，止盈类出场（含 11-01 的日线研究）和按资金费率筛空头都没有增益，不再沿这个方向调参。',
    source: 'docs/research/2026-11-08-fq-crypto-shortexit-funding-study.md',
  },
  {
    id: 'ic-overlap-h1',
    date: '2026-11-08',
    title: 'H1：zoo 准入 t 改用不重叠口径（预注册备选 B）',
    domain: '加密 + 美股 · 研究方法 · 因子评估',
    verdict: 'partial',
    verdictText: '评估器已改为不重叠口径 · 已部署 11-08',
    idea: '接续重叠样本 IC 审计。计算前登记：主口径为均匀核 HAC（滞后 h）+ Student t(df=⌊n/h⌋−1) 换算到正态 z；判据是 12 组空模型的 |z|>1.96 在 2%–8% 且 z 标准差在 0.85–1.15；不通过只允许退到备选 B（偏移 0 每 h 日取样的普通 t，df=k−1 换算 z）。然后用只读干跑脚本，在 11-07 的 zoo 上按旧/新口径各重分类一遍。',
    bullets: [
      '主口径误判率 2.5%–8.0%，但加密 AR h=1 组 z 标准差 1.15002 超出上限，判为不通过（h=1 时各方法都偏高，原因是收益的一阶横截面自相关）；备选 B 的 12 组误判率 2.5%–7.0%、标准差 0.873–1.103，通过，评估器改为 B（evaluate.py sha256 78f70129…），与审计脚本的 B 数值逐个相同。',
      '干跑（旧口径重现原状态 100%）：加密 h=7 accepted 12→0，美股 1→0、候选 11084→200；加密 h=3 accepted 2→1（f_eda12cac 训练 z 4.64，门槛 4.65），h=1 4→3（f_a241597b 4.57）。',
      '模拟盘影响：加密因子量化 h=3 入选因子会从 {f_0ce8b2ee, f_eda12cac} 变成只剩 f_0ce8b2ee；夜间任务会把多出的 rejected 裁出 zoo，所以部署前要备份。',
    ],
    conclusion:
      '评估口径修正已实现并通过校准，旧口径确实放进了一批证据被高估的慢因子。用户确认后于 2026-11-08 合并（PR #104）并部署到夜间运行副本，部署前已备份 data/factor_mining/backup-pre-ic-overlap-h1-20261108-200839；从 11-09 02:30 那次夜间任务起按新口径重分类，加密因子量化模拟盘的 h=3 组合随之只剩 f_0ce8b2ee。交易配置、提示词和实盘未改。',
    source: 'docs/research/2026-11-08-ic-overlap-h1-study.md',
  },
  {
    id: 'ic-overlap-audit',
    date: '2026-11-08',
    title: '重叠样本 IC 显著性审计：挖矿评估器的 NW lag=h 仍然偏松',
    domain: '加密 + 美股 · 研究方法 · 因子评估',
    verdict: 'none',
    verdictText: '诊断 · 慢因子误判率约 2 倍，评估器已按 H1 修正',
    idea: '用户贴来的帖子：预测周期 h 大于 IC 计算间隔、因子又变得慢时，重叠样本 IC 的普通 t 会严重虚高，NW（滞后 h−1）也只修到一半。nofx 冻结评估器 factor_mining/evaluate.py 每天算 RankIC、用 Bartlett NW lag=h 算 t，正是帖子里“NW 滞后 19 天”那一档。用与收益独立的随机因子（iid 与 AR(1) 0.98）配真实训练段标签（2022-05 至 2025-05）做空模型校准，每个市场 200 个种子，并重算 zoo 已准入因子的不重叠 t。诊断性质，不计 K。',
    bullets: [
      '理论：t 放大倍数在 NW lag=h 时，h=3/7/20 分别为 1.13/1.18/1.21，lag=4h 时约 1.04；在 K≈15000 的门槛 4.65 处，单次误判概率是名义值的 6–8 倍。',
      '空模型 |t|>1.96 比例（慢因子）：普通 t 29%–57%，现行 NW lag=h 为 9%–11%（加密 h=3、h=7 都是 11%），NW lag=4h 为 8%–9.5%，每 h 天取一次样 2.5%–5.5%；iid 随机因子在各口径下都是 2.5%–6.5%，说明虚高来自“重叠 + 持续性”。',
      '准入因子：加密 h=7 的 12 个 accepted 换成不重叠 t 后训练 t 为 2.79–4.15，全部低于 4.65（验证段仍 ≥2.3）；美股唯一的 h=20 accepted 训练 2.53、验证 1.16，两道门槛都不过。加密 h=1 的 4 个、h=3 的 2 个仍然通过。',
      '影响面：实盘因子量化（加密）用 h=3 的目标文件，美股用动量规则，都不受影响；历史 S1 中失败的结论方向不变，判“通过”的动量与波动缩放 S1 本来就用不重叠 20 日周期；cycleic 已有不重叠 t；全部使用 RankIC，帖子里 Pearson 被极端值拽偏的问题已规避。',
    ],
    conclusion:
      '现行评估器偏松但不是普通 t 那种量级；建议（需用户同意，因为是冻结文件）把 zoo 准入 t 改为不重叠或 Hansen-Hodrick 口径并重分类，预计清空加密 h=7 与美股的 accepted，h=3 实盘不变。本轮未改评估器、zoo、交易配置、提示词与模拟盘。',
    source: 'docs/research/2026-11-08-ic-overlap-audit.md',
  },
  {
    id: 'macro-event-window-s0',
    date: '2026-11-08',
    title: '宏观事件窗口 S0：FOMC/CPI/非农前入场的止损触发率',
    domain: '加密 · 风险机制 · 事件窗口',
    verdict: 'none',
    verdictText: '描述 · 机制成立，但实盘窗口内入场仅 2%，不做 S1',
    idea: 'dao-quant-research 评估的 H1：事件发布时波动跳升，事件前几小时按 ATR 设定的止损容易被直接打掉。补下 BTC/ETH/SOL/BNB/XRP/DOGE 永续 2020-01 至 2026-11 的 1h K 线（0 缺口），从美联储新闻稿和 BLS 档案原文整理 220 次实际发布时刻（FOMC 57、CPI 81、非农 82，含 2020 年紧急会议与 2025 年停摆推迟）。在事件前 0–6 小时的每个整点放多空各一笔 1.5×ATR14 止损的假想入场，看 12 小时内是否触及，对照为同币、同 UTC 整点、±1–4 周且离任何事件 ≥48 小时的普通时段；按事件聚类，配 1000 次时间错位 placebo。登记先于计算，只描述、不计 K。',
    bullets: [
      '主结果 D=+0.094（触发率约 62% 对 52%），95% CI [+0.072, +0.117]，placebo 分位 1.000（假事件均值 +0.002、标准差 0.011），判定机制成立；220 个事件中 159 个为正。',
      'FOMC +0.159、CPI +0.083、非农 +0.060；k∈{1,1.5,2.5}×H∈{6,12,24} 全部显著；六个币都显著；2021 与 2026 年 CI 含 0 或贴边，其余年份显著，没有系统性减弱。',
      '机制形态：发布前 6 小时 |收益| 比普通时段低约 10%（ATR 被低估），发布那一小时 1.76 倍、下一小时 1.24 倍，两小时后恢复；观察窗区间/ATR 1.20 倍。',
      'S1 潜在样本（只计笔数）：加密已平仓 759 笔中只有 16 笔（2.1%）在事件前 0–6 小时入场，主交易员 436 笔中 7 笔（1.6%）。',
      '偏离披露：ZCode 触发速率限制无产出、ALFRED 超时，事件时刻改由主 agent 直接核对官方原文（文件名日期与禁发行一致）；定义和判定未改。',
    ],
    conclusion:
      '机制真实而稳健，但只说明止损更易被触及，不等于亏损；nofx 实盘在窗口内入场极少，按登记设计做 crypto_llm B 类过滤 S1 几乎必然证据不足，建议现在不做 S1，作为风险常识记录。交易配置、提示词与模拟盘未改。',
    source: 'docs/research/2026-11-08-macro-event-window-s0-study.md',
  },
  {
    id: 'dao-quant-research',
    date: '2026-11-08',
    title: 'laozdao/dao-quant-research「双引擎四层融合模型」知识库评估',
    domain: '加密 + 美股 · 方法论 · 外部资料',
    verdict: 'none',
    verdictText: '证据不足 · 无可直接接入内容，H1/H2 待定',
    idea: '用户给出 GitHub 仓库 laozdao/dao-quant-research（main 1ba7b89，MIT），要求分析其量化方案能否融合借鉴。按 AGENTS.md 外部资料流程完成阅读、对照与实验方案。仓库 349 个文件中 345 个是 Markdown，没有代码、数据或回测产物；核心是面向 A 股的“双引擎四层融合模型”（基本面 60% + 量价 25% + 风控 15%，0–100 分、五档评级），其余是行业/个股分析、120 多篇宏观事件随笔、开源项目介绍和证书指南。',
    bullets: [
      '回测数字不可复现且前后矛盾：M07-01 称 v1.0 年化 19.5%、基准 8.2%，按同表六个年度收益复利只有 18.6% 和 4.6%；M07-02 对同一模型给出另一套年度收益（2019 年 32.5% vs 38.5%）；v0.1 于 2024-06 才开始，却有 2019 年起的收益。M03-08 的 FOMC 事件表把 t=2.31、2.12 标成 p<0.01。',
      '对照 nofx：基本面引擎（美股 SEC 基本面 S1 0/18）、IC/IR 与状态权重（MSRR、多特征 ML、regime 研究）、Alpha101、订单流、相关集中度与波动缩放都已实现或已检验；“筹码分布”需要 A 股持仓数据，不适用。ai-hedge-fund 的波动分档 + 相关性乘数仓位规则已被现有单笔 R 定额与同向集中度限制覆盖。',
      '未覆盖的只有两处，证据都来自资料引用的外部工作：H1 宏观事件窗口（FOMC/CPI/非农前入场被事件波动打止损；先做 S0 机制描述，现有 1h 缓存只有约 32 个事件，需补 5 年主流币 1h 数据，再用 incremental_filter 做 crypto_llm B 类过滤 S1，K=2）；H2 开仓前反方复核（TradingAgents 多空辩论的最小版本，用 llmreplay 离线重放配噪声组，成本高，且因子否决过滤的前例是交易变少、方向相反）。H3 GTJA191 与 Alpha101 同族，不单独立项。',
    ],
    conclusion:
      '证据不足，没有可直接接入的内容。H1 值得先做 S0 机制描述，H2 留作备选，二者都需另写预注册并经用户同意。交易配置、挖掘器与模拟盘未改。',
    source: 'docs/research/2026-11-08-dao-quant-research-assessment.md',
  },
  {
    id: 'fq-crypto-admission-arith',
    date: '2026-11-07',
    title: 'fq_crypto 挖掘器准入修正：算术多空（含资金费）显著性门槛的影响',
    domain: '加密 · 因子量化 · 挖掘器准入',
    verdict: 'none',
    verdictText: 'no_factors · 新门槛下 0 个因子通过',
    idea: '凸性分解显示秩 IC 看不到空头凸性，而挖掘器准入主门槛是秩 IC（t≥4.63），算术多空只要求 ls_ret>0（只看符号、不计资金费）。在冻结快照 zoo（13,157 个因子）上保持秩 IC 部分不变，把符号条件换成“训练与验证的算术五分位多空净收益（扣成本、计资金费）ls_t 均 ≥1.65”（A），并描述不计资金费的 A0 和只加资金费仍看符号的 S_f；按挖掘器顺序重做冗余判定，B′ 非空才做前向配对 S1（fq_crypto K=7）。预注册先于计算；S0 复现 13,157 个状态零差异、40 个 accepted 的 ls_ret 误差 1e-16。',
    bullets: [
      '判定 no_factors（不计 K）：h=1/3/7 秩 IC 部分通过 5,268/3,626/2,711 个，原规则 accepted 7/7/26，S_f 5/2/22，A0 与 A 全部为 0。不计资金费也是 0，问题在算术多空本身。',
      '秩 IC 合格因子的训练段算术多空 ls_t 中位数为负（h=1 −2.06，h=3 −1.52，h=7 −0.78）；训练 ls_t 最高的 h=1 量价相关因子验证段约 −2.4。事后放宽到两段 ≥1.0 仍为 0。',
      '线上 h=3 的 7 个因子算术多空 t 在训练段 0.003–0.13、验证段 0.03–0.42（不计资金费），计资金费后多为负；当初靠秩 IC 加“ls_ret>0”通过。',
    ],
    conclusion:
      '候选池在算术意义上没有可兑现的多空边际，不是门槛太严。若把准入改成 A，fq_crypto 组合为空、等于停掉这条模拟盘。用户 2026-11-07 决定维持现状只观察：挖掘器准入、每晚任务与模拟盘不变，fq_crypto 结果不作为扩大或接入实盘的依据。',
    source:
      'docs/research/2026-11-07-fq-crypto-admission-arith-prereg.md · docs/research/2026-11-07-fq-crypto-admission-arith-study.md · scripts/factor_mining/admission_arith_study.py · data/factor_mining/admission_arith/s1_v1/report.md',
  },
  {
    id: 'fq-crypto-shortleg-convexity',
    date: '2026-11-07',
    title: 'fq_crypto 空头腿凸性分解：秩 IC 为什么高而多空亏钱',
    domain: '加密 · 因子量化 · 机制诊断',
    verdict: 'none',
    verdictText: '描述 · 机制成立：空头凸性吃掉排序收益',
    idea: '来自《一页纸量化理论》评估的 H3（图中 4.5 凸性/Jensen）。恒等式：空头持有期价格盈亏 −R = −l − (R−l)，l=ln(1+R)，凸性项 R−l≥0 永远是空头成本，期望约 σ²T/2；秩 IC 对单调变换不变，看不到这一项。对线上 7 因子合成 B 与 ML 线性岭 R，按 fq_crypto 原口径（每 3 日、前后 20%、开盘进出、资金费）逐币逐期分解，核对与 vectorized_replica 逐日一致（误差 ≤7e-16），R 复现 ML 报告 IC 与分腿收益。登记先于计算，只描述、不计 K。',
    bullets: [
      '验证+前向 180 期：B 空头价格 P_S −0.43 = 对数部分 L_S +2.42 + 凸性 C_S −2.84（资金费另 −0.15），ρ=6.7；R 为 −0.91 = +2.00 − 2.92，ρ=3.2。两者都判“机制成立（强）”：对数意义上做空排序是对的，亏损全部来自凸性。',
      'B 秩 IC 0.105（t 5.2）；五分位多空对数收益 +1.18%/期（t 2.6），算术收益 −0.20%/期（t −0.4），训练段同样（算术 t 0.37 vs 对数 2.06）。最高波动组对数 −1.20%/期、算术 +0.42%/期、凸性 1.62%，空头腿 74% 在这一组；凸性可由事前 σ̂²T/2 部分预测（斜率 0.54，R² 0.07）。',
      '尾部：涨幅 >30% 的空头币期占 3.9%，价格亏损合计 −4.19，其余 96% 空头币期合计 +3.76。挖掘器准入主门槛是秩 IC 的 t≥t_req，算术多空只要求 ls_ret>0（不看显著性、不计资金费），B 训练段算术价差 t 0.37 仍通过。',
    ],
    conclusion:
      '解释了 fq_crypto “IC 高、多空亏”：因子识别的是“高波动币的中位数更低”，但高波动币算术均值比中位数高约 σ²T/2，空头腿正好付这一项。研究口径应改为看算术多空净收益（含资金费）或按波动调整的标签；挖掘器准入的修正会改变每晚结果，需另立方案经用户同意。交易配置未改。',
    source:
      'docs/research/2026-11-07-fq-crypto-shortleg-convexity-prereg.md · docs/research/2026-11-07-fq-crypto-shortleg-convexity-study.md · scripts/factor_mining/shortleg_convexity_study.py · data/factor_mining/shortleg_convexity/s1_v1/report.md',
  },
  {
    id: 'quant-theory-sheet',
    date: '2026-11-07',
    title: '《the entire quant theory on one sheet》量化速查表评估',
    domain: '加密 + 美股 · 方法论 · 外部资料',
    verdict: 'none',
    verdictText: '无可直接接入内容 · H3 机制成立，H1/H2 待定',
    idea: '用户给出一张《the entire quant theory on one sheet》长图（@RitOnchain，10 层 50 个公式：概率、统计、线性代数、优化、时间序列、随机微积分、衍生品、组合与风险、微观结构、研究与 ML），要求识别方案并分析能否融入 nofx。按 AGENTS.md 外部资料流程完成阅读、对照与实验方案。资料是面试/入门速查表，没有数据、代码、回测或可执行规则；图中数值例子全部复算正确（贝叶斯 50%、BS 看涨 10.45、DSR 门槛 1.14 等）。',
    bullets: [
      '对照 50 张卡片：第 2、3、8、10 层（标准误、多重检验、PCA/风格、收缩、均值方差、凯利、回撤熔断、滚动验证、DSR、精确率）nofx 已实现或已检验并否定；第 6、7 层（随机微积分、期权）与第 9 层做市不适用；盘口不平衡已在 breakout 模块计算，但无历史 L2 无法检验。',
      '未检验的只有：4.5 凸性/波动拖累、5.5 GARCH、5.3–5.4 系统化协整配对、8.5 ES。协整配对因加密短周期反转被换手吃掉（alpha101）、单币空头被右尾和资金费吃掉（pit60-btchedge）而不提出。',
      '假设：H1 fq_us 熊市状态停空头腿（Daniel-Moskowitz，叠加波动率缩放；但 SPY 24 个月收益为负在 2012–2026 年只有 40 天，效力几乎全靠已看过的 2008–10）；H2 用 GARCH/EWMA 替换 126 日波动做缩放（先验偏低）；H3 描述性分解 fq_crypto 空头腿亏损中的凸性项 σ²T/2（日波动 6–8% 时 3 日约 0.54–0.96%，与 ML 研究空头腿每期约 −0.65% 同量级）。',
    ],
    conclusion:
      '证据不足，没有可直接接入的内容。H1 针对已知动量崩溃风险但统计效力弱，H2 先验低，二者都需另写预注册并经用户同意后做 S1（fq_us K 8/9）；H3 已完成（fq-crypto-shortleg-convexity）：空头腿亏损确实来自凸性，对数意义下排序正确。交易配置未改。',
    source: 'docs/research/2026-11-07-quant-theory-sheet-assessment.md',
  },
  {
    id: 'fq-us-ml-multifeature',
    date: '2026-11-07',
    title:
      'fq_us 信号层：多特征机器学习打分（线性岭 / 随机特征岭）vs 12-1 动量',
    domain: '美股 · 因子量化 · 增量评估',
    verdict: 'none',
    verdictText: 'S1 fail · 显著输给动量',
    idea: '用户要求把加密货币上的多特征机器学习检验也用到美股。35 个特征（30 个与加密版同名的通用价量特征 + SPY 贝塔/特质波动 + 12-1、6-1 动量与 52 周高点），在标普 500 宽池（498 只，2012–2021，每 5 日抽样）上预测 20 日收益截面秩；两个判定臂线性岭 R 与随机傅里叶特征岭 RF，各配置换标签噪声组。模型分数替换 fq_us 线上 mom_ls_invvol_v1（90 只 bStock、每 20 日、前后 20% 多空、波动率倒数加权、Backtrader）的动量排序，其余不变；预注册早于加密结果。数据已看过，两池有幸存者偏差，只作筛选。',
    bullets: [
      'S1 两臂 fail（fq_us K=6/7，已记账）：60 个周期，按周期聚类；R z=−3.25（验证 −0.117%/日，前向 −0.176%/日），RF z=−2.96，都显著差于动量 B；只做多变体同样落后（z −2.55、−2.22）。',
      'B 验证 +80%、前向 +192%（收益来自多头腿）；R −21.9%、+53.2%，RF +0.3%、+42.7%。宽池样本外 IC 很弱：R 训练 0.053 → 验证 0.014、前向 0.026，RF 0.066 → 0.011、0.016；RF 不优于 R。',
      '模型偏好高波动、低流动性、短期反转（对 vol_30 相关 +0.65、对 dvol_30 −0.49），在 bStock 上验证段 IC 为负（R −0.035，t −4.4），与动量多头组只重合 25–34%。空头腿各臂两段都亏。',
    ],
    conclusion:
      '美股上多特征模型样本外信号弱、迁移到 bStock 后 IC 为负，显著输给 12-1 动量（基线被 bStock 幸存者偏差抬高，但宽池 IC 本身也弱）。结合加密结果，“多特征 + 收缩”在两个市场都关闭；线上不变。',
    source:
      'docs/research/2026-11-07-fq-us-ml-multifeature-prereg.md · docs/research/2026-11-07-fq-us-ml-multifeature-study.md · scripts/factor_mining/us_ml_multifeature_study.py · data/factor_mining/ml_multifeature/us_study/s1_v1/report.md',
  },
  {
    id: 'fq-crypto-ml-multifeature',
    date: '2026-11-07',
    title:
      'fq_crypto 信号层：多特征机器学习打分（线性岭 / 随机特征岭）vs 等权因子合成',
    domain: '加密 · 因子量化 · 增量评估',
    verdict: 'none',
    verdictText: 'S1 fail · IC 很高但多空更亏',
    idea: '来自 Kelly & Xiu 的“复杂度的美德”。当前挖掘逐条搜索公式、等权合成，没有模型同时学习多个特征。用 45 个特征（38 个事先固定的通用价量/资金费特征 + 7 个线上因子），每日截面秩变换，预测 3 日超额收益的截面秩；两个判定臂：线性岭 R（45 维）与随机傅里叶特征岭 RF（4096 维），训练段 5 折分块交叉验证选 λ 后冻结，各配一个日内置换标签的噪声组。模型分数直接替换 B 的打分，组合与执行完全相同（每 3 日、五分位多空，Backtrader 扣成本与资金费）。数据已被多项研究看过，只作筛选。',
    bullets: [
      'S1 两臂 fail（fq_crypto K=5/6，已记账）：R 合并 z=−2.25（验证 −0.077%/日，前向 −0.073%/日），显著差于 B；RF z=−0.57；两臂都不如各自噪声组（z_noise −0.53、−1.00）。',
      '截面秩 IC 很高：R 验证 0.113（t 7.2）、前向 0.081（t 4.6）；RF 0.104、0.070。但多空扣成本后验证 −36.6%/−14.2%、前向 −30.7%/−31.0%（B −16.4%、−20.8%）。亏损集中在空头腿（R 验证空头 −29.9%、资金费 6.7%；前向空头 −32.9%，多头 +0.3%）。',
      '模型学到的就是低波动：分数对 30 日波动率截面相关 R −0.92、RF −0.76，对 B 0.94、0.83；交叉验证两臂都选最强收缩，RF 样本外 IC 与 R 相同，没有非线性增量。噪声组前向反而赚（+0.3%、+7.3%）。',
    ],
    conclusion:
      '多特征、复杂模型只会把低波动风格学得更纯：IC 更高、多空更亏。fq_crypto 的瓶颈是秩 IC 与盈亏错位（空头腿撞上少数暴涨高波动币并付资金费），不是预测精度。线上不变；该方向关闭，不再换树模型重试。若继续改进，应在空头腿风险约束或以收益幅度为目标上另立假设。',
    source:
      'docs/research/2026-11-07-fq-crypto-ml-multifeature-prereg.md · docs/research/2026-11-07-fq-crypto-ml-multifeature-study.md · scripts/factor_mining/ml_multifeature_study.py · data/factor_mining/ml_multifeature/study/s1_v1/report.md',
  },
  {
    id: 'fq-crypto-msrr',
    date: '2026-11-07',
    title: 'fq_crypto 组合权重：岭收缩 MSRR vs 等权五分位多空（H1）',
    domain: '加密 · 因子量化 · 增量评估',
    verdict: 'none',
    verdictText: 'S1 fail · 回撤降低但收益无改善',
    idea: '来自 Kelly & Xiu 综述评估的 H1。fq_crypto 线上组合是 7 个因子 z 分数等权、前后 20% 多空；IC 为正但多空亏钱。改为 MSRR：把每个因子的多头腿、空头腿各作一个管理组合（14 列）再加 BTC 列，训练段（2022-05→2025-05，363 期）用岭收缩求夏普最优权重，5 折分块交叉验证选收缩参数，β 冻结；币级权重归一到总杠杆 1、单币 ≤10%。与基线 B（等权五分位，style-neutral 研究同口径）在验证段与前向段做配对 Δ（周聚类 SE），Backtrader 扣成本与资金费。数据已被多项研究看过，只作筛选。',
    bullets: [
      'S1 判 fail（fq_crypto K=4，已记账）：合并日均 Δ +0.025%，z=0.24；验证段 +0.027%（z 0.27），前向段 +0.020%（z 0.09）；BTC 权重占比 10.2%。',
      '回撤明显变小（验证 41.5%→21.6%，前向 38.3%→16.1%），但 M 仍亏（−4.0%、−14.6%），换手为 B 的 1.5–1.8 倍；回撤变小来自 15 条腿互相抵消、方向性风险降低。',
      'β 过拟合：交叉验证选中网格最小收缩，训练样本内夏普 3.0 → 交叉验证 0.83 → 验证/前向亏损；多个因子的多头腿系数为负、空头腿为正。分解后验证段空头赚、多头亏，前向段反过来，没有稳定的腿。去掉 BTC 列（M₀，只描述）z=0.30。',
    ],
    conclusion:
      '组合权重这一层救不回来：问题在信号（7 个因子本质是低波动风格），不在权重分配。线上不变；H3（联合收缩准入）不再推进；H2（部分调仓）只省成本，B 扣掉全部交易成本后仍亏，不建议单独做。',
    source:
      'docs/research/2026-11-07-fq-crypto-msrr-prereg.md · docs/research/2026-11-07-fq-crypto-msrr-study.md · scripts/factor_mining/msrr_study.py · data/factor_mining/msrr/study/s1_v1/report.md',
  },
  {
    id: 'kelly-xiu-financial-ml',
    date: '2026-11-07',
    title: 'Kelly & Xiu《Financial Machine Learning》综述评估',
    domain: '加密 + 美股 · 方法论 · 外部资料',
    verdict: 'none',
    verdictText: '无可接入内容 · H1 已检验 fail',
    idea: '用户给出 Kelly 与 Xiu 的综述《Financial Machine Learning》（SSRN 4501707，159 页），问能否融入 nofx。按 AGENTS.md 外部资料流程完成阅读、对照与实验方案。正文 133 页全部读过（其中 3 段为补读），参考文献没读。综述没有代码、数据和可直接交易的规则，数字均来自所引论文的美股月频样本。',
    bullets: [
      '可借鉴：①多重检验当选择器会过于保守，应对候选池做联合收缩（p.102–104），对应挖掘器逐因子 Bonferroni 准入（K≈1.5 万、t≥4.65）；②MSRR：对因子管理组合做带岭收缩的夏普最优权重（p.112–118）；③交易成本下的部分调整 w_t = m·w_{t−1} + (1−m)·A_t（p.126–130）。',
      '已覆盖或不适用：经济指标优先、时间切分（增量评估框架已有）；信号层 ML 过滤已失败（meta-labeling AUC 0.43–0.54）；复杂模型需要信号分散且样本大，加密 60 币 × 4 年、因子主要是低波动风格，不适用；ML 收益主要来自小盘低流动性股（p.126），与美股挖掘暂停一致；LLM 新闻嵌入缺历史新闻数据。',
      '校准预期：Da 等（2022）测得美股可实现夏普约 0.5（扣成本前），只有不可实现值的约 1/4（p.101）。',
    ],
    conclusion:
      '证据不足，没有可以直接接入的内容。提出 3 个待检验假设：H1 用 MSRR 岭收缩组合权重替换 fq_crypto 的等权打分加五分位多空（针对“IC 为正但多空亏钱”，优先）；H2 部分调整降换手；H3 联合收缩准入（先验低，H1 通过后再做）。需另写预注册并经用户同意后做 S1。',
    source:
      'docs/research/2026-11-07-kelly-xiu-financial-ml-assessment.md · ~/Downloads/ssrn-4501707.pdf',
  },
  {
    id: 'us-fundamental-factors',
    date: '2026-11-06',
    title: '美股基本面因子（SEC EDGAR 按时点）检验',
    domain: '美股 · 因子量化 · 增量评估',
    verdict: 'none',
    verdictText: 'S1 fail · 0/18，SUE 只卡训练段',
    idea: '量价因子三步检验后，用 SEC EDGAR 按时点构建的基本面数据（PR #90 调研，本分支数据层：提交后下一交易日可用，重述按自身可用日生效，超过 200 天置空，拆股一致市值，8-K 2.02 财报生效日）检验 9 个经典基本面因子：GP/A、ROE、B/M、E/P、S/P、应计项、资产增长、SUE、财报日超额收益。持有 20/60 日，共 18 个检验。宽池为标普 500 现成分股，训练 2012–21、验证 2022–24、前向 2025–26，Bonferroni 训练 t ≥ 2.99，再迁移到 78 只有季度财报的 bStock。',
    bullets: [
      'S1 判 fail（fq_us K=5，已记账）：宽池通过 0/18，可迁移通过 0/18。',
      '价值类（B/M、E/P）训练段反向、2025–26 转正；GP/A、ROE 前向为负；应计项只在训练段显著（t 3.3/3.5），之后失效。',
      'SUE 是唯一近期方向一致为正的信号：验证 t 2.4/2.5，宽池前向为正，bStock 前向 t 2.1；但 2012–21 年 IC 约为 0，只卡在 G1，与 12-1 动量同样是“近几年才有效”。',
    ],
    conclusion:
      '补上基本面数据也没有改变结论：2012–2026 年美股大盘股的单因子溢价随时期翻转，宽池样本量与按时点取数都足够，问题不在数据缺口。若要用 SUE，只能另立预注册（K=6），作为动量规则的附加项直接进在线配对；否则可结束美股因子挖掘，维持动量加风控。',
    source:
      'docs/research/2026-11-06-us-fundamental-factors-prereg.md · docs/research/2026-11-06-us-fundamental-factors-study.md · scripts/factor_mining/fundamentals.py · scripts/factor_mining/us_fundamental_factor_study.py · data/factor_mining/fundamentals_study/s1_v1/report.md',
  },
  {
    id: 'us-fundamental-data-sources',
    date: '2026-11-06',
    title: '美股基本面数据源调研',
    domain: '美股 · 因子量化 · 数据',
    verdict: 'partial',
    verdictText: '调研 · SEC EDGAR 可用',
    idea: '美股量价三步检验无因子，诊断认为缺基本面信息。实测调研免费、可编程、能按时点回放的基本面数据源：SEC EDGAR companyfacts / submissions / frames、Nasdaq 盈利意外、Yahoo 报表序列，并核对标普 500 与 bStock 90 的覆盖率。',
    bullets: [
      'SEC EDGAR companyfacts 每个数值带 filed/accn，可以按“截至 t 首次披露”回放，申报从 2009 年起；submissions 中 8-K Item 2.02 的 acceptanceDateTime 给出精确的财报发布时点。',
      'Nasdaq 盈利意外只有最近 4 季、Yahoo 报表只有约 4–5 年且无提交日，都不能用于回测；分析师预期没有免费历史。',
      '覆盖率：标普 500 共 503 只全部映射到 CIK；bStock 90 只中 78 只有季度 us-gaap XBRL，另有 12 只外国发行人（ARM、ASML、TSM、BABA、PDD 等）没有。',
    ],
    conclusion:
      '可以用 EDGAR 加 Yahoo 价格构建 GP/A、ROE、B/M、E/P、S/P、应计项、资产增长、SUE、财报日超额收益。正式抓取需要用户提供 SEC User-Agent 联系方式；下一步是数据管道加预注册 S1（fq_us K 加 1）。文献中这些因子在大盘股里同样偏弱，不保证有结果。',
    source:
      'docs/research/2026-11-06-us-fundamental-data-sources.md · data/factor_mining/fundamentals_probe/coverage_20261106.json',
  },
  {
    id: 'style-neutral-factors',
    date: '2026-11-05',
    title: '因子风格中性化：加密 ensemble 的信息有多少是风格',
    domain: '加密 · 因子量化 · 增量评估',
    verdict: 'none',
    verdictText: 'S1 fail · 因子主要是低波动/低贝塔',
    idea: '来源 Quant Bible（MIT）的遗漏变量偏差 / 回归解剖。对线上 fq_crypto 的 h=3 ensemble（7 个因子）做风格中性化：每日把因子百分位秩对 5 个风格秩（30 日成交额、60 日 BTC 贝塔、30 日波动率、7 日与 30 日动量）做 OLS，取残差再合成。B 原始 vs N 中性化，Backtrader 每 3 日调仓、五分位多空、扣成本与资金费，在验证段与前向段做配对 Δ（周聚类 SE）。另描述加密 zoo 全部 40 个 accepted 因子和美股 top300 候选。数据已看过，只作筛选。',
    bullets: [
      'S1 判 fail（fq_crypto K=3，已记账）：合并日均 Δ +0.011%，z=0.15；验证段 −0.038%，前向段 +0.107%，中性化没有稳定改善多空。',
      '7 个因子与 30 日波动率截面相关 −0.48～−0.84，风格 R² 0.54～0.77；ensemble 秩 IC 验证 0.115→0.029、前向 0.077→−0.005。只用 5 个风格合成的分数 IC 验证 0.094、前向 0.070，与 ensemble 几乎相同，多空同样亏。',
      '40 个 accepted 因子风格 R² 中位数 0.54，验证 IC 中位数 0.082→0.017；美股 top300 候选风格 R² 仅 0.09，中性化前后都没有 t ≥ 1.65。',
    ],
    conclusion:
      '加密挖掘出的因子本质上是低波动、低贝塔异象的不同写法，秩 IC 好看但多空亏钱（空头腿是高波动币），去掉风格后几乎没有独立信息。线上 fq_crypto 实际在做低波动减高波动。改进方向是挖掘器准入加风格中性门槛（另需预注册），按本次结果现有因子大概率无一能留下。',
    source:
      'docs/research/2026-11-05-style-neutral-factors-prereg.md · docs/research/2026-11-05-style-neutral-factors-study.md · scripts/factor_mining/style_neutral_study.py · data/factor_mining/style_neutral/study/s1_v1/report.md',
  },
  {
    id: 'fq-us-volscale',
    date: '2026-11-05',
    title: 'fq_us 动量多空 + 波动率缩放',
    domain: '美股 · 因子量化 · 增量评估',
    verdict: 'partial',
    verdictText: 'S1 screen_pass · 降回撤，宽池仍不赚钱',
    idea: '2008 压力测试显示 mom_ls_invvol_v1 在 2009 年反弹中亏损 29%。按文献（Barroso 和 Santa-Clara、Daniel 和 Moskowitz）加波动率缩放：每次调仓按未缩放组合 126 日波动率与其扩展中位数之比，取 k=min(1, σ_ref/σ̂)，两腿敞口乘以 k，只缩不放。在 D1（标普 500，2006–2011H1）、D2（bStock，2021–2026）、D3（标普 500，2012–2026）三组上与基础规则配对，要求三组夏普都不低、最大回撤都更低，且 D1 不触发 25% 熔断。数据都已看过，只作筛选。',
    bullets: [
      'S1 判 screen_pass（fq_us K=4，已记账）：夏普 D1 −0.65→−0.48、D2 0.90→0.98、D3 0.01→0.17；最大回撤 35.4%→20.7%、26.0%→20.1%、29.1%→14.6%；D1 缩放版没有触发熔断。',
      '2009 年反弹窗从 −29.1% 降到 −12.0%；平均缩放系数 D1 0.83、D2 0.91、D3 0.78，最小约 0.3。',
      '重要提醒：基础规则在 D3 宽池 14 年累计 −3.4%（夏普 0.01），在 bStock 上却是 +134%，说明 S1 的好结果主要来自名单的选择偏差。缩放能降风险，不能制造收益。',
    ],
    conclusion:
      '波动率缩放作为风控层有效。按预注册，下一步需另写在线配对设计（缩放版新交易员对现行 S2），由用户决定；现行 S2 不改。宽池结果提示：对动量规则本身的预期应放低。',
    source:
      'docs/research/2026-11-05-fq-us-volscale-prereg.md · docs/research/2026-11-05-fq-us-volscale-study.md · scripts/backtest/fq_us_volscale_study.py · data/factor_mining/us_volscale/study/s1_v1/report.md',
  },
  {
    id: 'fq-us-momentum-stress-2008',
    date: '2026-11-05',
    title: 'fq_us 动量多空规则：2008 压力测试（描述性）',
    domain: '美股 · 因子量化 · 压力测试',
    verdict: 'none',
    verdictText: '描述性 · 2009 反弹亏 29%，25% 熔断触发',
    idea: '用户问美股量化是否考虑 2008 这类极端行情。线上 S2 规则 mom_ls_invvol_v1（12-1 动量、20 日调仓、多空各 0.5、1/σ）原样放到 2005-01→2011-06 的 Yahoo 复权日线上，复用 S1 的选股与 Backtrader 两腿：bstock90（冻结名单中当年有数据的 40 只）与 sp500（当前成分 432 只），均有幸存者偏差。线上做法（每次调仓多空重设各 0.5）与 25% 回撤 / 7% 单日熔断按日收盘后处理。只作描述，不计 K，不改 S2。',
    bullets: [
      'sp500 等权重置多空 2006–2011H1 −31.1%（SPY +12.8%），最大回撤 35.4%；崩盘窗 +3.9%（空头腿 +101% 抵消多头腿 −53%），反弹窗 −29.1%（空头腿 −68%），2009 年 −27.1%：典型动量崩溃。',
      '25% 回撤熔断按收盘在 2009-05-04 触发（回撤 26%），之后空仓，总收益 −23.6%；7% 单日熔断从未触发（最差单日 −4.6%）。',
      'bstock90 每条腿只有 3–5 只：等权重置多空 +7.6%，回撤 22.1%，无熔断；样本太窄，参考价值有限。',
    ],
    conclusion:
      '多空不对冲熊市后的急速反弹，规则收益高度依赖市场阶段（2021–26 大赚，2006–11 宽池亏 31%）。25% 熔断能把损失限制在约四分之一，但是一次性锁定、需人工重置；单日熔断对连续数周的动量崩溃无效。缓解办法（按波动率缩放、熊市状态下停空头腿）需另立预注册，K 加 1；正在运行的 S2 不改。',
    source:
      'docs/research/2026-11-05-fq-us-momentum-stress-2008.md · scripts/backtest/fq_us_momentum_stress.py · data/factor_mining/us_stress/study/v1/report.md',
  },
  {
    id: 'us-range-reversal',
    date: '2026-11-05',
    title: '美股候选排序：52 周区间位置 / 6 个月反转 vs 12-1 动量',
    domain: '美股 · LLM 交易路径 · 候选排序 · 增量评估',
    verdict: 'none',
    verdictText: 'S1 fail · 反转排序明显更差',
    idea: '来自 Yartseva (2025) 10 倍股论文：6 个月动量系数为负、越接近 12 个月高点下一年收益越低。论文按结果选样（只看已涨 10 倍的股票），不能直接当选股规则，只检验其技术面部分。us_stock 扫描现按 TopMomentum 选候选：动量有效且高于 SMA200 的个股中按 mom12_1 取前 5。E 类改动：同一合格池内改按 52 周区间位置（V1）或 6 个月动量（V2）从低到高取前 5，比较之后 20 个交易日收益。数据为 90 只 bStock 个股的 Yahoo 复权日线（排除 11 个 ETF/杠杆 ETF），2021-11 至 2026-10 共 1166 天；Newey-West lag 19，us_llm 线 K=1、2。',
    bullets: [
      'S1 两个变体都判 fail（已记账）：V1 每日 Δ = −4.72%/20 日，z = −3.36（z_K 1.96），两半 −2.6%/−6.8%；V2 Δ = −4.25%，z = −2.77（z_K 2.24），两半 −2.8%/−5.7%。',
      '随机前 5 安慰剂（200 次）：随机挑选平均比动量前 5 少 3.2%/20 日，两个变体比全部随机结果都差（分位 0%）。',
      '全币池 RankIC 三个信号都为正：range_pos 20 日 +0.073（t 3.4），mom6 +0.046，mom12_1 +0.057。越接近 52 周高点之后越强，是动量延续，不是反转。去掉 SMA200 条件仍为负；变体换手为动量排序的 3.4–3.7 倍。',
    ],
    conclusion:
      '不进入线上配对，线上排序不变。论文的反转是“已知赢家”内部的选样均值回归。现行 12-1 动量 + SMA200 排序在现有币池内跑赢随机和等权，但币池是 2026 年仍上架的 bStock（多为近年走强后上架），动量优势会被幸存者偏差高估。',
    source:
      'docs/research/2026-11-05-us-range-reversal-prereg.md · docs/research/2026-11-05-us-range-reversal-study.md · scripts/factor_mining/us_range_reversal_study.py',
  },
  {
    id: 'fq-us-momentum-ls',
    date: '2026-11-05',
    title: 'fq_us 动量多空单一信号（mom_ls_invvol_v1）',
    domain: '美股 · 因子量化 · 增量评估',
    verdict: 'partial',
    verdictText: 'S1 screen_pass · 非样本外，空头腿为负',
    idea: 'fq_us 无因子（第 1 步标普 500 经典因子 0/30，第 2 步挖掘器多样化父代 fail），只有 12-1 动量在近期与 bStock 上方向一直为正；用户要求 fq_us 能多能空。预注册规则 mom_ls_invvol_v1：90 只 bStock 个股，12-1 动量每 20 个交易日调仓，前 20% 现货做多、后 20% 永续做空，各 0.5 总敞口，1/σ 加权、单只上限 0.1，成本多 13bp/空 7bp。S1 用 Backtrader 在 2021-11→2026-10 共 62 个周期上检验，判定 z ≥ 1 且两半均值 > 0。声明：数据已看过、名单有幸存者偏差，S1 只筛可行性，最终判定靠 S2 在线模拟。',
    bullets: [
      'S1 判 screen_pass（fq_us K=3，已记账）：每周期均值 +3.02%，z = 2.44，两半 +0.62%/+5.43%。两腿每期重置为各 0.5 的复核 z = 2.11，结论不变。',
      '收益全部来自多头腿：多头腿 +840%（相对 5 万），空头腿 −64%（两半均为负，仅 2022 年盈利）；只做多 +920%，等权持有 +157%，SPY +77%。',
      '多头 +840% 远超等权，主要反映 bStock 名单的事后选择偏差；另有 9 只股票没有永续映射，实际不能做空。',
    ],
    conclusion:
      '通过的是可行性筛查，不是样本外证据。S2 需用户批准后接入（quant_targets 新规则 + fq_us 永续空头腿）才启动。空头腿回测为负贡献：要么照预注册跑多空 S2，要么另立只做多预注册（K=4），不能事后改规则。',
    source:
      'docs/research/2026-11-05-fq-us-momentum-prereg.md · docs/research/2026-11-05-fq-us-momentum-study.md · scripts/backtest/fq_us_momentum_study.py · data/factor_mining/us_momentum/study/s1_v1/report.md',
  },
  {
    id: 'us-miner-diverse-parents',
    date: '2026-11-05',
    title: '美股因子挖掘器：多样化变异父代（解决因子库塌缩）',
    domain: '美股 · 因子量化 · 增量评估',
    verdict: 'none',
    verdictText: 'S1 fail · 两组均 0 个通过验证',
    idea: '诊断：us 因子库 h=10 前 300 个候选按 0.8 秩相关聚类只有 1 簇，偏向大盘高流动性（与 −log 成交额秩相关 −0.33；该代理训练段 IC −0.063、验证段 ≈0）。成因是变异父代 = 训练 t 前 20，全在同一簇。改动（开关 FM_DIVERSE_PARENTS，默认关）：父代池与 LLM top-10 在训练 t 前 300 中按训练段秩相关 < 0.8、每个 family_fine 至多 4 个贪心挑选。A/B：从同一冻结快照出发，B 现状 vs D 改动各跑 4 晚（1500 变异、无 LLM、同种子），主指标为新增 accepted 且保留段前向 confirmed 的因子数。“K 按簇计”未做：卡住的是验证段而非 t_req，且会放松多重检验。',
    bullets: [
      'S1 判 fail（fq_us K=2，已记账）：B、D 两组新增 accepted 都是 0，前向 confirmed 都是 0。',
      '前 300 名里按规则只能选出 1～4 个父代（不是 20 个），D 组父代池基本只剩随机种子：塌缩比诊断时更彻底。',
      'D 组训练通过的新因子 104 个（B 组 513），新增簇数相当，验证 IC 中位数仍为负（−0.010 对 −0.013）。B 组新增因子已分布在 4～8 个簇，同样无一通过验证。',
    ],
    conclusion:
      '第 2 步无增量，线上夜间任务不打开该开关，代码保留为默认关闭。结合第 1 步（标普 500 经典因子 0/30），问题不在搜索方式或池子宽度：2022–25 训练段学到的美股截面方向在 2025–26 验证段不成立。剩下的选项是为 12-1 动量另立预注册（K+1），或暂停 fq_us。',
    source:
      'docs/research/2026-11-05-us-miner-diverse-parents-prereg.md · docs/research/2026-11-05-us-miner-diverse-parents-study.md · scripts/factor_mining/diversity.py · scripts/factor_mining/miner_ab_study.py · data/factor_mining/us_miner_ab/report_v1/report.md',
  },
  {
    id: 'us-broad-classic-factors',
    date: '2026-11-05',
    title: '美股宽池（标普 500）经典因子检验：能否给 fq_us 提供因子',
    domain: '美股 · 因子量化 · 增量评估',
    verdict: 'none',
    verdictText: 'S1 fail · 0/30 通过',
    idea: 'fq_us 从未调仓（no_validated_factors）。诊断发现：us 因子库 1.1 万多个通过训练的因子 99.9% 属于成交量族（变异自我强化），验证期 IC 中位数为负；每日可用标的只有 76–86 只。假设：在宽池上，预先登记的 10 个经典价量因子（短期反转、周反转、12-1/6-1 动量、低波动、特质波动、52 周高点、彩票效应、低贝塔、非流动性）× 5/10/20 日，按 Bonferroni t ≥ 3.14 + 验证 t ≥ 1.65 + 前向 IC > 0 能通过，并能迁移到 90 只 bStock 个股。数据：标普 500 当前成分 498 只，15 年 Yahoo 复权日线（有幸存者偏差）。',
    bullets: [
      'S1 判 fail（fq_us K=1，已记账）：宽池通过 0/30，可迁移通过 0/30。',
      '低波动、特质低波动、低贝塔、彩票效应四个防御类因子在 2012–26 三段 IC 全为负：高波动成长股系统性跑赢。',
      '12-1 动量训练段（2012–21）≈ 0，2022 年后转正，bStock 前向 IC +0.04～0.06；只卡在 G1。非流动性过 G1 但验证衰减。反转因子在 bStock 上为负。',
    ],
    conclusion:
      '“宽池 + 经典因子”不能解决美股无因子：问题不只是样本小，而是美股因子溢价本身不稳定。12-1 动量是唯一在近期与 bStock 上方向稳定为正的信号（us-stock 候选排序已在用），若要作为 fq_us 单一信号需另立预注册、K+1，不能事后放行。',
    source:
      'docs/research/2026-11-05-us-broad-classic-factors-prereg.md · docs/research/2026-11-05-us-broad-classic-factors-study.md · scripts/factor_mining/us_broad_classic_study.py · data/factor_mining/us_broad/study/classic_v1/report.md',
  },
  {
    id: 'llm-long-veto',
    date: '2026-11-04',
    title: 'LLM 加密交易员：因子弱币做多否决（B 类过滤）',
    domain: '加密 · LLM 交易路径 · 增量评估',
    verdict: 'none',
    verdictText: 'S1 fewer_trades · 否决集反而更好',
    idea: 'fq_crypto 的 S1 显示：在全量时点 top 60 上重新验收的 20 个因子（F1）前向 RankIC 0.19，但信息集中在“谁会跌”，单币空头无法兑现。改为 B 类过滤器：LLM 交易员准备做多时，若该币 F1 分数在开仓前一日处于全币池（不设 N 上限，覆盖约 91% 的 AI 做多）最低 20%，则否决这次做多；做空、出场、仓位不变。样本是 4 个不含因子字段的加密 LLM 交易员（实盘 deepseek + 3 个 glm 模拟盘）在 2026-10-31 之前的 AI 归因做多平仓，约 138 笔（排除疑似手动单）；用 incremental_filter 做多头内随机剔除安慰剂（2000 次），crypto_llm 线 K=1，z_K 1.96。',
    bullets: [
      'S1 判 fewer_trades（crypto_llm K=1，已记账）：138 笔 AI 归因做多中 71 笔被否决（p = 51%，命中 p > 0.5 规则）。S0 通过：F1 RankIC 逐日复现，覆盖率 91%。',
      '方向与假设相反：被否决集 avgR −0.046，保留集 −0.234；Δ = −0.097R，z = −1.47，安慰剂分位 7%，后半段 −0.16。总 R 变好（+3.2）只是因为基线本身亏损。',
      '描述：阈值 0.10/0.30 也都为负（z −1.97/−1.07）；F2 现有 ensemble 为负（z −0.88/−0.93）；对称做空否决无信息（z 0.21）。实盘 117 笔单独看方向相同。被否决的主要是 BTW、MUBARAK、AKE、CAP、PHA 等高波动小币。',
    ],
    conclusion:
      '不进入 S2，按预声明不调参重试。LLM 做多的币有一半落在因子判为弱的一侧，但 LLM 带止损的短线做多在这些币上并不更差：因子预测的是 3 日截面相对收益，与 LLM 的交易对象不同。至此，截面因子在加密市场的三种用法（独立多空、对冲多头、LLM 否决器）都没有通过，只剩 A 类参考字段的线上配对在跑。',
    source:
      'docs/research/2026-11-04-llm-long-factor-veto-prereg.md · data/factor_mining/crypto_full/prereg_20261104b/f1_selected.json · docs/research/2026-11-04-llm-long-factor-veto-study.md · scripts/factor_mining/llm_long_veto_study.py · data/factor_mining/crypto_full/study/llm_long_veto/report.md',
  },
  {
    id: 'pit60-btchedge',
    date: '2026-11-04',
    title: '因子量化-加密：时点 top 60 全量币池 + BTC 对冲空头腿',
    domain: '加密 · 因子量化程序化交易员 · 增量评估',
    verdict: 'none',
    verdictText: 'S1 fail · 不进入线上',
    idea: '用户选择了“时点 top 60 + 空头腿改造”作为下一步。冻结 11-03 nightly 的 zoo/ensemble 快照（h=3 共 11 个因子），比较四组：B 为现状；UH 为主变体，用全量时点 top 60（含已下架币），把 3866 个 h=3 表达式在新币池上按 K=16502（t_req 4.669）重新验收并组合，空头腿改为按多头篮子 beta 做空 BTC；U 和 H 分别只换币池、只换空头腿，仅作拆解。主检验是前向 2026-05-07 至 2026-10-31 的 UH − B 每日收益配对差（按周聚类，K=2，z_K 2.24）；S0 要求 B 组复现 quant_targets 回测。',
    bullets: [
      'S1 判 fail：前向 2026-05-07～10-31 共 178 天，UH − B 每日 Δ = +0.064%（SE 0.145%），z = 0.44（z_K 2.24），前半段为负。已记账，fq_crypto K=2。S0 复现与 quant_targets 回测完全一致。',
      '四组前向收益：现状 B −14.5%，UH +BTC 对冲 −1.4%，U 全量池 + 单币空头 −35.2%，H 现有因子 + BTC 对冲 +1.2%。改善几乎全部来自“不做单币空头”；换币池本身无增量（UH − H 的 z 为 −0.93）。',
      '在新币池上重新验收：94 个因子通过 t ≥ 4.67，前 20 个与快照组合重合为 0，几乎全是负方向的波动率/振幅因子（做多低波、做空高波）。前向 RankIC 达 0.19（t 9.0），而基线为 0.08。',
      '但排序信息集中在“谁会跌”，无法兑现：U 组单币空头在 val 段赚 +59%，前向亏 −32%。3 日涨幅 >30% 的空头持仓贡献了 63% 的空头亏损，还要倒贴负资金费（每 1000 初始资金付出 76）。多头腿在所有组前向都为负（−1.3% 到 −3.2%）。',
    ],
    conclusion:
      '不进入 S2，按预声明不调参重试。加密截面因子的信息主要是识别弱币：单币空头因右尾拉盘和负资金费无法兑现，多头一侧跑不赢 BTC。这不是币池宽度或因子数量的问题。唯一未试的方向是把因子作为 B 类过滤器，在 LLM 交易路径上否决做多弱币，需另写预声明并让 K 加 1。',
    source:
      'docs/research/2026-11-04-pit60-btchedge-prereg.md · docs/research/2026-11-04-pit60-btchedge-study.md · scripts/factor_mining/pit60_hedge_study.py · data/factor_mining/crypto_full/study/pit60_btchedge/report.md',
  },
  {
    id: 'crypto-universe-expansion',
    date: '2026-11-03',
    title: '加密因子挖掘股票池扩展：含已下架币的全量 USDT-M 永续',
    domain: '加密 · 因子挖掘数据',
    verdict: 'partial',
    verdictText: '建议时点 top60 含已下架币 · 不扩到 150',
    idea: '用户问为什么加密因子挖掘池只有 60 个币，而美股有几千只。现有挖掘池是固定的 104 币名单（实际 100 个），只包含今天还在交易的币：训练窗口 2022-05～2025-05 每天只有 35–83 个币有数据，LUNA、FTT 等 166 个已下架币完全缺席。这次从 data.binance.vision 拉取了全部 685 个 USDT-M 币本位永续（519 个在交易、135 个 SETTLING、31 个已从 exchangeInfo 删除）的 1d K 线、资金费和 premium 月度归档，写入新目录 data/factor_mining/crypto_full。然后做时点普查，计算有效宽度、成本和拉盘尾部，并用冻结评估器把 zoo 的 40 个 accepted 因子和冻结组合在 top 60/100/150 上重算（只用 train/val，holdout 仍封存）。',
    bullets: [
      '数据校验：6.4 万个归档文件全部 sha256 一致；OHLC 异常 0 条，重复日期 0 条。2026-10-28 是 Binance 归档的全市场缺口，已用 fapi 为 518 个在交易的币补齐。59,309 根下架后的零成交量平盘 K 线已剔除。100 个存量币与现有 fapi 数据逐日一致（只有 TRUMP 1 天差 0.018%）。',
      '普查：训练窗口内全市场平均 223 个币在交易，其中 133 个日成交额 ≥$20M；现有名单平均只有 52 个。时点 top 60 与现有名单平均只重合 30 个，约 15% 的成员后来被下架；top 150 中这一比例约 21%。',
      '有效宽度：去掉截面均值后，特征值参与比在 top 60/100/150 下分别为 17.8 / 22.3 / 25.3（训练段）。名数扩大 2.5 倍，独立下注数只增长 1.4–1.75 倍，IR 理论上限提高约 20%–30%。',
      '成本与风险：盘口快照下 $10k 单边成本，1–60 名 3 bp，61–100 名 10 bp，101–150 名 12 bp，151–250 名 14 bp（配置是 8 bp）。7 日涨幅 >50% 的概率各档都在 1.2%–1.4%，与排名无关；下架率则随排名上升，151–250 名是前 60 名的 2.6 倍。',
      '重算：换成全量时点池后，因子中位 train t 从约 5.6 升到约 8。加回已下架币后，三个周期的 val 多空都比仅现存币 top 100 好 14–51 个百分点。但从 60 扩到 100、150 时，三个周期的多空都下降。h=3 组合（fq_crypto 所用）的 val 多空在 base60 / 全量 60 / 100 / 150 上分别为 +12% / −1% / −18% / −26%；空头腿亏损中来自 3 日涨幅 >30% 持仓的份额从 27% 升到 50%–57%。',
      '重新挖掘的影响：现有 40 个 accepted 因子在全量 top 60/100/150 下分别保留 30/19/14 个。K 应与原账本合并计算：K≈24,402 时 t_req 从 4.61 升到 4.75。fq_crypto 的基线变更需要按增量框架做配对评估。',
    ],
    conclusion:
      '建议重新挖掘时改用含已下架币的时点 top 60（N 不变）。这一步能消除幸存者偏差，并让 IC 的 t 提高约 2.5，但它本身不能让 fq_crypto 的 h=3 组合赚钱，瓶颈仍是空头腿的拉盘尾部。所以应与空头腿改造一起预注册、作为配对变更评估。N=100 等空头腿改造后再考虑；不建议 N=150（成本 12–36 bp，下架风险更高，多空为负）。切换线上挖掘池需用户另行决定，本研究没有改动 config、zoo、ensemble 或交易员。',
    source:
      'scripts/factor_mining/full_universe.py · scripts/factor_mining/universe_expansion_study.py · docs/research/2026-11-03-crypto-universe-expansion.md · data/factor_mining/crypto_full/study/result.json',
  },
  {
    id: 'wide-pool-ensemble',
    date: '2026-11-03',
    title: '加密宽因子池组合（40 个低相关因子 vs 现有 14 因子）',
    domain: '加密 · 因子挖掘 · 增量评估',
    verdict: 'none',
    verdictText: '无增量（S1 fail）',
    idea: '成熟多因子策略用几十个低相关因子一起打分，而现有因子量化-加密只用 14 个 accepted 因子等权。按增量评估框架做第一个用例：从 zoo 里 h=3 训练期达标的 3650 个因子中，按训练 ICIR 贪心选出 40 个两两秩相关 <0.5 的因子，权重按训练 IC 再向等权收缩一半；持仓规则、费用、资金费都不变，只把打分换掉，在 2026-05-04 之后的前向区间与现有方案做每日收益配对差。预声明在运行前提交。',
    bullets: [
      '主检验：Δ = −0.125%/日，周聚类 SE 0.085%，z = −1.47（z_K 1.96），前后两半都为负，判 fail，账本 fq_crypto K=1。验证段配对差同样为负（z −2.33，对基线有利）。',
      '信号层几乎相同：前向 RankIC 基线 0.073（t 2.99），宽池 0.076（t 3.08），差 0.0025（t 0.38）；随机 40 因子安慰剂中排第 82.5 分位。为凑够 40 个低相关因子要考察 3294 个，池子高度同质。',
      '亏损来自空头腿：前向空头腿净损益基线 −140、宽池 −327（初始 1000），多头腿 +8 / +3；宽池偏向波动率类因子（13/40），把高波动币排到末档，多吃了暴涨右尾，换手多 45%。',
      '基线本身前向也亏：当前因子量化-加密规则 2026-05-04 之后 −13.2%（年化约 −25%），同样主要亏在空头腿。',
    ],
    conclusion:
      '因子数量不是瓶颈，组合构建（空头腿）才是。不按本次结果调参重试；后续优先做空头腿改造（只做多、剔除暴涨/新币并按波动率缩仓、截尾收益挖掘目标），以及扩充含已下架币的币池后再看多因子组合，均需新的预声明并计入 K。',
    source:
      'scripts/factor_mining/wide_pool_study.py · docs/research/2026-11-03-wide-pool-ensemble-prereg.md · docs/research/2026-11-03-wide-pool-ensemble-study.md',
  },
  {
    id: 'fib-fvg-bos',
    date: '2026-11-01',
    title: '斐波那契 + FVG + BOS 入场模型',
    domain: '加密 · 程序化入场模型',
    verdict: 'none',
    verdictText: '无可交易 edge',
    idea: '用户问能否在自动量化交易员中融合：等结构突破（BOS），回撤进入 FVG，FVG 与斐波那契 0.618–0.786 重叠处挂限价，止损放在结构外，目标为下一个流动性池。10-18 的 ICT 研究已测过其中 5 步，这次只补斐波那契过滤和“不要求先扫流动性”两点。预注册 4 个变体 × 2 种出场：V1 用户版、V2 去掉斐波那契、V3 10-18 “full” 加斐波那契、V4 “full” 原样。100 币 5m K 线（2025-10-15～2026-10-17），Backtrader，0.05%+0.03% 成本，同几何随机错位对照。',
    bullets: [
      'G0 随机游走校准通过（与对照差 t −1.1）；G1/G2/G3 全部不通过：V1/ERL 净 avgR −1.13（周聚类 t −7.6），比随机对照还差 0.50R（t −3.2），开发段和留出段都为负。',
      '5m 结构止损很窄（中位 0.36%），R 口径被成本放大。换成每笔收益率：V1 毛收益约 −0.05%、净 −0.22%，扣费前就亏。',
      '斐波那契过滤没有增量：V1 与 V2 每笔净收益 −0.216% 对 −0.214%；V3 − V4 t −0.15。',
      '止损至少 1×1h ATR（参考列）时，毛收益约 +0.05%/笔，略好于随机对照，但覆盖不了 0.16% 成本。“先扫流动性”的版本只有 34/67 笔成交，无法判断。',
    ],
    conclusion:
      '无可交易 edge，不并入因子量化交易员，也不单独做程序化交易员。10-18 的 ICT 结论在加入斐波那契共振、去掉扫荡前提后仍然成立。',
    source:
      'scripts/backtest/fib_fvg_study.py · docs/research/2026-11-01-fib-fvg-bos-prereg.md · docs/research/2026-11-01-fib-fvg-bos-study.md',
  },
  {
    id: 'fq-stop-tp',
    date: '2026-11-01',
    title: '因子量化-加密：单币止损阈值与分批止盈',
    domain: '加密 · 因子量化程序化交易员',
    verdict: 'partial',
    verdictText: '保留 20% 止损 · 止盈无增量',
    idea: '用户要求把因子量化-加密的空单止损从 +50% 降到 20%、多单加 −20% 止损，并问止损阈值是否合理、能否分批止盈。预注册 11 个变体，用 Backtrader 重放 ls_invvol_protected_v1（冻结 h=3 ensemble，5bp+3bp 加真实资金费，日线，同根 K 线先止损）：无止损、现行空 50%、多空 30/20/15/10%、波动缩放 2.5σ√3，以及在 20% 之上叠加的 4 种止盈：10% 止盈一半、10%/20% 各 1/3、移动止损、止盈一半后保本。判定以 forward（2026-05 起）为主，要求块自助法 P≥0.90 且 val 同向。',
    bullets: [
      'S0 重放复现此前描述性回测（val +27.1%，forward −12.7%），撮合与记账未被扩展改变。',
      '20% 优于现行空 50%：forward −8.3% 对 −17.3%，Sharpe −0.56 对 −1.20，回撤 25.8% 对 31.3%；val +38.4% 对 +25.3%。两段同向，但 P(差<0)=0.14，不显著。forward 中约 11% 的空单持仓触发 20% 止损。',
      '其他止损无一达标：10% 在 forward 最好（−2.8%），但 val 变差；15% 与波动缩放都不稳定。',
      '分批止盈 T1/T2 在 val 与 20% 持平，在 forward 更差，净收益更低；保本止损和移动止损两段都更差。但移动止损受日线“同根先高后低”的悲观假设影响很大，不能据此断定无效。',
    ],
    conclusion:
      '保留用户选择的多空 20% 止损（PR #60），不接入止盈。所有变体 forward 都为负，问题在入场信号而非出场。移动止损若要公平评估，需用 1h K 线重做并另行预注册。',
    source:
      'scripts/backtest/fq_stop_tp_study.py · scripts/backtest/quantjourney.py · docs/research/2026-11-01-fq-stop-tp-prereg.md · docs/research/2026-11-01-fq-stop-tp-study.md',
  },
  {
    id: 'orderflow-vwap',
    date: '2026-11-01',
    title: '主动买卖差（delta/CVD）与 VWAP 偏离：相对已有指标的增量',
    domain: '加密 · 大模型提示词指标',
    verdict: 'none',
    verdictText: '无增量',
    idea: '用户问能否给大模型交易链路加均线、VWAP、布林带、RSI、MACD、成交量、delta、CVD、成交量分布和大单。前五项提示词已有；成交量分布 10-26 研究已关闭；大单需要逐笔数据、成本高。剩下的 delta/CVD 和 VWAP 能从已拉取的 K 线零成本算出，于是先做预注册离线验证：100 币 1h K 线（2025-10-15～2026-10-16），6 个特征（4h/24h 主动买卖失衡、价格未解释的资金流、距 24h/当日/7 日 VWAP 的 ATR 倍数）× 未来 4h/24h 截面超额收益，门槛为 G0 零假设校准、G1 开发集（|t|≥3 且扣除 RSI/MACD/EMA/布林/量比/近期涨跌后的偏 IC 同号 |t|≥2）、G2 留出集（2026-07 起同向）、G3 五分位多空扣 0.16% 往返成本仍为正。',
    bullets: [
      'G0 通过：标签置换 100 次 0 次误报（上限 10），合成随机游走面板 12 格全不通过。',
      '原始方向是短期均值回归：价格在 VWAP 之上、主动买入偏多的币随后 4–24h 跑输，dev 与 holdout 都显著（vwap24_dist/h4 IC −0.033 t −10.1 → −0.023 t −5.2）。',
      '但信息已被已有指标覆盖：vwap24_dist 与 (close−EMA20)/ATR 秩相关 0.93、与 RSI14 0.89；扣除后偏 IC 反号或≈0，G1 全部不通过。主动买卖失衡与已有指标相关仅 0.1–0.4，但偏 IC 在 holdout 不显著且方向反转。',
      '经济性：|IC|≈0.02–0.03，4h 多空毛收益每期 0.02%–0.05%，远低于 0.16% 往返成本；vwap24_dist/h24 净 +0.12%/期但 P(均值>0)=0.67<0.90。',
    ],
    conclusion:
      '0/12 通过，不加入提示词、不开 A/B。线索（未预注册，不作结论）：vwap24_dist 控制已有指标后偏 IC 在 dev/holdout 均为正（t 2.8/2.6），若要验证需新预注册并计入 K。',
    source:
      'scripts/backtest/orderflow_vwap_study.py · docs/research/2026-11-01-orderflow-vwap-prereg.md · docs/research/2026-11-01-orderflow-vwap-study.md',
  },
  {
    id: 'factor-quant-paper',
    date: '2026-11-01',
    title: '因子量化交易员（程序化模拟盘，不经过大模型）',
    domain: '加密 + 美股 · 因子挖掘第二路输出',
    verdict: 'running',
    verdictText: '模拟盘前向检验中',
    idea: '因子挖掘的输出分成两路：一路照旧作为 factor_ensemble 提示词参考；另一路由每晚挖掘生成 quant_targets.json 目标权重，新策略类型 factor_quant 的交易员按调仓周期在模拟账户自动调仓，不调用大模型，代码层只允许模拟账户。加密规则 ls_invvol_protected_v1：h=3 ensemble 做多前 20%、做空后 20%，1/σ 加权，空头排除近 7 日涨幅前 10% 与上市不足 90 天的币，单币上限 10%，空头 50% 灾难止损，每 3 天调仓；美股 long_invvol_v1 只做多，目前没有通过验证的因子，保持空仓等待。',
    bullets: [
      '描述性回测（Backtrader，5bp+3bp 与真实资金费，当前 h=3 成分历史重放）：val 2025-05～2026-04 保护规则 +27.1%（Sharpe 0.94，回撤 16.5%），朴素等权 −1.6%；forward 2026-05～10 保护规则 −12.7%（Sharpe −0.65，回撤 29.3%），朴素等权 −19.2%。val 有选择偏差，forward 是当前成分的历史重放，模拟盘才是真正的前向检验。',
      '已知风险来自 ensemble 前向研究：因子排最后的一档会混入暴涨币，空头保护只能减轻、不能消除；空头灾难止损未计入回测。',
    ],
    conclusion:
      '运行中：两个模拟交易员（加密、美股）上线后按模拟盘结果判断；不接入实盘。',
    source:
      'scripts/factor_mining/quant_targets.py · trader/auto_trader_factor_quant*.go · store/strategy_factor_quant.go · docs/architecture/FACTOR_QUANT_TRADER_DESIGN_2026-11-01.md',
  },
  {
    id: 'ensemble-forward',
    date: '2026-11-01',
    title: '加密因子 ensemble 前向校验（市场中性组合可行性）',
    domain: '加密 · 因子挖掘',
    verdict: 'none',
    verdictText: '前向未通过',
    idea: '因子分数目前只作为 factor_ensemble 写进 AI 提示词当参考：预测目标是截面相对收益，而交易员做的是少数币的方向性交易，信号宽度被浪费，A/B 模拟盘也测不出差异（10 个配对日，日差 −0.45%±1.09%）。替代方案是把 ensemble 做成独立的市场中性组合直接交易。前提是 ensemble 样本外有效，因此冻结当前成分（h=1/3/7 分别为 7/14/14 个因子），只读 2026-05-04 之后约 180 天从未参与选择的数据做预声明检验。',
    bullets: [
      'A1 信号层：前向 RankIC 均为正且显著，h=1/3/7 分别为 0.065（t 4.02）、0.070（t 2.86）、0.075（t 2.42），前后两半同号，IC 水平与 train/val 相当。',
      'A2 五分位多空扣手续费和资金费：每期均值年化 −129%/−85%/−196%，全部未通过；按预声明，B 部分（Backtrader 市场中性组合、6 道门槛）没有运行。',
      '诊断：两腿中位数之差为正（h=3 +1.26%/期，h=7 +1.61%/期），排序方向对；但因子排最后的一档混入暴涨币（AKEUSDT 一周 +196%/+264%，QUSDT +343%，BRUSDT +108%），h=7 五分位均值从 Q1 到 Q5 为 4.1%、2.3%、1.3%、1.4%、0.5%，单调递减。秩相关不受右尾影响，等权做空却正好吃下右尾。',
    ],
    conclusion:
      '不做独立组合，维持仅作参考。风险提示：factor_ensemble 低 pct（因子看空）集中了暴涨币，据此做空等于承担右尾，提示词是否追加说明由用户决定。后续方向（只做多腿、空头剔除暴涨/新币或按波动率缩仓、挖掘目标改为截尾收益）需要新的预声明实验，并计入 K。',
    source:
      'scripts/factor_mining/ensemble_forward_study.py · docs/research/2026-11-01-ensemble-forward-study.md',
  },
  {
    id: 'alpha101',
    date: '2026-11-01',
    title: 'WorldQuant Alpha101 因子（BigQuant 复现文章）',
    domain: '加密 + 美股 · 截面因子',
    verdict: 'none',
    verdictText: '无可融合因子',
    idea: '用户给出 BigQuant 三篇文章（Alpha101 复现与解析、附录三 SQL、附录四 Alpha#100 因子分析），问能否融合进本系统。系统已有 qlib 风格因子挖掘（Alpha158 种子 + 每晚变异/LLM 搜索 + 前向校验，分数仅作 factor_ensemble 提示参考），因此融合路径是把 Alpha101 作为种子进入 zoo，门槛与 zoo 完全一致：冻结评估器、K=现有 ledger 试验数+本批（t_req≈4.6）、val 达标、与已接受因子相关<0.8、加密扣资金费后仍达标。',
    bullets: [
      '按论文原式手工翻译 100 个公式（#56 缺市值跳过；小数窗口 floor、scale 保留符号、行业中性化无行业数据改为截面去均值），测试覆盖算子手算、逐个因果性、原文逐字一致；附录三 SQL 由用户登录后只读核对，发现 scale 丢符号、#54/#60/#29/#64 笔误、#96 残留调试过滤，不能当标准答案。',
      '加密（60 币池，h=1/3/7）：截面 IC 存在，h=1 有 9 个过多重检验门槛（#5/#38/#33/#49/#44/#51/#35/#84/#90，IC 0.02–0.04），但都是高换手短周期因子（每次调仓约 40% 换手、单边 0.08%），五分位多空扣费后 train −18%～−70%/年，全部停在 candidate；最接近的 #20 在 h=7 val t=5.3，但 train t 4.31 < 4.59。',
      '美股（100 只 bStock 正股，h=5/10/20）：train t 最高 3.74（#36），val 全不显著；Alpha101 原设计持有期 0.6–6.4 天，本系统美股持有期≥5 天，且 vwap 只是 (H+L+C)/3 近似。',
      '与现有因子重叠：#33=rank(open/close) 与 Alpha158 的 OPEN0 相关 1.000，#38/OPEN0 0.88，#54/KSFT2 0.94，#40/CORR10 0.82；有效部分大多已被 zoo 覆盖。',
    ],
    conclusion:
      '0 个可融合（accepted 0、redundant 0），不改挖掘流程与交易代码。若要再试，需先降低换手（decay 平滑或延长调仓）作为新的预声明实验，并计入 K。',
    source:
      'scripts/factor_mining/alpha101.py · scripts/factor_mining/alpha101_study.py · docs/research/2026-11-01-alpha101-study.md · data/alpha101/',
  },
  {
    id: 'probability-martingale',
    date: '2026-11-01',
    title: '数学家视角：鞅、赌徒破产与 Kelly 检验',
    domain: '加密 + 美股 ETF · 概率论',
    verdict: 'none',
    verdictText: '无可融合策略',
    idea: '用户给出 CMU 教材 bws_book.pdf，要求从数学家角度、基于概率论尝试交易。核对后该书是证明写作入门（逻辑、归纳、集合、函数、模算术、组合计数），不讲期望、方差、随机游走、鞅或 Kelly；因此借用书中“精确命题 + 找反例 + 鸽笼式多重检验”的方法，概率工具来自标准概率论：可选停止定理说明价格为鞅时任何止盈止损/加减仓都无正期望，优势只能来自对鞅的偏离。',
    bullets: [
      'P1 方差比（Lo–MacKinlay 稳健 z*，222 个检验，Holm 校正，前 60%/后 40% 同号才算稳定）：显著且稳定 0 个；BTC/ETH 日线与小时线 VR 0.93–1.16 均不显著，美股日线仅有轻微均值回归倾向。',
      'P2 双障碍（先碰止盈 2s 还是止损 1s 等 6 组，528 个检验）：命中率只有 EFA 多头 (2,1) 显著（0.402 对鞅 0.333），但 10 只 ETF 普遍偏高、约一半是权益漂移，另有向下跳空造成的偏差；按实际跳空成交价的期望检验 z=0.89。预声明 Backtrader 策略 BARRIER_LONG FAIL（后段 Sharpe 0.47 对同敞口持有 0.55，DSR 0.13，平台 3/15，ETF 1/10）。',
      '期望检验在加密篮子上找到 BNB/DOGE/XLM 带止损空头的 6 个稳定偏离；预声明 BARRIER_SHORT（32 币等权）FAIL：年化 −16%、回撤 85%、两半 −59%/−31%。原因是空头凸性：跌 2s 只赚 1−e^(−2s)、涨 1s 亏 e^(s)−1，按对数价格取反计量把 σ²/2 的方差拖累算成了优势（DOGE 约 0.07s，与观测 0.08s 吻合）。',
      'P3 Kelly：前段估的 f* 95% 区间大多跨 0（BTC −0.26～2.64），TLT 估出 4.5 倍、后段回撤 98%；ETH 半 Kelly 增长高于全 Kelly。公式没错，错在 μ 估不准，应使用半 Kelly 或更小。',
      'P4 nofx 实盘（ai_managed=1，293 笔可算 R，R 已扣手续费）：胜率 48.1%、赔率 0.78、E[R]=−0.077R（95% 区间 −0.147～−0.007，P(E[R]>0)=1.6%），6 个 trader 全部为负，Kelly f*=−0.18：最优仓位为 0，问题在入场优势而非仓位。',
    ],
    conclusion:
      '没有可融合的策略，不改交易代码。留下四条检查清单：止盈止损比例本身不创造期望；评估止盈止损规则看实际成交价的期望而不是命中率；高波动币做空每天承担约 σ²/2 的凸性拖累；先证明 E[R]>0 再谈 Kelly，且只用半 Kelly 或更小。',
    source:
      'scripts/backtest/probability_study.py · scripts/backtest/barrier_strategy.py · scripts/backtest/live_kelly.py · docs/research/2026-11-01-probability-martingale-study.md · data/math_book/',
  },
  {
    id: 'quantjourney-bt',
    date: '2026-10-31',
    title: 'QuantJourney 开源回测库 50 个示例策略移植验证',
    domain: '美股 ETF + 加密 · 外部策略',
    verdict: 'none',
    verdictText: '无可融合策略（79 个组合全部未通过）',
    idea: '用户给出 GitHub 仓库 QuantJourneyOrg/quantjourney-bt（Apache-2.0，宣传为“50 个 Python 交易策略免费公开”：动量、突破、配对、风险平价、RSI 回归、走前优化）和一篇 X 文章《How to Become a Quant》，要求全部回测验证能否融合进 nofx。仓库实际是回测引擎的功能示例集：25 个权重型（演示再平衡/风控叠加）、20 个订单型（演示限价/止损/跟踪止损/括号单/OCO）、5 个走前优化流程，README 自述为教学用例、不构成投资建议。',
    bullets: [
      '官方自报结果（45 份公开 performance_report，含月度收益与成交明细）与同期买入持有比较（同 rf=2%、同标的同区间）：可比的 35 个中 29 个 Sharpe 低于买入持有；订单型 O01–O14 为 −0.43~0.21（SPY 0.42）；只有月度动量轮动 O17（0.53 对 0.51）、波动率目标动量 W18（0.57 对 0.51）及两个 0.45 对 0.45 的打平跑赢。日内样本只有约一个月，FX/期货无可比基准。',
      '数据核对（数据保留在 data/quantjourney/，不删除）：Yahoo 美股 ETF/个股 23 只（2000-01 至 2026-10-30）交易日历与 SPY 完全一致，近 10 年与纳斯达克官方历史逐日比对收盘价偏差 >0.5% 仅 1 天（纳斯达克的占位行），与 QJ 自己的成交价比值逐标的为常数（仅差其后的分红复权）；加密 10 币日线与币安 fapi 全历史逐日 OHLC 完全一致，资金费抽样逐结算一致，BTC/ETH 1h、5m 无缺口。',
      '复现（证明移植正确）：订单型 16/16 合格（月度收益相关 0.999–1.000，入场日期一致率 98.9%–100%）；权重型 18/19 合格，W19 风险平价不合格是 QJ 原 ERC 迭代数值不稳定（协方差差一个浮点 ULP 单资产权重变 78 个百分点），未为追官方数字改算法。',
      '评估：t 收盘决策 t+1 开盘成交；美股佣金 1bp+滑点 2bp+借券 0.5%/年+融资 5%/年（门槛样本截至 2025-12-31，2026 单列）；加密 5bp+3bp+真实资金费。门槛：G1 两窗 Sharpe 都胜同敞口基准、G2 Deflated Sharpe ≥0.95、G3 两半都赚钱、G4 参数平台、G5 加密 10 币横截面 ≥60%；按文章“谁在付钱”标注收益来源。',
      '审查时三处更正（已披露）：G2 原作用于超额收益导致全部为 0，改为策略自身收益 DSR（事后放宽）；日内规则 SR≈−10 被放进 DSR 试验池把门槛抬到年化约 3.6，改为只用日线组合；对数收益方差拖累让低敞口策略机械胜过满仓基准，G1 改为同敞口基准（收紧），原先通过 G1 的 14 个组合全部变为不通过。',
      '结果：没有择时能力超过同仓位持有（如 W22 MACD 在 BTC 上两窗 0.78/0.44 对同敞口持有 0.80/0.64）。唯一过 G1/G3/G4/G5 的是 O07 止损限价突破，但 DSR 仅 0.09（美股）/0.31（加密）；权重型 DSR 最高 W05 逆波动率 0.35、W06 0.29、W17 0.29。配对、截面动量/反转为负或接近零，日内规则每笔净 −15~−17 bps，短期均值回归在加密上为负。',
    ],
    conclusion:
      '这些都是公开多年的教科书规则，按真实成本与同敞口基准比较后没有一个能证明有超额，与文章“无付钱方即噪声、多重检验出假赢家、发表后衰减”的观点一致；不改任何交易代码。移植模块与报告保留，供以后复查。',
    source:
      'scripts/backtest/quantjourney.py · scripts/backtest/quantjourney_orders.py · scripts/backtest/market_cache.py · docs/research/2026-10-31-quantjourney-strategies.md · data/quantjourney/',
  },
  {
    id: 'volrix-strategies',
    date: '2026-10-31',
    title: 'Volrix.ai 公开策略库（83 个）移植回测',
    domain: '加密 · 外部策略',
    verdict: 'none',
    verdictText: '无可融合策略',
    idea: '用户要求把 app.volrix.ai 策略库里所有公开策略抓下来，本地回测验证能否融合进 nofx。',
    bullets: [
      '抓取：通过公开 API（无需登录）拿到全部 83 个策略的规则描述、指标与成交明细；策略代码需登录（未注册），只用公开文字规则与成交。62 个为印度期权（NIFTY/SENSEX/MCX 卖方、跨式等），需印度期权链数据且 nofx 不交易期权，不可移植；22 条价格规则移植到币安永续。',
      '复现：三个原生币安策略与 Volrix 成交对齐——BTC 20 日新高入场日 100% 一致（119.4% 对 133.2%）、ETH EWMAC 波动率目标入场日 97.3%（228.6% 对 223.9%）、BTC VWAP reclaim 入场时间 ±5 分钟 98.4%。Volrix 的加密回测不计手续费与资金费，Sharpe 算法未公开、不可比。',
      '口径：佣金 0.05%+滑点 0.03%+真实资金费，按当前权益复利定仓，基准为现货等价买入持有。教训：BTC 永续从 2019-09 满仓长持累计资金费约 3,553 美元（本金 1,000），2022-11 权益一度为负，长持基准必须用现货等价。',
      '结果：16 条日线/小时规则只有 SUPERTREND_D 在 ETH 上机械通过（全样本 Sharpe 0.91 对持有 0.90、回撤 48% 对 79%，但后半段 0.25 对 0.44、60/40 留出段 0.01 对 −0.03），22 条规则×2 币的多重比较下与随机相符；BTC 上慢速趋势规则 Sharpe 0.53–0.59 低于持有 0.79，本质是降回撤也降收益。6 条日内止损止盈规则每笔净 −8~−18 bps，扣成本前也接近 0。',
      '事后线索（未预声明）：MAX20、HIGH52 放到 49 币等权篮子（2023-08..2026-10）Sharpe 1.48/0.91、回撤约 14%，等权持有 0.76/73%；单币中位 Sharpe 仅 0.34/0.12，窗口短且有幸存者偏差，用户 10-31 决定暂缓。AI 历史信号按日线趋势分组：样本期 BTC 日线一直向上，逆势组每组仅 4–16 笔，无法判断。',
    ],
    conclusion:
      '没有可以直接融合进加密交易系统的 Volrix 策略；不改任何交易代码。若跟进篮子线索，应作为截面因子交给 scripts/factor_mining 冻结评估，而不是直接上线。',
    source:
      'scripts/backtest/volrix.py · scripts/backtest/volrix_intraday.py · docs/research/2026-10-31-volrix-strategies.md · data/volrix/',
  },
  {
    id: 'factor-mining-sensitivity',
    date: '2026-10-28',
    title: '因子挖掘已准入因子的币池（幸存者偏差）/ 资金费敏感性',
    domain: '加密 · 因子挖掘',
    verdict: 'partial',
    verdictText: '多数不稳：子池 + 资金费下仅 11/41 仍满足准入',
    idea: '因子挖掘的 100 币池来自当前存活快照，且多空收益未计资金费。检查 zoo 中 41 个 accepted 因子×持有期在两种口径下是否仍满足准入：只用 2022-01-01 前已有数据的 32 币子池（减轻幸存者偏差）；多空腿计入真实资金费。',
    bullets: [
      '方法：全部 IC、HAC t、分层收益调用冻结的 evaluate.py（SHA256 记录在报告），不读 holdout 标签、不重搜表达式、不翻转方向；子池重新计算截面算子与成交额排名；资金费按每日 3 次结算估算、以每腿入场名义计费，缺失记 NA 不补零（实际缺失 0/606,928）。',
      '结果：只换子池仍满足 12/41，只加资金费 22/41，两者同时 11/41。三种口径都稳的有 7 个（如 f_709d7407、f_8dd9bbca、f_a601391e、f_ac795953 的 7 日期，f_86c39d5d、f_c0b3235b 的 1 日期，f_cba0f8c6 的 3 日期）；不少因子在子池的验证段多空收益由正转为 −30%~−77%。',
      '局限：32 币子池仍来自 10-18 存活快照，无法消除退市合约缺失造成的偏差，完整修复需 data.binance.vision 历史合约数据。',
    ],
    conclusion:
      '已准入因子中相当一部分依赖幸存者偏差或忽略资金费，实盘参考需谨慎；本报告只作为是否另开评估器实验的证据，未修改冻结评估器、zoo 或 ledger。',
    source:
      'scripts/factor_mining/sensitivity_20261028.py · docs/research/factor-mining-sensitivity-20261028.md（提交 142b19ff）',
  },
  {
    id: 'us-factor-mining-v2',
    date: '2026-10-27',
    title: '美股因子挖掘 v2（us2：S&P 500 ∪ bstock 544 只）',
    domain: '美股 · 因子挖掘',
    verdict: 'none',
    verdictText: 'G0 零效应校准未通过，中止，无因子',
    idea: '现行美股挖掘（96 只 bstock 池）9,031 次试验只得 2 个 accepted（20 日成交量族），前向 105 天均失败。v2 先预注册，把面板扩到 S&P 500 ∪ bstock 正股 544 只（2020-10-27..2026-10-26，逐日成交额前 300、min_history=60），加入 SPY 日收益与 VIX 作为市场字段，并要求先通过时间错位 null 校准（G0）才可运行真实挖掘。',
    bullets: [
      '数据审计：547 个文件逐个 SHA256 核对一致；13 只因历史过短在下载阶段排除；幸存者偏差按预注册披露。',
      'G0：3 个种子 × h=1/3/5 × 每格 5,000 次试验（t_req=4.42），在时间错位的零效应面板上仍有 200–566 个因子被判 accepted、179–890 个 candidate，全部 9 格失败（应接近 0）。',
      '按预注册第 4 节停止：未运行真实挖掘、未打开 holdout、未调整门槛或种子；耗时 G0 约 183 分钟。',
    ],
    conclusion:
      '该评估设计在美股截面上无法控制误报，不能据此提出任何因子；“无证据”不等于证明效应为零。代码与报告在未合入 dev 的分支 claude/wyckoff-trading-review-7954ae（提交 2d604427）。',
    source:
      'scripts/factor_mining/us2_study.py · docs/research/2026-10-27-us-factor-mining-v2-study.md · docs/research/us-factor-mining-v2-summary/（分支 claude/wyckoff-trading-review-7954ae）',
  },
  {
    id: 'wyckoff-vp',
    date: '2026-10-26',
    title: '威科夫 / 成交量分布（VP）事件信号层研究',
    domain: '加密 · 价格行为 / 成交量',
    verdict: 'none',
    verdictText: 'null 校准未通过，中止，不接入',
    idea: '检验威科夫/VP 事件（日线成交量分布、UT/Spring、努力与结果背离等 E1/E2h/E2l/B0/E3 五类事件 × 方向 × 24/72 根，共 45 格）能否作为加密 1h 信号层证据，先预注册再看结果。',
    bullets: [
      'v1：对照规则自相矛盾（错位 ±[6,48] 又要求不落在任一事件 ±72 根内），可用对照恒为 0，45 格配对 n=0，无任何推断。',
      'v2：对照改为排除同类事件 ±6 根；随机游走 null 的 3 个面板各有 11、11、12/45 格 BH 通过——向更早错位的对照覆盖了事件的铺垫行情（对照 Y1 被压低约 50–300 bps），零效应下也显著。v2 真实结果已被看到，一律作废。',
      'v3：对照只取事件之后 +[7,48] 根，新增前置门槛 G0（每个 null 面板 BH 通过 ≤1）。51 币×8,700 根随机游走，种子 100 有 2 格通过，G0 未通过；植入 80 bps 已知效应时 44–45 格可检出（检出力足够）。',
    ],
    conclusion:
      '真实数据从未得到裁决；用户 10-26 决定关闭，不再改规格，不并入系统。若重开需新的 v4 预注册，先修正 null 面板 E3 事件数不匹配（null 约 6,700 对真实 128）。代码与报告在未合入 dev 的分支 claude/wyckoff-trading-review-7954ae（提交 4d1a2e1e）。',
    source:
      'scripts/backtest/wyckoff_study.py · docs/research/2026-10-25-wyckoff-vp-study.md · 预注册 v1–v3 · docs/research/wyckoff-summary/（分支 claude/wyckoff-trading-review-7954ae）',
  },
  {
    id: 'threepush-wedge',
    date: '2026-10-24',
    title: '三推 / 楔形反转按斜率分类（陡峭·中等·低斜率·近水平）信号层研究',
    domain: '加密 + 美股 · 价格行为',
    verdict: 'none',
    verdictText: '无证据支持，不接入',
    idea: '用户提供一张“不同斜率的三推/楔形反转”价格行为图与文字：陡峭三推第三推后常继续延伸、不宜逆势；中等斜率三推反转机会较好；低斜率三推更像区间、盈亏比差；近水平为三重顶/底；强调位置+力量+空间，三推是背景而非入场信号。系统里没有真正的三推识别（cycle.go 的 wedge_pop/drop 只是 EMA 事件），Brooks 研究也没测过。',
    bullets: [
      '因果识别器：分形摆动点右侧 k 根确认后才可见，检出时点=第三推确认收盘；三推不重叠复用；斜率按 ATR/根数归一，训练期三分位冻结分 steep/medium/low，近水平单列。对照：同币同方向、±30 日、过去同幅度同向五分位匹配的 5 个随机时点（回答“三推是否超出‘刚涨过一段’的信息”）。数据：加密 1h（100 币约 2~3 年）、加密日线、美股日线（泛化）。',
      'v1 校准失败：标准 10 小种子零通过，但大面板随机游走出现 605 个训练通过/436 个保留确认。复核定位两个设计偏差：对照抽样把检出时点之前的 k 根也排除（对未来的条件化）；Y2 首次穿越 R 期望/rr_space/延续幅度由形态几何机械决定，类别间天然不同。v1 的“有效”全部被否决（真实数据本身也是 0 通过）。',
      'v2 修正（预注册先于重跑，并披露 v1 结果已被看过）：对照只排除 [t,t+k]；推断仅保留几何中性的 Y1（形态−匹配对照反转收益，成本后）及类别差、H5 要素增量；Y2/rr_space/Y3 降为描述性统计。校准：10 个种子、每个 1h 50×15,000 + 日线 100×2,500（按真实逐币波动缩放）训练通过全为 0；植入 medium 反转效应训练通过 504、保留确认 474。本人换种子 777/778 独立复跑：每个约 2.5 万形态，0 通过/0 确认；植入版 1702/1450。',
      '真实 v2：检验 21,384 项（可估计 6,630），训练 FDR 通过 0，保留确认 0，默认参数“有效”清单为空。形态数（训练/保留）：1h steep 2286/4314、medium 2285/4572、low 2286/4920、flat 134/260；日线 steep 163/431、medium 163/345、low 164/314、flat 11/17。形态−对照的 Y1 点估计在训练与保留窗符号常相反（如 1h medium 中期 −26.0/+15.6 bps；日线 medium 短期 +179/−151 bps），没有稳定的类别差。',
      '三个原问题：陡峭三推逆势是否更差——不支持（无证据表明 steep 比 medium 差）；中等斜率是否最好——不支持；低斜率反转空间是否有限——不可推断（空间/盈亏比由几何决定，不是预测证据）。日线与 flat 类样本偏少，“不支持”不等于“原文错误”。',
      '最脆弱：v1 保留窗已被看过，v2 并非全新独立验证；日线/flat 匹配样本少；1h 仅 2~3 年且大半处于同一大行情；检出器参数（k、回调下限、分位切点）的选择自由度虽有邻域检验，仍是一族。',
    ],
    conclusion:
      '没有证据支持把“三推按斜率分类”做成可交易规则或参考字段；不改任何提示词与风控。三推更适合作为人工阅读图形时的背景判断，而非系统信号。研究脚本与预注册、校准框架保留（scripts/backtest/threepush_study.py）。',
    source:
      'scripts/backtest/threepush_study.py · docs/research/threepush-study.md · docs/research/threepush-preregistration.md · docs/research/threepush-summary/',
  },
  {
    id: 'regime-statistics',
    date: '2026-10-24',
    title: '市场形态统计特征（15 种形态）信号层研究',
    domain: '加密 + 美股 · 市场状态',
    verdict: 'partial',
    verdictText:
      '部分有效：仅波动/回撤风险类特征有效，收益择时与 exit_mode 无证据',
    idea: '一张“15 种市场形态”图（趋势/均值回归/随机游走/暴涨/波动聚集/挤压/厚尾/跳跃/闪崩/区间/V 反转/状态切换…）能否转成可检验的统计特征，补充现有仅 EMA+ADX×BB/ATR 的 market_regime。先预注册标准再看结果，不接入任何交易逻辑。',
    bullets: [
      '数据：加密 1h（100 币，2023-10 起约 3 年）、加密日线（2019 起）、美股日线（96 只，仅泛化）。特征 28 个（效率比、方差比、自相关、Hurst-lite、凸性、波动比、波动的波动、峰度、跳跃、影线、区间穿越、回撤反弹…）× 5 个窗口邻域 × 3 个预测期 × 目标：T1 顺势/逆势收益差（扣成本）、T2 未来波动（HAR 基线控制）、T3 尾部/回撤概率（当前波动 logit 基线）、T4 状态可用性。每个周期 2,955 项检验，两个加密周期合并 5,910 项做一次 BH FDR=10%。',
      '统计纪律：预注册文档在真实数据检验前写入（v1→v3 的修订只依据合成数据负对照，未看真实目标）；60/40 时间切分并 purge；日期聚类 + HAC 取较大 SE；候选清单在保留窗打开前冻结并存哈希；保留窗只评一次；14 个随机游走面板的负对照训练拒绝为 0；植入的高 ER 动量效应可被检出；完整性检查全部通过。',
      '结果：训练 FDR 通过 708 项，保留窗同向确认 594 项（含所有五点窗口，不是独立发现数）；默认窗口且同时满足平台与经济门槛的“有效”只有 4 个特征、7 个组合：日线 ewma_ratio / volvol / tail_frequency → 未来 3/7 日波动（HAR 控制后增量 R² 0.55~1.65 个百分点，美股同向）；last_jump（单根 |r|/σ>4）→ 未来回撤风险（1h h=4：保留窗 9.9% 对波动基线 2.7%，3.7×；日线 h=7 为 3.4~3.9×，美股仅同向 t≈1.1）。',
      '无效：T1（顺势/逆势收益择时）全部在保留窗未确认；T4（用 ER/VR 状态选 trend/range/quick）训练窗无候选；ER、VR、ρ1、Hurst、凸性、加速度、stretch、squeeze、BB 分位、峰度、区间穿越、回撤/反弹等均无效。盘口深度/买卖价反弹在 1h 与日线频率不可检验。',
      '独立复算（本人自己的实现，不用研究脚本）：1h last_jump → 未来 4 小时回撤>3×ATR，波动匹配基线下训练 1.87×、保留 3.67×——方向与量级复现，但训练明显弱于保留（训练 q=0.075 勉强通过），且“跳跃”不分方向（向上暴涨后的回落也算）。',
      '最脆弱：volvol 增量 R² 仅比门槛高 0.047pp；跳跃样本稀少（保留窗 1h 约 7,000 条，日线仅数百）且集中在共同冲击日，不是独立事件；美股回撤只同向；状态持续性有机械持续性；加密与美股共享全球风险周期。',
    ],
    conclusion:
      '可考虑的落地范围很窄：把“近期出现跳跃”作为短期回撤风险的参考证据、把日线波动特征作为未来波动的参考估计，先做影子记录。本批不支持任何开仓门控、收益择时，也不支持用状态自动选 exit_mode；未改 market_regime 或其它交易代码。“无效”表示未达预注册标准，不等于证明为零。',
    source:
      'scripts/backtest/regime_study.py · docs/research/regime-statistics-study.md · docs/research/regime-statistics-preregistration.md · docs/research/regime-study-summary/',
  },
  {
    id: 'us-candidate-filter',
    date: '2026-10-23',
    title: '美股扩大候选数 / 趋势过滤能否改善（候选池质量检验）',
    domain: '美股 · 候选筛选',
    verdict: 'none',
    verdictText: '无证据支持，维持现状',
    idea: 'us-stock 交易员近一周无新开仓：扫描器按 12-1 动量取前 5 名，而领涨股集体回撤，前 5 名几乎都在下降趋势，AI 按规则全部 wait。检验：扩大候选数（前 10/15），或先剔除下降趋势标的再取前 N，是否改善结果。AI 逐笔决策无法回测，只验证候选池质量。',
    bullets: [
      '数据：95 个美股正股/ETF（SPY 外）日线，有效回测 2021-10 ~ 2026-10；宇宙是“当前已上线 bStock”，存活者/选择偏差严重（绝对 CAGR 被高估，如基线 79.8%），只有变体间的相对比较有意义，且该偏差也可能影响相对比较。',
      '信号层（不含订单，按日期聚类 + 整日自助法）：动量前 15 名按趋势分类，下行（close<EMA20<EMA50）vs 上升（close>EMA20>EMA50）的前瞻收益，样本外 10 日 2.86% vs 3.15%（差 −0.29pp，区间 [−2.19, 1.61]），大盘回撤期 10 日 4.35% vs 3.14%（差 +1.21pp，区间 [−2.60, 4.87]）；训练/验证期下行组 10 日反而比上升组高 2.2~2.7pp，样本外未确认。即没有证据表明“下降趋势的动量标的更差”。',
      'Backtrader 机械组合（MOM_TOP，每 10 个交易日调仓、等权、佣金 0.1%/边，预注册 7 个变体）：V0 前 5 无过滤 Sharpe 1.29 / CAGR 79.8% / MaxDD 53.0%；扩大到 10/15 名 Sharpe 1.15/1.17、CAGR 56.1%/53.3%；T1(close>EMA50) 过滤前 5/前 10 Sharpe 0.91/0.96；T2(close>EMA20>EMA50) 0.75/0.80。所有变体相对 V0 的日收益差为负（全期 −7.6 ~ −17.1 bp/日），大盘回撤期差异区间全部低于 0（−47 ~ −75 bp/日）。波动与回撤略降，但收益与 Sharpe 都更差。',
      '训练+验证按预定规则选中 T1，但它只是两个定义里落后较少的；样本外仍落后。因此不支持“回撤期加趋势过滤会改善”。',
    ],
    conclusion:
      '维持现状：不扩大候选数，不加趋势过滤。近期无开仓是规则（downtrend / wedge_drop 禁开）与行情（领涨股集体回撤）的共同结果，符合设计，不是故障。注意：同一份数据显示下降趋势的动量标的前瞻收益并不更差（样本内更高），但因宇宙存活者偏差（今天上线的 bStock 本身就是赢家集合，回调后“反弹”有构造性偏差），不能据此放宽“downtrend 绝不开仓”的规则。局限：6 年单一行情、日期聚类对重叠标签区间偏窄、未做多重检验校正、EMA 分类不等同线上完整结构判断。',
    source:
      'scripts/backtest/us_candidate_study.py · scripts/backtest/stocks_cache.py · scripts/backtest stocks（MOM_TOP 增加候选过滤参数）',
  },
  {
    id: 'brooks-price-action',
    date: '2026-10-23',
    title:
      'Al Brooks 价格行为体系（always-in / H2·L2 / 高潮 / 均线缺口）信号层检验',
    domain: '加密 + 美股 · 价格行为',
    verdict: 'none',
    verdictText: '无证据支持，未进入订单回测',
    idea: '用户提供从《高级趋势技术分析》提取的量化规则（trend_trade/）。先验证核心断言在我们数据上是否成立：always-in 状态是否真有条件区分力、“80% 反转/突破失败”、强趋势分层、H2/L2 顺势回调加过滤器、高潮与 20 根均线缺口后的调整、禁做清单的价值。',
    bullets: [
      '特征库（Codex）：183 个因果向量化特征 + 与提取代码 brooks_pa 的 46 项规则差异审计（H/L 计数未保留尝试间隔与重置；参考强趋势评分最高仅 20 分却以 30 分为门槛；二次入场比较符号、下影线公式、量度目标单位有误）。强趋势表 8 项因缺会话开盘/明确分段定义等无法程序化。',
      '数据：加密日线（约 100 币，2019 起）、加密 1h（7 个满 2 年的主流币，2022 起）、美股日线（SPY 外 95 个文件，含 ETF）；训练 ~2023、验证 2024、样本外 2025-01 起只看一次。信号层标签（前瞻收益，不含止损与盈亏），日期聚类稳健 SE + 2000 次整日自助法 + 500 次时间错位随机对照；预注册 7 组检验，共 3168 项，BH 校正后 123 项显著（其中样本外 37 项，含反方向结果）。',
      '“80% 失败”公理被否定：区间向上突破后收回区间的比例样本外为 70.5%（币日）、70.2%（币 1h，相对 80% q=5.8e-10）、57.4%（美日，q=2.8e-10）；强趋势里的逆势反转分支样本为 0，无法检验。50/50 基线也不成立：样本外币日线 43.7% 上涨（bearish 阶段）。',
      'always-in 条件化：主周期 H2/L2 顺势减逆势在三个市场均不显著（q≥0.47）；仅美股“反转最低要求”在 10/20 根上顺势比不确定高 +118/+160 bps（q=.005/.014），但训练与验证阶段没有提名、单一市场，属探索性发现。H2/L2 加顺势过滤、再加反转K线质量过滤，增量均不显著（q≥.27）。禁做清单三条（十字星、过度重叠、微型通道逆势）样本外无一通过校正。',
      '均线缺口：首次触线后回到 EMA20 附近的比例为 89.0%（币 1h）/ 83.7%（美日），比基线高约 10~12 个百分点（q<2e-4），只是“回归均线”的统计规律，并非可交易边际；高潮停止后回均线的概率反而低于基线（69.0% / 63.7%），与书中“高潮后调整”的说法相反。',
      '按事先冻结的晋级规则（训练与验证共同提名才进入订单回测）：没有任何规则被提名。原书语境是 Emini 5 分钟图，规则在日线与 1h 上的迁移本身可能就不成立；没有测 5 分钟级别。',
    ],
    conclusion:
      '没有可落地的交易规则，不进入 Backtrader 订单回测，不改任何提示词或风控。特征库与检验脚本保留为研究工具（scripts/backtest/brooks*）。若要继续：先补充 5 分钟数据与会话/开盘类特征再测日内剧本；否则不建议在这套规则上继续投入。“证据不足”不等于证明效应为零，样本含存活者偏差与收益重叠，周聚类可能低估不确定性。',
    source:
      'scripts/backtest/brooks/ · scripts/backtest/brooks_study.py · scripts/backtest/brooks_fetch.py · scripts/backtest/brooks/DISCREPANCIES.md',
  },
  {
    id: 'factor-ensemble-vs-trades',
    date: '2026-10-22',
    title: '因子集成分数能否区分真实交易的好坏（206 笔）',
    domain: '加密 · 因子 × 实盘交易',
    verdict: 'none',
    verdictText: '无证据支持提高因子比重',
    idea: '因子集成在验证集上 IC 为正（0.086/0.118/0.148，t≈5.6~5.9），但扣费后多空收益不稳定（1 日 −13%、3 日 +70%、7 日 −3.6%），前向校验 34 个入选因子里 31 个未定论、3 个失败、0 个确认。检验这个分数对实际成交的入场点有没有区分力：若有，才谈提高它在大模型开平仓里的比重。',
    bullets: [
      '方法：206 笔已平仓、币在因子宇宙内的交易（2026-08-29~10-21，其余约 248 笔为代币化股票/小币种不在宇宙内）；取入场前一个已收盘日的集成百分位，按多空方向对齐（越高 = 因子越同意该方向），与该笔实际收益做秩相关。',
      '结果（对齐分数 与 交易收益 的秩相关，95% 自助法区间）：1 日 −0.124 [−0.27, +0.03]；3 日 −0.077 [−0.24, +0.08]；7 日 −0.083 [−0.25, +0.08]。因子最同意的 1/3：胜率 39~41%、平均收益 −0.56%~−0.83%；最不同意的 1/3：胜率 46~56%、平均收益 −0.21%~+0.26%。整体基准胜率 46%、平均收益 −0.16%。',
      '解读：区间都跨过 0，只能说“没看到任何帮助”，不能说有害。检验对因子偏有利（因子用截至 10 月的数据挑选，这些交易多数落在其训练/验证窗口内），仍无正向。分数是约 60 个币内的截面排序，AI 入场本身已是突破候选里挑出来的，持有期与止盈止损也与 1/3/7 日因子周期不对应。样本 137 多 / 41 空，偏小。',
      '同时改了一处：前向校验失败的因子不再进入给 AI 看的实盘参考分数（live_scores.json 新增 forward_failed_excluded 字段）；ensemble.json 与研究侧保持对前向结果“只展示、不参与选择”，否则前向不再是干净的样本外证据。',
    ],
    conclusion:
      '不提高因子在大模型开仓/平仓中的比重，仍仅作参考。若要升级，按顺序：前向出现 confirmed（扣费后多空转正）→ 候选/对照模拟盘跑满 ≥7 天且 ≥20 笔 → 先做确定性规则（因子强烈反对时否决开仓、仓位小幅缩放），最后才考虑提示词比重。',
    source:
      'scripts/factor_mining/live_scores.py · 检验脚本：对 data.db trader_positions 与 factor_mining 面板做点时分数对齐（一次性分析）',
  },
  {
    id: 'factor-mining-rdagent-followups',
    date: '2026-10-22',
    title: '因子挖掘后续优化（参考 RD-Agent）：四项均无可测量的质量收益',
    domain: '加密 · 因子挖掘流程',
    verdict: 'none',
    verdictText: '无法证明有价值',
    idea: '对照 microsoft/RD-Agent 的因子循环，检验我们流程还能怎么优化：增量选择集成因子、按家族历史产出分配变异预算、LLM 跨夜记忆。另对夜内闭环（每批评估后把训练集结果反馈给下一批，PR #6）做了有无反馈对照。',
    bullets: [
      '增量贪心选集成（按训练集 IC t 值逐个加入）：不论增益阈值取 0~2%，集成都被压到 2~3 个因子；训练集 t 升（h1 8.3→11.2）、验证集 t 两升一降，但验证集 IC 三个周期都下降（0.085→0.073、0.117→0.092、0.142→0.105）。未采用。',
      '变异按家族产出加权（仅用训练集 t 统计，保留 30% 均匀探索）：同数据同随机种子各 600 个变异，训练集 t≥3 的比例 49.4% 对 50.0%、t≥5 为 34.6% 对 35.5%。现有 family() 把大多数表达式归为 other，粒度太粗。未采用。',
      'LLM 跨夜记忆（前 3 晚训练集最优表达式与失败原因统计）：真实 GLM 各连跑两晚（每晚 40 条）；第二晚训练集初筛通过 64% 对 54%，新颖表达式 29 对 29；样本约 87，差距在噪声内。未采用。',
      '夜内闭环有无反馈对照（同数据副本、各 3 次、每次 60 条真实 GLM、不带变异）：第 1 批两臂条件相同，初筛通过率（训练集 t≥3）却是 94% 对 83%，这就是噪声量级；第 2/3 批 76%/59% 对 67%/72%，差距落在噪声内且方向不一致，top10 平均 t 也无差别（11.6/11.4/10.6 对 11.5/10.7/10.3）。唯一一致的信号：有效表达式数 41/44/46 对 39/40/37（带反馈约多 13%，3 次中最低值高于对照最高值），推测反馈里的合法样例减少了语法错误。结论：闭环不提升质量，只略增有效产出；保留（无副作用、无验证集泄漏），但不要期待它抬高入选率。',
      '实现过程中发现：evaluate.py 是冻结评估器，其 SHA256 会写入每次运行，不能往里加辅助函数；train_screen / reject_reason 因此放在 feedback.py。',
    ],
    conclusion:
      '三项优化没有证据支持，已回退；夜内闭环对质量也没有可测量提升，只略增有效表达式数，作为低成本改进保留。需要更大样本或更细的家族划分才可能看出差别；在此之前，把精力放在数据与前向校验上更有价值。',
    source:
      'scripts/factor_mining/ · PR #6（夜内闭环）· 实验：每臂 3 次重复的有无反馈对照',
  },
  {
    id: 'factor-ensemble-live',
    date: '2026-10-20',
    title: '因子挖掘 ensemble 接入实盘提示词（仅参考字段）',
    domain: '加密 · 提示词参考',
    verdict: 'partial',
    verdictText: '已接入 · 默认关闭 · 无 edge 证据',
    idea: '把夜间因子挖掘里已 accepted 因子的等权方向调整 z 分 ensemble，取最新已收盘日的截面百分位，导出为 data/factor_mining/crypto/live_scores.json；实盘引擎在 enable_factor_ensemble 开启时，把该币 1/3/7 日 horizon 的 pct/z 作为 factor_ensemble 参考字段交给 AI。',
    bullets: [
      '研究记录里已采用的结论（basket_vol 仓位缩放、12-1 动量排序）早已在线上，本次只补上因子挖掘这一路。',
      '数据过期保护：as_of 距今超过 3 个日历日、或币不在因子宇宙（约 60 个币）时不输出该字段；文件缺失/损坏一律静默降级。',
      '任何 hard gate、评分、候选筛选、下单逻辑都不读取该字段；提示词明确写「不能绕过 hard_entry_gate / rr_scan」。',
      '当前 crypto 入选因子的前向校验（约 176~179 天）绝大多数为 inconclusive（1 个 failed）：IC 为正（0.02~0.06），但多空净收益为负，属于「排序有信息、扣费后不可交易」。',
    ],
    conclusion:
      '只作为 AI 的参考证据上线，不提升为评分或入选条件；等前向校验出现 confirmed（多空净收益转正）且实盘决策样本里 pct 与结果有可测关系，再考虑升级。',
    source:
      'scripts/factor_mining/live_scores.py · kernel/factor_ensemble.go · docs/research/factor-mining-design.md「实盘参考字段导出」',
  },
  {
    id: 'breaker-state',
    date: '2026-10-19',
    title: '账户级连亏 / 日亏熔断：状态之后入场是否更差',
    domain: '加密 · 风控',
    verdict: 'none',
    verdictText: '无法证明有价值',
    idea: '问题：账户级、跨币种的“连亏 k 笔 / 当日累计亏损”之后再入场的交易，期望是否显著更差？现有熔断：日亏 10%（有效默认值）、连亏禁入仅按单币种、净方向止损风险 20%。10-19 日内约 −8% 未触发任何熔断。',
    bullets: [
      '数据两套：实盘成交 200 笔有初始止损的 R（6 周，入场时只用已平仓交易的状态）；历史 NEW≥50 信号流（同币同向单仓，每 UTC 日下采样 ≤8 笔近似实盘，20 个种子）。共 1650 个探索性比较。',
      '历史（20 种子均值）：24h 连亏≥4 之后入场 avgR −0.073R，与其余的差 −0.126±0.064R（p=0.050）；日亏≤−3R 之后 −0.110R，差 −0.157±0.077R（p=0.043）；24h 连亏≥3 差 −0.069±0.062R 不显著。名义显著未通过多重校正，后半段未复现。',
      '实盘：样本只有 6 个日历周，周聚类 SE 不可靠；其中 BNCUSDT 一笔 +34.44R 是止损距离几乎为 0 的手动同步仓造成的数据假象，主导了总体结果，因此实盘数字不能作为部署依据。静态剔除这些状态后，历史样本 sumR 与最大回撤改善，实盘样本几乎无变化或略差；未重放被剔除交易对后续状态的反馈。',
    ],
    conclusion:
      '无法证明账户级连亏冷却或更紧的日亏线有正期望价值，因此未改任何风控参数。若出于控制尾部风险想收紧，应作为风险偏好决定（如日亏线 10%→6%），而不是已被回测证明的优势。',
    source:
      'scripts/backtest/breaker_state_study.py（报告 docs/research/breaker-state-report.txt）',
  },
  {
    id: 'range-breakdown-short',
    date: '2026-10-19',
    title: '区间震荡期的破位做空：降级 / 回抽确认',
    domain: '加密 · 做空',
    verdict: 'none',
    verdictText: '无法证明有差异',
    idea: '10-19 实盘连续止损：BTC 三天在 80.8k–82.7k 区间震荡，凌晨砸到下沿后 V 型反弹 +2%，TIA / SEI / WLD / PROM 的破位做空在下沿附近入场被反弹打掉。问：区间期的破位做空是否该降级？改成等反抽再空是否更好？',
    bullets: [
      '沿用 breakdown_study 的 22569 个历史信号（100 币，2025-10 ~ 2026-10-13，下一根 5m 开盘市价空，SL=2×ATR，TP=4×ATR，72h，扣费滑点，同币同向单仓）。新增特征：BTC 最近 18 根 4h 振幅 btc_range72（三分位 + 先验阈值 <3%），入场价离 24h 低点的 ATR 距离 chase_low_atr。',
      '区间期 / 追下沿均无显著更差：range<3% 的 BASELINE 为 −0.037±0.064R（n=475），NEW≥50 为 +0.030±0.073R；振幅最低三分位反而是 +0.067±0.030R，且前半段 +0.39R、后半段 −0.09R，不稳定。',
      '回抽确认（限价空 ref+0.5/1.0×ATR，未成交按 0R 计）：成交率 53% / 38%，按信号计 sumR 相对市价入场的配对差 +0.003±0.032 / −0.014±0.040R；range<3% 子集 +0.053±0.091R，均不显著。',
      '更大的因素是市场方向：该破位空策略逐月 avgR 在 −0.33R ~ +0.51R 之间摆动（2026-03/04/05/07/08/09 为负，其余多为正），是净空头 beta，行情反弹的月份必然成串止损。共 66 项检验，未校正多重比较。',
    ],
    conclusion:
      '不建议为区间期加降级或回抽确认门：样本里没有证据。10-19 的连续止损更像反弹日的市场方向风险。若要治理，应试验组合层面的相关性 / 日亏熔断，而不是区间过滤。',
    source:
      'scripts/backtest/breakdown_range_study.py（报告 docs/research/range-breakdown-short-report.txt）',
  },
  {
    id: 'factor-mining-qlib',
    date: '2026-10-18',
    title: 'qlib 式自动因子挖掘（美股 + 虚拟币）',
    domain: '美股 + 加密 · 截面因子',
    verdict: 'running',
    verdictText: '进行中',
    idea: '参考 microsoft/qlib 的 Alpha158 表达式因子库与 RD-Agent 的 LLM 提案闭环，在日线截面上自动挖掘“因子值越高，未来 h 日超额收益越高”的因子，页面「因子挖掘」可实时查看。',
    bullets: [
      '表达式 DSL：白名单 AST，字段 $open/$high/$low/$close/$volume/$vwap/$ret，约 40 个算子（Ref/Mean/Std/Rank/Corr/Slope/Rsquare/Resi/EMA/CSRank…），窗口 ≤120，禁止任意代码；通用无前视测试。',
      '候选三路：195 个 Alpha158 风格种子 → 对 top 因子随机变异 → GLM-5.3-flash 提案（提示词只含 train 指标，不含 val / holdout）。',
      '评估：日 RankIC、Newey-West HAC t（lag=h）、五分位多空净收益（币 0.08% / 股 0.05% 单边）、换手；train/val/holdout 为定长滚动窗口（币 1095/365/180 天、股 756/252/126 交易日，每晚整体前移，purge h+2，旧因子每晚重评估），holdout 仅 judge.py 人工开启。',
      '前向校验：因子首次 accepted 时登记并冻结方向，仅用入选前选择从未读过的新数据统计 IC / 多空，只展示、不参与任何筛选，实盘参考以此为准。',
      '多重检验：同一 (市场, 周期) 的有效试验数 K 持续累加，t_req = max(2, Φ⁻¹(1−0.025/K))，旧因子会随 K 增大被降级。',
      'accepted 需 train 达标 + val IC 同号 t≥1.65 + train 与 val 扣费后多空收益均 > 0；与已接受因子截面相关 ≥0.8 标为冗余。',
      '首次运行：币 100 个标的（2019~今，点时刻成交额前 60），美股 91 个 bStock 正股 + SPY 基准（Yahoo 复权日线，约 6 年）；币圈大量 IC 显著但多空净收益为负（均值被高波动币的偏态主导），因此几乎没有 accepted。',
    ],
    conclusion:
      '这是研究层筛选，不接入任何下单；accepted ≠ 可交易（未建模资金费、冲击成本与容量，美股存在幸存者偏差）。每晚增量运行，结果以页面为准。',
    source:
      'scripts/factor_mining/ · docs/research/factor-mining-design.md · data/factor_mining/',
  },
  {
    id: 'autoresearch-glm',
    date: '2026-10-18',
    title: 'GLM 自进化评分挖掘框架',
    domain: '加密 · 多空评分',
    verdict: 'running',
    verdictText: '进行中',
    idea: '用订阅的 GLM-5.3-flash 夜间自主提出候选评分函数 score(X)，目标是“分数越高，对应方向收益 / 胜率越高”。',
    bullets: [
      '冻结评估器；候选评分在 AST 沙箱内运行，特征 ≤12 个。',
      '时间切分 train / val / holdout = 60/20/20，间隔 76h purge；holdout 放在独立私有目录，验证只返回通过/不通过。',
      '通过门槛 t_req = max(2, Φ⁻¹(1−0.025/K))，K 为有效试验次数（多重比较校正）。',
      '只晋升为“候选”，需人工 + Backtrader 复核；永不自动上线。',
      '新增数据源：OI 历史、全局 / 大户多空比、主动买卖比、premiumIndex K 线、恐慌贪婪指数、资金费历史。爆仓流因 allForceOrders 已下线（404）且无 websockets 库，暂未接入。',
    ],
    source: 'scripts/autoresearch/（构建中，定时任务待创建）',
  },
  {
    id: 'short-features-audit',
    date: '2026-10-18',
    title: '做空前置筛选审计 + 特征 IC + 样本外评分',
    domain: '加密 · 做空',
    verdict: 'none',
    verdictText: '无稳定优势',
    idea: '当前“前置筛选”本身是否把更适合做空的币选了出来？有没有“分数越高收益越高”的更好评分？',
    paragraphs: [
      '方法：100 币、2100 个决策时点（2025-10-29 ~ 2026-10-13，4h 步长），入场 = 下一根 5m 开盘做空，SL = ref + 2×ATR14(1h)，TP = ref − 4×ATR，72h；价格、成交量、主动买卖比、OI、资金费等特征，Fama-MacBeth 式截面 IC（周聚类 SE），五分位价差，50/50 与 4 折扩展窗口 walk-forward。',
    ],
    bullets: [
      '前置筛选（涨幅榜 / 历史涨幅池 / 破位池等）选出的币，扣费后收益不优于随机 12 币。',
      '单特征 IC 量级只有 ±0.02 ~ 0.03，且前后半段、牛 / 熊 / 震荡状态下符号会翻；ret_5d、ema_gap 对 netR 的 IC 为正但集中在后半段 / btc_bull（等于“趋势延续而非回落”，与做空直觉相反），并受多重比较影响。',
      '样本外综合评分（价格 + 量 + 主动买卖 + 资金费）没有找到稳定跨折有效的组合。',
      '市场状态开关（仅 btc_bear 时做空）样本外不成立：btc_bull 下做空约 −0.14 ~ −0.19R，btc_bear 略正但不显著。',
    ],
    conclusion:
      '当前数据下无法靠价量 / 资金费特征构造出“分数越高收益越高”的做空评分；“候选少”主要是供给结构问题，而不是漏掉了好机会。',
    source:
      'scripts/backtest/short_features_study.py · 提交 179ca29a · 报告 data/short_features_full_v3/report.txt',
  },
  {
    id: 'breakdown-score',
    date: '2026-10-18',
    title: '破位池延续型结构评分 + 豁免顶部确认门',
    domain: '加密 · 做空',
    verdict: 'partial',
    verdictText: '已上线代码 · 无 edge 证据',
    idea: '市场偏空但做空候选达标者少。根因：破位池沿用 pump-fade 的结构 / 背离维度，对已下跌币恒为 ~0（45% 权重失效），分数上限约 26，永远过不了 short_scan_min_score；破位候选还会被 SHORT_TOP_CONFIRM_MISSING 顶部确认门拦下。',
    paragraphs: [
      '改动：新分数 = 0.35 延续（1h EMA20 反弹失败 .45 + 24 根新低 .30 + 4h 更低高点 .25）+ 0.25 下行空间 + 0.15 拒绝 + 0.10 相对 BTC 弱势 + 0.15 资金费健康；universe=breakdown 豁免顶部确认门。',
    ],
    table: {
      head: ['方案', 'n', 'avgR（扣费）', '毛 avgR', '每决策候选数'],
      rows: [
        ['NEW ≥ 50', '4713', '+0.017 ± 0.020', '+0.075', '4.83'],
        ['随机对照（匹配 NEW）', '7484', '+0.021 ± 0.016', '+0.081', '—'],
        ['OLD ≥ 50', '620', '+0.064 ± 0.056', '+0.128', '0.31'],
        ['基线（全部破位候选）', '6946', '−0.003 ± 0.016', '+0.051', '—'],
      ],
    },
    bullets: [
      'NEW vs 随机 Δ = −0.004（95% CI [−0.065, +0.057]），NEW vs OLD Δ = −0.047（CI [−0.162, +0.068]）：均不显著。',
      '分数分层也不单调（NEW 30–40 反而 +0.086R，≥60 为 +0.036R）。',
    ],
    conclusion:
      '修复了供给（达标候选 0.31 → 4.83 个/决策），但没有证明收益更好；评分只是“把候选交给模型”，不是 edge 来源。',
    source:
      '提交 54074535（研究脚本）、c5fd7226（market/breakout/breakdownscan.go、kernel/engine_prompt.go）· scripts/backtest/breakdown_study.py',
  },
  {
    id: 'ict-standalone',
    date: '2026-10-18',
    title: 'ICT 概念作为独立入场信号',
    domain: '加密 / 股票永续',
    verdict: 'none',
    verdictText: '≈随机择时，扣费后为负',
    idea: '流动性扫荡（sweep）、MSS、CISD、FVG 回补、溢价 / 折价区（p1–p3）、ERL 被扫、SMT。每个 setup 配“同币同向同几何、错位 6–48h”的随机对照。',
    table: {
      head: ['样本', '信号', 'n', 'avgR', '对照 avgR', '差'],
      rows: [
        [
          '加密 30 币 5m ~120 天',
          'sweep/any',
          '18134',
          '−0.149',
          '−0.181',
          '+0.03',
        ],
        [
          '加密 100 币（剔除缺口币）',
          'sweep/any',
          '82950',
          '−0.112',
          '−0.122',
          '+0.010 ± 0.007',
        ],
        [
          '同上',
          'sweep/erl_swept',
          '10632',
          '−0.141',
          '−0.197',
          '+0.056 ± 0.019',
        ],
        [
          '同上',
          'cisd/any、mss/any',
          '35.8k',
          '−0.12 ~ −0.13',
          '−0.11',
          '−0.02 ~ −0.03',
        ],
        [
          '股票永续',
          'sweep/any',
          '23941',
          '−0.211',
          '−0.260',
          '+0.049 ± 0.013',
        ],
      ],
    },
    bullets: [
      '个别子条件（ERL 被扫、SMT）相对对照有 +0.05 左右的小幅差，但绝对 avgR 仍为负，扣费后亏损；p1 区间相对对照为 −0.15。',
      '111k 个 setup 的绝对结果一致为负：胜率 ~33%、盈亏比 ~1.6、PF 0.75–0.85。',
    ],
    conclusion: 'ICT 单独使用没有可交易 edge。',
    source:
      'scripts/backtest/{ict,ict_bt,ict_fetch,ict_study}.py · 提交 20d7083f、d024f15b、fdf49994',
  },
  {
    id: 'ict-on-ai',
    date: '2026-10-18',
    title: 'ICT 叠加到 nofx 的 AI 开仓信号上',
    domain: '加密 · AI 信号',
    verdict: 'none',
    verdictText: '没有帮助',
    idea: '用 2026-09-12 ~ 10-12 的 420 个 AI 开仓信号（可回测 317 个），按“近 4h 有 sweep / MSS / CISD / FVG 回补 / 位置是否折价做多”分组。',
    table: {
      head: ['分组', 'n', 'avgR', '胜率'],
      rows: [
        ['全部 AI 信号', '317', '−0.031 ± 0.056', '55%'],
        ['近 4h 有 sweep', '239', '−0.057 ± 0.064', '54%'],
        ['近 4h 有 MSS', '164', '−0.096 ± 0.077', '53%'],
        ['无 ICT 触发', '62', '+0.104 ± 0.127', '61%'],
        ['ICT 触发 & 位置合理', '32', '−0.083 ± 0.179', '53%'],
      ],
    },
    paragraphs: ['有 ICT 触发的信号反而略差，且样本小、SE 大于差距。'],
    conclusion:
      'ICT 不能提升现有 AI 信号质量。作为提示词参考字段保留 liquidity_sweep（enable_liquidity_sweep，默认关闭，仅作参考证据）。',
    source: '提交 d63cca06（kernel 可选字段）',
  },
  {
    id: 'regime-overlay',
    date: '2026-10-17',
    title: '美股市场状态仓位缩放（regime overlay）',
    domain: '美股 · 组合',
    verdict: 'adopted',
    verdictText: '已采用 basket_vol',
    idea: '在动量 Top-10 组合上叠加：已实现波动分位（RV_PCT / RV_RATIO）、广度（BREADTH）、VIX 期限结构、动量篮子波动（BASKET_VOL）、组合（COMBO），以及硬开关版本。Backtrader 日线，佣金 0.10%/边，无滑点。',
    table: {
      head: ['策略', 'CAGR', 'Sharpe', 'MaxDD', '曝险'],
      rows: [
        ['MOM_TOP + NONE', '94.7%', '1.510', '51.4%', '98%'],
        ['MOM_TOP + BASKET_VOL', '77.3%', '1.690', '29.5%', '80%'],
        ['MOM_TOP + RV_PCT', '76.1%', '1.484', '37.0%', '83%'],
        ['MOM_TOP + VIX_TS', '78.4%', '1.431', '50.0%', '90%'],
        ['MOM_TOP + BREADTH', '61.8%', '1.318', '36.3%', '86%'],
        [
          'HARD_RV / HARD_VIX / HARD_BREADTH',
          '62–68%',
          '1.27–1.35',
          '38–51%',
          '81–93%',
        ],
      ],
    },
    conclusion:
      '只有 BASKET_VOL 同时提高 Sharpe 并把回撤从 51% 压到 30%；硬开关因换手高、成本重，均不如连续缩放。绝对收益含幸存者偏差，应看相对改善。',
    source:
      '提交 a1a5f37c（回测）、0ddbad23（us_stock 上线 basket_vol）· docs/research/2026-10-17-regime-overlay-backtrader-1d.md',
  },
  {
    id: 'ma2060',
    date: '2026-10-16',
    title: 'MA20/60 双均线规则 vs 动量选股（美股组合）',
    domain: '美股 · 组合',
    verdict: 'partial',
    verdictText: '均线规则不占优',
    idea: '把 20/60 双均线规则与现行动量选股做组合级对比（1d 与 1h 两个周期）。',
    table: {
      head: ['策略', 'CAGR', 'Sharpe', 'MaxDD', '交易数', '胜率'],
      rows: [
        ['MOM_TOP', '94.7%', '1.510', '51.4%', '175', '54%'],
        [
          'MOM_X_MA（动量 × 均线过滤）',
          '59.6%',
          '1.391',
          '34.8%',
          '183',
          '51%',
        ],
        ['MA2060_RULES', '51.1%', '1.223', '40.9%', '688', '35%'],
        ['MA_CROSS', '43.1%', '1.090', '46.3%', '163', '41%'],
        ['等权买入持有 EW_BH', '55.6%', '1.520', '32.6%', '0', '—'],
        ['SPY 买入持有', '17.3%', '1.078', '18.8%', '0', '—'],
      ],
    },
    conclusion:
      '20/60 规则交易 688 次、胜率 35%，Sharpe 低于等权持有；宇宙是当前上市的 bStock 名单，存在幸存者偏差，等权持有本身就跑出 55%。均线只适合作过滤，不适合作为主信号。',
    source:
      '提交 0cd412af、28de52a3 · docs/research/2026-10-16-ma2060-backtrader-{1d,1h}.md',
  },
  {
    id: 'kell-ic',
    date: '2026-10-15',
    title: 'Kell 价格周期扫描分（美股）',
    domain: '美股 · 排序',
    verdict: 'none',
    verdictText: '无正向 edge',
    idea: '对生产用 stockengine.ClassifyCycle 评分做 IC 检验：77 个 bStock 标的、2022-08 ~ 2026-09、1020 个日期，目标为 β×SPY 残差收益，信号滞后 1 日。',
    bullets: [
      '10 日残差 Spearman IC = −0.014（NW t −1.91）；5 / 20 日同为负（t −2.3 / −2.8）。',
      'LongSetup 标的比其余低 0.84% / 10 日（t −3.31）；Top-10 超额 −21%/年，扣 10bp 成本后 −25%。',
      '相位事件：“买点”相位最差（wedge_pop ≈ 0%，ema_crossback +0.11%）；uptrend +1.07%、exhaustion_extension +1.71% 最好——在该宇宙里是动量有效，不是回踩入场。',
    ],
    conclusion: '当前扫描排名未经证实，任何改造都要先过 cmd/cycleic。',
    source: 'cmd/cycleic · docs/research/2026-10-15-kell-cycle-ic.md',
  },
  {
    id: 'momentum-ic',
    date: '2026-10-15',
    title: '动量类信号 IC（mom12_1 / rs63 / trend_rs / ext10 / sma200_mom）',
    domain: '美股 · 排序',
    verdict: 'adopted',
    verdictText: '动量有支持',
    idea: '检验可替代 Kell 评分的排序信号（10 日残差收益 IC）。',
    table: {
      head: ['信号', '10d IC', 'NW t', '备注'],
      rows: [
        ['mom12_1', '+0.045', '2.36', '非重叠 t 2.13，5 年全为正，换手 15%'],
        [
          'sma200_mom',
          '+0.049',
          '2.59',
          '先站上 SMA200 再按 12-1 排序；20d IC +0.066；换手 19%',
        ],
        ['trend_mom', '+0.045', '2.69', '2022 年为负，换手 43%'],
        ['trend_rs', '+0.030', '1.82', '不显著'],
        ['rs63', '+0.025', '1.43', '与 ret63 截面等价'],
        ['ext10', '+0.016', '—', '不显著'],
      ],
    },
    conclusion:
      '12-1 动量是唯一显著、跨年稳定的信号；趋势过滤版略好但与朴素版差异在噪声内。Top-N 组合 +35 ~ 40%/年的超额含幸存者偏差，只信 IC 符号与一致性，不信收益水平。',
    source: 'docs/research/2026-10-15-{momentum-signals,trend-momentum}-ic.md',
  },
  {
    id: 'entry-exit-replay',
    date: '2026-10-15',
    title: '加密开仓 / 平仓规则回测（决策记录重放）',
    domain: '加密 · 执行规则',
    verdict: 'partial',
    verdictText: '差异多在噪声内',
    idea: '信号来源：decision_records，约 420 个（2026-09-12 ~ 10-12，60 分钟去重）；每笔 σ ≈ 1R，sumR 标准误约 20R。',
    bullets: [
      '重叠约束是关键：不限制同币同向单仓时，市价入场与“纯 SL/TP”出场看起来好很多（+17R / +57R）；加上现实约束后差异缩回噪声，之前的结论被推翻。现为默认。',
      '市价 vs 限价入场：约持平；因此 10-12 修复了 limit_entry_enabled=false 时仍按限价的问题（cd81a9b1），上线 1–2 周后需用该工具复盘。',
      '出场：最一致（仍弱）的信号是过早保本档（breakeven_arm_r 0.75）在市价入场的两个半段都有害。',
      'quick 模式时间止损（4h）：全部强制 quick 时 −1.1R vs −9.5R，回撤减半；实际只有约 7 个信号用到，影响很小，保留。',
      'AI 平仓 vs 程序规则：25 笔历史 ai_close 从真实入场回放——实际 −9.1R，按程序规则持有 −12.4R，纯 SL/TP −14.9R；19/25 笔 AI 平仓更好。se≈3.5R，偏弱，但没有理由限制 AI 平仓。',
    ],
    conclusion:
      '真正的问题是入场 edge（strategy_health NO_EDGE，PF≈1.0），不是出场。',
    source: '提交 41382354（scripts/backtest）',
  },
  {
    id: 'meta-labeling',
    date: '2026-10-13',
    title: '信号过滤器（meta-labeling）',
    domain: '加密 · AI 信号',
    verdict: 'none',
    verdictText: '无可部署过滤器',
    idea: '420 个信号 × 67 个入场时特征（Structured Signal JSON），标签 = 模拟 R。walk-forward logit / ridge / HGB 样本外 AUC 仅 0.43–0.54。',
    paragraphs: [
      '一个 logit 前 50% 切分看似显著（p=0.007），但在多重检验后失效，换标签后翻转；严格嵌套 walk-forward（特征选择只用过去数据）p≈0.5。btc_beta（低 beta 更好）只在事后挑选时有效。',
    ],
    conclusion:
      '此样本量下没有可部署的统计过滤。累计 ~1000+ 信号后用嵌套流程重测。',
    source: 'scripts/backtest',
  },
  {
    id: 'quant-vault',
    date: '2026-10-07',
    title: 'Quant Trading Vault 策略族（每 5 分钟跑规则、AI 开仓）',
    domain: '加密 + 股票永续',
    verdict: 'none',
    verdictText: '0/6 族通过',
    idea: '6 个策略族代表 × 加密 1h/4h + Binance TradFi 股票永续 15m/1h，计入成本与资金费。',
    paragraphs: [
      '无一通过；唯一零成本下通过的是股票 15m RSI 均值回归，每单位换手仅约 1.5bp edge，无法交易。股票永续 2026-01-28 才上线，样本短。',
    ],
    conclusion:
      '不接入 nofx 信号层；至多把低换手的加密趋势特征作为 shadow-only 输入。',
    source:
      '~/workspace/quant-vault-research/（nofx 仓库外；REPORT.md、wf_harness.py）',
  },
]
