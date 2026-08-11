"""
量化综合分析 v3.5
统一评分 + 交易日历 + 量比修正 + 布林警告
"""
import sys
from quant.news import multi_channel_news
import pandas as pd
import numpy as np
import re
import urllib.request


def _sina_quote(symbol: str) -> dict:
    """新浪实时行情。自动标注数据新鲜度。"""
    from quant.trading_calendar import get_data_freshness_note
    code = "sz" + symbol if symbol.startswith(("0", "3")) else "sh" + symbol
    url = 'https://hq.sinajs.cn/list=' + code
    try:
        text = urllib.request.urlopen(
            urllib.request.Request(url, headers={'Referer': 'https://finance.sina.com.cn'}),
            timeout=10
        ).read().decode('gbk')
        parts = re.search(r'"(.+)"', text).group(1).split(',')
        result = {
            'name': parts[0], 'open': float(parts[1]), 'prev_close': float(parts[2]),
            'price': float(parts[3]), 'high': float(parts[4]), 'low': float(parts[5]),
            'volume': float(parts[8]), 'amount': float(parts[9]),
            'date': parts[30], 'time': parts[31],
        }
        note = get_data_freshness_note()
        if note:
            result['freshness_note'] = note
        return result
    except Exception as e:
        return {'error': str(e)[:80]}


def _db_kline(symbol: str, days: int = 250):
    try:
        from quant.data_engine import load_daily
        df = load_daily(symbols=[symbol], start_date="20230101")
        if not df.empty:
            return df.tail(days).reset_index(drop=True)
    except Exception:
        pass
    return pd.DataFrame()


def _calc_indicators(cls, hi, lo, vol, current, realtime_vol=None):
    cls, hi, lo, vol = cls.copy(), hi.copy(), lo.copy(), vol.copy()

    ma5 = cls.rolling(5).mean().iloc[-1] if len(cls) >= 5 else 0
    ma10 = cls.rolling(10).mean().iloc[-1] if len(cls) >= 10 else 0
    ma20 = cls.rolling(20).mean().iloc[-1] if len(cls) >= 20 else 0
    ma30 = cls.rolling(30).mean().iloc[-1] if len(cls) >= 30 else 0
    ma60 = cls.rolling(60).mean().iloc[-1] if len(cls) >= 60 else 0

    bb_mid = cls.rolling(20).mean().iloc[-1] if len(cls) >= 20 else 0
    bb_std = cls.rolling(20).std().iloc[-1] if len(cls) >= 20 else 0
    bb_upper = bb_mid + 2 * bb_std
    bb_lower = bb_mid - 2 * bb_std

    if len(vol) >= 5:
        today_vol = vol.iloc[-1]
        prev_5d_avg = vol.iloc[-6:-1].mean() if len(vol) >= 6 else vol.iloc[-5:].mean()
        vol_ratio = today_vol / prev_5d_avg if prev_5d_avg > 0 else 1.0
    else:
        vol_ratio = 1.0

    # 早盘量比失真修复: 盘中用实时成交量时, 按已交易时间折算全天预估量
    # A股交易时段: 上午9:30-11:30(120min) + 下午13:00-15:00(120min) = 240min
    if realtime_vol and realtime_vol > 0 and prev_5d_avg > 0:
        from datetime import datetime as _dt
        _now = _dt.now()
        _elapsed = 0
        if 9 <= _now.hour < 12:
            _elapsed = max(0, (_now.hour - 9) * 60 + _now.minute - 30)  # 9:30起算
        elif 13 <= _now.hour < 15:
            _elapsed = 120 + (_now.hour - 13) * 60 + _now.minute  # 含午休后
        elif _now.hour >= 15:
            _elapsed = 240
        if _elapsed >= 5:  # 至少5分钟才折算, 避免开盘瞬间噪声
            _factor = 240 / _elapsed
            vol_ratio = realtime_vol * _factor / prev_5d_avg

    ema12 = cls.ewm(span=12).mean()
    ema26 = cls.ewm(span=26).mean()
    macd_val = ema12.iloc[-1] - ema26.iloc[-1]
    macd_signal = (ema12 - ema26).ewm(span=9).mean().iloc[-1]

    delta = cls.diff()
    gain = delta.where(delta > 0, 0).rolling(14).mean().iloc[-1]
    loss_val = (-delta.where(delta < 0, 0)).rolling(14).mean().iloc[-1]
    rsi = 100 - 100 / (1 + gain / loss_val) if loss_val != 0 else 50

    lo9 = lo.rolling(9).min()
    hi9 = hi.rolling(9).max()
    rsv = (cls - lo9) / (hi9 - lo9) * 100
    k_now = rsv.ewm(com=2).mean().iloc[-1]
    d_now = rsv.ewm(com=2).mean().ewm(com=2).mean().iloc[-1]
    j_now = 3 * k_now - 2 * d_now

    tr_hl = hi - lo
    tr_hc = abs(hi - cls.shift(1))
    tr_lc = abs(lo - cls.shift(1))
    tr = pd.concat([tr_hl, tr_hc, tr_lc], axis=1).max(axis=1)
    atr14 = tr.rolling(14).mean().iloc[-1]

    bb_pos = (current - bb_lower) / (bb_upper - bb_lower) if bb_upper != bb_lower else 0.5
    bb_warning = ''
    if bb_pos > 0.95:
        bb_warning = '触及布林上轨，严重超买'
    elif bb_pos > 0.85:
        bb_warning = '接近布林上轨，注意回调风险'
    elif bb_pos < 0.05:
        bb_warning = '触及布林下轨，严重超卖'

    chg_5d_val = 0.0
    if len(cls) >= 6:
        try:
            v6, v1 = float(cls.iloc[-6]), float(cls.iloc[-1])
            if v6 > 0 and not (np.isnan(v6) or np.isnan(v1)):
                chg_5d_val = (v1 / v6 - 1) * 100
        except (ValueError, ZeroDivisionError):
            pass

    recent_high = hi.iloc[-60:].max()
    recent_low = lo.iloc[-60:].min()

    return {
        'ma5': ma5, 'ma10': ma10, 'ma20': ma20, 'ma30': ma30, 'ma60': ma60,
        'bb_lower': bb_lower, 'bb_mid': bb_mid, 'bb_upper': bb_upper,
        'bb_pos': bb_pos, 'bb_warning': bb_warning,
        'vol_ratio': vol_ratio,
        'macd_val': macd_val, 'macd_signal': macd_signal,
        'rsi': rsi, 'k_now': k_now, 'd_now': d_now, 'j_now': j_now,
        'atr14': atr14, 'chg_5d': chg_5d_val,
        'recent_high': recent_high, 'recent_low': recent_low,
    }


