#!/usr/bin/env python
"""早盘交易流水线 — 9:31 cron 执行"""
import sys, json, os
sys.path.insert(0, 'F:/Hermes-Projects')
os.chdir('F:/Hermes-Projects')

from quant.paper_engine import PaperEngine
from quant.analyze_full import _sina_quote, _calc_indicators
from quant.data_engine import load_daily
from quant.score import compute_score, quick_news_scan
from datetime import datetime

print("=" * 60)
print("🚀 早盘交易流水线 | " + datetime.now().strftime('%Y-%m-%d %H:%M %A'))
print("=" * 60)

# Load watchlist
with open('quant/data/paper_trading/watchlist.json') as f:
    wl = json.load(f)['symbols']

engine = PaperEngine()
print(f"自选池: {len(wl)}只 | 当前持仓: {len(engine.positions)}只 | 现金: ¥{engine.cash:,.0f}")

# Step 1: 技术面初筛
print("\n📊 Step 1: 技术面扫描...")
signals = []
errors = 0
for i, sym in enumerate(wl):
    try:
        q = _sina_quote(sym)
        if 'error' in q:
            errors += 1
            continue
        df = load_daily(symbols=[sym], start_date='20240101')
        if df.empty or len(df) < 60:
            continue
        hist = df[df['date'] < datetime.now().strftime('%Y-%m-%d')]
        if len(hist) < 60:
            continue
        ind = _calc_indicators(hist['close'], hist['high'], hist['low'], hist['volume'], hist['close'].iloc[-1])
        s = compute_score(ind, hist['close'].iloc[-1])
        signals.append({
            'symbol': sym,
            'name': q.get('name', 'N/A'),
            'tech_score': s['score'],
            'indicators': ind,
            'close': hist['close'].iloc[-1],
            'open': q['open'] if q['open'] > 0 else q['price']
        })
    except Exception:
        errors += 1
        continue
    if (i + 1) % 500 == 0:
        print(f"  已扫描 {i+1}/{len(wl)}...")

tech60 = sum(1 for s in signals if s['tech_score'] >= 60)
print(f"扫描: {len(signals)}只有效 (错误{errors}) | 技术≥60: {tech60}只")

if signals:
    top_scores = sorted(signals, key=lambda x: x['tech_score'], reverse=True)[:5]
    print("  TOP5技术评分:")
    for s in top_scores:
        print(f"    {s['symbol']} {s['name']}: 技术{s['tech_score']:.1f} 昨收{s['close']:.2f}")

# Step 2: 消息面增强
print(f"\n📰 Step 2: 消息面扫描...")
top = sorted([s for s in signals if s['tech_score'] >= 60], key=lambda x: x['tech_score'], reverse=True)[:20]
scan_list = list(set([s['symbol'] for s in top] + list(engine.positions.keys())))
if scan_list:
    from quant.proxy_manager import ProxySession
    with ProxySession():
        news_results = quick_news_scan(scan_list, max_stocks=min(25, len(scan_list)))
else:
    news_results = {}
pos = sum(1 for v in news_results.values() if v['sentiment'] == 'positive')
neg = sum(1 for v in news_results.values() if v['sentiment'] == 'negative')
neutral = sum(1 for v in news_results.values() if v['sentiment'] == 'neutral')
print(f"消息面: {len(news_results)}只 (利好{pos} 利空{neg} 中性{neutral})")

# Step 3: 最终评分
print(f"\n🧮 Step 3: 最终评分...")
for s in signals:
    ns = news_results.get(s['symbol'])
    final = compute_score(s['indicators'], s['close'], news_sentiment=ns)
    s['score'] = final['score']
    s['news_bonus'] = final.get('news_bonus', 0)
    s['news_summary'] = final.get('news_summary', '')

final60 = sum(1 for s in signals if s['score'] >= 60)
final35 = sum(1 for s in signals if s['score'] < 35)
print(f"消息面过滤: ≥60: {final60}只 | <35: {final35}只")

