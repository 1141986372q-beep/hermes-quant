"""
策略模板库 v1 — 网格交易 | 海龟交易 | 动量反转 | 布林突破 | 均值回归 | RSI择时
"""
import pandas as pd
import numpy as np
from dataclasses import dataclass


def _calc_position(cash: float, price: float, initial_capital: float = 300000, max_pct: float = None) -> tuple:
    """计算仓位：至少买1手(100股)，资金不足则买不起返回(0,0)。v3.6加入仓位上限"""
    if max_pct is None:
        max_pct = MAX_POSITION_PCT
    max_shares = int(cash / price / 100) * 100
    if max_shares < 100:
        return 0, 0  # 买不起一手
    # 仓位上限限制
    position_limit = int(initial_capital * max_pct / price / 100) * 100
    shares = max(100, min(max_shares, position_limit))
    return shares, shares * price

# 交易成本：印花税0.05%(卖) + 佣金0.025%(买+卖) + 滑点0.1%
BUY_COST = 0.00025   # 佣金
SELL_COST = 0.00075  # 佣金+印花税
SLIPPAGE = 0.001     # 滑点
MAX_POSITION_PCT = 0.25  # 单次最大仓位比例（风控）

def _buy(cash, price, shares):
    """买入：扣滑点+佣金"""
    cost = price * (1 + SLIPPAGE) * shares
    fee = cost * BUY_COST
    return cash - cost - fee

def _sell(cash, price, shares):
    """卖出：扣滑点+佣金+印花税"""
    revenue = price * (1 - SLIPPAGE) * shares
    fee = revenue * SELL_COST
    return cash + revenue - fee


# =============================================
# 1. 网格交易策略 (Grid Trading)
# =============================================
def grid_strategy(df: pd.DataFrame, grid_num: int = 10, mode: str = 'neutral') -> dict:
    """
    网格交易：在价格区间内设置N个网格，低买高卖
    mode: 'neutral'中性 | 'long'做多 | 'short'做空
    """
    cls = df['close'].values
    hi, lo = df['high'].values, df['low'].values

    if len(cls) < 60:
        return {'error': '数据不足'}

    # 确定网格区间（近60日高低点）
    recent_high = hi[-60:].max()
    recent_low = lo[-60:].min()
    center = (recent_high + recent_low) / 2
    grid_width = (recent_high - recent_low) / grid_num

    # 当前价格在网格中的位置
    current = cls[-1]
    grid_pos = (current - recent_low) / (recent_high - recent_low)

    # 回测模拟（强制最终清仓）
    positions = []
    cash = 300000
    shares = 0
    grid_buy_levels = [recent_low + i * grid_width for i in range(grid_num)]
    grid_sell_levels = [lvl + grid_width * 1.05 for lvl in grid_buy_levels[:-1]]

    trades = []
    bought_at = {}

    for i in range(60, len(cls)):
        price = cls[i]
        # 检查网格买入
        for j, level in enumerate(grid_buy_levels):
            if price <= level and j not in bought_at and cash >= price * 100:
                buy_qty = 100
                cash = _buy(cash, price, buy_qty)
                shares += buy_qty
                bought_at[j] = price
                trades.append((i, 'BUY', price, buy_qty))

        # 检查网格卖出
        for j, level in enumerate(grid_sell_levels):
            if j in bought_at and price >= level:
                sell_qty = min(100, shares)
                cash = _sell(cash, price, sell_qty)
                shares -= sell_qty
                trades.append((i, 'SELL', price, sell_qty))
                del bought_at[j]

    # 最终清仓
    if shares > 0:
        cash = _sell(cash, cls[-1], shares)
        trades.append((len(cls)-1, 'CLOSE', cls[-1], shares))
        shares = 0

    final_value = cash + shares * cls[-1]
    total_return = (final_value / 300000 - 1) * 100

    return {
        'strategy': '网格交易',
        'grid_center': round(center, 2),
        'grid_low': round(recent_low, 2),
        'grid_high': round(recent_high, 2),
        'grid_num': grid_num,
        'current_position': f'{grid_pos:.0%}',
        'total_return': f'{total_return:+.1f}%',
        'trades': len(trades),
        'suggestion': _grid_suggestion(grid_pos, current, recent_low, recent_high),
    }


def _grid_suggestion(pos, current, low, high):
    if pos < 0.2:
        return '🔴 价格在网格下沿，适合开始建仓'
    elif pos < 0.4:
        return '🟡 价格偏低区域，可逐步建仓'
    elif pos < 0.6:
        return '⏸️ 价格中枢区域，持有为主'
    elif pos < 0.8:
        return '🟡 价格偏高区域，可逐步减仓'
    else:
        return '🔴 价格在网格上沿，建议清仓观望'


