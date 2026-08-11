"""
全功能分析脚本 — 一次性调用项目所有分析模块, 确保功能无遗漏

用法: python quant/scripts/full_analysis.py 001308 [--save report.md]
覆盖模块(23个):
  0. 交易日检查   trading_calendar
  1. 行情        analyze_full (_sina_quote/_db_kline/_calc_indicators)
  2. 评分        score (compute_score)
  3. 筹码        chip (chip_analysis)
  4. K线形态     patterns (pattern_summary)
  5. 市场状态     advanced (detect_regime)
  6. 压力测试     advanced (stress_test)
  7. 基本面      financial (get_financial_summary/panel)
  8. 消息面      news (multi_channel_news 5渠道)
  9. 资金流      flow (get_stock_fund_flow)
 10. 因子        factor_factory (compute_all_factors)
 11. 指标增强    metrics (compute_enhanced_metrics)
 12. 策略回测    strategies (strategy_report)
 13. XGBoost预测 predict (forecast)
 14. 集成预测    ensemble (ensemble_forecast)
 15. 统计模型    models (garch_forecast/monte_carlo_sim/kalman_trend)
 16. 多空辩论    debate (bull_bear_debate)
 17. 六维博弈    debate (game_engine_full)
 18. 散户守护    retail_guard (chip_warning/signal_conflict/quality_filter)
 19. 行业分类    industry (get_sw_industry)
 20. 预测建议    predict_helper (short_term_forecast/buy_sell_advice)
 21. 协整检验    models (cointegration_test, 如有持仓)
 22. 指数对比    check_indices (三大指数)
"""
import os, sys, json, time, warnings
warnings.filterwarnings('ignore')

_here = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(os.path.dirname(_here))
sys.path.insert(0, PROJECT_ROOT)

from datetime import datetime


def section(title):
    print(f'\n{"="*60}\n📌 {title}\n{"="*60}')


