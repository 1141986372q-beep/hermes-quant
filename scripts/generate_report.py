"""Hermes Quant v5.5 — 全部维度补齐"""
import sqlite3, random, time, os, sys, numpy as np
sys.path.insert(0, '.')
conn = sqlite3.connect('quant/data/market.db')
syms = [r[0] for r in conn.execute("SELECT DISTINCT symbol FROM daily WHERE symbol NOT LIKE '688%' AND symbol NOT LIKE '300%'").fetchall()]
conn.close()
random.seed(time.time_ns())
sym = random.choice(syms)

from quant.analyze_full import _sina_quote, _db_kline, _calc_indicators, _market_mood
from quant.chip import chip_analysis
from quant.retail_guard import chip_warning, signal_conflict, quality_filter
from quant.strategies import strategy_report
from quant.predict import forecast
from quant.patterns import find_patterns
from quant.industry import get_sw_industry
from quant.score import compute_score
from quant.factor_factory import compute_all_factors
from quant.news import multi_channel_news
from quant.financial import get_financial_panel, get_financial_summary, _get_yahoo
from quant.advanced import detect_regime, ic_weighted_score, stress_test
from quant.metrics import compute_enhanced_metrics
from datetime import datetime

q = _sina_quote(sym)
df = _db_kline(sym)
ind = _calc_indicators(df['close'], df['high'], df['low'], df['volume'], q['price'])
chip = chip_analysis(df=df)
strat = strategy_report(df)
pred = forecast(df=df, days=3)
patterns = find_patterns(df)
mood = _market_mood()
score = compute_score(ind, q['price'])
factors = compute_all_factors(df)
industry = get_sw_industry(sym)
fin = get_financial_panel(sym)
fins = get_financial_summary(sym)
from quant.proxy_manager import ProxySession
with ProxySession():
    yahoo = _get_yahoo(sym)
    news = multi_channel_news(sym)
regime = detect_regime(df)
ret_5d = df['close'].pct_change(5).shift(-5).values
ic_w = ic_weighted_score(factors, ret_5d)
stress = stress_test(df)
mets = compute_enhanced_metrics(df, yahoo, fins, chip, q['price'])

if fins and fins.get('eps', 0) != 0:
    ind['eps'] = fins['eps']
score = compute_score(ind, q['price'])

now = datetime.now().strftime('%m-%d %H:%M')
price = q['price']; prev = q['prev_close']
chg_pct = (price / prev - 1) * 100
total_score = score['score']
rating = ('🟢买入' if total_score >= 80 else '🔵增持' if total_score >= 65 else
          '⚪观望' if total_score >= 45 else '🟡减持' if total_score >= 30 else '🔴卖出')
factor_n = sum(1 for c in factors.columns if c not in ('symbol', 'date', 'close'))
rets_arr = df['close'].pct_change().dropna().values
n_days = len(rets_arr)
sharpe = sortino = var95 = max_dd = vol_annual = win_rate = 0
if n_days > 60:
    sharpe = np.mean(rets_arr) / np.std(rets_arr) * np.sqrt(252) if np.std(rets_arr) > 0 else 0
    sortino = (np.mean(rets_arr) / np.std(rets_arr[rets_arr < 0]) * np.sqrt(252)
               if len(rets_arr[rets_arr < 0]) > 0 and np.std(rets_arr[rets_arr < 0]) > 0 else 0)
    var95 = np.percentile(rets_arr, 5) * 100
    max_dd = ((df['close'] / df['close'].cummax() - 1).min()) * 100
    vol_annual = np.std(rets_arr) * np.sqrt(252) * 100
    win_rate = sum(1 for r in rets_arr if r > 0) / len(rets_arr) * 100

nl = '\n'
print('┌──────────────────────────────────────────────┐' + nl +
      '│  Hermes Quant v5.5  量化技术参考  ' + now + '  │' + nl +
      '│  ⚠️ 量化辅助工具 | 1-5天视野 | 非投资建议        │' + nl +
      '└──────────────────────────────────────────────┘')
