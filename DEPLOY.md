# Hermes Quant 模拟交易系统 v3.0 — 部署与功能文档

## 〇、部署前配置（必须修改）

```bash
# === 以下变量由部署者根据实际环境填写 ===

# 项目根目录
export QUANT_ROOT=/path/to/Hermes-Projects   # 例如 /data/hermes-projects

# Python 虚拟环境（需预装 numpy/pandas/scipy/statsmodels/yfinance/sklearn/xgboost）
export QUANT_PYTHON=/path/to/venv/bin/python  # 例如 /opt/venv/bin/python

# 代理工具路径 + 端口（用于 Yahoo Finance / Wikipedia 访问）
# 如果你的服务器能直连外网，设为空即可跳过代理
export CLASH_PORT=7890                        # 代理端口，无代理则留空
export CLASH_BIN=/path/to/clash               # Clash 可执行文件路径
```

**部署者需要做的事**：
1. 配好上面 3 个路径 + 代理端口
2. 确保 `$QUANT_ROOT/quant/data/market.db` 存在（1145MB SQLite 数据库）
3. 安装 Python 依赖：`$QUANT_PYTHON -m pip install numpy pandas scipy statsmodels yfinance scikit-learn xgboost matplotlib`
4. 运行验收测试确认环境正常

## 一、系统概览

| 参数 | 值 |
|------|------|
| 定位 | A股全栈量化分析 + 模拟交易 + 自适应学习 |
| 数据源 | 新浪财经（直连）+ 腾讯财经（直连）+ Yahoo Finance（需代理） |
| 代理策略 | 自动管理，用时开启、用后关闭、嵌套安全 |
| 模型 | 6 个数学模型 + 107 因子 + XGBoost/LightGBM 预测 |
| 评分 | ~57-62/70（对标同花顺 iFinD 机器报告 ≈55） |
| 风控 | 9 层 |
| 自适应 | 滚动胜率→动态阈值+熔断+凯利仓位 |
| 部署 | Python 3.11+ / SQLite / 无外部数据库 |
| 兼容 | Linux / macOS / Windows |

## 二、目录结构（相对 $QUANT_ROOT）

```
quant/
├── analyze_full.py             # 新浪行情 + 技术指标（MA/MACD/RSI/KDJ/ADX/Aroon/布林）
├── score.py                    # 评分引擎（IC加权+EPS惩罚+MACD金叉保底20+KDJ超卖保底15+信号共振保底30）
├── factor_factory.py           # 107因子工厂（IC显著性+行业中性化+dist_52w回退）
├── financial.py                # 财务数据（腾讯PE/PB/ROE/营收/利润/趋势/行业对标 + Yahoo分析师/BS/PE分位）
├── models.py                   # 6模型：GARCH(1,1) + MC 5000路径 + Kalman滤波 + 因子分解 + 协整检验 + Beta/Alpha
├── metrics.py                  # 增强指标：成交量250日分位/MA60金叉5日胜率/PB分位/催化剂
├── advanced.py                 # 市场状态识别(牛/熊/震荡) + IC加权多因子 + 压力测试(σ+历史情景)
├── adaptation.py               # 自适应学习层：滚动胜率→动态阈值+连亏熔断+凯利仓位+IC每周滚动
├── auto_trader.py              # 自动交易决策引擎（scan→signal→execute→review完整管线）
├── paper_engine.py             # 模拟交易引擎（T+1批次追踪/限价单/风险平价/移动止损/涨跌停保护）
├── proxy_manager.py            # 代理管理（可重入上下文管理器，嵌套只开关一次）
├── review.py                   # 复盘分析（收益曲线/回撤/信号质量/决策归因）
├── news.py                     # 5渠道并发消息面（公告/官网/微信/股吧/Wikipedia）
├── chip.py                     # 筹码分布（获利盘/套牢盘/成本集中度）
├── predict.py                  # AI预测（XGBoost+LightGBM集成）
├── industry.py                 # 申万31行业分类
├── strategies.py               # 6策略回测（均值回归/趋势/布林带/动量/反转/突破）
├── data_engine.py              # 数据库管理+新浪全量清单拉取
├── data.py                     # 多源数据拉取（新浪+腾讯+行业排名）
├── trading_calendar.py         # 交易日历+交易时段判断
├── patterns.py                 # K线形态识别（W底/头肩顶/三角形等）
├── retail_guard.py             # 散户守护（品质过滤+信号冲突检测+过拟合标注）
├── risk_manager.py             # 风控模块（VaR/回撤/熔断）
├── backtest_engine.py          # 回测引擎
├── backtest_visual.py          # 回测可视化
├── ensemble.py                 # 模型集成
├── scripts/
│   ├── generate_report.py      # 随机选股分析报告（10段式）
│   ├── acceptance_test.py      # 37项5轮验收测试
│   ├── fast_update.py          # 数据库快速更新（腾讯源+多线程）
│   └── deep_probe.py           # 18项深度质量探查
├── data/
│   ├── market.db               # SQLite（5205只/650万行/1145MB，WAL模式）
│   ├── sw_industry_map.json    # 申万行业映射
│   └── paper_trading/          # 模拟交易状态目录（自动创建）
│       ├── account.json        # 账户快照（现金+持仓+交易记录）
│       └── adaptation.json     # 自适应学习状态（胜率/熔断/IC）
└── DEPLOY.md                   # 本文档
```