# =============================================
# 2. 海龟交易策略 (Turtle Trading)
# =============================================
def turtle_strategy(df: pd.DataFrame, 
                    entry_period: int = 20, 
                    exit_period: int = 10,
                    atr_period: int = 20,
                    risk_per_trade: float = 0.02) -> dict:
    """
    海龟交易法则：
    - 入场：价格突破 entry_period 日最高价
    - 出场：价格跌破 exit_period 日最低价
    - 仓位：基于 ATR 波动率调整
    """
    cls = df['close'].values
    hi = df['high'].values
    lo = df['low'].values

    if len(cls) < entry_period + 10:
        return {'error': '数据不足'}

    # 计算 ATR
    tr_hl = hi - lo
    tr_hc = np.abs(hi - np.roll(cls, 1))
    tr_lc = np.abs(lo - np.roll(cls, 1))
    tr = np.maximum(np.maximum(tr_hl, tr_hc), tr_lc)
    atr = pd.Series(tr).rolling(atr_period).mean().values

    # Donchian 通道
    donchian_high = pd.Series(hi).rolling(entry_period).max().values
    donchian_low = pd.Series(lo).rolling(exit_period).min().values

    # 回测
    cash = 300000
    shares = 0
    position = None  # None=空仓, 'long'=做多
    trades = []

    for i in range(entry_period, len(cls)):
        price = cls[i]
        if position is None:
            # 入场信号
            if hi[i] >= donchian_high[i - 1] and atr[i] > 0:
                shares = int(cash * risk_per_trade / atr[i] / 100) * 100
                # 仓位上限约束（v3.6）
                max_pos = int(300000 * MAX_POSITION_PCT / price / 100) * 100
                shares = max(100, min(shares, max_pos))
                cash = _buy(cash, price, shares)
                position = 'long'
                trades.append((i, 'ENTRY', price, shares))
        else:
            # 离场信号
            if lo[i] <= donchian_low[i - 1]:
                cash = _sell(cash, cls[i], shares)
                trades.append((i, 'EXIT', price, shares))
                shares = 0
                position = None

    final_value = cash + shares * cls[-1]
    total_return = (final_value / 300000 - 1) * 100

    # 当前信号
    current_dh = pd.Series(hi).rolling(entry_period).max().iloc[-1]
    current_dl = pd.Series(lo).rolling(exit_period).min().iloc[-1]

    signal = 'WAIT'
    if hi[-1] > donchian_high[-2]:
        signal = 'BUY (突破入场)'
    elif lo[-1] < donchian_low[-2]:
        signal = 'SELL (跌破出场)'

    return {
        'strategy': '海龟交易',
        'entry_channel': round(donchian_high[-1], 2),
        'exit_channel': round(donchian_low[-1], 2),
        'atr': round(atr[-1], 2) if atr[-1] > 0 else 'N/A',
        'current_price': round(cls[-1], 2),
        'signal': signal,
        'total_return': f'{total_return:+.1f}%',
        'trades': len(trades),
        'position_size_pct': f'{risk_per_trade:.0%}',
    }


# =============================================
# 3. 动量反转策略 (Momentum + Reversal)
# =============================================
def momentum_reversal_strategy(df: pd.DataFrame,
                                lookback: int = 20,
                                hold_days: int = 5) -> dict:
    """
    动量+反转双信号：
    - 短期（5日）反转效应：跌多了买，涨多了卖
    - 中期（20日）动量效应：趋势延续
    """
    cls = df['close'].values

    if len(cls) < lookback + hold_days + 10:
        return {'error': '数据不足'}

    # 计算多周期收益
    ret_5d = pd.Series(cls).pct_change(5).values
    ret_20d = pd.Series(cls).pct_change(lookback).values
    vol_20d = pd.Series(cls).pct_change().rolling(20).std().values

    # 回测
    cash = 300000
    shares = 0
    trades = []
    daily_returns = []

    for i in range(lookback + 5, len(cls) - hold_days):
        # 信号（NaN保护）
        momentum = ret_20d[i] if np.isfinite(ret_20d[i]) else 0  # 中期动量
        reversal = -ret_5d[i] if np.isfinite(ret_5d[i]) else 0   # 短期反转（取反）

        # 综合信号
        signal = 0.6 * momentum + 0.4 * reversal

        if signal > 0.05 and shares == 0:
            # 买入
            shares = _calc_position(cash, cls[i])[0]
            cash = _buy(cash, cls[i], shares)
            trades.append((i, 'BUY', cls[i], shares))
        elif signal < -0.03 and shares > 0:
            # 卖出
            cash = _sell(cash, cls[i], shares)
            trades.append((i, 'SELL', cls[i], shares))
            shares = 0

    final_value = cash + shares * cls[-1]
    total_return = (final_value / 300000 - 1) * 100

    # 当前多空信号
    current_mom = ret_20d[-1] if not np.isnan(ret_20d[-1]) else 0
    current_rev = -ret_5d[-1] if not np.isnan(ret_5d[-1]) else 0
    current_signal = 0.6 * current_mom + 0.4 * current_rev

    if current_signal > 0.05:
        bias = "🟢 偏多"
    elif current_signal > -0.03:
        bias = "⏸️ 中性"
    else:
        bias = "🔴 偏空"

    return {
        'strategy': '动量反转',
        'momentum_20d': f'{current_mom:+.2%}',
        'reversal_5d': f'{current_rev:+.2%}',
        'current_bias': bias,
        'total_return': f'{total_return:+.1f}%',
        'trades': len(trades),
        'params': f'动量权重60% 反转权重40% 持有{hold_days}天',
    }