if final60 > 0:
    top_final = sorted([s for s in signals if s['score'] >= 60], key=lambda x: x['score'], reverse=True)[:5]
    print("  TOP5最终评分:")
    for s in top_final:
        print(f"    {s['symbol']} {s['name']}: 最终{s['score']:.1f}(技术{s['tech_score']:.1f}+消息{s['news_bonus']:+.0f})")

# Step 4: 卖出（评分<35）
print(f"\n💰 Step 4: 卖出检查...")
sell_count = 0
for sym in list(engine.positions.keys()):
    sig = next((s for s in signals if s['symbol'] == sym), None)
    if sig and sig['score'] < 35:
        pos = engine.positions[sym]
        try:
            engine.sell(sym, pos.shares, sig['open'], reason=f'评分{sig["score"]:.0f}<35')
            print(f"  🔴 卖出 {pos.name}({sym}) {pos.shares}股 @{sig['open']:.2f} 评分{sig['score']:.0f}")
            sell_count += 1
        except Exception as e:
            print(f"  ⚠️ 卖出{sym}失败: {e}")

if sell_count == 0:
    print("  无需卖出")

# Step 5: 买入（评分≥60）
print(f"\n🟢 Step 5: 买入执行...")
holdings = set(engine.positions.keys())
buy_candidates = [s for s in signals if s['score'] >= 60 and s['symbol'] not in holdings]
buy_candidates.sort(key=lambda x: x['score'], reverse=True)

max_new = min(5 - len(holdings), 3)
buy_candidates = buy_candidates[:max_new]

buy_count = 0
for sig in buy_candidates:
    try:
        # 等权重仓位：初始资金 × 25% / 价格，取100股整数倍
        max_per_stock = engine.initial_capital * 0.25
        shares = int(max_per_stock / sig['open'] / 100) * 100
        if shares == 0:
            print(f"  ⚠️ {sig['symbol']} {sig['name']}: 仓位计算为0 (价格{sig['open']:.2f}, 最大每票¥{max_per_stock:.0f})")
            continue
        reasons = ['评分' + str(int(sig['score']))]
        if sig.get('news_summary'):
            reasons.append(sig['news_summary'][:50])
        engine.buy(sig['symbol'], sig['name'], shares, sig['open'], score=sig['score'], reasons=reasons)
        print(f"  🟢 买入 {sig['name']}({sig['symbol']}) {shares}股 @{sig['open']:.2f} 评分{sig['score']:.0f}")
        buy_count += 1
    except Exception as e:
        print(f"  ⚠️ 买入{sig['symbol']}失败: {e}")

if buy_count == 0:
    print("  无符合条件的买入")

# Update current prices
for s in signals:
    if s['symbol'] in engine.positions:
        engine.positions[s['symbol']].current_price = s['open']

engine.snapshot()

# Final summary
print(f"\n{'='*60}")
print(f"📊 早盘交易完成")
print(f"{'='*60}")
print(f"持仓: {len(engine.positions)}只")
for sym, p in engine.positions.items():
    pnl = (p.current_price - p.avg_cost) / p.avg_cost * 100 if hasattr(p, 'current_price') and p.current_price else 0
    mkt_val = p.total_shares * (p.current_price if hasattr(p, 'current_price') else 0)
    cost = p.avg_cost
    print(f"  {p.name}({sym}) {p.total_shares}股 成本{cost:.2f} 现价{p.current_price if hasattr(p, 'current_price') else 'N/A'} 市值¥{mkt_val:,.0f} 盈亏{pnl:+.1f}%")
print(f"现金: ¥{engine.cash:,.0f}")
print(f"总资产: ¥{engine.total_value():,.0f}")

if engine.total_value() > 0:
    snapshot_count = len(engine.snapshots)
    if snapshot_count >= 2:
        prev = engine.snapshots[-2]['total_value']
    else:
        prev = 50000
    daily_change = (engine.total_value() - prev) / prev * 100
    print(f"日变动: {daily_change:+.2f}%")
