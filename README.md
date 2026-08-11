# 量化分析 + 模拟交易系统 v4.0

> 42模块 | 8010行 | Python 3.11 | A股主板

---

## 一、快速上手（5分钟）

```bash
# 1. 安装依赖
pip install pandas numpy scipy scikit-learn xgboost lightgbm matplotlib

# 2. 初始化数据库
python -c "from quant.data_engine import init_db; init_db()"

# 3. 分析一只股票
python -c "from quant.analyze_full import analyze; analyze('001308')"

# 4. 运行模拟交易（需先有market.db数据）
python quant/auto_trader.py

# 5. 查看复盘报告
python quant/review.py
```

---

## 二、架构总览

```
┌─────────────────────────────────────────────────────────────┐
│                      数据层                                  │
│  data_engine.py (SQLite 5205只日线) + _sina_quote (实时行情) │
└──────────────────────────┬──────────────────────────────────┘
                           ↓
┌─────────────────────────────────────────────────────────────┐
│                      分析层                                  │
│  analyze_full.py → _calc_indicators (8指标)                  │
│  score.py → compute_score (技术+消息统一评分)                │
│  news.py → multi_channel_news (5渠道并行)                    │
│  patterns.py / chip.py / predict.py                          │
└──────────────────────────┬──────────────────────────────────┘
                           ↓
┌─────────────────────────────────────────────────────────────┐
│                      执行层                                  │
│  auto_trader.py → 扫描→评分→信号→执行                       │
│  paper_engine.py → 订单/仓位/风控/基准                      │
│  review.py → 复盘报告                                       │
└─────────────────────────────────────────────────────────────┘
```

---

## 三、核心模块速查

### 3.1 数据引擎 `data_engine.py`

| 函数 | 用途 | 示例 |
|------|------|------|
| `init_db()` | 建表(market.db) | 首次运行 |
| `load_daily(symbols, start_date)` | 加载日K线 | `load_daily(['001308'], '20240101')` |
| `get_stock_list()` | 获取全A股列表 | 返回DataFrame |
| `get_db_stats()` | 数据库统计 | 行数/日期范围 |

**重要**: 数据存储在 `quant/data/market.db`（846MB），表结构：
```sql
CREATE TABLE daily (symbol TEXT, date TEXT, open/high/low/close/volume/amount REAL);
CREATE TABLE stock_list (symbol TEXT PRIMARY KEY, name TEXT);
```

### 3.2 技术指标 `analyze_full.py`

```python
from quant.analyze_full import _sina_quote, _calc_indicators

q = _sina_quote('001308')   # 实时行情
# → {name, price, open, high, low, volume, date, time, freshness_note}

ind = _calc_indicators(cls, hi, lo, vol, current_price)
# → {ma5, ma10, ma20, ma30, ma60, macd_val, macd_signal,
#    rsi, k_now, d_now, j_now, atr14, chg_5d,
#    bb_lower, bb_mid, bb_upper, bb_pos, bb_warning, vol_ratio}
```

**指标参数**: MACD(12,26,9)、RSI(14)、KDJ(9,3,3)、BB(20,2σ)、ATR(14)

**量比公式**: `当日成交量 / 前5日均量`（A股标准定义，v4.0修正）

### 3.3 统一评分 `score.py`

```python
from quant.score import compute_score, quick_news_scan

# 纯技术评分
s = compute_score(ind, current_price)
# → {score, trend_score, risk_penalty, volume_bonus, quality_bonus,
#    news_bonus, ma_count, macd_golden, rsi, j, chg_5d}

# 技术+消息评分
news = quick_news_scan(['001308', '600519'], max_stocks=25)
s2 = compute_score(ind, price, news_sentiment=news.get('001308'))
```

**评分公式**:
```
score = trend_score - risk_penalty + volume_bonus + quality_bonus + news_bonus
      = 均线多头×8 + 5日动量×2 + MACD金叉×12
        - abs(RSI-50)×0.3 - J值超买惩罚
        + 量价奖励(-5/0/+5) + 基本面溢价(-5~+15) + 消息面(-15~+10)
```

**评分含义**: ≥70买入、50-69轻仓、30-49观望、<30回避

### 3.4 消息面 `news.py` + `score.py`

5个数据源，4线程并行请求：

