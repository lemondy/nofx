"""Render the five guide figures from the archived experiment bundle."""

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter, PercentFormatter
import numpy as np


HERE = Path(__file__).resolve().parent
DPI = 220
INK = "#172b3a"
MUTED = "#546979"
GRID = "#dee7eb"
BLUE = "#22587c"
TEAL = "#007c78"
ORANGE = "#b85425"
PURPLE = "#624881"
SLATE = "#75828d"
LIGHT = "#dceaf2"
RED = "#a8323b"

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Hiragino Sans GB', 'STHeiti']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams.update({
    "font.size": 11, "text.color": INK, "axes.labelcolor": INK,
    "axes.edgecolor": GRID, "axes.titleweight": 600, "axes.titlesize": 13,
    "xtick.color": MUTED, "ytick.color": MUTED, "figure.facecolor": "white",
    "savefig.facecolor": "white", "axes.spines.top": False,
    "axes.spines.right": False, "grid.color": GRID, "grid.linewidth": .65,
})


def figure(title, size):
    fig = plt.figure(figsize=size, layout="constrained")
    fig.suptitle(title, fontsize=19, weight=600, x=.02, ha="left")
    return fig


def save(fig, filename):
    path = HERE / filename
    fig.savefig(path, dpi=DPI, pad_inches=.08)
    plt.close(fig)
    print(f"{path.name}\t{path.stat().st_size:,} bytes")


def bar_labels(ax, bars, labels):
    ax.bar_label(bars, labels=labels, padding=5, fontsize=10, color=INK)


def zero_grid(ax, axis="x"):
    ax.set_axisbelow(True)
    ax.grid(axis=axis)
    if axis == "x":
        ax.axvline(0, color=MUTED, linewidth=.8, zorder=1)
    else:
        ax.axhline(0, color=MUTED, linewidth=.8, zorder=1)


def corpus_funnel(data):
    fig = figure("图 1  从 36,296 份 PDF 到可进一步审读的策略卡片", (14, 5.2))
    left, right = fig.subplots(1, 2, gridspec_kw={"width_ratios": [1.05, 1]})
    stage_names = ["原始 PDF", "首轮保留", "规则 YAML", "新颖洁净加密", "新颖洁净美股"]
    stages = [data[key]["total"] for key in ("raw_pdfs", "stage1_keep", "stage2_yaml")]
    stages.extend([data["novel_clean_crypto_count"], data["clean_equity_novel_count"]])
    bars = left.barh(stage_names, stages, color=[BLUE, BLUE, BLUE, TEAL, PURPLE], height=.56)
    bar_labels(left, bars, [f"{n:,}" for n in stages])
    left.set(xlim=(0, max(stages) * 1.18), xlabel="文档数（线性刻度）")
    left.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f"{x:,.0f}"))
    left.set_title("语料漏斗 / 末两条是同层分支", loc="left")

    blockers = data["blocker_hits_all_explicit"]
    names = ["黑盒深度学习 / 强化学习", "期权 / 预测市场", "订单簿 / 高频逐笔",
             "文本 / 新闻 / 社交 / 基本面", "DeFi / 链上 / AMM"]
    keys = ["blackbox_dl_rl", "options_or_prediction_mkt", "orderbook_hft_tick",
            "text_news_social_fundamental", "defi_onchain_amm"]
    counts = [blockers[key] for key in keys]
    bars = right.barh(names, counts, color=ORANGE, height=.56)
    bar_labels(right, bars, [f"{n:,}" for n in counts])
    right.set(xlim=(0, max(counts) * 1.22), xlabel="命中数（同一卡片可计入多类）")
    right.set_title("全库五类硬阻断", loc="left")
    for ax in (left, right):
        ax.invert_yaxis()
        ax.set_axisbelow(True)
        ax.grid(axis="x")
    save(fig, "fig1_corpus_funnel.png")


