# 模拟交易系统 — 当前任务与指令

## 一、系统状态

| 科目 | 当前值 |
|------|------|
| 日期 | 2026-08-09（周六，非交易日） |
| 下一交易日 | **2026-08-10 周一** |
| 账户现金 | ¥50,000 |
| 持仓 | 0 只（空仓） |
| 历史交易 | 0 笔（从未实盘交易） |
| adaptation.json | 含测试数据，**部署后请重置**（见下方） |

## 二、选股逻辑（重要——不是盲取前 N 只）

```
全量自选池（~2180只）
  │
  ├─ ① 拉取热门行业 Top 15（Sina API，秒级）
  │     板块涨跌幅越大 → 板块内股票权重越高
  │
  ├─ ② 秒级预筛打分（每只 < 1ms）
  │     quick_score = 量比×10 + 涨幅绝对值×0.3
  │                 + 价格档位（>10¥加1分, <3¥减1分）
  │                 + 热门板块加成（板块涨3%→+1.5分，最多+15分）
  │
  └─ ③ 只对 Top 60 做完整深度扫描
        含: 107因子 + 6模型(GARCH/MC/Kalman/因子/协整/Beta)
            + Yahoo分析师 + PE/BS/PE分位 + 压力测试 + 风控9层
```

## 三、定时任务（Cron）

这 3 个任务需要在部署环境的 AI Agent 中配置，周一至周五自动运行：

### 任务 1：早盘交易执行
- **时间**：每个交易日 **9:31**
- **动作**：预筛→深扫→信号→执行
- **实现**：

```python
import sys; sys.path.insert(0, '$QUANT_ROOT')
from quant.auto_trader import AutoTrader
import json

with open('$QUANT_ROOT/quant/data/paper_trading/watchlist.json') as f:
    watchlist = json.load(f)

trader = AutoTrader(watchlist=watchlist)
result = trader.daily_run()  # 内部自动: 热门板块→预筛→Top60深扫→信号→执行

print(f"日期: {result['date']}")
print(f"信号数: {result['signals']}")
print(f"执行数: {result['executed']}")
print(f"止损触发: {result['stops_triggered']}")
print(f"仓位系数: {result.get('position_mult', 1.0)}")
print(trader.review())
```

### 任务 2：收盘复盘报告
- **时间**：每个交易日 **15:00**
- **动作**：更新市价→检查止盈止损→消息面扫描→快照

```python
import sys; sys.path.insert(0, '$QUANT_ROOT')
from quant.paper_engine import PaperEngine
from quant.analyze_full import _sina_quote
from quant.news import multi_channel_news
from quant.proxy_manager import ProxyGuard

engine = PaperEngine()
prices = {}
for sym in list(engine.positions.keys()):
    q = _sina_quote(sym)
    if 'error' not in q:
        prices[sym] = q['price']
engine.update_prices(prices)
stops = engine.check_stops(prices)  # 固定-8% + 移动止损(峰值回撤5%)
engine.snapshot()
summary = engine.summary()

print("=== 收盘复盘 ===")
for k, v in summary.items():
    print(f"  {k}: {v}")
print(f"  止盈止损触发: {len(stops)}")
for s in stops:
    print(f"  {s.get('type','?')} {s['symbol']}")

# 消息面跟踪（内部自动管理代理）
with ProxyGuard():
    for sym in engine.positions:
        news = multi_channel_news(sym)
        print(f"\n  {sym} 消息面:")
        print(news[:300])
```

### 任务 3：数据库更新 + 周期性优化
- **时间**：每个交易日 **15:05**
- **实现**：
```bash
cd $QUANT_ROOT
$QUANT_PYTHON quant/scripts/fast_update.py

# 7天一次: 因子IC重算 + XGBoost滚动重训（内部有时间间隔校验）
$QUANT_PYTHON -c "
import sys; sys.path.insert(0, '$QUANT_ROOT')
from quant.adaptation import refit_xgboost, check_ic_update

# 因子IC每周更新
if check_ic_update():
    print('IC weights updated')

# XGBoost每周重训（内部7天间隔保护）
r = refit_xgboost(n_samples=300, retrain_every_days=7)
print(f'XGBoost: {r.get(\"status\")} samples={r.get(\"n_samples\")} acc={r.get(\"test_accuracy\",\"?\")}')
"
```

