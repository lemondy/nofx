# scripts/backtest — 回测引擎（NautilusTrader + QuantStats & Backtrader 兼容层）

自 **2026-11-16** 起，本仓库所有**新量化研究、多空组合回测与绩效指标**统一切换为经过验证的开源框架 **[NautilusTrader 1.222.0](https://nautilustrader.io/)** + **[QuantStats 0.0.86](https://github.com/ranaroussi/quantstats)**（入口模块 `scripts/backtest/nt_engine.py`）：

| 组件 / 入口 | 开源原语与职责 |
|---|---|
| `nt_engine.run_portfolio` | 统一单账户多空保证金引擎（`AccountType.MARGIN` + `OmsType.NETTING` + `BookType.L1_MBP`），彻底替代双 `Cerebro` 拼接；支持 `execution="next_open" \| "close"`、`MakerTakerFeeModel`、`PctSlippageFillModel` 与 `CarryFundingModule`（`SimulationModule` 原生隔夜资金费/借券费/融资息） |
| `nt_engine.run_signal_trade` / `run_trade_nt` | 单信号入场 + OCO 止损/止盈 + 动态移动止损（保本/ATR追踪/峰值回撤），使用原生 `BarDataWrangler`、`LimitOrder(GTD)`、`StopMarket`、`modify_order`、`MakerTakerFeeModel` 与 `FillModel(prob_fill_on_limit=0.0)`（严格 `through` 穿价成交，无 `BackBroker` 私有方法 monkey-patch） |
| `nt_engine.compute_metrics` | 基于 `quantstats.stats` 与 `PortfolioAnalyzer` 的统一指标（CAGR / Sharpe / Sortino / Calmar / MaxDD / Volatility / WinRate），消除各研究脚本重复手写公式 |
| `--engine nautilus`（默认）/ `nt-parity` | `entry` / `exit` / `ml-dataset` / `replay-score` 默认即走 `nautilus`；`.venv/bin/python -m scripts.backtest nt-parity` 可在冻结快照上横向对照 `NautilusTrader` 与旧 `Backtrader` 的收益相关性与速度 |
| `--engine backtrader`（冻结兼容） | 仅保留只读兼容已提交 `PREREG_SHA256` 预注册研究脚本与回归测试；**不再用于新研究**，禁止继续新增 `BackBroker` 私有方法 monkey-patch 或双 `Cerebro` 拼接 |

快速命令：

```bash
uv pip install --python .venv/bin/python -r scripts/backtest/requirements.txt
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m scripts.backtest nt-parity
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m scripts.backtest exit --set mkt --horizon 72
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s scripts/backtest/tests -v
```

---

## 原有入口说明（兼容保留）

| 入口 | 能力与定位 |
|---|---|
| `scripts/backtest entry / exit` | 默认走 **NautilusTrader 1.222.0**（传 `--engine backtrader` 可切回历史冻结口径）；Market/Limit/Stop、OCO、手续费、滑点和账户盈亏 |
| `scripts/backtest stocks` | 离线美股多资产共享资金组合；每策略独立 Cerebro，原生 broker/订单/手续费/分析器 |
| `scripts/backtest ml-dataset` | 默认走 `--engine nautilus`（`nt_engine`），两套出场策略标签使用同一引擎生成；`--engine backtrader` 仅保留给冻结研究回归 |
| `scripts/backtest ml-eval` | 信号特征的统计检验，不执行订单；仅接受标记为 `nautilus_trader` 或 `backtrader` 的标签，拒绝旧模拟器来源 |
| `market/breakout/backtest.go`，`GET /api/breakout/params` | 突破信号的 1h/4h/24h 前瞻收益研究，`evaluation_scope=signal_forward_returns_research_only`；没有订单、账户或 SL/TP 模拟，不属于交易执行回测 |
| `GET /api/entry-quality-stats` | 实盘决策质量与已发生交易结果的聚合，不是历史回测执行入口 |

以下为历史兼容层说明：项目最初基于 [Backtrader](https://github.com/mementum/backtrader)（GPL-3.0）替代自写撮合与盈亏模拟器；自 2026-11-16 起，`entry` / `exit` / `ml-dataset` / `replay-score` 已默认切换至 **NautilusTrader 1.222.0 + QuantStats 0.0.86**，`--engine backtrader` 仅用于只读兼容冻结的 `PREREG_SHA256` 研究与历史 `stocks` / `volrix` 脚本。缺少对应依赖时明确退出，不回退到旧逻辑。

`entry` / `exit` 用于独立信号的出场/入场规则研究，每笔等权归一到初始风险 R；`stocks` 是多资产、共享资金的股票组合回测。均不模拟合约保证金，没有新增 Web 回测页面。

## 安装与执行

在仓库根目录执行。本次验证环境为 Python 3.12。

```bash
uv venv .venv
uv pip install --python .venv/bin/python -r scripts/backtest/requirements.txt

# 只读提取已有 AI 决策；日期参数为 UTC
.venv/bin/python -m scripts.backtest signals \
  --trader mac-nofx --since 2026-09-12 --until 2026-10-12T16:00

# 查看缺失的历史 K 线；去掉 --dry-run 才下载
.venv/bin/python -m scripts.backtest fetch --dry-run

# 两种入场方式均使用 Backtrader 撮合
.venv/bin/python -m scripts.backtest entry --horizons 8,24

# 基线为数据库里当前策略的 risk_control，不是历史配置快照
.venv/bin/python -m scripts.backtest exit --set mkt --horizon 72 \
  --csv data/backtest_cache/backtrader_mkt_72h.csv
.venv/bin/python -m scripts.backtest exit --set lim --horizon 72 \
  --csv data/backtest_cache/backtrader_lim_72h.csv

# 扫描现有出场规则变体
.venv/bin/python -m scripts.backtest exit --set mkt --horizon 72 \
  --variants scripts/backtest/variants/exit_grid.json --csv data/backtest_cache/variants.csv

.venv/bin/python -m unittest discover -s scripts/backtest/tests -v
```

`signals` / `fetch` 的数据工具和命令帮助仍可用不含 Backtrader / NautilusTrader 的 Python 环境执行。`entry` / `exit` / `ml-dataset` / `replay-score` 必须使用安装了依赖的环境。

通用参数：`--db` 默认 `<repo>/data/data.db`，`--cache` 默认 `data/backtest_cache`，`--signals` 默认 `<cache>/signals.json`，`--trader` / `--trader-id` 可选择策略。回测命令的 `--engine` 默认为 `nautilus`；`backtrader` 仅保留用于冻结预注册研究与历史回归兼容。

成交参数：`--commission 0.0005` 表示每次成交收取 0.05%；默认对所有订单使用同一费率，包括限价单，不区分 maker/taker。`--slippage 0.0003` 表示市价/止损默认滑点 0.03%；限价单不额外滑点。`--limit-valid-min 45` 为从原始信号时间起算的限价有效期。`--limit-fill` 选择限价成交模式：`through`（默认）要求价格穿过限价至少 1 个 tick 才成交，`touch` 为触价即成交的旧行为；穿价阈值优先取信号/品种的 tick 字段，缺省按该限价的 0.01% 近似（无交易所 tick 数据时的保守近似）。这些都使用原生 broker 配置；费用根据实际成交价格和实际数量收取（同根止损的估算出场费除外，见下）。

## 数据来源

| 数据 | 来源与用途 |
|---|---|
| 入场信号 | `data/data.db` 的 `decision_records.decisions`，只读打开；成功的 `open_long/short(_limit)` 决策 |
| 初始 SL/TP/限价 | `sl0` / `tp0` / `px0`，只使用该信号首次决策当时的参数 |
| 出场模式与 ATR | 首次记录的 `decision_json.exit_mode` 和 Structured Signal 的 1h ATR% |
| 历史成交标签 | `trader_positions` 的匹配结果，仅作实盘标签分组；不决定模拟限价单是否成交或成交价格 |
| 基线出场参数 | `traders.strategy_id → strategies.config.risk_control`，每次运行读取当前配置；CSV 保存实际参数 |
| K 线 | 币安 `fapi/v1/klines` → `<cache>/{kl1m,kl5m}/{SYMBOL}_{t0ms}.json`；每行 `[openMs,o,h,l,c]` |
| NAS MySQL K 线（只读） | `scripts/backtest/nas_klines.py` 直连局域网 MariaDB（`192.168.1.36:3307`，`.env` `NAS_MYSQL_*`）；`crypto_klines`（`1h`/`4h`/`1d`）与 `us_daily`（已复权 1d）；因子管线可用 `scripts.factor_mining.data_fetch --source nas-mysql\|hybrid` |

信号去重沿用原来的方法：同币同向连续限价决策间隔小于 `--dedupe-min`（默认 60 分钟），且期间无实盘成交，合并为一个信号。模拟只提交首次决策的订单，不使用 `sl_last` / `tp_last` / 实际 `fill_px` 来重建未来状态。合并后的撤单/改价过程没有重放。

缓存先用 1m，再接不重叠的 5m 数据。5m 段起点取最后一根 1m 的**收盘时刻**（open+1m）向上取整到 5m 边界，`fetch` 会用 1m 把缺口补满到该边界（每信号最多补 4 根），保证拼接后无时间空洞；`load_bars` 发现空洞（5m 段晚于最后一根 1m 收盘）会直接报错并提示重新 fetch，不返回带洞数据——空洞内的 SL 触发不可见，结果恒偏乐观。旧缓存（本修复前抓取）需重新运行一次 `fetch` 补齐。适配器把时间戳转换为 **K 线收盘时间**（分别加 1/5 分钟），所有时间为 UTC；找不到信号分钟、OHLC 不合法或数据重叠会跳过。`fetch` 复用 `HTTPS_PROXY`，请求间隔至少 1 秒，权重高时退避。

## Backtrader 执行口径

- 不启用 cheat-on-close/open。信号分钟收盘后提交开仓订单，市价单最早在下一根开盘成交；限价单由 broker 按 OHLC 和有效期撮合。限价默认要求**穿价至少 1 个 tick** 才成交（`--limit-fill through`，保守口径，降低对实盘未成交信号的过度成交）；`--limit-fill touch` 保留触价即成交的旧行为。出入场限价单（含 TP/减仓档）都适用该模式。
- 开仓成交的通知到达后，策略根据实际成交价和原始止损计算初始风险，创建保护订单。保护订单从后续 K 线开始执行；若入场成交所在根的区间已穿过 SL，按同根「先止损」约定保守记为 SL 出场：按 SL 价结算净盈亏，出场手续费按 SL 价名义金额估算（broker 无法回溯撮合同一根），`how=sl`、`open=false`。开仓根内的 TP 触发不回溯（忽略它只会更保守）。
- 原始止损使用原生 Stop，止盈/减仓使用原生 Limit，关联为 OCO。减仓成交后，用剩余数量重建保护订单，防止旧订单超额平仓形成反向仓位。同根触及多档时先撮合近档，其余档最早在后续 K 线上重挂。
- 保本、盈利锁、ATR 追踪和峰值回撤根据已经收盘的 K 线更新 Stop 价格；新价从下一根生效。不会在同一根先观察最高价，再假定已在该根低价路径上成交。跳空成交、同根已有订单的处理顺序均由 Backtrader 决定。
- quick 时间止损和 horizon 到点后提交原生 Market 平仓，最早在下一根可用 K 线开盘成交。数据结束仍有持仓则标记 `open`，用 broker 账户价值盯市，只收取已发生成交的费用，不伪造最后一笔平仓。
- 每笔研究账户使用足够的虚拟现金和 1 单位资产，不引入实际资金约束。收益 `R = broker 净盈亏 / 实际初始止损风险`，包括真实发生的部分减仓费用。原生 TradeAnalyzer/DrawDown 可在 `backtrader_adapter.run_trade` 的结果中查看。

默认按 (币, 方向) 过滤持仓重叠，`--allow-overlap` 可关闭，`entry` 的市价和限价两组分别过滤。持仓时间取框架执行结果；数据不足而持仓未结束时，保守占用到覆盖末尾或预定 horizon 中较晚的时间。该过滤只是独立信号研究的样本筛选，不是一个共享账户的并发撮合模型。

### 报告

`exit` 输出 n、sumR、avgR、胜率、`maxDD_R`、前后半段 sumR、去掉最大 5 笔后的均值、blocked、unfilled、open 和出场类型。`maxDD_R` 为按信号时间排序的等权累计 R 回撤，**不是组合权益回撤百分比**。CSV 同时保存 engine、engine_version、手续费、滑点和每个变体的完整出场参数。

`entry` 的 A 行为框架模拟限价入场，B 行为下一根开盘市价入场；B1/B2 仍按实盘 filled/unfilled 标签做描述性分组。改变回测规则后，各组实际接纳交易的数量可能不同。

### 策略参数

`params.py` 从线上配置推导基线：保本 `breakeven_arm_r`，锁盈 `profit_lock_at_r` / `profit_lock_be_offset_r` / `tp_trim_yields_to_lock`，减仓 `tp_trim_at_r`，止盈上限 `tp_max_r`，趋势止盈比例 `tp_close_fraction`，ATR 追踪 `trailing_stop_enabled`，峰值回撤 `peak_drawdown_arm_r` / `peak_drawdown_giveback_r`，quick 时间止损 `time_stop_hours`。旧 ROE 减仓/回撤档未建模时会提示。追踪默认 1.5R 启动、2×开仓时 1h ATR。

变体 JSON 为 `[[名称, {覆盖参数}], ...]`，第一行始终是 baseline。支持键：`be_arm be_off lock_r lock_trim trim_r trim_frac tp_cap tp_frac_trend trail trail_arm trail_atr pd_arm pd_give quick_stop_h force_mode use_tp horizon_h`。未知键和不合法减仓比例会报错。

## 信号过滤器检验

```bash
.venv/bin/python -m scripts.backtest ml-dataset --csv data/backtest_cache/ml_rows.csv
uv run --no-project --with numpy --with scikit-learn python -m scripts.backtest ml-eval \
  --label both --perms 400 --folds 5 --min-train 0.4 --min-coverage 0.8 --seed 7
```

`ml-dataset` 用同一个 Backtrader 适配器生成 `r_base` / `r_plain`，不做单仓样本过滤，保存 engine 和费率。`mfe` 是框架持仓期间已收盘 K 线的最大有利 R。特征提取和信号与决策记录的 ±10 分钟匹配沿用原工具；匹配是研究近似，不能保证所有特征严格来自开仓前。plain 关闭保本/盈利锁/减仓/追踪/峰值回撤/止盈上限。

`ml-eval` 的 expanding train、模型、置换检验和嵌套筛选保持原来的统计流程：只有嵌套检验与同一个模型在 `r_base` 和 `r_plain` 两个标签上都通过 Bonferroni 阈值，才输出 `PASS`。仅跑单标签不能通过。4 个模型、2 个标签共 18 项检验，400 次置换满足 p 值精度要求。

**旧模拟器的收益标签、CSV 和 2026-10-13 的检验结果不适用于新执行口径。** 使用新的 `ml-dataset` 重建标签后再评估，不能将旧数值与 Backtrader 数值直接混用。

## 数据与模型边界

历史 AI 决策是已记录的信号，回测不会重新调用 AI 生成历史决策。当前策略配置的基线只是对历史信号重放当前规则，不代表当时实际采用的配置。

OHLC 无法确定 K 线内部事件顺序，混合 1m/5m 精度也不同；为此采用保守约定：入场成交根穿过 SL 按先止损结算（见上），同根触及多档先撮合近档。缓存不含成交量，因此未启用成交量约束或部分成交模型；这里只模拟订单规则中的主动部分减仓。未建模资金费率、合约保证金/清算、交易所最小数量和精度、AI 主动平仓、组合最大仓位数、共享资金或历史改价链。结果应作为规则研究，不能当作实盘账户收益。

Backtrader 参考：[订单执行](https://www.backtrader.com/docu/order-creation-execution/order-creation-execution/)、[OCO](https://www.backtrader.com/docu/order-creation-execution/oco/oco/)、[手续费](https://www.backtrader.com/docu/commission-schemes/commission-schemes/)、[滑点](https://www.backtrader.com/docu/slippage/slippage/)。

## quant_audit 信号审计

`python3 -m scripts.backtest.quant_audit` 用于信号层面的审计与基准对比，**不是下单模拟器**：不模拟杠杆、资金费率、止损或订单成交时序。`positions[i]` 表示第 i 根收盘决定的目标敞口，第 i+1 根收益才应用，并在生效 bar 扣除换向成本。涉及订单与盈亏的结论仍走上述 `scripts/backtest` 的 NautilusTrader 主流程（冻结研究传 `--engine backtrader`）。

可复用入口包括 `audit_returns`（对齐对数收益的时间切分裁决）、`grid_around` / `sweep_plateau`（参数邻域平台判定），以及 `flag_lookahead_signal`（信号函数截断因果性检验）。`flag_lookahead` 仅是额外滞后一根后的 Sharpe 衰减启发式，不能代替因果性检验；截断检验未报警也只表示所选点未发现泄漏。NaN/inf 按对应日期成对过滤后保序切分；训练窗或保留窗少于 20 期时返回 `INSUFFICIENT_SAMPLE`，不输出收益指标。默认 60/40 切分采用整数截断，至少需要 48 期（28/20），40 期只有 24/16，仍不足。

已知教训：BTC 2019–2026 日线的 200 日滞回规则，旧同 bar 口径曾显示 CAGR **+73.5%**、Sharpe **1.33**、MDD **32.7%**、`DATA_VALIDATED`；改为次日生效后为 **+41.1% / 0.83 / 52.5% / TRADE_OFF**。买入持有为 **+33.5% / 0.47 / 76.7%**。旧启发式因基线自身带前视而漏报，说明必须先修正收益时序再比较。

promotion 报告附加审计仅比较已完成 UTC 日的权益对数收益，按日期与本地 BTC 日线基准内连接；默认基准来自主仓库 `data/factor_mining`，可用 `FACTOR_MINING_DIR` 覆盖。该审计不改变晋升裁决，短期实验会显示样本不足；基准缺失、损坏或没有共同日期时显示 `UNAVAILABLE`。

## 美股组合回测（stocks）

完全离线读取 `<cache>/<SYMBOL>.json` 日线和 `<cache>/1h/<SYMBOL>.json` 小时线，不下载、不调用 LLM。依赖 Backtrader 1.9.78.123 和 Pandas 2.2.3（见 `requirements.txt`）。在仓库根目录运行：

```bash
PYTHONDONTWRITEBYTECODE=1 /Users/zhangyun/workspace/nofx/.venv/bin/python -m scripts.backtest stocks \
  --tf 1d --compare data/backtest_cache/stocks/go_ma2060_1d.json \
  --out data/backtest_cache/stocks/bt_1d.md --json data/backtest_cache/stocks/bt_1d.json

PYTHONDONTWRITEBYTECODE=1 /Users/zhangyun/workspace/nofx/.venv/bin/python -m scripts.backtest stocks \
  --tf 1h --compare data/backtest_cache/stocks/go_ma2060_1h.json \
  --out data/backtest_cache/stocks/bt_1h.md --json data/backtest_cache/stocks/bt_1h.json

PYTHONDONTWRITEBYTECODE=1 /Users/zhangyun/workspace/nofx/.venv/bin/python -m unittest discover -s scripts/backtest/tests -v
```

参数：`--cache` 默认 `data/backtest_cache/stocks`；`--tf 1d|1h`；`--maxpos 10`；`--rebalance 10`（SPY 交易日）；`--commission 0.001`（每边成交额的 0.1%）；`--cash 100000`；`--strategies MOM_TOP,MA_CROSS,MA2060_RULES,MOM_X_MA,SPY_BH,EW_BH`。`--exclude` 是逗号分隔列表，替换默认 TQQQ/SQQQ/SOXL/SOXS/UVXY/MUU/KORU 排除项，接受 underlying 或完整 BUSDT 名称；SPY/QQQ 始终不进入选股池。`--compare` 接受结果 JSON 路径或 cache 下文件名；`--out` 省略则输出 Markdown；`--json` 保存权益、订单、原生交易、分析器及交叉核对数据。

执行与信号规则：

- 每个策略独立运行原生 Cerebro，`broker.setcash` / `setcommission`；PandasData 多 feed，SPY 驱动日历。`prenext → next` 保证晚上市股票不推迟共同起点：SPY 已有 253 根日线排名数据、至少 61 根执行 K 线，且在该交易日最后一根 K 线上。仅对时间戳与当前策略时间一致的 feed 生成订单；指标使用该股票自身已完成的历史 K 线。
- 不启用 cheat-on-close/open，**无滑点**。t 收盘提交 Market，t+1 SPY 开盘起由 BackBroker 撮合。若缺少该根开盘则取消，不延迟成交或用低排名候选补位。末尾只盯市，不伪造清仓；最后一根提交的未成交订单单独记录。
- 做多、可用小数股，每个普通仓位目标为当前权益的 `1/maxpos`；收盘计算固定股数，下一开盘跳空会改变实际权重。先卖后买；原生 filler 回调只按 broker 实际可用现金和手续费缩减成交数量并检查槽位，剩余数量当根取消。撮合价格、手续费、仓位及 P&L 均由 Backtrader 管理，无自写账务。与 Go 在下一开盘重算名义金额/费后权重的口径存在差异。
- `MOM_TOP`：按有效日线排名、是否高于 SMA200、12–1 动量 `close[t-21]/close[t-252]-1` 排序，选高于 SMA200 的前 N 名，每 10 个 SPY 交易日末等权调仓；不足 N 名留现金。
- `MA_CROSS`：SMA20 上穿 SMA60 开仓，下穿平仓；同根候选按上述动量优先级分配空槽（无有效排名的候选仍可排在最后）。退出优先，预计退出可释放槽位；退出失败只会缩减实际新买入。
- `MA2060_RULES`：E1 金叉；E2 上行 SMA60 的多头趋势中回踩 SMA20（0.5% 容差）、收于 SMA60 上且阳线；E3 同趋势中最近 3 根收盘曾在 SMA20 下但不低于 SMA60 的 98%，当前重回 SMA20 上；E4 最近 3 根 dev20 ≤ −2.5×ATR/close 后关键阳线（破前高或阳包阴）。按 E1→E4 首个匹配归因。
- X1 死叉；X2 最近 20 根曾 dev20 ≥ 3×ATR/close、连续 5 根无严格 20 根收盘新高且跌破此前 5 根最低价；X3 连续 10 根无新高且低于两均线；X4 收盘低于实际开仓价 − 2×**信号 ATR**；E4 另有收盘回到 SMA20 的 TARGET。X1→X4→TARGET 优先级，均在下一根开盘平仓，不是盘中 Stop/Limit。
- `MOM_X_MA`：先选动量前 N，再以 SMA20>SMA60 否决，不补位；调仓间死叉退出，金叉不自行补仓。`SPY_BH` 首日买 SPY 并持有。`EW_BH` 固定共同首日有数据的全部股票，每 63 根**执行 K 线**等权再平衡，不添加后续 IPO；此基准明确例外于 maxpos。
- SMA20/60/200、Wilder ATR14（首根高低差参与 14 根 seed）和事件窗口严格向前计算。新高排除当根的此前 20 根收盘；事件回看包含当根。1h 均线/ATR 按小时根数，动量仅使用当前 UTC 日期之前的最后完整日线，避免上午偷看当日收盘。

指标：原生 TimeReturn 的**日度权益收益**计算 CAGR、年化波动（252）、Sharpe（rf=0）、Sortino、分年和近 12 月收益；CAGR 按 365.25 天实际跨度。原生 DrawDown 计算最大回撤，权益观测补充峰谷日期；原生 TradeAnalyzer 计算完整平仓交易数、胜率、平均盈利/亏损金额、profit factor、平均持仓执行根数。另记录平均投入比例和实际成交手续费。MA2060 按 E1–E4、X1–X4/TARGET 记录完整交易与已成交订单数，订单 info 保留规则及信号 ATR。

报告包括策略比较、分年收益、规则归因、Go 核对、逐股覆盖和局限。Go 核对明确区分原生完整 trade 与 FIFO lot portion，并为 1h 额外把缓存 Go 权益聚合为日度 Sharpe，区分收益频率和执行差异。当前缓存存在幸存者偏差；Yahoo 调整后的 underlying 常规时段价格不是 bStock 可成交价格；无 LLM；1h 仅约两年。此前本 README 中独立信号 R、仓位重叠等限制仅适用于 entry/exit，不适用于 stocks。

### 仓位缩放（regime overlay，仅 MOM_TOP / 1d）

```bash
env -u PYTHONPATH PYTHONDONTWRITEBYTECODE=1 /Users/zhangyun/workspace/nofx/.venv/bin/python -m scripts.backtest stocks \
  --tf 1d --strategies SPY_BH,EW_BH \
  --scalers NONE,RV_PCT,RV_RATIO,BREADTH,VIX_TS,BASKET_VOL,COMBO,HARD_RV,HARD_VIX,HARD_BREADTH \
  --sweep --out data/backtest_cache/stocks/regime_1d.md --json data/backtest_cache/stocks/regime_1d.json
```

`--scalers` 在 `--strategies` 之外逐个增加 `MOM_TOP+名称`，始终保留 `NONE` 对照；不传此参数则沿用原有策略行为。拒绝 `--tf 1h`。`--floor 0.25`、`--band 0.20`、`--target-vol 0.40` 为默认参数。日终目标权重为 `s/maxpos`；两次普通调仓之间，相对上次已应用的 scale 变化达到 band（绝对百分点）或发生零值转换时，仅调整已有股票。零仓位恢复且空仓时，按当天排名重新选篮子。订单仍由原生 Backtrader 下一开盘执行，先卖后买，手续费及现金/槽位限制完全相同。额外调整日的成交标记 `SCALE`，普通调仓继续标记 `REBALANCE`。

`RV_PCT` 根据 SPY 21 日对数收益年化样本波动率在最近 252 个有效值中的百分位缩放；`RV_RATIO` 使用同窗口波动率中位数/当日波动率。`BREADTH` 为排名有效股票中高于 SMA200 的比例，再取滚动百分位。百分位含当天，采用平均秩/n，至少 126 个值，否则 scale=1；RV_RATIO 在首个 21 日波动率出现后使用可用中位数。`VIX_TS` 在 VIX/VIX3M 的 0.90→1.10 区间从 1 线性降到 floor。`BASKET_VOL` 用当前前 maxpos 股票固定篮子过去 21 个交易日的等权简单收益样本波动率，scale=target-vol/vol（截到 floor～1）；只纳入具有完整 21 个收益（22 个收盘价）的股票，不填补股价。`COMBO` 为 RV_PCT、BREADTH、VIX_TS 的均值。`HARD_RV`、`HARD_VIX`、`HARD_BREADTH` 分别在 RV 百分位>0.80、VIX 比值>1、breadth 百分位<0.20 时清仓。输入不可用时保持 scale=1；波动率为零时满额。

宏观缓存默认为 `<cache>/macro/VIX.json` 与 `VIX3M.json`，可用 `--macro` 指定目录；需要宏观数据的 scaler 或 sweep 会校验缓存，缺失则报错，不下载。缓存预先由 **Yahoo chart v8** 的 `^VIX`、`^VIX3M`（`range=10y&interval=1d`）取得，日线覆盖 2016-10-17～2026-10-16，格式与股票相同：`{"series":{"symbol":"VIX","timeframe":"1d","bars":[...]}}`。`open_time` 为交易日 00:00Z。每个序列独立使用日期≤当天的最新收盘价前向填充，绝不后向填充。VIX 收盘约 16:15 ET，股票 16:00 ET，均在次日开盘下单前已知。命令完全离线。

报告增加 scale/敞口、额外缩放成交数及手续费、Calmar、分年收益、按评估日历前后各半的风险指标，以及 NONE 最差三个不重叠回撤峰谷窗口的各策略收益。后半段用前一日收盘作收益锚点，避免漏掉分界日收益；无需重新拟合。JSON 包含每次 overlay（含 sweep）的逐日 `scale_series`。`--sweep` 是固定的单因素扫描：RV_PCT/COMBO 的 floor=0/0.25/0.50，BASKET_VOL 的 target-vol=0.30/0.40/0.50，以及 COMBO 的 band=0.10/0.20/0.35；其余参数固定为默认值，重叠默认组合只运行一次。这些规则没有优化，结果仍受当前股票池幸存者偏差影响。

## Volrix 规则移植（volrix）

完全离线读取主仓库 `data/factor_mining/crypto/{daily,alt_daily/funding}` 与 `data/volrix/{detail,trades,klines}`。使用指定环境运行，避免 PYTHONPATH 污染：

```bash
env -u PYTHONPATH PYTHONDONTWRITEBYTECODE=1 /Users/zhangyun/workspace/nofx/.venv/bin/python -m scripts.backtest volrix \
  --rules all --symbols BTCUSDT,ETHUSDT --universe-min-years 3 \
  --out .volrix_out/volrix_report.md --json .volrix_out/volrix_report.json

# 分钟缓存不全时明确排除三条分钟规则，完整执行日线评估：
env -u PYTHONPATH PYTHONDONTWRITEBYTECODE=1 /Users/zhangyun/workspace/nofx/.venv/bin/python -m scripts.backtest volrix \
  --rules MAX20,EWMAC_VT,EWMAC,GOLDEN_CROSS,TURTLE,VOL_MANAGED,HIGH52,SMA250,SUPERTREND_D,POST_DOWN,POST_DOWN_VOL,FABER,TOM \
  --out .volrix_out/volrix_report.md --json .volrix_out/volrix_report.json

env -u PYTHONPATH PYTHONDONTWRITEBYTECODE=1 /Users/zhangyun/workspace/nofx/.venv/bin/python -m unittest scripts.backtest.tests.test_volrix -v
```

`--rules` 接受注册表名称；`--symbols` 增加主表币种，BTC/ETH始终参与准入和邻域，不缩小截面池；`--data-root` 可覆盖只读缓存根目录。分钟规则仅限BTC/ETH，缺文件明确报错退出，不下载或以合成数据替代。测试用合成数据，不依赖分钟缓存。

每条规则为纯函数，返回当根收盘的目标值。每币每策略独立原生 Cerebro/PandasData/BackBroker，不开 cheat-on-close/open；**仅目标值变化时**定数量，Market 单下一根开盘成交。`run_rule(..., sizing='compound')` 为主评估默认：数量=新目标×当前策略权益/信号根收盘价，权益含已实现/未实现盈亏、手续费与资金费。按权益复利、不加杠杆（多头满仓名义≈权益）；目标未变则不交易，两次变化之间数量固定。权益一旦≤0即记录 `bankrupt=True` 并永久停止新开仓；目标变化时仍可平仓。`sizing='fixed'` 仅用于复现核对：数量=新目标×1000/信号根收盘价。EWMAC_VT仅在翻向时用sign×min(1,0.2/rv25)定目标，再乘相应模式的资本/收盘价，此后数量保持不变。BH基准为现货等价买入持有：首根按1000/close定买入数量，下一根开盘成交后一直持有，计手续费滑点、不计资金费——永续多头多年持有的累计资金费会超过本金（BTC 2019-09 起持有，2022-11 权益为负），使对数收益与 audit 无定义。末根不伪造平仓，交易数为原生TradeAnalyzer完整平仓数。

`MAX20`按文字规则：在最近20根（含当根）最高收盘时持多，否则空仓。Volrix 的187笔成交为连续持仓（24–168小时，信号变化才平仓），与该描述一致。

`volrix` 成本为零手续费、单边0.05%滑点、无资金费，仅配合 `fixed` 用于窗口对齐复现；`real` 为单边0.05%手续费、0.03%滑点并计资金费，主表、截面、裁决、参数邻域与准入全部使用 `compound` + `real`。资金费通过 `broker.add_cash` 原生现金调整，**按每日 3 次结算近似**：UTC日首根开盘前的隔夜数量×当根开盘价×当日日均费率×3；缺失日费率按0，记录覆盖天数。多头正费率付费，空头正费率收款。

报告策略权益=broker value−初始虚拟现金+1000，CAGR、日度波动/Sharpe（rf=0，365）、峰谷MaxDD、Calmar均通过 `equity_statistics` 基于此权益序列计算，初始1000；1e9现金仅消除现金限制。原生TimeReturn/DrawDown的大现金口径保留作审计，不用作主指标。成本表平均名义/1000与换手/1000以初始资本为分母。TradeAnalyzer胜率/PF含手续费，不含现金调整型资金费。紧凑JSON仅为BTCUSDT/ETHUSDT保存逐日权益、收益、成交及原生分析器；其他主表币种和截面币仅保存汇总metrics，保留全部参数点，不保存截面组合日序列。主表前后半按日期中点，后半以前一日权益作锚且不重启策略；audit_returns另用默认60/40。截面等权组合在所有合格币共同日期交集上，将各币权益除以共同首日权益×1000后取算术平均，以1000为初始权益，用同一 `equity_statistics` 计算Sharpe/CAGR/MaxDD；等权BH同法。这是共同首日等权、之后不再平衡的组合。共同首日任一币权益≤0则无法归一；组合自身权益曾≤0时组合指标记“—”。

BH在 `fixed` 和 `compound` 下买入数量相同；累计资金费仍可能使策略权益≤0，因此BH仍可能出现MaxDD>100%及不可定义的Sharpe。保留这些日期与实际权益；策略或BH权益曾≤0时audit记NO_EDGE。

月末使用可事先知道的自然月末，截断样本末根不充当月末。滚动窗口须完整预热；“前N根”排除当根；rv为简单收益样本标准差；VOL_MANAGED参考前252个rv（排除当日）；POST_DOWN_VOL参考前20个收益（排除事件日）。POST_DOWN第五持仓根收盘下平仓单，第六根开盘成交；SAR首次突破前空仓，首次突破后永远在场。

准入门槛预声明：同一BTC/ETH全样本Sharpe≥0.8且两半Sharpe都>0，audit为VALIDATED/TRADE_OFF且MaxDD低于BH，截面Sharpe>0占比≥60%，邻域PLATEAU；按顺序写首个失败条件。邻域用grid_around五档×sweep_plateau；超过125点只扫主要窗口，固定项在报告列明。分钟规则只做主表/audit，无截面和邻域不能判PASS。复现核对以入场日为主，JSON 另存持仓日比较（来源持仓日取 [entryDate, exitDate)），±1日采用一对一匹配。

局限：缓存幸存者偏差；上市年数以缓存跨度估计；日线收盘UTC 00:00与Volrix时区及01:00检查可能不同；印度交易日改为加密自然日；复现窗口起始空仓与来源跨窗持仓不同；未建模保证金/强平/最小下单量；下根开盘跳空、成本及空头持仓损失仍会改变名义/权益比。等权组合、历史时间切分和参数邻域均不是独立样本外证明，报告不能当作实盘账户收益。

### 日内止损/止盈规则（volrix_intraday）

`VWAP_RECLAIM`、`HOLY_GRAIL`、`NR7`、`ICHI_ST`、`RSI3_2C`、`PDH_PDL` 六条 Volrix 日内规则单独由 `scripts/backtest/volrix_intraday.py` 回测（未注册到 cli）。数据为 `data/volrix/klines/{BTCUSDT,ETHUSDT}_5m.json`（2023-08 起，15m 由 5m 重采样）；原 1m/3m 规则以 5m 代替。会话取 UTC 日，日末最后一根收盘下 Market、次日首根开盘强平。入场/止损/止盈均为原生 Market/Stop/Limit + OCO，同根触及 SL/TP 先止损，入场根不回溯 TP；资金费在 00/08/16 UTC 结算时刻按当日平均费率用 `broker.add_cash` 记账。每笔固定名义 USD1000，收益以 1000 为分母。

```bash
env -u PYTHONPATH PYTHONDONTWRITEBYTECODE=1 /Users/zhangyun/workspace/nofx/.venv/bin/python -m scripts.backtest.volrix_intraday \
  --out .volrix_out/intraday.md --json .volrix_out/intraday.json

env -u PYTHONPATH PYTHONDONTWRITEBYTECODE=1 /Users/zhangyun/workspace/nofx/.venv/bin/python -m unittest scripts.backtest.tests.test_volrix_intraday -v
```

`--rules`、`--symbols`、`--start`、`--end` 可缩小范围。复现核对：`VWAP_RECLAIM` 在 BTCUSDT、volrix 口径（无手续费、0.01% 滑点、无资金费）下与 Volrix 6191 笔成交按 ±5 分钟一对一匹配。准入（预声明）：real 口径下 BTC 或 ETH 全样本 Sharpe≥0.8、两半 Sharpe 都>0、平均每笔净收益≥5 bps，且另一币全样本收益>0。

原始抓取数据（策略列表、详情、报告、公开成交明细）存于 `data/volrix/`（gitignored），其中 `summary.csv` 为 83 个策略的汇总，`portable_specs.md` 为可移植规则的原文。

## QuantJourney 示例策略移植（quantjourney / quantjourney_orders）

QuantJourneyOrg/quantjourney-bt（Apache-2.0）的 50 个示例：源码只读放在主仓库 `data/quantjourney/src/`（不 import、不执行），官方 45 份 `performance_report.json` 在 `data/quantjourney/reports/`，美股日线在 `data/quantjourney/prices/`。两个模块都完全离线，执行走 Backtrader：

```bash
# 权重型 W01–W25（美股原始 ETF 篮子 + 加密 10 币篮子 / BTC、ETH）
env -u PYTHONPATH PYTHONDONTWRITEBYTECODE=1 /Users/zhangyun/workspace/nofx/.venv/bin/python -m scripts.backtest.quantjourney \
  --market all --out .qj_out/weights.md --json .qj_out/weights.json
# 订单型 O01–O18、O20 逻辑（市价/限价/止损/止损限价/跟踪止损/括号单/OCO）
env -u PYTHONPATH PYTHONDONTWRITEBYTECODE=1 /Users/zhangyun/workspace/nofx/.venv/bin/python -m scripts.backtest.quantjourney_orders \
  --market all --out .qj_out/orders.md --json .qj_out/orders.json
```

- **复现**：原标的、原区间、原成本与原成交时序，对照官方月度收益（相关 ≥0.90 且总收益误差 ≤30% 或 ≤10 个百分点）与入场日期。
- **评估**：t 收盘决策、t+1 开盘成交；美股佣金 1bp + 滑点 2bp + 空头借券 0.5%/年 + 杠杆融资 5%/年，门槛样本截至 2025-12-31，2026-01..10 单列为发布后样本外；加密 5bp + 3bp + 真实资金费。
- **准入**：G1 60/40 两窗 Sharpe 都高于**同敞口基准**（`log(1+平均总敞口×基准简单收益)`，避免对数收益方差拖累让低敞口策略机械胜出）；G2 策略自身日收益 Deflated Sharpe ≥0.95（试验池只含日线规则×市场组合）；G3 两半净收益 >0；G4 参数平台；G5（加密单标的）10 币正 Sharpe ≥60%。日内规则沿用 volrix_intraday 门槛。G1 与 G2 的口径在审查时更正过，报告内披露。

## 行情缓存（market_cache）

研究用行情只增量更新、从不删除（原子写；美股复权基准变化时整只重下并保留 `.bak-YYYYMMDD`；重下结果不完整时拒绝覆盖；盘中未收盘的美股 bar 不入缓存）：

```bash
P="env -u PYTHONPATH PYTHONDONTWRITEBYTECODE=1 /Users/zhangyun/workspace/nofx/.venv/bin/python -m scripts.backtest.market_cache"
$P us SPY QQQ IWM                       # data/quantjourney/prices/<SYM>.json
$P klines BTCUSDT 1h --start 2019-12-01 # data/volrix/klines/<SYM>_<interval>.json（已有文件时无需 --start）
$P check --cross-check                  # 校验全部缓存；--cross-check 对照纳斯达克 / 币安官方数据
```

## 概率论检验（probability_study / barrier_strategy / live_kelly）

出发点是可选停止定理：价格（扣成本后）若为鞅，任何止盈止损或加减仓规则都没有正期望。结论见 `docs/research/2026-11-01-probability-martingale-study.md`。

| 命令 | 内容 |
|---|---|
| `python -m scripts.backtest.probability_study --out .prob_out/report.md --json .prob_out/report.json [--parts P1,P2,P3]` | P1 方差比（Lo–MacKinlay 稳健 z*）；P2 双障碍命中率与跳空感知期望检验；P3 Kelly 前段估计、后段 Backtrader 每日再平衡实测。统计检验不下单，只有 P3 走 Backtrader |
| `python -m scripts.backtest.barrier_strategy --out .prob_out/barrier.md --json .prob_out/barrier.json` | 由 P2 偏离预声明的 BARRIER_LONG（美股 ETF）与 BARRIER_SHORT（加密 32 币篮子），原生 OCO，同敞口基准，G1–G5 门槛 |
| `python -m scripts.backtest.live_kelly --db data/data.db --out .prob_out/live_kelly.md --json .prob_out/live_kelly.json` | 只读数据库，实盘已平仓交易的 R 值、Kelly、Beta 后验与所需样本量 |

注意：做空的收益不是对数价格变化取反（跌 2s 赚 1−e^(−2s)，涨 1s 亏 e^(s)−1）。用对数价格衡量空头会把 σ²/2 的凸性拖累算成优势，评估空头一律以 Backtrader 仓位收益为准。

## 离线 LLM 决策重放（llmreplay / replay-score）

先用 `cmd/llmreplay` 固定历史提示词样本，再把各组的新开仓交给现有入场/出场适配器（`replay-score` 默认 `--engine nautilus`，历史冻结研究可显式传 `--engine backtrader`）。数据库通过 `file:...?mode=ro` 打开，不启动交易员、不迁移表、不下单。`--trader` 接受完整 id 或唯一名称；日期为 UTC，`since` 含、`until` 不含。

```bash
# 预演：写 sample.json，打印分层权重、补丁命中与输入 token 粗估；绝不调用 LLM
GOCACHE=$PWD/.gocache go run ./cmd/llmreplay \
  --db data/data.db --trader mac-nofx --since 2026-10-01 --until 2026-11-01 \
  --sample 600 --seed 7 --arm baseline --dry-run --out data/evolution/replay/oct

# 三组必须共用 trader / 时间窗 / sample / seed / out；先检查变体补丁
GOCACHE=$PWD/.gocache go run ./cmd/llmreplay \
  --db data/data.db --trader mac-nofx --since 2026-10-01 --until 2026-11-01 \
  --sample 600 --seed 7 --arm variant --variant variant.json --dry-run --out data/evolution/replay/oct

# 实际运行时分别执行以下三组（会产生 LLM 费用；本期验收只运行 dry-run）
go run ./cmd/llmreplay --trader mac-nofx --since 2026-10-01 --until 2026-11-01 \
  --sample 600 --seed 7 --arm baseline --concurrency 3 --out data/evolution/replay/oct
go run ./cmd/llmreplay --trader mac-nofx --since 2026-10-01 --until 2026-11-01 \
  --sample 600 --seed 7 --arm noise --noise-subset 200 --out data/evolution/replay/oct
go run ./cmd/llmreplay --trader mac-nofx --since 2026-10-01 --until 2026-11-01 \
  --sample 600 --seed 7 --arm variant --variant variant.json --out data/evolution/replay/oct

# 完全离线评分，缺 K 线则计数并排除整个配对点
.venv/bin/python -m scripts.backtest replay-score \
  --replay-dir data/evolution/replay/oct --variant no-chase-v1 \
  --track crypto_llm --baseline-version CONFIG_HASH --change-type D \
  --cache data/backtest_cache --horizon 72 --ledger data/evolution/ledger.jsonl
# 只有显式追加 --fetch 才允许调用既有 fetch 下载；两组评分可指定 --arms baseline,variant
```

变体格式：

```json
{
  "id": "no-chase-v1",
  "hypothesis": "等待回踩确认可减少追高亏损",
  "source": "auto-review failure_mode 统计",
  "system_append": "仅在回踩确认后考虑开仓。",
  "system_replace": [{"old": "某段唯一的原文", "new": "替换原文"}],
  "rules_text": "## Review Rules\n- 等待回踩确认。"
}
```

三个补丁字段均可省略。每个 `system_replace.old` 在原系统提示里必须恰好出现一次；重复、缺失或互相覆盖都记 `patch_miss`。`rules_text` 插在独立行 `## Current Positions` / `Current Positions: None` 前，标题缺失也记 miss；全部 miss 拒绝运行。变体以规范化 JSON 内容的 SHA-256 标识，保存为 `variant-<hash>.json`。

样本按原 `decision_json` 是否含开仓分层，各抽一半；稀少层全取后由另一层补足，奇数时开仓层多一条。每点权重为层总体大小/实际抽取数。噪声取混合随机顺序的前 M 条，避免全是开仓层。`sample.json` 固定顺序、权重、提示词哈希和总体信息；续跑沿用已有清单，新历史不会改变它，参数不匹配或原提示词改变会拒绝运行。不同实验使用不同 `--out`。

`results.jsonl` 逐行追加并 fsync，以 `(record_id, arm, variant_hash, model, repeat)` 续跑；基线、噪声的变体哈希为空，可以跨变体复用。模型键含 `ai_models` id 及 provider/URL/模型名称的配置哈希，避免模型配置变更后误用旧缓存。默认模型沿用交易员当前配置（含旧 provider id 的解析路径），`--model` 可覆盖为该用户的模型 id。真实调用复用 `store.AIModel` 的自动解密和 `mcp` provider registry，需要现有 `.env`/环境变量里的加密配置；干跑不读取 API key、不解密、不创建客户端。每个 worker 独享客户端，`--timeout 3m` 限制一次调用，429/5xx 按 `--backoff 1s` 指数退避，最多 `--retries 3`；`--repeat` 默认 0。调用错误允许续跑重试，解析错误和 patch_miss 已完成键不会重复调用。缓存持有进程锁，崩溃残尾只追加哈希恢复标记，不覆盖已写内容。

每行保存时间、组别、开仓列表（方向、订单类型、入场/限价、SL、TP、置信度）、解析决策、原始回复及其哈希、耗时和错误。市价回复未给价格时 `entry_price=0`，实际模拟价由下一根 K 线成交决定。逐项校验拒绝或内核安全回退会记解析失败，不能当成成功的零开仓。解析包装仅新增代码：使用既有逐项解析和批内冲突处理，未知账户/持仓状态取中性值；不补造 gate/anchor，不做线上防追高、规则与账户风控过滤，保留 SL/TP、动作、限价等结构校验。

评分不做历史成交匹配、不合并连续限价信号，也不按模拟持仓阻挡后续决策点；每个历史状态下的开仓都独立研究。默认通过 `exitsim._run_trade_for_engine(..., engine='nautilus')` 调度 **NautilusTrader** 适配器（仅冻结研究传 `--engine backtrader` 走 `backtrader_adapter.run_trade`），只保留决策 SL/TP、完整止盈和时间止损（默认 72h），限价有效期默认 45 分钟；费用/滑点/限价穿价沿用 entry 默认值，可用同名参数覆盖。没有 SL 的开仓不计入并计数；未成交限价贡献 0；没有开仓的决策点贡献 0。缓存须覆盖信号至 horizon（限价再加有效期与 10 分钟退出缓冲），缺失/短缺 K 线或未完成交易会排除整个配对点，避免覆盖不足选择性留下早止盈样本；默认不下载。现有 fetch 的覆盖长度通常足够 72h，设置更长 horizon 时仍可能报告缺失。

配对差为每点 `R_variant − R_baseline`，用分层权重求均值；SE 使用 UTC 日聚类 sandwich（`G/(G−1)` 修正），95% CI 使用正态临界值。按有效配对的 UTC 日排序，前 ceil(日数/2) 天为 dev，其余为 holdout，两半分别报告加权统计。少于两个 UTC 日仍保留均值，但无法估计 SE；合并 z 或任一半均值不可估计时不能 `strong` / `screen_pass`。解析失败率按各组计算，取最大值执行 >10% 门槛，避免其他成功组稀释问题；解析失败、调用失败、patch_miss 均不参与有效配对。补丁命中率 = 1 − 变体组 patch_miss 行数 / 清单记录数，使用指定模型、repeat、变体哈希的缓存行，在排除无效配对前计算。报告还含开仓率、决策一致率（忽略推理文字与注释）、方向翻转、成交开仓加权 avgR 与可用时的 failure_mode 描述性关联。缺少 `trade_journal.failure_mode` 会明确显示不可用，不修改 schema。噪声可省略，但会提示健康检查缺失。

S1 按以下顺序分级，首个命中生效：

- `invalid`：噪声 `|z|≥2`、有效配对不足 100、解析失败率 >10% 或补丁命中率 <80%。
- `fewer_trades`：相对开仓率变化超出 ±50%，`--open-rate-limit` 可调整阈值。基线开仓率为 0 而变体大于 0 时变化视为无穷。
- `strong`：`z≥z_K=Φ⁻¹(1−0.05/(2K))`，且 dev、holdout 的 Δ 均 >0。
- `screen_pass`：`z≥1.0`，且两半 Δ 均 >0。
- `fail`：其余。

评分通过共享 `evolution_ledger.append_event` 追加 S1 行，文件锁保护 K 的读取、判定与 O_APPEND/fsync 写入。`--track`（crypto_llm / us_llm / fq_crypto / fq_us）和 `--baseline-version` 必填；`--change-type` 只接受 A/D，默认 D；`--idea-id` 默认使用变体 id。K 只累计同一 track 的非 invalid S1 评分，含本次与重复评分；其他 track、S2/S3 和 invalid 行不占用预算。invalid 行的 K 为 null，z_K 仍按该 track 下一次有效尝试的 K 计算。账本保留变体、假设、样本哈希、模型、参数及完整汇总，增加 delta/se/z、trade_ratio（变体/基线开仓率，基线为 0 时为 null）、placebo_pct=null、dev_delta、holdout_delta、patch_hit_rate 与 z_K。省略逐点 pairs/noise_pairs 数组以控制账本大小，逐点信息可从原重放清单和缓存重新评分得到。缺少噪声组的评分不会伪造噪声统计。

局限：历史提示词含真实持仓状态，并非反事实账户；今天的模型不等于当时版本；固定 SL/TP/时间止损不重放实盘逐周期持仓管理；单一市场阶段有偏差。screen_pass/strong 仅进入线上配对队列，不直接上线；fewer_trades 归入基线交易频率问题。

### A 类输入字段补丁：`input_inject`

在 `variant.json` 中增加可选字段：

```json
{
  "id": "factor-reference-v1",
  "input_inject": {
    "file": "fields.jsonl",
    "label": "Factor reference",
    "require_all": true
  }
}
```

`file` 相对 `variant.json` 所在目录解析，也可使用绝对路径。JSONL 每行包含一个记录、币种和参考文字；`text` 最多 300 个 Unicode 字符，重复的 `(record_id, symbol)` 或超长文字在加载时拒绝。示例：

```jsonl
{"record_id":123,"symbol":"BTCUSDT","text":"factor_rank=0.85","as_of":"2026-10-01T00:00:00Z"}
{"record_id":123,"symbol":"ETHUSDT","text":"factor_rank=0.60"}
```

每条记录的字段按 symbol 升序组成 `## <label>` 和 `- <symbol>: <text>` 列表，末尾空一行，插在原输入提示词独立行 `## Candidate Coins (` 开头的候选标题之前。已只读检查 2026 年 8–11 月历史样本及最新提示词，均使用此前缀。候选标题不存在时，回退到 `rules_text` 使用的独立行 `## Current Positions` / `Current Positions: None`；两者都不存在则记 `patch_miss`。

补丁顺序固定为 `system_replace` → `system_append` → `rules_text` → `input_inject`，所有输入锚点均从原始提示词查找，插入的文字不会制造新锚点。两种输入补丁都回退到同一持仓标题时，最终顺序是规则、参考字段、持仓标题。`require_all=true` 且该记录没有任何字段行时，错误为 `patch_miss: input_inject 无该记录字段`；false（默认）时不注入，正常计命中。该选项检查记录覆盖，不要求覆盖每个候选币种。`--dry-run` 除总补丁命中数外，还独立报告 `input_inject` 命中/缺失数，允许缺字段的无操作计命中；其他补丁失败不改变此独立计数。

可选 `as_of` 必须为 RFC3339 时间；加载时通过只读数据库逐条核对，晚于对应记录决策时间、记录不存在或时间无效均拒绝，并指出 record_id。此校验覆盖整个字段文件，包括未进入当前交易员、时间窗或抽样的行。**字段生成器负责 point-in-time 正确性：只使用决策时刻已可获得的数据，正确处理发布延迟、修订和窗口截止；省略或通过 `as_of` 检查不能替代这一责任。**

加载后的变体快照在 `input_inject.sha256` 保存字段文件原始字节的 SHA-256，并将其纳入变体哈希及缓存键；每次加载都会重新计算，文件内容（包括空白）改变会使用新的缓存键。

## B 类过滤器增量筛选与影子闸门（incremental_filter）

独立模块运行，不经过 `cli.py`；数据库只读。导出真实平仓交易的扣费 R，按 UTC **入场时间**筛选（`since` 含、`until` 不含），可重复传入 `--trader`：

```bash
python -m scripts.backtest.incremental_filter export-trades \
  --db data/data.db --trader TRADER_ID --since 2026-10-01 --until 2026-11-01 \
  --out .incr_out/trades.jsonl
python -m scripts.backtest.incremental_filter evaluate \
  --trades .incr_out/trades.jsonl --mask mask.jsonl --idea-id no-chase-v1 \
  --hypothesis '开仓时的追高过滤可提高每笔 R' --track crypto_llm --baseline-version CONFIG_HASH \
  --seed 20261103 --placebo-n 2000 --ledger data/evolution/ledger.jsonl
python -m scripts.backtest.incremental_filter shadow \
  --db data/data.db --since 2026-10-01 --horizon 48 --min-n 30
```

掩码每行 `{"trade_id": 123, "drop": true}`，每笔交易均应有一行；缺失不超过 5% 时计错并按保留处理，超过 5% 中止绩效计算、记 `invalid` 并返回非零状态。重复 ID、非布尔 `drop`、无效 R/时间均报错。`evaluate --no-ledger` 只打印预览，K 取当前账本；正常评估在账本锁内计算 K 和判定，并记录两个输入文件的 SHA256。时间排序后前半为 dev、后半为 holdout；被剔除集的 CI 按 UTC 入场周聚类，不足三周不报告 CI。`screen_pass/strong` 仅进入线上配对队列，不直接上线。

`shadow` 可重复指定 `--trader`，默认全选；每个代码与贡献该代码的交易员在同一时间窗内的真实执行 avgR 比较。未指定 `since` 时从所选影子的最早创建时间开始，截止运行时间；空结果、`no_data`、`unfilled` 和无效止损排除并计数，多代码记录分别计入各代码。该分析仅作描述，不写账本、不作判定；影子结果按计划止损止盈先到先算，非大模型逐周期管理的真实离场。

## 提前减仓 0.8R 离线复核 S1

`early_trim_offline_study` 按 `docs/research/2026-11-09-early-trim-offline-s1-prereg.md` 的冻结规格运行。先导出只读数据库快照，再增量下载分钟线，最后离线校验和撮合。

```bash
python -m scripts.backtest.early_trim_offline_study export \
  --db data/data.db --out data/llm_trim_offline/export
python -m scripts.backtest.early_trim_offline_study fetch \
  --trades data/llm_trim_offline/export/trades.jsonl \
  --klines-dir data/llm_trim_offline/kl1m --sleep 0.3
python -m scripts.backtest.early_trim_offline_study run \
  --trades data/llm_trim_offline/export/trades.jsonl \
  --klines-dir data/llm_trim_offline/kl1m --out data/llm_trim_offline/results
```

`export` 核对模拟盘策略更新时间和档位，写交易 SHA256 与策略元数据。`fetch` 复用 `market_cache.fetch_binance_klines`，保留缓存行，完整文件跳过。`run` 校验预注册 SHA、manifest、分钟覆盖、入场价和机制一致率，写 `results.json` 与中文 `report.md`；校验失败仍写报告并返回 1。撮合使用 Backtrader 原生 Market 订单及 cheat-on-close，逐笔核对算术参考，净 R 差上限为 `1e-9`。

`run --write-ledger [PATH]` 追加 S1 记录，省略 PATH 时使用 `data/evolution/ledger.jsonl`。默认仅生成报告。判定固定 K=2、z≥2.241；有效结果追加时核对账本实际 K=2，invalid 按账本惯例不计 K，另记 `preregistered_K=2`。缺少 `export_meta.json` 时使用预注册固定机制时间和档位，结果注明来源。补充约定、描述项口径及预先承认的局限均写入报告。

## 资金费 carry 离线 S1

`crypto_carry_study` 执行 `docs/research/2026-11-09-crypto-funding-carry-s1-prereg.md` 的冻结规格。

```bash
python -m scripts.backtest.crypto_carry_study fetch --data-dir data/carry --sleep 0.3
python -m scripts.backtest.crypto_carry_study run --data-dir data/carry \
  --panel-daily data/factor_mining/crypto/daily --out data/carry_results
python -m unittest scripts.backtest.tests.test_crypto_carry_study -v
```

`fetch` 通过默认代理增量补齐六个币的结算历史及两腿日线，保留旧行并写 manifest，日线只收录完整 UTC 日。`run` 离线校验预注册 SHA、manifest、覆盖率、4h/8h 分段结算周期和面板收盘价，使用 Backtrader 双数据源撮合，逐日核对独立算术参考及收益拆分。输出 `results.json` 和中文 `report.md`，校验失败也输出报告并返回 1。强平时刻、现货强平价格、容许缺日的处理等补充约定写入报告。

`run --write-ledger [PATH]` 可追加 `crypto_carry` 的 S1/E 记录，省略 PATH 时使用 `data/evolution/ledger.jsonl`。有效记录要求实际 K=1，invalid 不计 K。主检验、日期、门槛和判定固定，描述项单独列出，正式研究按预注册只执行一次。

## DVOL 波动预测离线 S1

`dvol_vol_forecast_study` 执行 `docs/research/2026-11-10-dvol-vol-forecast-s1-prereg.md`，分别比较 BTC、ETH 的 HAR 与 HAR 加 DVOL 方差预测。

```bash
python -m scripts.backtest.dvol_vol_forecast_study fetch --data-dir data/dvol --sleep 0.5
python -m scripts.backtest.dvol_vol_forecast_study run \
  --dvol-dir data/dvol --carry-dir data/carry --out data/dvol_results
python -m unittest scripts.backtest.tests.test_dvol_vol_forecast_study -v
```

`fetch` 通过默认代理按最多 900 日时间窗增量补齐完整 UTC 日线，保留旧行并记录 manifest。出现 continuation 时细分时间窗。`run` 离线校验预注册 SHA、两类输入的 manifest、覆盖率和 DVOL 范围，使用 NumPy OLS。每月 1 日 m 仅用 t+7<m 的训练样本，整月共用系数。输出 `results.json` 和中文 `report.md`，包含逐日变量、剔除计数、训练截止、预测与描述项。数据无效时仍输出报告并返回 1。补充口径见报告，正式研究按预注册只执行一次。

## DVOL 仓位缩放离线 S1

`dvol_sizing_study` 按 `docs/research/2026-11-10-dvol-sizing-s1-prereg.md` 运行，仅提供离线 `run`。

```bash
python -m scripts.backtest.dvol_sizing_study run \
  --dvol-dir data/dvol --carry-dir data/carry \
  --trades data/llm_trim_offline/export_v1/trades.jsonl --out data/dvol_sizing_results
python -m unittest scripts.backtest.tests.test_dvol_sizing_study -v
```

脚本核对九个冻结输入 SHA256、两个 manifest、覆盖率和取值，校准 B/C 的月度残差方差，比较 U/T/B/C 的同敞口风险。输出逐日缩放、月度系数与 s²、中文报告及描述性 LLM 交易叠加。哈希不符拒绝运行，数据校验失败输出 `invalid` 并返回 1。`--write-ledger [PATH]` 可选追加 `crypto_llm` S1/C，省略 PATH 使用 `data/evolution/ledger.jsonl`，有效结果要求实际 K=3。正式研究按预注册只运行一次，补充口径见报告。

## 币种相关性状态缩放离线 S1

`corr_state_scaler_study` 按 `docs/research/2026-11-10-corr-state-scaler-s1-prereg.md` 执行冻结的离线研究。

```bash
python -m scripts.backtest.corr_state_scaler_study run \
  --data-dir data/factor_mining/crypto_full \
  --trades data/llm_trim_offline/export_v1/trades.jsonl --out data/corr_state_results
python -m unittest scripts.backtest.tests.test_corr_state_scaler_study -v
```

脚本校验 manifest、validation、按文件名拼接的 685 个日线文件及交易 JSONL 的冻结哈希，分别构建 TOP10、TOP20、TOP50 时点组合。比较 HAR 与加入相关性状态的月度校准预测和只减不加的仓位缩放，输出 `results.json` 与中文 `report.md`，包括无目标尾端预测及 TOP20 的 LLM 交易叠加。数据校验失败保留诊断并返回 1。`--write-ledger [PATH]` 可选追加 `crypto_llm` S1/C，默认账本为 `data/evolution/ledger.jsonl`，非 invalid 结果要求实际 K=4。

预注册同时要求 TOP10 与至少 15 个可用相关性成员，故 TOP10 无有效特征，R3 必定不通过。脚本严格保留该约束并报告空样本。正式研究只运行一次，补充约定见报告。

## 研究风控、归因与基线快照工具

| 模块 | 职责与主要入口 |
|---|---|
| `scripts/backtest/quant_breaker.py` | 5 项对抗证伪测试（LOSO、参数悬崖、最差窗口、成本扫描 +0/3/5/10 bps、+1 bar 延迟），`compute_data_sha256` 数据指纹，以及带 `fcntl.flock` 锁的单次留出集网关 `SealedEvalGateway`；也提供夜间 CLI `--root ... --out-json ...` |
| `scripts/backtest/live_markout_attribution.py` | 只读实盘成交归因：决策参考价→成交价有符号滑点（bps）、严格因果 `ASOF` 多周期 markout（日线 `+1d`/`+5d`，传 `--intraday` 含 `+1h`/`+4h`/`+24h`）、手续费证据分级（`exchange_reported` / `explicit_zero` / `missing`） |
| `scripts/backtest/baseline_pin.py` | 纯标准库不可变 JSON 基线快照工具：`pin_json_snapshot(src_path, dst_dir)` 复制原字节为 `<stem>-<sha256[:12]>.json` 并校验 SHA-256（拒绝覆盖内容漂移的同名快照）；`load_pinned_json(path, expected_sha256)` 强制验证完整 64 位 SHA-256，漂移即抛错 |
