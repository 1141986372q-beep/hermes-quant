"""
风控模块 v1 — 仓位管理/止损/凯利公式/日亏损限额
对标: vnpy风控引擎
"""
import numpy as np
import json
import os

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'risk_config.json')
STATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'risk_state.json')


def save_risk_state(state: dict):
    """持久化风控状态（回撤/熔断标记）"""
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    with open(STATE_PATH, 'w', encoding='utf-8') as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def load_risk_state() -> dict:
    if os.path.exists(STATE_PATH):
        try:
            with open(STATE_PATH, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {'drawdown': 0, 'frozen': False, 'last_trade': None, 'max_capital': 0, 'current_capital': 0}


def position_size_kelly(win_rate: float, avg_win: float, avg_loss: float, capital: float,
                         max_position_pct: float = 0.25) -> dict:
    """
    凯利公式仓位计算
    f* = (p*b - q) / b
    p=胜率, b=盈亏比(avg_win/avg_loss), q=1-p
    """
    if avg_loss <= 0:
        return {'error': 'avg_loss必须为正值'}

    b = avg_win / avg_loss
    q = 1 - win_rate
    kelly_f = (win_rate * b - q) / b if b > 0 else 0

    # 实际使用半凯利
    half_kelly = max(0, kelly_f * 0.5)
    # 限制最大仓位
    position_pct = min(half_kelly, max_position_pct)
    shares = int(capital * position_pct / 100) * 100 if capital > 0 else 0

    return {
        'kelly_full': round(kelly_f * 100, 1),
        'kelly_half': round(half_kelly * 100, 1),
        'recommended_pct': round(position_pct * 100, 1),
        'recommended_shares': shares,
        'formula': f'f* = ({win_rate:.0%}×{b:.1f} - {q:.0%}) / {b:.1f}',
        'advice': '满仓' if kelly_f > 0.5 else '重仓' if kelly_f > 0.25 else '半仓' if kelly_f > 0.1 else '轻仓' if kelly_f > 0 else '不参与',
    }


def atr_stop(current_price: float, atr: float, multiplier: float = 2.0, direction: str = 'long') -> float:
    """ATR止损 — 最经典的趋势跟踪止损"""
    if direction == 'long':
        return round(current_price - atr * multiplier, 2)
    return round(current_price + atr * multiplier, 2)


def trailing_stop(entry_price: float, current_price: float, trail_pct: float = 0.05) -> dict:
    """移动止损 — 从最高点回撤trail_pct触发。entry_price为用户实际入场价"""
    # 如果有持仓历史，应该用持仓期间的最高价；这里简化为当前价
    effective_entry = max(entry_price, current_price * 0.9)  # 确保止损不低于入场价90%
    stop_price = round(max(current_price * (1 - trail_pct), effective_entry * 0.98), 2)
    profit_pct = round((current_price / entry_price - 1) * 100, 2)
    return {
        'stop_price': stop_price,
        'current_profit': profit_pct,
        'locked_profit': round((stop_price / entry_price - 1) * 100, 2),
        'trail_pct': f'{trail_pct:.0%}',
    }


def daily_risk_check(holdings: list, daily_loss_limit: float = 5000) -> dict:
    """
    日亏损限额检查
    holdings: [{'symbol':'001308','shares':1900,'cost':18.40}, ...]
    """
    from quant.analyze_full import _sina_quote
    total_mv = 0
    total_cost = 0
    total_day_pnl = 0
    positions = []

    for h in holdings:
        q = _sina_quote(h['symbol'])
        if 'error' in q:
            continue
        mv = q['price'] * h['shares']
        cost_total = h['cost'] * h['shares']
        day_chg_amt = (q['price'] - q['prev_close']) * h['shares']
        total_mv += mv
        total_cost += cost_total
        total_day_pnl += day_chg_amt

        positions.append({
            'symbol': h['symbol'],
            'name': q.get('name', ''),
            'price': q['price'],
            'day_chg': round(day_chg_amt, 0),
        })

    # 如果今天亏损超过限额
    loss_ratio = abs(total_day_pnl) / daily_loss_limit if daily_loss_limit > 0 else 0
    if total_day_pnl < -daily_loss_limit:
        status = '🚨 日亏损超限, 建议停止交易'
    elif total_day_pnl < -daily_loss_limit * 0.7:
        status = '⚠️ 日亏损接近限额'
    else:
        status = '✅ 风险可控'

    return {
        'total_day_pnl': round(total_day_pnl, 0),
        'daily_limit': daily_loss_limit,
        'loss_ratio': round(loss_ratio * 100, 1),
        'status': status,
        'positions': positions,
    }


def comprehensive_risk_report(holdings: list) -> str:
    """综合风控报告"""
    if not holdings:
        return "无持仓"

    from quant.data_engine import load_daily
    from quant.analyze_full import _sina_quote

    lines = ["=" * 50, "  🛡️ 风控报告", "=" * 50]

    total_mv, total_cost = 0, 0
    for h in holdings:
        q = _sina_quote(h['symbol'])
        if 'error' in q:
            continue
        df = load_daily(symbols=[h['symbol']], start_date='20240101')
        mv = q['price'] * h['shares']
        total_mv += mv
        total_cost += h['cost'] * h['shares']

        # ATR止损
        if not df.empty:
            hi, lo, cls = df['high'].values, df['low'].values, df['close'].values
            tr = np.maximum(hi[-14:] - lo[-14:],
                           np.maximum(np.abs(hi[-14:] - np.roll(cls[-15:-1], 1)[-14:]),
                                      np.abs(lo[-14:] - np.roll(cls[-15:-1], 1)[-14:])))
            atr_val = tr.mean()

            stop = atr_stop(q['price'], atr_val)
            trail = trailing_stop(h['cost'], q['price'], 0.05)
            pnl = (q['price'] - h['cost']) * h['shares']

            lines.append(f"\n  {q['name']}({h['symbol']}) {h['shares']}股")
            lines.append(f"  现价:{q['price']:.2f} 成本:{h['cost']:.3f} 盈亏:{pnl:+,.0f}")
            lines.append(f"  ATR止损:{stop} 移动止盈:{trail['stop_price']}")

    lines.append(f"\n  总市值:{total_mv:,.0f} 总成本:{total_cost:,.0f}")
    pnl_total = total_mv - total_cost
    lines.append(f"  总盈亏:{pnl_total:+,.0f} ({(total_mv/total_cost-1)*100:+.2f}%)")

    return "\n".join(lines)


def check_drawdown_meltdown(initial_capital: float = 100000, current_capital: float = None) -> dict:
    """回撤熔断检查 — 自动存取持久化状态"""
    if current_capital is None:
        current_capital = initial_capital
    state = load_risk_state()
    if state['frozen']:
        return {'status': '熔断中', 'action': '禁止交易', 'frozen': True}
    # max_capital 至少从初始本金开始
    if state['max_capital'] < initial_capital:
        state['max_capital'] = initial_capital
    if current_capital > state['max_capital']:
        state['max_capital'] = current_capital
    dd = (state['max_capital'] - current_capital) / state['max_capital'] * 100 if state['max_capital'] > 0 else 0
    state['drawdown'] = round(dd, 2)
    state['current_capital'] = current_capital
    if dd > 20:
        state['frozen'] = True
        save_risk_state(state)
        return {'status': '回撤{:.1f}% 熔断'.format(dd), 'action': '清仓', 'frozen': True, 'drawdown': dd}
    elif dd > 10:
        save_risk_state(state)
        return {'status': '回撤{:.1f}%'.format(dd), 'action': '减半仓', 'frozen': False, 'drawdown': dd}
    save_risk_state(state)
    return {'status': '回撤{:.1f}%'.format(dd), 'action': '正常', 'frozen': False, 'drawdown': dd}


def reset_meltdown():
    """手动解除熔断"""
    state = load_risk_state()
    state['frozen'] = False
    state['drawdown'] = 0
    state['max_capital'] = state.get('current_capital', 0)
    save_risk_state(state)
    return True
