"""
盘中高频巡检脚本 — 交易时段每10分钟执行一次

职责:
  1. 交易日+交易时段校验 (非交易时段静默退出)
  2. 现有持仓: 止损/止盈/评分跌破卖出线 → 卖出
  3. 全市场扫描: 未满仓时捕捉新买入信号 → 新开仓
  4. 持仓评分强 + 有现金 + 未达25%上限 → 加仓
  5. 输出: 有动作→详细摘要, 无动作→静默(空输出)

cron 挂载: */10 9-14 * * 1-5 (脚本内部处理时段/竞态)
"""
import sys, os, json, time

# 确保可导入 quant (兼容 cron 环境)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, 'F:/Hermes-Projects')

from datetime import datetime


def _is_in_trading_window() -> tuple:
    """返回 (是否巡检窗口, 原因)。9:30-11:30, 13:00-15:00"""
    now = datetime.now()
    h, m = now.hour, now.minute
    t = h * 60 + m
    am = 9 * 60 + 30 <= t <= 11 * 60 + 30
    pm = 13 * 60 <= t <= 15 * 60
    if am or pm:
        return True, ''
    return False, f'{now.strftime("%H:%M")} 非交易时段'


def _is_early_race() -> bool:
    """9:30-9:35 窗口跳过全市场扫描, 避免与 9:31 早盘任务竞态"""
    now = datetime.now()
    return (now.hour == 9 and 30 <= now.minute < 35)


