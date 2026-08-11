#!/usr/bin/env python
"""每日收盘复盘脚本 v2.0 — 15:00 cron"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
os.chdir(sys.path[0])

from datetime import datetime
import urllib.request

# 0. 交易日检查
from quant.trading_calendar import trading_status
ts = trading_status()
print(f'📅 {datetime.now().strftime("%Y-%m-%d %H:%M")} 周{["一","二","三","四","五","六","日"][datetime.now().weekday()]}')
print(f'   交易日状态: {ts["status"]} | 交易时段: {ts.get("is_trading", False)}')

# 1. 加载引擎
from quant.paper_engine import PaperEngine, MAX_POSITION_PCT
from quant.analyze_full import _sina_quote

engine = PaperEngine()
holdings = list(engine.positions.keys())

# 2. 获取收盘价
prices = {}
names = {}
for sym in holdings:
    q = _sina_quote(sym)
    if 'error' not in q:
        price = q.get('price', 0) or q.get('prev_close', 0)
        prices[sym] = price
        names[sym] = q.get('name', sym)
    else:
        print(f'  ⚠️ {sym} 行情获取失败')

print(f'\n持仓数: {len(holdings)} | 现金: ¥{engine.cash:,.2f}')

# 3. 止损止盈检查
if prices:
    stops = engine.check_stops(prices)
else:
    stops = []

# 4. 日终快照
benchmark_val = None
try:
    bm_url = 'http://hq.sinajs.cn/list=s_sh000300'
    req = urllib.request.Request(bm_url, headers={'Referer': 'http://finance.sina.com.cn'})
    with urllib.request.urlopen(req, timeout=5) as resp:
        bm_data = resp.read().decode('gbk')
        bm_parts = bm_data.split(',')
        if len(bm_parts) > 1 and bm_parts[1]:
            benchmark_val = float(bm_parts[1])
except Exception:
    pass

engine.snapshot(benchmark_value=benchmark_val)

# 5. 消息面扫描
news_results = {}
if holdings:
    try:
        from quant.score import quick_news_scan
        nq = quick_news_scan(holdings[:10], max_stocks=min(10, len(holdings)))
        if nq:
            news_results = nq
    except Exception as e:
        print(f'  消息面批量扫描异常: {e}')

# ===== 输出报告 =====
today_str = datetime.now().strftime('%Y-%m-%d')
today_trades = [t for t in engine.trades if t.date.startswith(today_str)]

print()
print('=' * 60)
print('  📊 每日复盘报告 — ' + datetime.now().strftime("%Y-%m-%d %H:%M"))
print('=' * 60)

# 账户总览
summary = engine.summary()
print()
print('  ┌─────────── 账户总览 ───────────┐')
for k, v in summary.items():
    print(f'  │ {k}: {v}')
print('  └────────────────────────────────┘')

# 今日交易
if today_trades:
    print()
    print('  【今日交易】')
    for t in today_trades:
        emoji = '🟢' if t.action == 'BUY' else '🔴'
        print(f'  {emoji} {t.date} {t.action} {t.name}({t.symbol}) {t.shares}股 @{t.price:.2f}')
else:
    print()
    print('  【今日交易】无')

# 止盈止损触发
if stops:
    print()
    print('  【止损止盈触发】')
    for s in stops:
        if 'error' not in s:
            pnl_str = ''
            if 'pnl_pct' in s:
                pnl_str = ' PnL=' + str(round(s['pnl_pct'], 2)) + '%'
            print('  🔔 ' + str(s.get('type', '')) + ': ' + str(s.get('symbol', ''))
                  + ' ' + str(s.get('shares', '')) + '股 @' + str(s.get('price', '')) + pnl_str)
        else:
            print('  ⚠️ ' + str(s.get('type', '')) + ' ' + str(s.get('symbol', ''))
                  + ': ' + str(s.get('error', '')))

# 当前持仓
print()
if engine.positions:
    print('  【当前持仓】')
    total_mv = 0
    for sym, p in engine.positions.items():
        price = prices.get(sym, p.avg_cost)
        pnl = (price / p.avg_cost - 1) * 100 if p.avg_cost else 0
        mv = price * p.total_shares
        total_mv += mv
        pos_weight = (p.avg_cost * p.total_shares / engine.initial_capital * 100) if engine.initial_capital else 0
        emoji = '\U0001f7e2' if pnl > 0 else ('\U0001f534' if pnl < 0 else '\u26aa')
        ns = news_results.get(sym, {})
        news_tag = ''
        if ns and ns.get('sentiment') and ns['sentiment'] != 'neutral':
            news_tag = (' \U0001f4f0利好' if ns['sentiment'] == 'positive' else ' \U0001f4f0利空')
        # 可加仓空间
        cur_mv_cost = p.avg_cost * p.total_shares
        headroom = engine.initial_capital * MAX_POSITION_PCT - cur_mv_cost
        add_shares = int(headroom / price / 100) * 100 if price > 0 else 0
        add_shares = max(0, add_shares)
        print('  ' + emoji + ' ' + str(p.name) + '(' + str(sym) + ') | 盈亏' + format(pnl, '+.2f') + '% | 仓位' + format(pos_weight, '.1f') + '%')
        print('     成本' + format(p.avg_cost, '.2f') + '\u2192现价' + format(price, '.2f')
              + ' | 持仓' + str(p.total_shares) + '股(可用' + str(p.available_shares) + ')'
              + ' | 市值\u00a5' + format(mv, ',.0f') + ' | 可加' + str(add_shares) + '股' + news_tag)

    utilization = total_mv / engine.total_value() * 100 if engine.total_value() else 0
    print()
    print('  总市值: \u00a5' + format(total_mv, ',.0f') + ' | 总资产: \u00a5' + format(engine.total_value(), ',.0f'))
    print('  仓位利用率: ' + format(utilization, '.1f') + '% | 现金闲置: \u00a5' + format(engine.cash, ',.2f'))
else:
    print('  (空仓)')

# 消息面回顾
has_news = False
for sym, ns in news_results.items():
    if ns and ns.get('sentiment') and ns['sentiment'] != 'neutral':
        has_news = True
        break

if has_news:
    print()
    print('  【消息面回顾】')
    for sym, ns in news_results.items():
        if ns and ns.get('sentiment') and ns['sentiment'] != 'neutral':
            tag = '\U0001f7e2利好' if ns['sentiment'] == 'positive' else '\U0001f534利空'
            summary = str(ns.get('summary', ns.get('sentiment', '')))[:80]
            print('  ' + tag + ' ' + str(sym) + ': ' + summary)

# 分析总结
print()
print('  【分析总结】')
print('  \u00b7 持仓数' + str(len(holdings)) + '只' + ('(满仓)' if len(holdings) >= 5 else '')
      + ' | 今日交易' + str(len(today_trades)) + '笔')
if stops:
    stop_actions = [s for s in stops if 'error' not in s]
    if stop_actions:
        stop_types = ', '.join(str(s.get('type', '')) for s in stop_actions)
        print('  \u00b7 止盈止损触发: ' + str(len(stop_actions)) + '笔 (' + stop_types + ')')
    stop_errors = [s for s in stops if 'error' in s]
    if stop_errors:
        for s in stop_errors:
            print('  \u00b7 ⚠️ 止损拦截: ' + str(s.get('symbol', '')) + ' - ' + str(s.get('error', '')))
print('  \u00b7 累计收益: ' + format(engine.total_return_pct(), '.2f') + '% | 最大回撤: ' + format(engine.max_drawdown(), '.2f') + '%')
print('  \u00b7 夏普比率: ' + format(engine.sharpe_ratio(), '.2f') + ' | 总交易: ' + str(len(engine.trades)) + '笔')
print()
print('  ⚠️ 模拟交易账户，不构成投资建议')
print('=' * 60)