def crypto_train_and_placebo(train, first, second):
    fig = figure("图 2  加密预筛成绩会衰减，安慰剂分位也可能掩盖负增量", (16, 8.6))
    outer = fig.add_gridspec(1, 2, width_ratios=[1.12, 1])
    left = fig.add_subplot(outer[0])
    draw_grid = outer[1].subgridspec(2, 2, hspace=.18)
    trial_labels = ["T01 回撤减半覆盖层", "T02 全池 30 日动量", "T03 主流七币动量",
                    "T04 回撤调制", "T05 Amihud 条件混合", "T06 流动币动量",
                    "T07 非流动币输家", "T08 双线性预测控制", "T09 网络社群限额",
                    "T10 网络外围多空", "T11 小时 EG 配对", "T12 小时 KSS 配对"]
    winners = {"T03": second["arms"]["H1"], "T11": second["arms"]["H2"]}
    for i, (key, trial) in enumerate(sorted(train["trials"].items())):
        value = trial["vs_B_S20"]["mean_delta_daily_bps"]
        winner = winners.get(key[:3])
        left.barh(i, value, color=LIGHT if winner is None else BLUE, height=.46)
        if winner is not None:
            oos = winner["paired"]["mean_delta_daily_bps"]
            left.plot([oos, value], [i, i], color=ORANGE, linewidth=1.4)
            left.plot(oos, i, marker="D", color=ORANGE, zorder=3)
            left.annotate(f"{oos:+.2f}", (oos, i), xytext=(-6, 6), textcoords="offset points",
                          ha="right", color=ORANGE, fontsize=10)
        left.annotate(f"{value:+.2f}", (value, i), xytext=(5 if value >= 0 else -5, 0),
                      textcoords="offset points", ha="left" if value >= 0 else "right", va="center")
    left.set(yticks=range(len(trial_labels)), yticklabels=trial_labels, xlim=(-9.7, 6.5),
             xlabel="相对 B_S20 的配对日均净收益差（bps / 日）")
    left.invert_yaxis()
    zero_grid(left)
    left.set_title("预筛十二组 / 两组晋级至 val + holdout", loc="left")
    left.legend(handles=[Line2D([], [], color=BLUE, lw=6, label="train"),
                         Line2D([], [], color=ORANGE, marker="D", label="样本外实测（仅晋级组）")],
                loc="lower left", bbox_to_anchor=(0, -.13), frameon=False)

    arms = [*first["arms"].values(), *second["arms"].values()]
    names = ["自排名", "三日叠仓", "七币动量", "小时配对"]
    for i, (arm, name) in enumerate(zip(arms, names, strict=True)):
        ax = fig.add_subplot(draw_grid[i // 2, i % 2])
        draws = np.asarray(arm["placebo"]["mean_deltas"]) * 10_000
        observed = arm["paired"]["mean_delta_daily_bps"]
        ax.hist(draws, bins=17, color=LIGHT, edgecolor="white", zorder=2)
        ax.axvline(draws.mean(), color=BLUE, linestyle="--", linewidth=1.4, label=f"随机均值 {draws.mean():+.2f}")
        ax.axvline(observed, color=ORANGE, linewidth=2, label=f"实测 {observed:+.2f}")
        ax.axvline(0, color=MUTED, linewidth=.8, zorder=1)
        ax.legend(loc="upper left", fontsize=9, frameon=True, framealpha=.95)
        ax.margins(y=.28)
        ax.set_title(f"K={arm['planned_k']} {name} / {arm['placebo_pct']:.1%} 分位", loc="left")
        ax.set(xlabel="配对日均差（bps / 日）", ylabel="随机次数" if i % 2 == 0 else "")
    save(fig, "fig2_crypto_train_vs_s1_and_placebo.png")


def llm_credibility_gate(data):
    fig = figure("图 3  相同的量价门控，在实盘与模拟队列给出相反结果", (13.9, 5.9))
    left, right = fig.subplots(1, 2, gridspec_kw={"width_ratios": [1.14, 1]})
    cohorts = data["diagnostics"]["cohorts"]
    names = ["全体", "mac-nofx 实盘", "pooled_6_paper 模拟"]
    groups = [data, cohorts["mac-nofx"], cohorts["pooled_6_paper"]]
    x = np.arange(len(groups))
    for offset, key, color, label in [(-.18, "kept_avg_r", TEAL, "保留单"),
                                       (.18, "dropped_avg_r", ORANGE, "被拦截单")]:
        values = [g[key] for g in groups]
        bars = left.bar(x + offset, values, width=.34, color=color, label=label, zorder=3)
        bar_labels(left, bars, [f"{val:+.4f}R" for val in values])
    left.set_xticks(x, [f"{name}\n{g['dropped_n']} 拦截 / {g['n'] - g['dropped_n']} 保留"
                         for name, g in zip(names, groups, strict=True)])
    left.set(ylim=(-.158, .39), ylabel="平均单笔净盈亏（R）")
    zero_grid(left, "y")
    left.set_title("P20：保留单与拦截单的净结果", loc="left")
    left.legend(loc="upper left", frameon=False, ncol=2)
    for i, g in enumerate(groups):
        precision = 2 if i == 2 else 1
        left.text(i, .255, f"增量 {g['delta']:+.4f}R\n安慰剂 {g['placebo_pct']:.{precision}%}",
                  ha="center", va="bottom", fontsize=10, color=INK)

    q = data["diagnostics"]["quantiles"]
    groups = [q["P15"], data, q["P25"]]
    pct = [g["placebo_pct"] for g in groups]
    bars = right.bar(x, pct, width=.52, color=[SLATE, BLUE, SLATE], zorder=3)
    for bar, value in zip(bars, pct, strict=True):
        right.text(bar.get_x() + bar.get_width() / 2, value - .026, f"{value:.1%}",
                   va="top", ha="center", color="white", fontsize=10)
    right.axhline(.9, color=RED, linestyle="--", linewidth=1.4, label="筛选所需安慰剂分位")
    right.set_xticks(x, [f"{name}\n增量 {g['delta']:+.4f}R\n拦截 {g['dropped_n']} 笔"
                          for name, g in zip(["P15（诊断）", "P20（预注册）", "P25（诊断）"], groups, strict=True)])
    right.set(ylim=(0, 1.13), ylabel="击败随机删单的比例")
    right.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    zero_grid(right, "y")
    right.set_title("P15 / P20 / P25 阈值敏感性：全体样本", loc="left")
    right.legend(loc="upper right", fontsize=9, frameon=False)
    save(fig, "fig3_llm_credibility_gate.png")


US_ARMS = {
    "B_S20": "BASE_B_S20", "VS_S20": "BASE_VS_S20", "H1_DRvol0_VS": "H4b_2312_09707_DRvol0_VS",
    "H2_negBBM_S20": "H2a_7460480_negBBM_S20", "H3_ClosedLoop_S20": "H9_2603_01298_ClosedLoop_S20",
}
US_LABELS = ["B_S20", "VS_S20", "K=16 最大分散", "K=17 符号反转", "K=18 闭环波控"]
US_COLORS = [SLATE, BLUE, PURPLE, ORANGE, TEAL]


def us_split_trap(data):
    tracks = data["track1_fq_us"]
    etfs = data["track2_us_etf"]
    fig = figure("图 4  价格单位会制造低波幻觉，股票与 ETF 也有不同基线", (15.2, 7.3))
    outer = fig.add_gridspec(1, 2, width_ratios=[.95, 1.1])
    left = fig.add_subplot(outer[0])
    right_grid = outer[1].subgridspec(2, 1, hspace=.12, height_ratios=[.92, 1.08])
    right_top = fig.add_subplot(right_grid[0])
    right_bottom = fig.add_subplot(right_grid[1])

    names = ["H3a 百分比变化", "H3b 价格差分", "H3e -close 对照"]
    keys = ["H3a_7498983_DecayLVret_S20", "H3b_7498983_DecayLVdiff_S20", "H3e_NominalLowPrice_Ctrl_S20"]
    stats = [tracks[key]["summary"] for key in keys]
    bars = left.barh(names, [s["total_return"] for s in stats], color=[SLATE, ORANGE, TEAL], height=.44)
    bar_labels(left, bars, [f"{s['total_return']:+.1%} / SR {s['sharpe']:+.3f}" for s in stats])
    left.set(xlim=(-.83, 1.46), xlabel="累计净收益（条末同时列出 Sharpe）")
    left.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    left.set_title("同一套个股回测：拆开低波信号", loc="left")

    stocks = [tracks[key]["summary"] for key in US_ARMS.values()]
    samples = [
        ("SPY 买入持有", "SPY_2000_2012", "ETF_SPY_BH"),
        ("SPY 共同动量", "SPY_2000_2012", "ETF_7318318_MktMom_SPY"),
        ("行业 ETF 等权", "EquityETFs_2001_2012", "ETF_EW_Equity"),
        ("行业 ETF 复合信号", "EquityETFs_2001_2012", "ETF_2101_01006_CompSig_LO"),
        ("股债金等权", "MultiAsset_VC_MVO_2005_2012", "ETF_EW_3StockBondGold"),
        ("股债金 Simple MVO", "MultiAsset_VC_MVO_2005_2012", "ETF_2609_07946_SimpleMVO_LQD"),
    ]
    etf_stats = [etfs[group][key] for _, group, key in samples]
    for ax, labels, results, colors in [
        (right_top, US_LABELS, stocks, US_COLORS),
        (right_bottom, [label for label, _, _ in samples], etf_stats, [SLATE, TEAL] * 3),
    ]:
        bars = ax.barh(labels, [s["sharpe"] for s in results], color=colors, height=.56)
        bar_labels(ax, bars, [f"{s['sharpe']:+.3f}" for s in results])
        ax.set_xlim(-.85, 1.40)
    right_top.set_title("Track 1 / Pre-D3 个股 Sharpe", loc="left")
    right_bottom.set_title("Track 2 / ETF Sharpe，仅比较同组两条", loc="left")
    right_bottom.set_xlabel("Sharpe（共用刻度，样本与资产池各异）")
    for ax in (left, right_top, right_bottom):
        ax.invert_yaxis()
        zero_grid(ax)
    save(fig, "fig4_us_split_trap_and_pred3.png")


def us_s1_and_z_gate(pre_d3, us_s1, us_draws, llm, first, second):
    fig = figure("图 5  美股跨窗口表现、真实随机对照和八项 S1 的证据门槛", (17.5, 10.2))
    root = fig.add_gridspec(2, 2, width_ratios=[.85, 1.15], height_ratios=[1, 1.18], hspace=.10)
    returns_ax = fig.add_subplot(root[0, 0])
    sharpe_ax = fig.add_subplot(root[1, 0])
    gate_ax = fig.add_subplot(root[0, 1])
    draw_grid = root[1, 1].subgridspec(2, 3, hspace=.26, wspace=.08)
    periods = ["Pre-D3", "D3", "D2", "D1"]
    x = np.arange(len(periods))
    for index, (key, pre) in enumerate(US_ARMS.items()):
        stats = [pre_d3["track1_fq_us"][pre]["summary"],
                 *[us_s1[period]["results"][key]["summary"] for period in periods[1:]]]
        for ax, field in [(returns_ax, "total_return"), (sharpe_ax, "sharpe")]:
            y = [stats_entry[field] for stats_entry in stats]
            ax.plot(x, y, marker="o", label=US_LABELS[index], color=US_COLORS[index], lw=1.75,
                    linestyle="--" if index < 2 else "-")
        if index == 3:
            returns_ax.annotate(f"{stats[2]['total_return']:+.2%} / D2 否决", (2, stats[2]["total_return"]),
                                xytext=(8, -14), textcoords="offset points", color=RED, fontsize=10)
    returns_ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    returns_ax.set_ylim(-.8, 1.8)
    returns_ax.set_title("美股：各窗口累计净收益", loc="left")
    sharpe_ax.set_title("美股：各窗口 Sharpe", loc="left")
    sharpe_ax.legend(loc="upper left", frameon=True, fontsize=9, ncol=2)
    for ax in (returns_ax, sharpe_ax):
        ax.set_xticks(x, periods)
        ax.set_xlim(-.14, 3.26)
        zero_grid(ax, "y")

    us_arms = list(us_s1["s1_primary"].values())
    crypto_arms = [*first["arms"].values(), *second["arms"].values()]
    labels = [f"crypto_llm K={llm['K']}", *[f"fq_crypto K={a['planned_k']}" for a in crypto_arms],
              *[f"fq_us K={a['K']}" for a in us_arms]]
    z_values = [llm["z"], *[a["paired"]["z_stat"] for a in crypto_arms],
                *[a["d3_paired"]["z_stat"] for a in us_arms]]
    gates = [llm["z_K"], *[a["z_k"] for a in crypto_arms], *[a["z_k"] for a in us_arms]]
    for i, (z, gate) in enumerate(zip(z_values, gates, strict=True)):
        gate_ax.hlines(i, abs(z), gate, color=GRID, zorder=1)
        gate_ax.plot(abs(z), i, marker="o", color=BLUE, zorder=3)
        gate_ax.plot(gate, i, marker="|", color=RED, markersize=11, markeredgewidth=1.9, zorder=3)
        gate_ax.text(abs(z) + .075, i, f"{z:+.3f}", va="center", fontsize=9)
        gate_ax.text(gate + .075, i, f"{gate:.4f}", va="center", fontsize=9, color=RED)
    gate_ax.set(yticks=range(len(labels)), yticklabels=labels, xlim=(-.08, 3.60),
                xlabel="实测点的位置为 |z|，标签保留正负号；红线为各赛道强门槛")
    gate_ax.set_title("八项外部论文 S1 / 全部 fail", loc="left")
    gate_ax.invert_yaxis()
    gate_ax.grid(axis="x")

    draw_names = ["K16_dirichlet", "K17_perm_bbm", "K18_perm_scale"]
    for i, period in enumerate(("D3", "D2")):
        for j, (arm, key) in enumerate(zip(us_arms, draw_names, strict=True)):
            ax = fig.add_subplot(draw_grid[i, j])
            draws = np.asarray(list(us_draws[period][key].values())) * 10_000
            actual = (arm["d3_paired"]["mean_delta_bps"] if i == 0
                      else arm["d2_deployability"]["d2_delta_bps"])
            percentile = arm[f"{period.lower()}_placebo"]["percentile"]
            ax.hist(draws, bins=12, color=LIGHT, edgecolor="white")
            ax.axvline(actual, color=ORANGE, linewidth=1.8)
            ax.axvline(draws.mean(), color=BLUE, linestyle="--", linewidth=1.4)
            ax.set_title(f"{period} / K={arm['K']} / {percentile:.0%}", loc="left", fontsize=10)
            ax.set_xlabel("bps / 期" if i == 1 else "")
            if j == 0:
                ax.set_ylabel(f"随机次数（{len(draws)} 抽）", fontsize=9)
            ax.tick_params(labelsize=9)
    save(fig, "fig5_us_s1_multiregime_and_z_gate.png")


def main():
    data = json.loads((HERE / "research_data_bundle.json").read_text(encoding="utf-8"))
    first, second = data["fq_crypto_k17_18"], data["fq_crypto_k19_20"]
    corpus_funnel(data["funnel_triage"])
    crypto_train_and_placebo(data["fq_crypto_108_train"], first, second)
    llm_credibility_gate(data["crypto_llm_k12"])
    us_split_trap(data["fq_us_1388_pre_d3"])
    us_s1_and_z_gate(data["fq_us_1388_pre_d3"], data["fq_us_k16_18_s1"],
                     data["fq_us_k16_18_placebo_draws"], data["crypto_llm_k12"], first, second)


if __name__ == "__main__":
    main()