## 三、数据库

| 表 | 字段 | 索引 | 说明 |
|------|------|------|------|
| daily | symbol/date/open/high/low/close/volume | (symbol, date) | 2020-06~至今，约650万行 |

- WAL 模式 → 读写并发安全
- 无其他表或外部依赖

## 四、核心模块详解

### 1. 评分公式 `score.py`

```
trend_score  = MA多头+8、MACD金叉+12、5日涨幅+2
risk_penalty = RSI偏离×0.15 + KDJ超买风险
volume_bonus = 量比驱动
quality_bonus= 价格档位（高价+8，低价-5，垃圾-10）
eps_penalty  = eps<0 ? min(eps×30, -5) : 0   # 亏损至少扣5分

保护机制:
  MACD金叉          → floor=20
  KDJ J<-5超卖      → floor=15
  MACD金叉+J<20低位  → floor=30（多信号共振）
```

### 2. 6个数学模型 `models.py`

| # | 模型 | 方法 | 输入 | 输出 |
|:--:|------|------|------|------|
| 1 | GARCH(1,1) | MLE参数估计 | 日收益率序列 | 波动率预测(vol_daily/vol_Nday) |
| 2 | 蒙特卡洛 | 5000条路径 | 现价+波动率+天数 | 触及止损/止盈概率, 预期收益, VaR |
| 3 | 卡尔曼滤波 | 局部线性趋势 | 价格序列 | 滤波价格, 偏差%, 斜率, 信号判断 |
| 4 | 因子分解 | IC加权z-score | 107因子+评分 | Top因子归属+贡献%+方向 |
| 5 | 协整检验 | Engle-Granger+ADF | 两只股票价格 | 是否协整, 对冲比率, 半衰期, 交易信号 |
| 6 | Beta/Alpha | OLS回归分解 | 股票收益+基准收益 | Beta系统性, Alpha超额, R², IR |

### 3. 自适应学习层 `adaptation.py`

- **滚动胜率**：每笔SELL后自动更新最近20笔胜率，持久化到 `adaptation.json`
- **连亏熔断**：连亏≥3笔 → 暂停交易(buy_thresh=999)；连赢≥2笔 → 自动恢复
- **动态阈值**：WR=30%→买入阈值+4（更难买），WR=70%→买入阈值-4（更容易买）
- **凯利仓位**：f*=(p×b-q)/b → 5%-25%之间动态缩放
- **IC滚动**：每7天自动触发因子IC重新计算

### 4. 交易决策引擎 `auto_trader.py`

```
scan_stock(symbol):
  输入: 股票代码
  输出: {
    score, trend_score, risk_penalty, eps_penalty,
    gates_ok, gate_reasons, gate_penalties,
    regime, regime_conf,
    indicators: {ma5,ma10,ma20,ma60,macd,rsi,j,adx,chg_5d},
    reasons: [决策理由列表],
    models: {garch, mc, kalman, factor_decomp, cointest},
    catalysts, risks, vol_pct, pb_pct, vol_annual
  }

generate_signals():
  市场状态阈值: 牛55/25  熊70/35  震荡60/30
  休眠保护: 0交易→买阈值-10, 卖-5
  自适应: 胜率驱动阈值调整+熔断检查
  输出: [{action:BUY|SELL|HOLD_WEAK, symbol, score, effective_score, reasons}]

execute_signals(signals):
  先卖后买
  仓位: 市场状态系数 × 凯利缩放
  动态止损: GARCH波动率×2.5 或 默认-7%
```