| 函数 | 来源 | 速度 | 可靠性 |
|------|------|:--:|:--:|
| `fetch_official_announcements()` | 深交所公告API | 0.1s | ★最高 |
| `fetch_company_website_news()` | 公司官网 | 0.9s | ▲高 |
| `fetch_wechat_articles()` | 搜狗微信 | 0.4~5s | ◆中 |
| `fetch_news()` | 东方财富股吧 | 0.2s | ?参考 |
| `_fetch_wiki()` | Wikipedia(需代理) | 11.7s | 🌐补充 |

```python
# 并行获取所有消息
from quant.news import multi_channel_news
text = multi_channel_news('001308')  # 返回格式化文本

# Wikipedia需要Clash代理(127.0.0.1:7890)
# 自动启动/关闭代理，用完强制清理系统代理设置
```

**情感分析 v3.0**: 加权词典(1-5级) + 否定词检测 + 标题加权 + 置信度过滤
**微信健康检查**: 连续3次超时自动跳过后续扫描

### 3.5 模拟交易引擎 `paper_engine.py`

```python
from quant.paper_engine import PaperEngine, Benchmark

engine = PaperEngine()           # 默认初始资金50000
engine.reset()                   # 重置账户

# 交易
engine.buy('001308', '康冠科技', 100, 19.0, score=61,
           reasons=['MACD金叉', '站上4/5均线'])
engine.sell('001308', 100, 20.0, reason='止盈')

# 仓位算法
shares = engine.equal_weight_position(price)  # 等权重，≤25%
shares = engine.kelly_position(price, 0.55, 0.05, 0.03)  # 凯利公式

# 风控
engine.check_stops(prices)       # 止损-8% / 止盈+15%
engine.snapshot(date_str=None)   # 日终快照
engine.snapshot(date_str='2026-08-10')  # 历史回放

# 查询
engine.summary()                 # 账户摘要
engine.sharpe_ratio              # 夏普比率(Rf=2%)
engine.max_drawdown              # 最大回撤(%)
engine.win_rate                  # 胜率(%)
engine.total_return_pct          # 累计收益率(%)

# 基准
benchmark = Benchmark()
benchmark.update()               # 获取沪深300点位
benchmark.latest                 # 最新点位
```

**关键常量** (在 `paper_engine.py` 顶部):
```python
INITIAL_CAPITAL = 50_000     # 初始资金
MAX_POSITION_PCT = 0.25      # 单票上限
MAX_POSITIONS = 5            # 最大持仓数
MAX_DAILY_LOSS_PCT = 0.03    # 日亏损熔断
MAX_DRAWDOWN_PCT = 0.15      # 总回撤熔断
RISK_FREE_RATE = 0.02        # 无风险利率(夏普计算用)
```

### 3.6 自动交易 `auto_trader.py`

```python
from quant.auto_trader import AutoTrader

trader = AutoTrader(watchlist=['001308', '600519', ...])

# 分步执行
signals = trader.generate_signals()   # 扫描评分→信号
executed = trader.execute_signals(signals)  # 执行交易
result = trader.daily_run()           # 一键日常

# 复盘
print(trader.review())
```

**决策管线**:
```
扫描自选池 → 技术评分 → TOP20消息面 → 最终评分
    → ≥60买入 / <35卖出 → 等权重执行 → 快照记录
```

### 3.7 策略回测 `strategies.py`

6个策略，每个独立可调用：

| 函数 | 策略 | 参数 |
|------|------|------|
| `grid_strategy(df)` | 网格交易 | grid_num=10 |
| `turtle_strategy(df)` | 海龟交易 | entry=20, exit=10 |
| `momentum_reversal_strategy(df)` | 动量反转 | lookback=20, hold=5 |
| `bollinger_breakout(df)` | 布林突破 | period=20, std=2.0 |
| `mean_reversion(df)` | 均值回归 | lookback=20, threshold=1.8 |
| `rsi_timing(df)` | RSI择时 | period=14, 30/70 |

```python
from quant.strategies import strategy_report
sr = strategy_report(df)
# 返回6个策略的收益/信号/过拟合警告
# 含 _data_warning (数据<250天) 和 _overfit_aggregate (≥2策略过拟合)
```

**回测设定**: 起始资金300k，佣金0.025%，印花税0.05%(卖)，滑点0.1%

### 3.8 交易日历 `trading_calendar.py`

```python
from quant.trading_calendar import is_trading_day, trading_status, get_data_freshness_note

is_trading_day()           # → (True/False, 原因)
trading_status()           # → {status, is_trading, session, data_freshness}
get_data_freshness_note()  # → 休市/盘前/已收盘 说明
```