print()
print('━━━ 核心摘要 ━━━')
print('  ' + q['name'] + '(' + sym + ') ¥' + f'{price:.2f} {chg_pct:+.2f}%' + ' | ' + industry)
print('  技术评级: ' + rating + '  ' + str(total_score) + '/100 | ' + regime.get('regime', '?') + ' 置信' + str(regime.get('confidence', 0)))
print('  ' + str(factor_n) + '因子 | ' + str(df.iloc[0].get('date', '?')) + '~' + str(df.iloc[-1].get('date', '?')) + ' (' + str(len(df)) + 'K)')
if fins and fins.get('eps'):
    print('  EPS: ' + str(fins.get('eps', 0)) + '  ROE: ' + str(fins.get('roe', 0)) + '%  PE: ' + str(fin.get('pe', 0) if fin else 0) + 'x  PB: ' + str(fin.get('pb', 0) if fin else 0) + 'x  营收: ' + str(fins.get('revenue', '--')))
if yahoo and yahoo.get('forwardPE'):
    parts = []
    fpv = yahoo.get('forwardPE', 0) or 0
    recv = yahoo.get('recommendationMean', 0) or 0
    tgtv = yahoo.get('targetMeanPrice', 0) or 0
    if fpv > 0: parts.append('FwdPE=' + str(round(fpv, 1)) + 'x')
    if recv and recv > 0: parts.append('分析师:' + str(round(recv, 1)) + '/5')
    if tgtv and tgtv > 0: parts.append('目标:' + str(int(tgtv)) + '(' + str(int((tgtv / price - 1) * 100)) + '%)')
    if parts: print('  Yahoo: ' + ' | '.join(parts))
print()
print('  【评级框架】买入≥80 增持≥65 观望≥45 减持≥30 卖出<30')
print('  定位: ' + str(factor_n) + '因子+市场状态+IC加权+压力测试 — 技术参考非估值')

print(); print('━━━ 一、实时行情 ━━━')
print('  现价 ¥' + f'{price:.2f}（{q.get("date","")} {q.get("time","")} {q.get("freshness_note","")}）')
print(f'  涨跌 {chg_pct:+.2f}%  昨收 ¥{prev:.2f}')
print(f'  最高 {q["high"]:.2f}  最低 {q["low"]:.2f}  振幅 {(q["high"]/q["low"]-1)*100:.1f}%')
if fin and fin.get('market_cap'):
    print(f'  市值: {fin["market_cap"]}亿  52周: {fin.get("low_52w","?")}~{fin.get("high_52w","?")}')

print(); print('━━━ 二、技术面 ━━━')
for n, k in [('MA5', 'ma5'), ('MA10', 'ma10'), ('MA20', 'ma20'), ('MA60', 'ma60')]:
    v = ind.get(k, 0); ch2 = '✅' if price > v and v > 0 else '❌'
    print(f'  {ch2} {n}: {v:.2f} ({(price/v-1)*100:+.1f}%)')
macd_v = ind.get('macd_val', 0); macd_s = ind.get('macd_signal', 0)
print(f'  {"🟢金叉" if macd_v > macd_s else "🔴死叉"}  RSI {ind.get("rsi",0):.0f}  J {ind.get("j_now",0):.0f}')
if macd_v > macd_s and ind.get('ma20', 0) < ind.get('ma60', 0):
    print('  ⚠️ MACD金叉年线下 — 反弹>反转')
jv = ind.get('j_now', 50)
if jv > 100: print('  ⚠️ KDJ超买')
if jv < 0: print('  💡 KDJ超卖')
body = abs(price - q['open']); upper = max(q['high'] - price, q['high'] - q['open'], 0)
lower = max(price - q['low'], q['open'] - q['low'], 0); tr = max(body + upper + lower, 0.01)
print(f'  K线: 实体{body/tr:.0%} 上影{upper/tr:.0%} 下影{lower/tr:.0%}')
for p in patterns[:2]:
    emoji = '🟢' if p['signal'] == 'bullish' else ('🔴' if p['signal'] == 'bearish' else '⚪')
    print(f'  {emoji} {p["type"]} — {p["description"]}')
if macd_v > macd_s and any(p['signal'] == 'bearish' for p in patterns[:2]):
    print('  ⚠️ 信号冲突: MACD金叉 vs 看空形态')
print('  策略回测:')
for name in strat:
    s = strat[name]; 
    if 'error' in s: continue
    print(f'  {s["strategy"]:6s}: {s["total_return"]:>7s} {s.get("trades",0):>2d}笔')

print(); print('  【市场状态】')
print('  ' + regime.get('regime', '?') + ' | 20日斜率:' + str(regime.get('slope_20', 0)) + '% | 60日:' + str(regime.get('slope_60', 0)) + '%')
print('  波动率:' + str(regime.get('vol_20', 0)) + '% | 最大回撤:' + str(regime.get('max_dd_60', 0)) + '%')
print('  牛' + str(regime.get('bull_prob', 0)) + '/熊' + str(regime.get('bear_prob', 0)) + '/震' + str(regime.get('sideways_prob', 0)))