def _market_mood():
    mood, mood_score = "中性", 0
    try:
        for code, name in [('s_sh000001', '上证'), ('s_sz399001', '深证'), ('s_sz399006', '创业板')]:
            url = 'https://hq.sinajs.cn/list=' + code
            text = urllib.request.urlopen(
                urllib.request.Request(url, headers={'Referer': 'https://finance.sina.com.cn'}),
                timeout=10
            ).read().decode('gbk')
            parts = text.split('"')[1].split(',')
            if len(parts) >= 4:
                chg = float(parts[3])
                if chg > 0.5: mood_score += 5
                elif chg > 0: mood_score += 2
                elif chg < -1: mood_score -= 5
                elif chg < 0: mood_score -= 2
    except Exception:
        pass

    if mood_score >= 8: mood, detail = "偏乐观", "+10"
    elif mood_score >= 2: mood, detail = "中性", "+4"
    elif mood_score >= -2: mood, detail = "观望", "+2"
    elif mood_score >= -8: mood, detail = "偏悲观", "-3"
    else: mood, detail, mood_score = "恐慌", "-8", -8

    return {'mood': mood, 'detail': detail, 'score': mood_score}


def _print_atr_pred(live_price, ind):
    print("    方法: ATR波动")
    print("    第1周: {:.2f} ~ {:.2f}".format(live_price - ind['atr14']*1.5, live_price + ind['atr14']*1.5))
    print("    第2周: {:.2f} ~ {:.2f}".format(live_price - ind['atr14']*2.5, live_price + ind['atr14']*2.5))