**2026节假日**: 已内置元旦/春节/清明/劳动/端午/中秋/国庆

### 3.9 其他模块

| 模块 | 用途 |
|------|------|
| `patterns.py` | K线形态(W底/头肩顶/三角形)，W底必须颈线突破才确认 |
| `chip.py` | 筹码分布(获利盘/套牢盘/集中度) |
| `retail_guard.py` | 散户保护(signal_conflict/quality_filter/pattern_risk_check) |
| `predict.py` | XGBoost 31因子预测 |
| `predict_helper.py` | 短周期预测(R²分级，<0.1抑制输出) |
| `risk_manager.py` | 风控(凯利/ATR止损/移动止盈/日亏损限额) |
| `trading_calendar.py` | A股交易日历+交易时段判断 |
| `watchlist.py` | 自选股管理+多股对比(compare_stocks) |
| `review.py` | 复盘报告(收益曲线/信号质量/归因) |

---

## 四、选股池管理

自选池存储在 `quant/data/paper_trading/watchlist.json`：
```json
{"symbols": ["000001","000002",...], "count": 2180}
```

**当前配置**: 沪主板+深主板非ST，共2180只，等距覆盖
**生成方法**: `python quant/setup.py`

---

## 五、定时任务

| ID | 名称 | 时间 | 功能 |
|------|------|:--:|------|
| `a36208449dd9` | 早盘交易执行 | 9:31 | 昨收评分+今开执行 |
| `26770dfd6dd7` | 收盘复盘报告 | 15:00 | 更新市值+止损止盈+复盘 |

---

## 六、测试

```bash
# 5轮验收测试(牛市/熊市/震荡/随机/边界)
python quant/scripts/acceptance_test.py

# 10日历史回放
python quant/scripts/sim_10days.py

# 公式验证
python -c "
from quant.analyze_full import _calc_indicators
from quant.data_engine import load_daily
df=load_daily(symbols=['001308'],start_date='20240101')
ind=_calc_indicators(df['close'],df['high'],df['low'],df['volume'],df['close'].iloc[-1])
print(f'RSI={ind[\"rsi\"]} MACD={ind[\"macd_val\"]:.4f} 量比={ind[\"vol_ratio\"]:.2f}')
"
```

---

## 七、常见坑

| 问题 | 解决 |
|------|------|
| `market.db` 为空 | 用akshare下载或从其他机器拷贝 |
| Sina指数行情失败 | 指数用 `s_sh000001` 格式，个股用 `sh/sz` 前缀 |
| 微信/股吧不稳定 | 并行架构下自动降级，不影响核心功能 |
| Wikipedia需要代理 | Clash在 `127.0.0.1:7890`，用完必须关系统代理 |
| 量比显示不对 | v4.0已修正为 `当日量/5日均量` |
| 评分不一致 | 全系统统一用 `score.py` 的 `compute_score()` |
| 策略收益虚高 | 仓位限制25%已解决大部分过拟合 |

---

## 八、依赖

```
pandas>=3.0   numpy>=2.0    scipy>=1.17
scikit-learn  xgboost>=3.0  lightgbm>=4.0
matplotlib    akshare (仅数据下载时需要)
```

---

## 九、关键函数签名速查

```python
# 行情
_sina_quote(symbol: str) -> dict

# 指标
_calc_indicators(close, high, low, volume, current_price) -> dict

# 评分
compute_score(indicators: dict, current_price: float,
              news_sentiment: dict = None) -> dict
quick_news_scan(symbols: list, max_stocks: int = 25) -> dict

# 消息
multi_channel_news(symbol: str) -> str
fetch_official_announcements(symbol: str) -> dict

# 交易
PaperEngine().buy(symbol, name, shares, price, score, reasons, indicators) -> dict
PaperEngine().sell(symbol, shares, price, reason) -> dict
PaperEngine().equal_weight_position(price: float) -> int
PaperEngine().snapshot(benchmark_value=None, date_str=None)

# 策略
strategy_report(df: pd.DataFrame) -> dict
grid_strategy(df) / turtle_strategy(df) / bollinger_breakout(df) / ...

# 日期
is_trading_day(date=None) -> (bool, str)
trading_status(now=None) -> dict

# 形态
pattern_summary(df: pd.DataFrame) -> str
chip_analysis(df: pd.DataFrame) -> dict

# 复盘
PerformanceReview().full_report() -> str
AutoTrader(watchlist).daily_run() -> dict
```
