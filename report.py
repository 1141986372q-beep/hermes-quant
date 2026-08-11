"""
日收益计算 + 性能报表 v1.0
"""
import json, os, numpy as np
from datetime import datetime

_PROJ = os.path.dirname(os.path.abspath(__file__)) if '__file__' in dir() else os.path.dirname(os.path.abspath(__file__))
_DATA = os.path.join(_PROJ, 'data', 'paper_trading')


def compute_daily_metrics() -> dict:
    """从 account.json 计算日收益率、累计收益、最大回撤、夏普比率、胜率"""
    path = os.path.join(_DATA, 'account.json')
    if not os.path.exists(path):
        return {'error': 'account.json 不存在'}

    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    snaps = data.get('snapshots', [])
    trades = data.get('trades', [])
    cash = data.get('cash', 50000)

    if len(snaps) < 2:
        return {
            'total_return': 0, 'daily_returns': [], 'max_dd': 0,
            'sharpe': 0, 'win_rate': 0, 'total_trades': len(trades),
            'avg_daily_return': 0, 'best_day': 0, 'worst_day': 0,
            'current_value': cash, 'days': len(snaps),
        }

    values = [s['total_value'] for s in snaps]
    initial = values[0] if values[0] else 50000
    total_return = (values[-1] / initial - 1) * 100

    # Daily returns
    daily_rets = []
    for i in range(1, len(values)):
        if values[i - 1] and values[i - 1] > 0:
            daily_rets.append((values[i] / values[i - 1] - 1) * 100)
        else:
            daily_rets.append(0)

    # Max drawdown
    peak = values[0]
    max_dd = 0
    for v in values:
        if v > peak: peak = v
        dd = (v / peak - 1) * 100 if peak > 0 else 0
        if dd < max_dd: max_dd = dd

    # Sharpe ratio
    daily_arr = np.array(daily_rets) / 100
    sharpe = (np.mean(daily_arr) / np.std(daily_arr) * np.sqrt(252)) if np.std(daily_arr) > 0 else 0

    # Win rate
    sells = [t for t in trades if t.get('action') == 'SELL']
    wins = sum(1 for t in sells if t.get('pnl', 0) > 0)
    wr = wins / len(sells) * 100 if sells else 0

    # Monthly returns
    monthly = {}
    for s in snaps:
        month = s.get('date', '')[:7]
        if month not in monthly:
            monthly[month] = s.get('total_value', 0)

    return {
        'total_return': round(total_return, 2),
        'daily_returns': [round(r, 4) for r in daily_rets],
        'max_dd': round(max_dd, 2),
        'sharpe': round(float(sharpe), 2),
        'win_rate': round(wr, 1),
        'total_trades': len(trades),
        'avg_daily_return': round(np.mean(daily_rets), 4) if daily_rets else 0,
        'best_day': round(max(daily_rets), 2) if daily_rets else 0,
        'worst_day': round(min(daily_rets), 2) if daily_rets else 0,
        'current_value': values[-1],
        'days': len(snaps),
        'monthly_values': monthly,
    }