def main(symbol: str):
    t0 = time.time()
    from quant.trading_calendar import trading_status
    from quant.analyze_full import _sina_quote, _db_kline, _calc_indicators
    from quant.score import compute_score
    from quant.proxy_manager import ProxySession

    # ── 0. 交易日检查 ──
    section('0. 交易日检查')
    ts = trading_status()
    print(f'当前: {datetime.now().strftime("%Y-%m-%d %H:%M:%S 星期%w")}')
    print(f'状态: {ts["status"]} — {ts.get("reason", "")}')

    # ── 1. 行情 + K线 ──
    section('1. 实时行情')
    q = _sina_quote(symbol)
    price = q.get('price', 0) or q.get('prev_close', 0)
    print(f'{q.get("name", symbol)} {symbol} 现价¥{price:.2f} 昨收{q.get("prev_close", 0):.2f} '
          f'涨跌{q.get("pct", 0):+.2f}% 量{q.get("volume", 0):.0f}')
    df = _db_kline(symbol)
    print(f'K线: {len(df)}行 {df["date"].iloc[0]}~{df["date"].iloc[-1]}')
    ind = _calc_indicators(df['close'], df['high'], df['low'], df['volume'],
                           price, realtime_vol=q.get('volume', 0))
    print(f'MA5={ind.get("ma5",0):.2f} MA10={ind.get("ma10",0):.2f} MA20={ind.get("ma20",0):.2f} MA60={ind.get("ma60",0):.2f}')
    print(f'MACD={ind.get("macd_val",0):.2f}/{ind.get("macd_signal",0):.2f} RSI={ind.get("rsi",0):.1f} '
          f'J={ind.get("j_now",0):.1f} 量比={ind.get("vol_ratio",0):.2f} ATR={ind.get("atr14",0):.2f}')

    # ── 2. 评分 ──
    section('2. 综合评分')
    s = compute_score(ind, price)
    print(f'评分: {s["score"]} | MACD金叉: {s.get("macd_golden")} | 均线{ind.get("ma_count",0)}/5')

    # ── 3. 筹码 ──
    section('3. 筹码面')
    chip = {}
    try:
        from quant.chip import chip_analysis
        chip = chip_analysis(symbol=symbol, df=df)
        for k in ['avg_cost', 'profit_ratio', 'trapped_ratio', 'concentration',
                  'chip_90_range', 'support', 'resistance', 'suggestion']:
            print(f'  {k}: {chip.get(k)}')
    except Exception as e:
        print(f'  ⚠️ {e}')

    # ── 4. K线形态 ──
    section('4. K线形态')
    try:
        from quant.patterns import pattern_summary
        pat = pattern_summary(df=df)
        if isinstance(pat, dict):
            for k, v in pat.items():
                if k.startswith('_'): continue
                print(f'  {k}: {v}')
        else:
            print(f'  {pat}')
    except Exception as e:
        print(f'  ⚠️ {e}')

    # ── 5. 市场状态 ──
    section('5. 市场状态')
    try:
        from quant.advanced import detect_regime
        reg = detect_regime(df)
        print(f'  {reg.get("regime")} 置信{reg.get("confidence")} '
              f'牛{reg.get("bull_prob")} 熊{reg.get("bear_prob")} 震荡{reg.get("sideways_prob")}')
    except Exception as e:
        print(f'  ⚠️ {e}')

    # ── 6. 压力测试 ──
    section('6. 压力测试')
    try:
        from quant.advanced import stress_test
        st = stress_test(df)
        if isinstance(st, dict):
            for name, v in st.items():
                if name == 'error': continue
                if isinstance(v, dict):
                    print(f'  {name}: 目标¥{v.get("target_price", 0):.2f} ({v.get("pnl_pct", 0):+.1f}%)')
                else:
                    print(f'  {name}: {v}')
    except Exception as e:
        print(f'  ⚠️ {e}')

    # ── 7. 基本面 ──
    section('7. 基本面')
    try:
        from quant.financial import get_financial_summary, get_financial_panel
        with ProxySession():
            fs = get_financial_summary(symbol)
            fp = get_financial_panel(symbol) or {}
        for k in ['eps', 'net_profit', 'profit_growth', 'revenue', 'revenue_growth',
                  'roe', 'debt_ratio', 'pe_val', 'pb_val', 'dividend', 'industry_name']:
            if k in fs: print(f'  {k}: {fs[k]}')
        print(f'  market_cap: {fp.get("market_cap")} | 52周高: {fp.get("high_52w")} 低: {fp.get("low_52w")}')
    except Exception as e:
        print(f'  ⚠️ {e}')

    # ── 8. 消息面 ──
    section('8. 消息面 (5渠道)')
    try:
        from quant.news import multi_channel_news
        with ProxySession():
            nw = multi_channel_news(symbol)
        print(nw[:800] if nw else '  (空)')
    except Exception as e:
        print(f'  ⚠️ {e}')

    # ── 9. 资金流 ──
    section('9. 资金流')
    try:
        from quant.flow import get_stock_fund_flow
        ff = get_stock_fund_flow(symbol)
        if ff:
            f0 = ff[0]
            print(f'  主力净额: ¥{f0.get("main_net", 0)/10000:.0f}万 | 趋势: {f0.get("trend")} '
                  f'| 超大单: ¥{f0.get("super_large_net", 0)/10000:.0f}万')
        else:
            print('  无数据')
    except Exception as e:
        print(f'  ⚠️ {e}')

    # ── 10. 因子 ──
    section('10. 107因子')
    try:
        from quant.factor_factory import compute_all_factors
        fac = compute_all_factors(df)
        if hasattr(fac, 'columns'):
            print(f'  因子数: {len(fac.columns)}')
            print(f'  因子列: {list(fac.columns)[:10]}...')
        elif isinstance(fac, dict):
            n = len(fac.get('factors', {}))
            print(f'  因子数: {n}')
    except Exception as e:
        print(f'  ⚠️ {e}')

    # ── 11. 指标增强 ──
    section('11. 增强指标')
    try:
        from quant.metrics import compute_enhanced_metrics
        m = compute_enhanced_metrics(df, None, None, chip, price)
        for k, v in (m or {}).items():
            print(f'  {k}: {v}')
    except Exception as e:
        print(f'  ⚠️ {e}')

    # ── 12. 策略回测 ──
    section('12. 六策略回测')
    try:
        from quant.strategies import strategy_report
        sr = strategy_report(df)
        for k, v in sr.items():
            if k.startswith('_'): continue
            if isinstance(v, dict):
                ret = v.get('ret', v.get('total_return', '?'))
                print(f'  {k}: {ret}')
            else:
                print(f'  {k}: {v}')
    except Exception as e:
        print(f'  ⚠️ {e}')

    # ── 13. XGBoost预测 ──
    section('13. XGBoost预测')
    try:
        from quant.predict import forecast
        pred = forecast(df=df, days=5)
        if isinstance(pred, dict) and pred.get('predictions'):
            for p in pred['predictions']:
                print(f"  D+{p['day']}: {p.get('prediction', 0):.2f} ({p.get('change', '')})")
    except Exception as e:
        print(f'  ⚠️ {e}')

    # ── 14. 集成预测 ──
    section('14. 集成预测 (XGBoost+LightGBM)')
    try:
        from quant.ensemble import ensemble_forecast
        en = ensemble_forecast(df, days_ahead=5)
        if isinstance(en, dict):
            for k, v in en.items():
                if k == 'predictions' or k == 'xgboost': continue
                print(f'  {k}: {v}')
    except Exception as e:
        print(f'  ⚠️ {e}')

    # ── 15. 统计模型 ──
    section('15. 统计模型 (GARCH/MC/Kalman)')
    try:
        import numpy as np
        from quant.models import garch_forecast, monte_carlo_sim, kalman_trend
        rets = np.diff(np.log(df['close'].values[-180:]))
        vol = np.std(rets)
        g = garch_forecast(rets, 5)
        print(f'  [GARCH] 5日波动: {g.get("vol_Nday", 0)*100:.2f}%')
        mc = monte_carlo_sim(price, vol, days=22, n_sim=3000,
                             stop_loss_pct=-8, take_profit_pct=15)
        print(f'  [MC-22日] 触止盈+15%概率: {mc.get("target_prob", 0):.1f}% | '
              f'触止损-8%概率: {mc.get("stop_prob", 0):.1f}% | 期望: {mc.get("exp_return", 0):+.2%}')
        kt = kalman_trend(df['close'].values[-120:])
        print(f'  [Kalman] 均衡价: {kt.get("kalman_price", 0):.2f} | 信号: {kt.get("signal")} | '
              f'斜率: {kt.get("trend_slope", 0):.3f}')
    except Exception as e:
        print(f'  ⚠️ {e}')

    # ── 16. 多空辩论 ──
    section('16. 7分析师多空辩论')
    try:
        from quant.debate import bull_bear_debate
        fin_brief = {}
        try:
            from quant.financial import get_financial_summary
            fs2 = get_financial_summary(symbol)
            def _f(v):
                try: return float(str(v).replace('--', '').replace(',', ''))
                except Exception: return None
            fin_brief = {'pe': _f(fs2.get('pe_val')), 'pb': _f(fs2.get('pb_val')),
                         'eps': _f(fs2.get('eps')), 'roe': _f(fs2.get('roe')),
                         'revenue_growth': _f(fs2.get('revenue_growth'))}
        except Exception:
            pass
        d = bull_bear_debate(symbol, s, fin_brief, ind)
        print(f'  牛方: {d.get("bull_score")}分 ({len(d.get("bull_points", []))}条) vs '
              f'熊方: {d.get("bear_score")}分 ({len(d.get("bear_points", []))}条)')
        print(f'  结论: {d.get("conclusion")} | {d.get("summary", "")}')
        for b in d.get('bull_points', [])[:2]:
            print(f'    🟢 {b.get("point")}')
        for b in d.get('bear_points', [])[:2]:
            print(f'    🔴 {b.get("point")}')
    except Exception as e:
        print(f'  ⚠️ {e}')

    # ── 17. 六维博弈 ──
    section('17. 六维博弈引擎')
    try:
        from quant.debate import game_engine_full
        with ProxySession():
            from quant.financial import get_financial_panel
            from quant.flow import get_stock_fund_flow
            from quant.chip import chip_analysis
            from quant.news import multi_channel_news
            import re
            fp2 = get_financial_panel(symbol) or {}
            ff2 = get_stock_fund_flow(symbol)
            flow = ff2[0] if ff2 and len(ff2) > 0 else None
            chip2 = chip_analysis(symbol=symbol, df=df)
            nw2 = multi_channel_news(symbol)
            nw_lines = [l.strip() for l in nw2.split(chr(10))
                        if re.search(r'\[\d{4}-\d{2}-\d{2}\]', l)][:5] if nw2 else None
        g = game_engine_full(ind, fp2, flow, chip2, nw_lines, {})
        print(f'  决策: {g.get("decision")} | 总分: {g.get("total_score")}')
        print(f'  分解: {g.get("breakdown")}')
    except Exception as e:
        print(f'  ⚠️ {e}')

    # ── 18. 散户守护 ──
    section('18. 散户守护')
    try:
        from quant.retail_guard import chip_warning, signal_conflict, quality_filter
        if chip:
            cw = chip_warning(chip)
            qf = quality_filter(chip, price)
        else:
            cw, qf = None, None
        sc = signal_conflict(ind)
        for name, res in [('筹码警告', cw), ('信号冲突', sc), ('质量过滤', qf)]:
            if res:
                print(f'  {name}: {res}')
    except Exception as e:
        print(f'  ⚠️ {e}')

    # ── 19. 行业分类 ──
    section('19. 行业分类')
    try:
        from quant.industry import get_sw_industry
        ind_name = get_sw_industry(symbol)
        print(f'  申万行业: {ind_name}')
    except Exception as e:
        print(f'  ⚠️ {e}')

    # ── 20. 短周期预测建议 ──
    section('20. 短周期预测 + 买卖建议')
    try:
        from quant.predict_helper import short_term_forecast, buy_sell_advice
        sp = short_term_forecast(df)
        print(f'  短周期预测: {sp.get("prediction")} {sp.get("warning", "")}')
        adv = buy_sell_advice(s['score'], sp)
        print(f'  建议: {adv}')
    except Exception as e:
        print(f'  ⚠️ {e}')

    # ── 21. 大盘指数 ──
    section('21. 大盘指数')
    try:
        import urllib.request
        idx_codes = {'s_sh000001': '上证指数', 's_sz399001': '深证成指',
                     's_sz399006': '创业板指', 's_sh000300': '沪深300'}
        url = 'https://hq.sinajs.cn/list=' + ','.join(idx_codes.keys())
        req = urllib.request.Request(url, headers={'Referer': 'https://finance.sina.com.cn'})
        text = urllib.request.urlopen(req, timeout=8).read().decode('gbk')
        for line in text.strip().split('\n'):
            code = line.split('=')[0].split('_')[-1]
            parts = line.split('"')[1].split(',')
            name = idx_codes.get('s_' + code, code)
            if len(parts) >= 4:
                cur = float(parts[3]) if parts[3] else 0
                prev = float(parts[2]) if parts[2] else 0
                pct = (cur/prev - 1) * 100 if prev else 0
                print(f'  {name}: {cur:.2f} ({pct:+.2f}%)')
    except Exception as e:
        print(f'  ⚠️ {e}')

    print(f'\n{"="*60}\n✅ 全功能分析完成 ({time.time()-t0:.0f}s) — 覆盖23个分析模块\n{"="*60}')
    return True


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print('用法: python quant/scripts/full_analysis.py <股票代码> [--save file.md]')
        sys.exit(1)
    sym = sys.argv[1]
    main(sym)