# =============================================
# 4. 布林带突破 (Bollinger Breakout)
# =============================================
def bollinger_breakout(df: pd.DataFrame, period: int = 20, std: float = 2.0) -> dict:
    cls, hi, lo = df['close'].values, df['high'].values, df['low'].values
    if len(cls) < period + 10: return {'error': '数据不足'}
    ma = pd.Series(cls).rolling(period).mean().values
    sd = pd.Series(cls).rolling(period).std().values
    upper, lower = ma + std * sd, ma - std * sd
    bb_pos = (cls - lower) / (upper - lower + 1e-10)
    cash, shares, trades = 300000, 0, []
    position = None
    for i in range(period, len(cls)):
        if position is None and hi[i] >= upper[i-1]:
            shares = _calc_position(cash, cls[i])[0]; 
            if shares == 0: continue
            cash = _buy(cash, cls[i], shares); position='long'
            trades.append((i, 'BUY', cls[i], shares))
        elif position and lo[i] <= lower[i-1]:
            cash = _sell(cash, cls[i], shares); shares=0; position=None
            trades.append((i, 'SELL', cls[i], shares))
    final = cash + shares * cls[-1]
    return {'strategy':'布林突破','upper':round(upper[-1],2),'mid':round(ma[-1],2),'lower':round(lower[-1],2),
            'bb_pos':f'{bb_pos[-1]:.0%}','current':round(cls[-1],2),
            'signal':'BUY' if hi[-1]>upper[-2] else 'SELL' if lo[-1]<lower[-2] else 'HOLD',
            'total_return':f'{(final/300000-1)*100:+.1f}%','trades':len(trades)}


# =============================================
# 5. 均值回归 (Mean Reversion)
# =============================================
def mean_reversion(df: pd.DataFrame, lookback: int = 20, threshold: float = 1.8) -> dict:
    cls = df['close'].values
    if len(cls) < lookback + 10: return {'error': '数据不足'}
    ma = pd.Series(cls).rolling(lookback).mean().values
    sd = pd.Series(cls).rolling(lookback).std().values
    zscore = (cls - ma) / (sd + 1e-10)
    cash, shares, trades = 300000, 0, []
    for i in range(lookback, len(cls)):
        if shares == 0 and zscore[i] < -threshold:
            s, cost = _calc_position(cash, cls[i])
            if s == 0: continue
            shares = s; cash = _buy(cash, cls[i], s)
            trades.append((i, 'BUY(超跌)', cls[i], shares))
        elif shares > 0 and zscore[i] > threshold:
            cash = _sell(cash, cls[i], shares); trades.append((i, 'SELL(超涨)', cls[i], shares)); shares=0
    final = cash + shares * cls[-1]
    return {'strategy':'均值回归','zscore':round(zscore[-1],2),'ma':round(ma[-1],2),
            'current':round(cls[-1],2),'total_return':f'{(final/300000-1)*100:+.1f}%',
            'signal':'超跌买入' if zscore[-1]<-threshold else '超涨卖出' if zscore[-1]>threshold else '区间持有','trades':len(trades)}


# =============================================
# 6. RSI 择时 (RSI Timing)
# =============================================
def rsi_timing(df: pd.DataFrame, period: int = 14, oversold: int = 30, overbought: int = 70) -> dict:
    cls = df['close'].values
    if len(cls) < period + 10: return {'error': '数据不足'}
    delta = np.diff(cls, prepend=cls[0])
    gain = np.where(delta>0, delta, 0); loss = np.where(delta<0, -delta, 0)
    ag = pd.Series(gain).rolling(period).mean().values; al = pd.Series(loss).rolling(period).mean().values
    rsi = 100 - 100/(1 + np.divide(ag, al, out=np.full_like(ag,100), where=al!=0))
    cash, shares, trades = 300000, 0, []
    for i in range(period, len(cls)):
        if rsi[i] < oversold and shares == 0:
            s, cost = _calc_position(cash, cls[i])
            if s == 0: continue
            shares = s; cash = _buy(cash, cls[i], s)
            trades.append((i, 'BUY', cls[i], shares))
        elif rsi[i] > overbought and shares > 0:
            cash = _sell(cash, cls[i], shares); trades.append((i, 'SELL', cls[i], shares)); shares=0
    final = cash + shares * cls[-1]
    return {'strategy':'RSI择时','rsi':round(rsi[-1],1),'current':round(cls[-1],2),
            'signal':'超卖买入' if rsi[-1]<oversold else '超买卖出' if rsi[-1]>overbought else '持有观望',
            'total_return':f'{(final/300000-1)*100:+.1f}%','trades':len(trades)}