print(); print('  【风险指标】')
print(f'  年化波动: {vol_annual:.1f}%  夏普: {sharpe:.2f}  Sortino: {sortino:.2f}')
print(f'  最大回撤: {max_dd:.1f}%  日VaR(95%): {var95:.2f}%  胜率: {win_rate:.0f}%')
if ic_w.get('mean_abs_ic'):
    print(f'  IC加权: {ic_w["n_factors_used"]}因子 | 平均|IC|={ic_w["mean_abs_ic"]:.3f}')
if mets.get('vol_pct'):
    print(f'  成交量250日分位: {mets["vol_pct"]:.0f}%')
if mets.get('ma60_win'):
    print(f'  MA60金叉5日胜率: {mets["ma60_win"]:.0f}% ({mets["ma60_count"]}次)')

print(); print('━━━ 三、消息面 ━━━')
news_text = news  # 复用 ProxySession 中已获取的结果
for l in news_text.split('\n')[:15]:
    if l.strip(): print('  ' + l.strip())

print(); print('━━━ 四、筹码面 ━━━')
print(f'  获利盘 {chip.get("profit_ratio",0):.0f}%  套牢盘 {100-chip.get("profit_ratio",0):.0f}%')
print(f'  平均成本 ¥{chip.get("avg_cost",0):.2f}')
m20 = ind.get('ma20', price); m60 = ind.get('ma60', price)
print(f'  支撑 ¥{min(m20,price)*0.97:.2f}  阻力 ¥{max(m60,price)*1.05:.2f}')
qf = quality_filter(chip, price)
print(f'  品质: {qf if qf else "✅ 通过"}')
cw = chip_warning(chip); sc = signal_conflict(ind)
if cw: print('  🛡️ ' + cw)
if sc: print('  ⚠️ ' + sc)

print(); print('━━━ 五、基本面 ━━━')
if fins and fins.get('eps'):
    print('  EPS: ' + str(fins.get('eps', 0)) + '  ROE: ' + str(fins.get('roe', 0)) + '%  负债率: ' + str(fins.get('debt_ratio', 0)) + '%')
    print('  营收: ' + str(fins.get('revenue', '--')) + '  利润: ' + str(fins.get('net_profit', '--')))
    rev_g = fins.get('revenue_growth', 0); prof_g = fins.get('profit_growth', 0)
    print('  收入增速: ' + str(rev_g) + '%  利润增速: ' + str(prof_g) + '%')
    trend = fins.get('trend', [])
    if trend:
        print('  历年趋势:')
        for t in trend[:4]:
            yr = t.get('year', '?'); rs = t.get('revenue_str', '?')
            rg = float(t.get('revenue_growth', 0) or 0)
            ns = t.get('net_profit_str', '?')
            ng = float(t.get('net_profit_growth', 0) or 0)
            print('  ' + str(yr) + ': 营收' + str(rs) + ' 增速' + f'{rg:+.1f}%  利润' + str(ns) + ' 增速' + f'{ng:+.1f}%')
    if yahoo and yahoo.get('grossMargins'):
        print('  毛利率: ' + str(round(yahoo['grossMargins'] * 100)) + '%')
    if yahoo and yahoo.get('pe_5y_current'):
        pct_pe = (yahoo['pe_5y_current'] - yahoo['pe_5y_min']) / (yahoo['pe_5y_max'] - yahoo['pe_5y_min'] + 0.01) * 100
        level = '低估' if pct_pe < 25 else ('合理偏低' if pct_pe < 50 else ('合理偏高' if pct_pe < 75 else '高估'))
        print('  PE分位(5年): ' + str(yahoo['pe_5y_current']) + 'x | 最低' + str(yahoo['pe_5y_min']) + 'x 中位' + str(yahoo['pe_5y_median']) + 'x ' + str(int(pct_pe)) + '%→' + level)
    if mets.get('pb_pct'):
        print('  PB分位: ' + str(yahoo['pb']) + 'x (~' + str(int(mets['pb_pct'])) + '%分位)')
    if yahoo and yahoo.get('total_assets'):
        ta = yahoo['total_assets']; td = yahoo.get('total_debt', 0) or 0; eq = yahoo.get('equity', 0) or 0
        print('  资产负债表: 总资产' + str(round(ta / 1e8, 1)) + '亿  负债' + str(round(td / 1e8, 1)) + '亿  净资产' + str(round(eq / 1e8, 1)) + '亿')
    if fins.get('self_pe') and fins.get('ind_pe'):
        print('  行业(' + str(fins.get('industry_name', '')) + '): PE=' + str(fins['ind_pe']) + ' vs 公司PE=' + str(fins['self_pe']))
    rb = fins.get('revenue_breakdown', [])
    for section in rb[:1]:
        for item in section.get('items', [])[:3]:
            print('  ' + item.get('name', '') + ': ' + item.get('income', '') + ' (' + item.get('pct', '') + '%)')

