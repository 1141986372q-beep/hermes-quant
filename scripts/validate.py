"""项目验证脚本 v1 — 一键检查所有模块"""
import sys, os, time
sys.path.insert(0, '.')

errors, passed = [], 0

def check(name, ok):
    global passed
    if ok: passed += 1; print('  PASS', name)
    else: errors.append(name); print('  FAIL', name)

t0 = time.time()
print('=== Hermes Quant 验证 ===')

# 导入
try:
    from quant.data_engine import get_db_stats, load_daily
    from quant.data_provider import get_provider
    from quant.analyze_full import _sina_quote, _calc_indicators
    from quant.factor_factory import compute_all_factors, full_factor_report
    from quant.strategies import strategy_report
    from quant.predict import forecast
    from quant.ensemble import ensemble_forecast
    from quant.chip import chip_analysis
    from quant.patterns import find_patterns
    from quant.retail_guard import chip_warning, signal_conflict, strategy_sanity
    from quant.industry import get_sw_industry
    from quant.risk_manager import trailing_stop
    from quant.watchlist import compare_stocks
    print('  PASS imports')
    passed += 1
except Exception as e:
    print('  FAIL imports:', e)

# 数据
check('DB', get_db_stats()['stocks'] > 0)
check('quote', 'error' not in _sina_quote('000001'))

# 分析
df = load_daily(symbols=['001308'], start_date='20240101')
q = _sina_quote('001308')
ind = _calc_indicators(df['close'], df['high'], df['low'], df['volume'], q['price'])
check('indicators', ind['rsi'] > 0)

f = compute_all_factors(df)
check('factors', len([c for c in f.columns if c not in ('symbol','date')]) >= 20)

# 策略
r = strategy_report(df)
check('strategies', len(r) == 6)

# AI
p = forecast(df=df, days=1)
check('predict', 'predictions' in p)

# 辅助
check('industry', get_sw_industry('600519') == '食品饮料')
check('chip', chip_analysis(df=df)['profit_ratio'] > 0)
check('patterns', isinstance(find_patterns(df), list))
check('retail', len(chip_warning({'profit_ratio':50})) > 0)
check('risk', 'stop_price' in trailing_stop(10, 12, 0.05))

elapsed = (time.time()-t0)*1000
print('\n=== {}/{} 通过 ({:.0f}ms) ==='.format(passed, passed+len(errors), elapsed))
if errors:
    print('失败:', errors)