# =============================================
# 综合策略报告
# =============================================
def strategy_report(df: pd.DataFrame) -> dict:
    """一键运行六个策略并输出对比，自动标注过度拟合"""
    results = {
        'grid': grid_strategy(df),
        'turtle': turtle_strategy(df),
        'momentum': momentum_reversal_strategy(df),
        'bollinger': bollinger_breakout(df),
        'mean_rev': mean_reversion(df),
        'rsi': rsi_timing(df),
    }
    # 策略收益异常检测：>30%标注过拟合警告
    overfit_count = 0
    for k, v in results.items():
        ret_str = v.get('total_return', '0%')
        try:
            ret_val = float(str(ret_str).replace('%', '').replace('+', ''))
            if abs(ret_val) > 30:
                v['overfit_warning'] = f'⚠️ 收益{ret_val:+.1f}%，可能过拟合，实盘不可复现'
                overfit_count += 1
            if abs(ret_val) > 50:
                v['overfit_warning'] = f'🚨 收益{ret_val:+.1f}%，极度异常，大概率回测公式错误'
        except (ValueError, TypeError):
            pass
    
    # 数据不足警告
    data_days = len(df)
    if data_days < 250:
        results['_data_warning'] = f'⚠️ 仅{data_days}个交易日数据，策略回测不可靠（需≥250天）'
    
    # 多策略过拟合聚合警告
    if overfit_count >= 2:
        results['_overfit_aggregate'] = f'🚨 {overfit_count}/6策略触发过拟合警告，该股历史波动异常，量化指标参考价值有限'
    
    return results


if __name__ == '__main__':
    from quant.data_engine import load_daily
    df = load_daily(symbols=['001308'], start_date='20230101')
    if not df.empty:
        report = strategy_report(df)
        for name, result in report.items():
            print(f'\n=== {result["strategy"]} ===')
            for k, v in result.items():
                if k not in ('strategy', 'error'):
                    print(f'  {k}: {v}')


# ═══════════════════════════════════════════════════════════
# 策略训练器 — 跨多只股票评估策略表现
# ═══════════════════════════════════════════════════════════
def strategy_trainer(symbols, n_stocks=30):
    """对随机 N 只股票运行全部策略，排名并返回最优策略"""
    import sqlite3, random
    from quant.data_engine import load_daily

    if len(symbols) > n_stocks:
        symbols = random.sample(symbols, n_stocks)

    strategy_scores = {
        'grid': [], 'turtle': [], 'momentum': [],
        'bollinger': [], 'mean_rev': [], 'rsi': []
    }
    detail_results = []
    skipped = 0

    for sym in symbols:
        try:
            df = load_daily(symbols=[sym], start_date='20230101')
            if df is None or df.empty or len(df) < 120:
                skipped += 1
                continue
            report = strategy_report(df)
            for name, result in report.items():
                if name.startswith('_'): continue
                try:
                    ret_str = str(result.get('total_return', '0%'))
                    ret_val = float(ret_str.replace('%', '').replace('+', ''))
                    strategy_scores[name].append(ret_val)
                    detail_results.append({
                        'symbol': sym, 'strategy': name,
                        'return': round(ret_val, 2),
                        'trades': result.get('trades', 0),
                        'win_rate': result.get('win_rate', 0),
                    })
                except (ValueError, TypeError):
                    pass
        except Exception:
            skipped += 1
            continue

    # Rank strategies by average return
    ranking = []
    for name, scores in strategy_scores.items():
        if scores:
            avg_ret = sum(scores) / len(scores)
            max_ret = max(scores)
            min_ret = min(scores)
            count = len(scores)
            ranking.append({
                'name': name,
                'avg_return': round(avg_ret, 2),
                'max_return': round(max_ret, 2),
                'min_return': round(min_ret, 2),
                'count': count,
                'score': round(avg_ret * count / (1 + abs(min_ret)) * 100, 1),
            })

    ranking.sort(key=lambda x: -x['score'])

    return {
        'ranking': ranking,
        'best_strategy': ranking[0]['name'] if ranking else None,
        'n_tested': len(detail_results),
        'n_skipped': skipped,
        'tested_symbols': len(symbols),
        'top_trades': sorted(detail_results, key=lambda x: -x['return'])[:10],
    }