evts = []
if '问询函' in news_text: evts.append('🔴上交所问询函')
if '业绩预告' in news_text: evts.append('🟡业绩预告')
if '分红' in news_text: evts.append('🟢分红')
if '减持' in news_text: evts.append('🔴减持')
if '增持' in news_text: evts.append('🟢增持')
if '重组' in news_text: evts.append('⚡重组/并购')
if evts: print('  事件: ' + ' | '.join(evts))

print(); print('━━━ 六、因子归因 ━━━')
cols = [c for c in factors.columns if c not in ('symbol', 'date', 'close')]
shifts = df['close'].pct_change().shift(-5).values
vi = np.where(~np.isnan(shifts))[0]
if len(vi) > 30:
    ics = {}
    for c in cols:
        fv = factors[c].values; rv = shifts
        mask = ~(np.isnan(fv) | np.isnan(rv) | np.isinf(fv) | np.isinf(rv))
        if mask.sum() > 20: ics[c] = np.corrcoef(fv[mask], rv[mask])[0, 1]
    sorted_ics = sorted(ics.items(), key=lambda x: -abs(x[1]))
    for n, v in sorted_ics[:5]:
        print(f'  {"+" if v > 0 else "-"}{abs(v):.3f} {n}')
    if ic_w.get('top_factors'):
        print('  IC加权Top5:')
        for n, v in ic_w['top_factors'][:5]:
            print(f'  {v:+.3f} {n}')

print(); print('━━━ 七、AI预测 ━━━')
if pred.get('predictions'):
    ups = sum(1 for p in pred['predictions'] if '+' in p['change'])
    for pp in pred['predictions']:
        print(f'  D+{pp["day"]}: {pp["prediction"]} ({pp["change"]})')
    print(f'  一致性: {"一致看多" if ups == 3 else "一致看空" if ups == 0 else "存在分歧"}')

print(); print('━━━ 八、量化参考 ━━━')
stop = min(m20 * 0.97, price * 0.93) if m20 > 0 else price * 0.93
tgt_pct = 0.10 if total_score >= 65 else (0.05 if total_score >= 45 else 0)
print(f'  技术评级: {rating}（{total_score}/100）')
if total_score >= 30: print(f'  参考区间: {price*0.98:.2f}~{price:.2f}')
if tgt_pct > 0: print(f'  参考高点: {price*(1+tgt_pct):.2f}（+{tgt_pct*100:.0f}%）')
print(f'  止损参考: {stop:.2f}（-{(1-stop/price)*100:.0f}%）')
pos = 0.15 if total_score >= 80 else (0.10 if total_score >= 65 else (0.05 if total_score >= 45 else 0))
print(f'  参考仓位: {pos*100:.0f}%')
print(f'  周期: {"短线(1-5天)" if total_score >= 65 else "等信号"}')
print(f'  信号: 站上{m60:.2f}(MA60)为趋势修复')

if mets.get('catalysts'):
    print('  催化剂: ' + ' | '.join(mets['catalysts']))
if mets.get('risks'):
    print('  核心风险: ' + ' | '.join(mets['risks']))

if stress and 'error' not in stress:
    print('  压力测试:')
    for name2, r in list(stress.items())[:5]:
        sgn = '+' if r['pnl_pct'] >= 0 else ''
        print('  ' + name2 + ': ¥' + str(r['target_price']) + ' (' + sgn + str(r['pnl_pct']) + '%)')

print(); print('━━━ 九、免责声明 ━━━')
print('  ⚠️ AI量化算法自动生成 | 仅供技术参考 | 非投资建议')
print('  ⚠️ 1-5天短期技术视野 | 非基本面估值 | 财务数据来自腾讯/Yahoo免费API')
print('  ⚠️ 股市有风险 | 过往表现不代表未来收益')