def analyze(symbol=None, shares=0, cost_price=0):
    if symbol is None:
        print("请指定股票代码，如 analyze('001308')")
        return

    from quant.trading_calendar import trading_status
    ts = trading_status()
    if ts['status'] == '休市':
        print("今日" + ts['reason'] + "，以下数据为最近交易日收盘价，仅供参考\n")
    elif not ts['is_trading']:
        print("当前状态: " + ts['status'] + "（" + ts['reason'] + "）\n")

    try:
        print(multi_channel_news(symbol))
    except Exception as e:
        print("消息面获取失败（" + str(e) + "），继续分析...")
    print()

    q = _sina_quote(symbol)
    if 'error' in q:
        print("行情获取失败: " + q['error'])
        return

    live_price, live_time = q['price'], q['date'] + " " + q['time']
    prev_close = q['prev_close']
    if 'freshness_note' in q:
        print("  " + q['freshness_note'])

    df = _db_kline(symbol)
    if df.empty:
        cls = pd.Series([live_price])
        hi = pd.Series([q['high']])
        lo = pd.Series([q['low']])
        vol = pd.Series([q['volume']])
    else:
        cls = df['close'].copy(); hi = df['high'].copy()
        lo = df['low'].copy(); vol = df['volume'].copy()
        cls.iloc[-1] = live_price
        hi.iloc[-1] = max(q['high'], hi.iloc[-1])
        lo.iloc[-1] = min(q['low'], lo.iloc[-1])

    ind = _calc_indicators(cls, hi, lo, vol, live_price)

    print("=" * 55)
    print("  技术面分析")
    print("=" * 55)
    print("  现价: {:.2f} | 昨收: {:.2f} | 涨跌: {:+.2f} | {}".format(
        live_price, prev_close, live_price - prev_close, live_time))
    print("  ATR(14): {:.2f} | 量比: {:.2f}".format(ind['atr14'], ind['vol_ratio']))
    if ind.get('bb_warning'):
        print("  " + ind['bb_warning'])
    print()

    print("【均线】")
    for name, val in [('MA5', ind['ma5']), ('MA10', ind['ma10']), ('MA20', ind['ma20']),
                       ('MA30', ind['ma30']), ('MA60', ind['ma60'])]:
        s = 'UP' if live_price > val else 'DN'
        print("  {}: {:.2f} {} (距{:.2f})".format(name, val, s, abs(live_price - val)))

    print()
    fib_diff = ind['recent_high'] - ind['recent_low']
    fib_382 = ind['recent_low'] + fib_diff * 0.382
    fib_618 = ind['recent_low'] + fib_diff * 0.618
    print("  布林: 下{:.2f} 中{:.2f} 上{:.2f} | 位置{:.0%}".format(
        ind['bb_lower'], ind['bb_mid'], ind['bb_upper'], ind['bb_pos']))
    print("  60日低: {:.2f} | 60日高: {:.2f} | 斐波 {:.2f} / {:.2f}".format(
        ind['recent_low'], ind['recent_high'], fib_382, fib_618))
    print("  MACD: {} | KDJ: K={:.0f} D={:.0f} J={:.0f}".format(
        '金叉' if ind['macd_val'] > ind['macd_signal'] else '死叉',
        ind['k_now'], ind['d_now'], ind['j_now']))

    from quant.score import compute_score
    result = compute_score(ind, live_price)
    score = result['score']
    ma_score = result['ma_count']
    macd_golden = 1 if result['macd_golden'] else 0
    trend_score = result['trend_score']
    risk_penalty = result['risk_penalty']
    volume_bonus = result['volume_bonus']
    quality_bonus = result['quality_bonus']

    details = []
    details.append(("均线多头({}/5)".format(ma_score), "+" + str(ma_score*8),
                    "MA5:{:.2f} MA20:{:.2f} MA60:{:.2f}".format(ind['ma5'], ind['ma20'], ind['ma60'])))
    details.append(("MACD金叉" if macd_golden else "MACD死叉",
                    "+" + str(macd_golden*12) if macd_golden else "+0", ""))
    details.append(("5日涨幅", "{:+.1f}".format(min(ind['chg_5d'], 15)*2),
                    "{:+.1f}%".format(ind['chg_5d'])))
    details.append(("RSI={:.0f} 风险扣分".format(ind['rsi']), "-{:.1f}".format(risk_penalty), ""))
    if ind['j_now'] > 80:
        details.append(("KDJ超买(J={:.0f})".format(ind['j_now']), "", "短期过热"))
    details.append(("量价奖励", "{:+d}".format(volume_bonus), ""))
    if quality_bonus != 0:
        details.append(("基本面溢价", "{:+d}".format(quality_bonus), "股价{:.2f}".format(live_price)))

    rating = '强势' if score >= 70 else ('观望' if score >= 50 else ('中性' if score >= 30 else '弱势'))
    print("\n  综合评分: {}/100 ({})".format(score, rating))

    if shares > 0 and cost_price > 0:
        profit = (live_price - cost_price) * shares
        profit_pct = (live_price / cost_price - 1) * 100
        if profit_pct <= 0:
            stop_loss = min(live_price - ind['atr14'] * 2, ind['ma20'] * 0.97)
        else:
            stop_loss = max(live_price - ind['atr14'] * 2, ind['ma20'] * 0.97, cost_price * 0.95)
        candidates = [v for v in [ind['ma60'], fib_618, ind['bb_upper']] if v > live_price * 1.01]
        target = min(candidates) if candidates else max(ind['ma60'], live_price * 1.05)

        if score >= 70:
            action = "持有观望(深套中)" if profit_pct <= -20 else "加仓"
        elif score >= 50:
            action = "持有" if profit_pct > 0 else "观望"
        elif score >= 30:
            action = "减仓" if profit_pct > 5 else "减仓或止损"
        else:
            action = "止损离场" if profit_pct <= 0 else "止盈离场"

        print("  建议: " + action)
        print("  持仓: {}股 | 成本: {:.3f} | 盈亏: {:+.0f}元 ({:+.1f}%)".format(
            shares, cost_price, profit, profit_pct))
        print("  止损: {:.2f} | 目标: {:.2f}".format(stop_loss, target))
    else:
        verdict = ("买入/加仓" if score >= 70 else "轻仓试探" if score >= 50
                   else "观望" if score >= 30 else "减仓/观望")
        print("  建议: " + verdict)

    print("\n  短期预测:")
    try:
        from quant.predict import forecast as xgb_forecast
        pred_result = xgb_forecast(df=df, symbol=symbol, days=5)
        if 'error' not in pred_result:
            print("    方法: " + pred_result.get('method', 'XGBoost'))
            print("    当前价: " + str(pred_result['current']))
            for p in pred_result.get('predictions', []):
                print("    Day{}: {} ({})".format(p['day'], p['prediction'], p.get('change', '')))
        else:
            print("    " + pred_result['error'] + "，回退ATR法")
            _print_atr_pred(live_price, ind)
    except Exception as e:
        print("    XGBoost异常(" + str(e)[:50] + ")，回退ATR法")
        _print_atr_pred(live_price, ind)

    if shares > 0 and cost_price > 0:
        profit = (live_price - cost_price) * shares
        profit_pct = (live_price / cost_price - 1) * 100
        print("\n  持仓: {}股 成本{:.3f} 盈亏{:+.0f}元({:+.1f}%)".format(
            shares, cost_price, profit, profit_pct))
        print("    止损: {:.2f} | 目标: {:.2f}".format(stop_loss, target))

    print("\n  以上分析仅供参考，不构成投资建议")


if __name__ == "__main__":
    sym = sys.argv[1] if len(sys.argv) > 1 else None
    analyze(sym)

def _tencent_depth(symbol: str) -> dict:
    """腾讯五档行情: 买1-5/卖1-5价格+量，手→股"""
    code = "sz" + symbol if symbol.startswith(("0","3")) else "sh" + symbol
    url = "https://qt.gtimg.cn/q=" + code
    try:
        text = urllib.request.urlopen(url, timeout=5).read().decode("gbk")
        parts = text.split("~")
        if len(parts) < 30:
            return {}
        depth = {}
        for i, idx in enumerate(range(9, 19, 2)):
            p = float(parts[idx]) if parts[idx] else 0.0
            v = int(parts[idx+1]) * 100 if parts[idx+1] else 0
            depth["buy_" + str(i+1) + "_price"] = p
            depth["buy_" + str(i+1) + "_vol"] = v
        for i, idx in enumerate(range(19, 29, 2)):
            p = float(parts[idx]) if parts[idx] else 0.0
            v = int(parts[idx+1]) * 100 if parts[idx+1] else 0
            depth["sell_" + str(i+1) + "_price"] = p
            depth["sell_" + str(i+1) + "_vol"] = v
        return depth
    except Exception:
        return {}