### 5. 模拟交易引擎 `paper_engine.py`

| 功能 | 参数 |
|------|------|
| 初始资金 | 50,000 |
| 单票上限 | 25%（基于总资产） |
| 最大持仓 | 5 只 |
| T+1 | 今日买入锁仓，FIFO先入先出 |
| 止损 | -8%固定 + 移动止损(峰值回撤5%) |
| 止盈 | +15% |
| 日熔断 | -3% |
| 总回撤熔断 | -15% |
| 手续费 | 买0.025% / 卖0.075%（含印花税） |
| 涨跌停 | 主板±10%，科创板/创业板±20% |
| 最低单位 | 100 股 |

### 6. 代理管理 `proxy_manager.py`

- **ProxyGuard**：可重入上下文管理器
  - 嵌套调用时只有最外层负责启动/关闭
  - 进入时检查端口→未开则启动进程+等待就绪
  - 退出时最外层强制杀进程+验证端口已关闭+清除系统代理
- **CLASH_BIN**：支持自定义代理路径
- **CLASH_PORT**：支持自定义代理端口
- 无代理时：ProxyGuard 静默跳过，不影响功能

## 五、风控体系（9层）

```
买入决策流:
  ├─ ① 交易日+交易时段           # trading_calendar
  ├─ ② PB<0.2 破产风险           # 唯一硬拦截
  ├─ ③ PE>200 扣10分             # 软分
  ├─ ④ 成交量分位<10% 扣8分       # 软分
  ├─ ⑤ 压力测试2σ<-30% 扣5分      # 软分
  ├─ ⑥ EPS亏损扣分                # score.py内置
  ├─ ⑦ 涨跌停±10/20%             # paper_engine
  ├─ ⑧ 单票≤25% / ≤5只           # paper_engine
  └─ ⑨ T+1批次隔离               # paper_engine
```

## 六、启动验证

```bash
# 1. 环境变量
export QUANT_ROOT=/path/to/Hermes-Projects
export QUANT_PYTHON=/path/to/venv/bin/python
export PYTHONPATH=$QUANT_ROOT

# 2. 验收测试（37项，必须全通过）
cd $QUANT_ROOT
$QUANT_PYTHON quant/scripts/acceptance_test.py

# 3. 生成一份报告确认数据正常
$QUANT_PYTHON quant/scripts/generate_report.py

# 4. 测试交易管线
$QUANT_PYTHON -c "
import sys; sys.path.insert(0, '$QUANT_ROOT')
from quant.auto_trader import AutoTrader
trader = AutoTrader(watchlist=['600519'])
r = trader.scan_stock('600519')
print('OK' if 'models' in r else 'FAIL')
"
```

## 七、注意事项

1. **代理**：Sina/腾讯直接访问中国CDN，不走代理。Yahoo/Wiki 才通过 ProxyGuard 自动管理代理。
2. **交易日历**：非交易日自动拒绝所有交易请求。
3. **T+1**：今日买入的股票锁定到下一个交易日才能卖出，FIFO 批次追踪。
4. **Python**：必须用预装了依赖的虚拟环境 Python。
5. **数据库**：`market.db` 首次部署需运行 `fast_update.py` 全量拉取（约2分钟）。
6. **adaptation.json**：每笔卖出后自动更新，连亏3笔熔断。如需人工解除熔断，删除 `adaptation.json` 中 `"paused": true` 即可。
7. **路径**：所有代码使用 `os.path.dirname(os.path.abspath(__file__))` 获取相对路径，无硬编码路径依赖。
8. **Cron**：如果需要定时运行（早盘9:31/收盘15:00/数据更新15:05），通过 Hermes Agent 的 `cronjob` 工具配置，job ID 见原部署环境。