## 四、风控体系（9层）

```
① 交易日+交易时段           # hard gate
② PB<0.2 破产风险            # 唯一硬拦截
③ PE>200 扣10分              # soft penalty
④ 成交量分位<10% 扣8分       # soft penalty
⑤ 压力测试2σ<-30% 扣5分      # soft penalty
⑥ EPS亏损扣分(min 5分)       # score.py 内置
⑦ 涨跌停±10/20%              # paper_engine
⑧ 单票≤25% / ≤5只            # paper_engine
⑨ T+1批次隔离                # paper_engine
```

## 五、自适应学习层（随交易自动进化）

| 机制 | 触发条件 | 效果 |
|------|------|------|
| 滚动胜率 | 每笔SELL后更新 | WR = 最近20笔胜率 → adaptation.json |
| 连亏熔断 | 连亏≥3笔 | paused=True, 停止交易 |
| 连赢恢复 | 连赢≥2笔 | paused=False, 恢复交易 |
| 动态阈值 | WR驱动 30-70% | WR高→降门槛多买, WR低→提门槛少买 |
| 凯利仓位 | f*=(p×b-q)/b | 5%-25% 动态缩放 |
| 移动止损 | 峰值回撤5% | 涨过的利润不吐回去 |
| IC滚动 | 每7天 | 重新计算因子IC权重 |

## 六、数学模型（每次深扫自动运行）

| # | 模型 | 作用 |
|:--:|------|------|
| 1 | GARCH(1,1) | 波动率预测→动态止损 |
| 2 | 蒙特卡洛 5000路径 | 触及止损/止盈概率 |
| 3 | 卡尔曼滤波 | 自适应趋势（比MA滞后小） |
| 4 | 因子分解 IC加权 | 解释评分来源 |
| 5 | 协整检验 | 配对交易信号（需要已有持仓） |
| 6 | Beta/Alpha | 系统风险vs超额收益 |

## 七、部署前检查清单

```
☐ 1. 设置环境变量 QUANT_ROOT / QUANT_PYTHON / CLASH_BIN / CLASH_PORT
☐ 2. 确认 market.db 存在于 $QUANT_ROOT/quant/data/（5205只/1145MB）
☐ 3. 安装依赖: $QUANT_PYTHON -m pip install numpy pandas scipy statsmodels yfinance scikit-learn xgboost
☐ 4. 运行验收: $QUANT_PYTHON quant/scripts/acceptance_test.py → 37/37 通过
☐ 5. 重置自适应状态（重要！当前含测试数据）:
     echo '{"rolling_win_rate":0.5,"consecutive_losses":0,"consecutive_wins":0,"total_trades":0,"recent_pnls":[],"paused":false,"pause_reason":"","ic_window_days":60,"last_ic_update":""}' > $QUANT_ROOT/quant/data/paper_trading/adaptation.json
☐ 6. 确认自选池: $QUANT_ROOT/quant/data/paper_trading/watchlist.json 存在
☐ 7. 配置 3 个定时任务（见上方）
☐ 8. 手动测试: 运行早盘脚本（周六日不会实际成交但会输出信号）
```

## 八、重要提醒

1. **adaptation.json 必须重置**——当前数据是测试时写入的（5笔模拟、WR=40%），部署后清空。
2. **周末不交易**——周六日 Cron 不触发，周一 9:31 是第一笔。
3. **代理**——Sina/腾讯不需要代理（中国CDN直连）。Yahoo/Wiki 通过 `ProxyGuard` 自动开关。代理可重入，嵌套调用只开关一次。
4. **日志**——交易记录在 `account.json`，胜率在 `adaptation.json`。
5. **熔断恢复**——连亏3笔自动暂停。查看 `adaptation.json` 中 `paused` 字段。手动恢复：删文件即可。
6. **选股不盲取**——预筛使用热门板块+量比+涨幅+价格 4维打分，按分排序取Top 60深扫。