def main():
    actions = []  # 有动作的摘要行

    # 1. 交易时段校验
    ok, reason = _is_in_trading_window()
    if not ok:
        return ''  # 静默
    from quant.trading_calendar import is_trading_day
    td, _ = is_trading_day()
    if not td:
        return ''

    from quant.paper_engine import PaperEngine
    from quant.analyze_full import _sina_quote
    from quant.auto_trader import AutoTrader
    from quant.proxy_manager import ProxySession
    from quant.score import compute_score
    from quant.analyze_full import _db_kline, _calc_indicators

    eng = PaperEngine()
    early = _is_early_race()

    # 2. 持仓止损/止盈 (任何时候都检查, 含早盘竞态窗口; 六维止盈需消息面→放ProxySession内)
    try:
        from quant.proxy_manager import ProxySession
        with ProxySession():
            prices = {}
            for sym in eng.positions:
                q = _sina_quote(sym)
                if 'error' not in q:
                    prices[sym] = q['price']
            stops = eng.check_stops(prices)
            # 盘中快照: 记录实时总资产(修复"显示-0.01%实际-0.45%"问题)
            # benchmark: 沪深300指数 (s_sh000300格式: [名称,点位,涨跌额,涨跌幅,...])
            bm = None
            try:
                import urllib.request
                _req = urllib.request.Request(
                    'https://hq.sinajs.cn/list=s_sh000300',
                    headers={'Referer': 'https://finance.sina.com.cn'})
                _txt = urllib.request.urlopen(_req, timeout=6).read().decode('gbk')
                _parts = _txt.split('"')[1].split(',')
                if len(_parts) > 1 and _parts[1]:
                    bm = float(_parts[1])  # 点位在[1]不是[3]!
            except Exception:
                pass
            eng.snapshot(benchmark_value=bm)
        for s in stops:
            if 'error' in s:
                actions.append(f'⚠️ {s["symbol"]} {s.get("type","")}: {s["error"]}')
            elif s.get('type') == '错杀暂缓':
                # 错杀型: 记录加仓机会 (由第6节加仓逻辑处理)
                actions.append(f'💡 错杀暂缓 {s["symbol"]}: {s.get("reason","")}')
            else:
                actions.append(f'🔴 卖出 {s["symbol"]} {s.get("type","")}')
    except Exception as e:
        actions.append(f'⚠️ 止损检查异常: {e}')

    if early:
        # 早盘竞态窗口: 只做持仓检查, 不扫市场
        if actions:
            return '\n'.join(actions)
        return ''

    # 3. 加载自选池
    wl_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           '..', 'data', 'paper_trading', 'watchlist.json')
    if os.path.exists(wl_path):
        with open(wl_path) as f:
            wl = json.load(f).get('symbols', [])
    else:
        wl = []

    # 4. 全市场扫描 (ProxySession 一次代理)
    with ProxySession():
        trader = AutoTrader(wl)
        signals = trader.generate_signals(max_deep_scan=20)

    slots = 5 - len(eng.positions)
    buy_sigs = [s for s in signals if s['action'] == 'BUY']
    buy_sigs.sort(key=lambda x: x.get('effective_score', x.get('score', 0)), reverse=True)

    # 5. 新开仓 (未满仓)
    for sig in buy_sigs[:slots]:
        sym = sig['symbol']
        if sym in eng.positions:
            continue
        r = eng.buy(sym, sig['name'], 100, sig['price'],
                    score=sig['score'], reasons=sig.get('reasons', []),
                    indicators=sig.get('indicators', {}), sizing='intraday')
        if 'error' not in r:
            actions.append(f'🟢 新开仓 {sym} {sig["name"]} 100股 @{sig["price"]:.2f} 评分{sig["score"]}')
        else:
            actions.append(f'⏭️ 跳过 {sym} {sig["name"]}: {r["error"]}')

    # 6. 持仓加仓 (评分强 + 未达单票上限 + 现金充足)
    from quant.paper_engine import MAX_POSITION_PCT as _MPP
    for sym, p in list(eng.positions.items()):
        q = _sina_quote(sym)
        price = q.get('price', 0) or q.get('prev_close', 0)
        if price <= 0:
            continue
        # 评分确认
        try:
            df = _db_kline(sym)
            ind = _calc_indicators(df['close'], df['high'], df['low'], df['volume'],
                                   price, realtime_vol=q.get('volume', 0))
            s = compute_score(ind, price)
        except Exception:
            continue
        if s['score'] < 60:
            continue
        cur_mv = sum(l.shares * l.cost for l in p.lots)
        headroom = 50000 * _MPP - cur_mv
        if headroom < 100:
            continue
        add_shares = int(headroom / price / 100) * 100
        if add_shares < 100:
            continue
        if add_shares * price > eng.cash:
            add_shares = int(eng.cash / price / 100) * 100
        if add_shares < 100:
            continue
        r = eng.buy(sym, p.name, add_shares, price, score=s['score'], sizing='intraday_add')
        if 'error' not in r:
            actions.append(f'➕ 加仓 {sym} {p.name} {add_shares}股 @{price:.2f} 评分{s["score"]}')
        else:
            actions.append(f'⏭️ 加仓跳过 {sym}: {r["error"]}')

    # 7. 输出 — 规则: 有操作(买卖/加仓)才发消息, 无操作静默不刷屏
    # 过滤出真实交易动作 (跳过/警告类不算操作)
    real_trades = [a for a in actions if any(k in a for k in ['卖出', '新开仓', '加仓 '])]
    if not real_trades:
        return ''  # 无操作 → 静默 (快照/止损已在上面执行, 不影响)

    header = f'🕐 盘中巡检 {datetime.now().strftime("%H:%M")}'
    # 持仓状态行: 明确区分 [盈亏%] 和 [仓位%]
    pos_lines = []
    try:
        for sym, p in eng.positions.items():
            q = _sina_quote(sym)
            price = q.get('price', 0) or q.get('prev_close', 0)
            shares = p.total_shares
            if shares <= 0 or price <= 0:
                continue
            avg = p.avg_cost
            pnl_pct = (price / avg - 1) * 100 if avg else 0
            pos_pct = (sum(l.shares * l.cost for l in p.lots)) / 50000 * 100
            emoji = '🟢' if pnl_pct > 0 else '🔴' if pnl_pct < 0 else '⚪'
            pos_lines.append(
                f'{emoji} {p.name}({sym}) 盈亏{pnl_pct:+.2f}% | 仓位{pos_pct:.1f}% | 现价{price:.2f}')
    except Exception:
        pass
    summary = eng.summary()
    footer = f'📊 总资产¥{summary["总资产"]:,.2f} ({summary["累计收益"]}) 现金¥{eng.cash:,.2f}'
    # 有交易动作时写同步日志, 让桌面端AI知道
    try:
        from quant.sync_guard import write_entry
        traded = [a for a in actions if '新开仓' in a or '加仓 ' in a or '卖出' in a]
        if traded:
            write_entry('feishu', ['quant/data/paper_trading/account.json'],
                        '盘中巡检交易: ' + '; '.join(traded))
    except Exception:
        pass
    return '\n'.join([header] + pos_lines + real_trades + [footer])


if __name__ == '__main__':
    try:
        out = main()
        if out:
            print(out)
    except Exception as e:
        print(f'⚠️ 巡检异常: {e}')
