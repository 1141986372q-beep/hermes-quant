"""
模拟交易引擎 v2.2 - T+1批次追踪 | 限价单 | 风险平价 | 交易日校验
"""
import json, os, numpy as np
from datetime import datetime
from dataclasses import dataclass, field
from typing import Dict, List

INITIAL_CAPITAL = 50_000
MAX_POSITION_PCT = 0.33  # 单票仓位上限 33% (2026-08-11 用户从25%上调, 提升资金利用率)
MAX_POSITIONS = 5
MAX_DAILY_LOSS_PCT = 0.03
MAX_DRAWDOWN_PCT = 0.15
MIN_COMMISSION = 0  # 免5: 最低佣金0元 (设为5则最低5元)
BUY_COST = 0.0001   # 万一佣金
SELL_COST = 0.0006  # 万一佣金 + 0.05%印花税

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'paper_trading')

def _check_can_trade():
    """交易日+交易时段双重校验"""
    from quant.trading_calendar import is_trading_day, trading_status
    is_td, reason = is_trading_day()
    if not is_td: return False, reason
    status = trading_status()
    if not status.get('is_trading'):
        return False, f"非交易时段 - {status.get('reason', '休市')}"
    return True, ""

@dataclass
class Lot:
    """持仓批次：记录每笔买入的日期、数量、成本"""
    shares: int; cost: float; date: str

@dataclass
class Position:
    symbol: str; name: str = ""
    lots: List[Lot] = field(default_factory=list)
    trail_peak: float = 0.0  # 移动止盈峰值(持久化, 跨进程不丢失)

    @property
    def total_shares(self): return sum(l.shares for l in self.lots)

    @property
    def avg_cost(self):
        total = sum(l.shares * l.cost for l in self.lots)
        return total / self.total_shares if self.total_shares else 0

    @property
    def available_shares(self):
        """可卖股数：排除今日买入的批次"""
        today = datetime.now().strftime("%Y-%m-%d")
        return sum(l.shares for l in self.lots if l.date != today)

    @property
    def locked_shares(self):
        """T+1锁定股数：今日买入不可卖"""
        today = datetime.now().strftime("%Y-%m-%d")
        return sum(l.shares for l in self.lots if l.date == today)

@dataclass
class TradeRecord:
    date: str = ""; action: str = ""; symbol: str = ""; name: str = ""
    shares: int = 0; price: float = 0; score: float = 0

class PaperEngine:
    def __init__(self, initial_capital=INITIAL_CAPITAL, db_dir=None):
        self.initial_capital = initial_capital
        self.cash = initial_capital
        self.positions: Dict[str, Position] = {}
        self.trades: List[TradeRecord] = []
        self.snapshots = []
        # 可配置存储目录: 测试传入临时目录隔离, 默认真实账户
        self.db_dir = db_dir or DB_PATH
        os.makedirs(self.db_dir, exist_ok=True)
        self._load()

    def _load(self):
        p = os.path.join(self.db_dir, 'account.json')
        if os.path.exists(p):
            try:
                with open(p) as f: d = json.load(f)
                self.cash = d.get('cash', self.initial_capital)
                for s, v in d.get('positions', {}).items():
                    lots_raw = v.get('lots', [])
                    if lots_raw:
                        lots = [Lot(ll['shares'], ll['cost'], ll.get('date', '')) for ll in lots_raw]
                    else:
                        # 兼容旧格式
                        lots = [Lot(v.get('shares', 0), v.get('cost', 0), v.get('buy_date', ''))]
                    pos = Position(s, v.get('name', ''), lots)
                    pos.trail_peak = float(v.get('trail_peak', 0) or 0)  # 恢复持久化峰值
                    self.positions[s] = pos
                for t in d.get('trades', []):
                    self.trades.append(TradeRecord(t.get('date',''), t.get('action',''), t.get('symbol',''), t.get('name',''), t.get('shares',0), t.get('price',0), t.get('score',0)))
                self.snapshots = d.get('snapshots', [])
            except: pass

    def _save(self):
        with open(os.path.join(self.db_dir, 'account.json'), 'w', encoding='utf-8') as f:
            json.dump({
                'cash': self.cash,
                'positions': {s: {
                    'name': p.name,
                    'lots': [{'shares': l.shares, 'cost': l.cost, 'date': l.date} for l in p.lots],
                    'trail_peak': p.trail_peak  # 持久化移动止盈峰值
                } for s, p in self.positions.items()},
                'trades': [{'date': t.date, 'action': t.action, 'symbol': t.symbol, 'name': t.name, 'shares': t.shares, 'price': t.price, 'score': t.score} for t in self.trades],
                'snapshots': self.snapshots
            }, f, ensure_ascii=False, indent=2, default=str)

    def total_value(self):
        from quant.analyze_full import _sina_quote
        mv = 0
        for sym, p in self.positions.items():
            q = _sina_quote(sym)
            if 'error' not in q and q.get('price', 0) > 0:
                price = q['price']
            else:
                # 行情失败时用成本价兜底，避免市值误算为0 → 假亏损/假回撤
                price = p.avg_cost if p.avg_cost > 0 else 0
            mv += price * p.total_shares
        return self.cash + mv

    def equal_weight_position(self, price: float) -> int:
        """等权仓位：现金等分 / MAX_POSITIONS """
        if price <= 0:
            return 0
        target_value = self.cash * MAX_POSITION_PCT
        shares = int(target_value / price / 100) * 100
        return max(shares, 100) if shares >= 100 else 0

    def total_return_pct(self):
        return (self.total_value() / self.initial_capital - 1) * 100 if self.initial_capital else 0

    def max_drawdown(self):
        if not self.snapshots: return 0
        peak = max(s['total_value'] for s in self.snapshots)
        trough = min(s['total_value'] for s in self.snapshots)
        return (peak - trough) / peak * 100 if peak else 0

    def sharpe_ratio(self):
        if len(self.snapshots) < 2: return 0
        rets = [self.snapshots[i]['total_value'] / self.snapshots[i-1]['total_value'] - 1 for i in range(1, len(self.snapshots))]
        return np.mean(rets) / np.std(rets) * np.sqrt(252) if np.std(rets) else 0

    def win_rate(self):
        sells = [t for t in self.trades if t.action == "SELL"]
        return sum(1 for t in sells if t.score > 0) / len(sells) * 100 if sells else 0

    def summary(self):
        return {
            '初始资金': self.initial_capital, '总资产': round(self.total_value(), 2),
            '累计收益': f"{self.total_return_pct():.2f}%", '最大回撤': f"{self.max_drawdown():.2f}%",
            '夏普比率': round(self.sharpe_ratio(), 2), '胜率': f"{self.win_rate():.0f}%",
            '交易次数': len(self.trades), '持仓数': len(self.positions),
            '运行天数': len(self.snapshots),
        }

    def reset(self):
        self.cash = self.initial_capital
        self.positions.clear(); self.trades.clear(); self.snapshots.clear()
        self._save()

    def _price_limit_check(self, symbol, price):
        """涨跌停板检查，返回错误字符串或None"""
        from quant.analyze_full import _sina_quote
        q = _sina_quote(symbol)
        if 'error' in q: return None  # 无法获取参考价时放行
        prev = q.get('prev_close', 0)
        if prev <= 0: return None
        # 科创板/创业板 ±20%，主板 ±10%
        if symbol.startswith(('688','30')):
            limit_pct = 0.20
        else:
            limit_pct = 0.10
        upper = prev * (1 + limit_pct)
        lower = prev * (1 - limit_pct)
        if price > upper:
            return f"涨停限制：上限{upper:.2f}，当前价{price:.2f}"
        if price < lower:
            return f"跌停限制：下限{lower:.2f}，当前价{price:.2f}"
        return None

    # ---------- 下单 ----------
    def _is_at_limit(self, symbol, price):
        """检查是否涨停或跌停。返回 ('up','down',None)"""
        from quant.analyze_full import _sina_quote
        q = _sina_quote(symbol)
        if 'error' in q: return None
        prev = q.get('prev_close', 0)
        if prev <= 0: return None
        limit_pct = 0.20 if symbol.startswith(('688','30')) else 0.10
        upper = round(prev * (1 + limit_pct), 2)
        lower = round(prev * (1 - limit_pct), 2)
        # 近似涨停/跌停: 当前价在涨停价±0.01范围内
        if abs(price - upper) <= 0.01:
            return 'up'
        if abs(price - lower) <= 0.01:
            return 'down'
        return None

    def _volume_check(self, symbol, shares):
        from quant.analyze_full import _db_kline
        try:
            df = _db_kline(symbol)
            if df.empty: return False, "无K线数据"
            vol = df["volume"].iloc[-1] if "volume" in df.columns else 0
            if vol == 0: return False, "今日无成交量"
            vol_shares = vol * 100  # 手→股
            if shares > vol_shares * 0.05:
                return False, "成交量不足：需{%d}股，但日成交量{%d}股(上限{%d}股)" % (shares, int(vol_shares), int(vol_shares * 0.05))
            return True, ""
        except Exception:
            return True, ""

    def _execution_price(self, symbol, base_price, action, shares=0):
        from quant.analyze_full import _tencent_depth
        try:
            d = _tencent_depth(symbol)
            if not d: return base_price, None
            filled, total = 0, 0.0
            prefix = ("sell" if action=="BUY" else "buy")
            for lvl in range(1, 6):
                p = d.get(prefix + "_" + str(lvl) + "_price", 0)
                v = d.get(prefix + "_" + str(lvl) + "_vol", 0)
                if p <= 0 or v <= 0: continue
                take = min(shares - filled, v) if shares else v
                total += take * p; filled += take
                if shares and filled >= shares: break
            if filled > 0: return round(total/filled,2), prefix + "成交" + str(filled) + "股"
            return base_price, None
        except: return base_price, None

    def buy(self, symbol, name, shares, price, score=0, reasons=None, indicators=None, sizing="equal_weight"):
        limit_status = self._is_at_limit(symbol, price)
        if limit_status == 'up':
            return {"error": f"涨停板封死({price})，买单无法成交"}
        elif limit_status == 'down':
            return {"error": f"跌停板({price})，不建议抄底买入"}
        # 规则2.6: 集合竞价时段不交易(9:15-9:25)
        now = datetime.now()
        if 9 <= now.hour < 10 and 15 <= now.minute < 26:
            return {"error": "集合竞价时段(9:15-9:25)，暂不执行"}
        # 规则2.7: 成交量检查
        vol_ok, vol_msg = self._volume_check(symbol, shares)
        if not vol_ok:
            return {"error": vol_msg}
        # 规则3: 涨跌停价格检查
        limit = self._price_limit_check(symbol, price)
        if limit:
            return {"error": limit}
        # 规则3: 单票仓位上限
        current_mv = sum(l.shares * l.cost for l in self.positions.get(symbol, Position(symbol)).lots)
        new_total_mv = current_mv + price * shares
        max_mv = self.initial_capital * MAX_POSITION_PCT
        if new_total_mv > max_mv:
            return {"error": f"单票仓位{new_total_mv:.0f}>{max_mv:.0f}({MAX_POSITION_PCT*100:.0f}%上限)"}
        # 规则4: 最大持仓数
        if len(self.positions) >= MAX_POSITIONS and symbol not in self.positions:
            return {"error": f"已满仓{MAX_POSITIONS}只"}
        exec_price, exec_note = self._execution_price(symbol, price, 'BUY', shares)
        # 修复: 用实际成交价重查涨跌停——信号价可能未触板但盘口成交价已在涨停价
        # (开开实业案例: 信号15.68未拦截, 盘口卖一15.70=涨停价成交)
        exec_limit = self._is_at_limit(symbol, exec_price)
        if exec_limit == 'up':
            return {"error": f"涨停板封死(成交价{exec_price})，买单无法成交"}
        # 信号价偏离保护: 盘口成交价 vs 信号价偏离>3%视为信号过期(价格已大幅变动),
        # 拒绝执行避免追高买入 (华电辽能案例: 信号16.75=开盘价, 09:58盘口17.53, 偏离+4.66%)
        if price > 0:
            slippage_pct = abs(exec_price / price - 1) * 100
            if slippage_pct > 3.0:
                return {"error": f"信号价偏离{slippage_pct:.1f}%超限(信号{price}→盘口{exec_price})，拒绝追单"}
        commission = max(exec_price * shares * BUY_COST, MIN_COMMISSION)
        cost = exec_price * shares + commission
        if cost > self.cash:
            return {"error": "资金不足"}
        self.cash -= cost
        today = datetime.now().strftime("%Y-%m-%d")
        if symbol in self.positions:
            self.positions[symbol].lots.append(Lot(shares, exec_price, today))
        else:
            self.positions[symbol] = Position(symbol, name, [Lot(shares, exec_price, today)])
        self.trades.append(TradeRecord(datetime.now().strftime("%Y-%m-%d %H:%M"), "BUY", symbol, name, shares, exec_price, score))
        self._save()
        return {"success": True, "action": "BUY", "symbol": symbol, "shares": shares, "price": round(price, 2)}

    def sell(self, symbol, shares, price, reason="手动卖出"):
        ok, reason_td = _check_can_trade()
        if not ok: return {"error": reason_td}
        if shares <= 0: return {"error": f"卖出股数必须为正，不能卖{shares}股"}
        if price <= 0: return {"error": f"卖出价格必须为正"}
        if symbol not in self.positions: return {"error": "无持仓"}
        # 跌停板封死→卖不出
        limit_s = self._is_at_limit(symbol, price)
        if limit_s == 'down':
            return {"error": f"跌停板封死({price})，卖单无法成交"}
        # 集合竞价时段
        now = datetime.now()
        if 9 <= now.hour < 10 and 15 <= now.minute < 26:
            return {"error": "集合竞价时段(9:15-9:25)，暂不执行"}
        p = self.positions[symbol]

        # T+1 规则：只卖可用批次
        available = p.available_shares
        locked = p.locked_shares
        if available == 0:
            return {"error": f"T+1锁定：全部{locked}股今日买入，明日方可卖出"}

        if shares > available:
            return {"error": f"T+1限制：{available}股可卖（{locked}股今日买入锁定中）"}

        shares = min(shares, p.total_shares)
        remaining = shares
        # FIFO: 从最早的批次开始卖出
        today = datetime.now().strftime("%Y-%m-%d")
        new_lots = []
        sold_cost = 0
        for l in p.lots:
            if l.date == today:
                new_lots.append(l)  # T+1 锁定批次不卖
                continue
            if remaining <= 0:
                new_lots.append(l)
                continue
            if l.shares > remaining:
                sold_cost += remaining * l.cost
                new_lots.append(Lot(l.shares - remaining, l.cost, l.date))
                remaining = 0
            else:
                sold_cost += l.shares * l.cost
                remaining -= l.shares
        p.lots = new_lots

        avg_sell_cost = sold_cost / shares if shares else 0
        pnl = (price / avg_sell_cost - 1) * 100 if avg_sell_cost else 0

        exec_p, _ = self._execution_price(symbol, price, 'SELL', shares)
        commission = max(exec_p * shares * BUY_COST, MIN_COMMISSION)
        stamp = exec_p * shares * 0.0005  # 印花税0.05%
        proceeds = exec_p * shares - commission - stamp
        self.cash += proceeds
        if p.total_shares == 0:
            del self.positions[symbol]

        self.trades.append(TradeRecord(
            datetime.now().strftime("%Y-%m-%d %H:%M"), "SELL", symbol, p.name, shares, exec_p, pnl
        ))
        self._save()
        # 自适应学习层: 每笔卖出后更新胜率统计
        try:
            from quant.adaptation import update_trade_stats
            update_trade_stats('SELL', pnl)
        except Exception:
            pass
        return {"success": True, "action": "SELL", "symbol": symbol, "shares": shares,
                "price": round(price, 2), "pnl_pct": round(pnl, 2),
                "available": available, "locked": locked}

    def buy_limit(self, symbol, name, shares, limit_price, reason="限价买入"):
        # ⚠️ [DEPRECATED-但保留] 限价买入方法 — 当前交易走 buy(), 此方法保留供未来"条件单/委托单"功能复用
        ok, reason_td = _check_can_trade()
        if not ok: return {"error": reason_td}
        from quant.analyze_full import _sina_quote
        q = _sina_quote(symbol)
        if 'error' in q: return {"error": "行情不可用"}
        if q['price'] > limit_price:
            return {"status": "pending", "reason": f"当前{q['price']:.2f}>{limit_price:.2f}"}
        return self.buy(symbol, name, shares, q['price'], 0, [f"{reason} 限价{limit_price:.2f}"])

    def sell_limit(self, symbol, shares, limit_price, reason="限价卖出"):
        # ⚠️ [DEPRECATED-但保留] 限价卖出方法 — 当前交易走 sell(), 保留供未来"条件单/委托单"功能复用
        ok, reason_td = _check_can_trade()
        if not ok: return {"error": reason_td}
        from quant.analyze_full import _sina_quote
        q = _sina_quote(symbol)
        if 'error' in q: return {"error": "行情不可用"}
        if q['price'] < limit_price:
            return {"status": "pending", "reason": f"当前{q['price']:.2f}<{limit_price:.2f}"}
        return self.sell(symbol, shares, q['price'], f"{reason} 目标{limit_price:.2f}")

    def position_detail(self, symbol):
        """返回持仓明细：可用/锁定/批次"""
        if symbol not in self.positions:
            return {"error": "无持仓"}
        p = self.positions[symbol]
        return {
            "symbol": symbol, "name": p.name,
            "total_shares": p.total_shares,
            "available": p.available_shares,
            "locked": p.locked_shares,
            "avg_cost": round(p.avg_cost, 2),
            "lots": [{"shares": l.shares, "cost": round(l.cost, 2), "date": l.date} for l in p.lots],
        }

    def risk_parity_allocate(self, candidates):
        from quant.data_engine import load_daily
        vols = []
        for c in candidates:
            df = load_daily(symbols=[c['symbol']], start_date='20250101')
            vol = df['close'].pct_change().std() * np.sqrt(252) if not df.empty and len(df) >= 20 else 0.3
            vols.append(vol)
        inv = np.array([1 / max(v, 0.01) for v in vols])
        w = inv / inv.sum()
        for i, c in enumerate(candidates): c['risk_weight'] = round(w[i], 3)
        return candidates

    def _momentum_strength(self, symbol: str, price: float) -> tuple:
        """六维博弈动能评估: 返回 (强度标签, 回撤容忍度, 依据)
        调用 game_engine_full 六维博弈(技术/资金/情绪/筹码/消息/模型)综合打分:
        强: 博弈≥60(买入共振) → 回撤容忍12% (连板股奔跑)
        中: 博弈30-59(观望偏多) → 回撤容忍8%
        弱: 博弈<30(观望/回避) → 回撤容忍5% (快走锁利)
        """
        try:
            from quant.analyze_full import _db_kline, _calc_indicators, _sina_quote
            from quant.score import compute_score
            from quant.debate import game_engine_full
            df = _db_kline(symbol)
            if df.empty or len(df) < 30:
                return '中', 0.08, '数据不足按中动能'
            q = _sina_quote(symbol)
            price = q.get('price', 0) or q.get('prev_close', 0) if 'error' not in q else price
            rt_vol = q.get('volume', 0) if 'error' not in q else 0
            ind = _calc_indicators(df['close'], df['high'], df['low'], df['volume'],
                                   price, realtime_vol=rt_vol)
            s = compute_score(ind, price)

            # 组装六维数据 (每维try/except, 失败降级为该维0分)
            fin_d = {}
            try:
                from quant.financial import get_financial_panel
                fin_d = get_financial_panel(symbol) or {}
            except Exception:
                pass
            flow_data = None
            try:
                from quant.flow import get_stock_fund_flow
                ff = get_stock_fund_flow(symbol)
                flow_data = ff[0] if ff and len(ff) > 0 else None
            except Exception:
                pass
            chip_data = None
            try:
                from quant.chip import chip_analysis
                chip_data = chip_analysis(symbol=symbol, df=df)
            except Exception:
                pass
            nw_lines = None
            try:
                from quant.news import multi_channel_news
                # 消息面超时保护: 无代理时Wiki会等10s×N, 限时3s避免巡检卡死
                from concurrent.futures import ThreadPoolExecutor
                with ThreadPoolExecutor(max_workers=1) as _ex:
                    _fut = _ex.submit(multi_channel_news, symbol)
                    nw = _fut.result(timeout=3)
                import re as _re
                nw_lines = [l.strip() for l in nw.split(chr(10))
                            if _re.search(r'\[\d{4}-\d{2}-\d{2}\]', l)][:5]
            except Exception:
                pass
            model_preds = {}
            try:
                import numpy as _np
                rets = _np.diff(_np.log(_np.array(df['close'].values[-120:])))
                from quant.models import garch_forecast, monte_carlo_sim
                gv = garch_forecast(rets, 5) if len(rets) > 10 else {}
                model_preds['garch_vol'] = gv.get('forecast', 0) if gv else 0
                mc = monte_carlo_sim(df['close'].values[-60:], 100, 5) if len(df) >= 60 else {}
                model_preds['mc_win_prob'] = mc.get('win_prob', 50) if mc else 50
            except Exception:
                pass

            # 六维博弈打分
            timing = game_engine_full(ind, fin_d, flow_data, chip_data, nw_lines, model_preds)
            game_total = int(timing.get('total_score', 0)) if timing else 0
            reason = timing.get('reason', f'博弈{game_total}分') if timing else f'博弈{game_total}分'

            # 博弈总分 → 动能等级 (叠加评分校验: 量化评分<60时即使博弈分高也降级)
            score = s.get('score', 50)
            if game_total >= 60 and score >= 60:
                return '强', 0.12, f'六维博弈{game_total}分+评分{score}'
            if game_total >= 30:
                return '中', 0.08, f'六维博弈{game_total}分+评分{score}'
            return '弱', 0.05, f'六维博弈{game_total}分+评分{score}'
        except Exception as e:
            return '中', 0.08, f'评估异常按中动能({str(e)[:30]})'

    def check_stops(self, prices):
        from quant.analyze_full import _sina_quote
        triggered = []
        for sym, p in list(self.positions.items()):
            price = prices.get(sym) or _sina_quote(sym).get('price', 0)
            if price <= 0: continue
            pnl = price / p.avg_cost - 1 if p.avg_cost else 0

            # 更新峰值 (持久化到 trail_peak, 跨进程保留)
            if p.trail_peak <= 0:
                p.trail_peak = p.avg_cost  # 首次初始化
            if price > p.trail_peak:
                p.trail_peak = price

            # ===== 动能感知止盈 (替代固定+15%) =====
            # 触发条件: 当前盈利≥10% 或 峰值曾达+10%(用trail_peak判断回撤中的盈利)
            peak_pnl = p.trail_peak / p.avg_cost - 1 if p.avg_cost else 0
            if pnl >= 0.10 or peak_pnl >= 0.10:
                strength, drawdown, basis = self._momentum_strength(sym, price)
                trailed_stop = p.trail_peak * (1 - drawdown)
                if price <= trailed_stop:
                    avail = p.available_shares
                    if avail > 0:
                        r = self.sell(sym, avail, price,
                                      f"止盈(峰值{p.trail_peak:.2f}回撤{drawdown*100:.0f}%,{strength}动能:{basis})")
                        triggered.append({**r, "type": f"移动止盈-{strength}"})
                    else:
                        triggered.append({"symbol": sym, "type": f"移动止盈-{strength}", "error": "T+1锁定"})
            # ===== 移动止损 (亏损侧, 峰值回撤5% + 确认亏损>3%) =====
            elif pnl <= -0.03 and p.trail_peak > p.avg_cost:
                trailed_stop = p.trail_peak * 0.95
                if price <= trailed_stop:
                    avail = p.available_shares
                    if avail > 0:
                        r = self.sell(sym, avail, price, f"移动止损({p.trail_peak:.2f}回撤5%)")
                        triggered.append({**r, "type": "移动止损"})
                    else:
                        triggered.append({"symbol": sym, "type": "移动止损", "error": "T+1锁定"})
            # ===== 智能止损 (v5.9 用户要求: 区分错杀vs恶化, 避免白亏8%) =====
            # 跌到-8%时先诊断下跌性质:
            #   错杀型(博弈≥30+评分≥60+无利空) → 暂停止损, 标记可加仓(反弹前不割)
            #   恶化型(博弈<0或利空) → 坚决止损
            elif pnl <= -0.08:
                # 性质诊断
                is_missell = False
                diag_reason = ""
                try:
                    # 完整六维数据组装 (资金流/筹码/消息面, 避免空参数导致博弈分虚低)
                    from quant.analyze_full import _db_kline, _calc_indicators
                    from quant.score import compute_score
                    from quant.debate import game_engine_full
                    df2 = _db_kline(sym)
                    if not df2.empty and len(df2) >= 30:
                        ind2 = _calc_indicators(df2['close'], df2['high'], df2['low'],
                                                df2['volume'], price, realtime_vol=0)
                        s2 = compute_score(ind2, price)
                        # 资金流/筹码/消息 (各try/except降级)
                        _flow2 = None
                        try:
                            from quant.flow import get_stock_fund_flow
                            _ff2 = get_stock_fund_flow(sym)
                            _flow2 = _ff2[0] if _ff2 and len(_ff2) > 0 else None
                        except Exception:
                            pass
                        _chip2 = None
                        try:
                            from quant.chip import chip_analysis
                            _chip2 = chip_analysis(symbol=sym, df=df2)
                        except Exception:
                            pass
                        _nw2 = None
                        try:
                            from quant.news import multi_channel_news
                            from concurrent.futures import ThreadPoolExecutor
                            with ThreadPoolExecutor(max_workers=1) as _ex2:
                                _fut2 = _ex2.submit(multi_channel_news, sym)
                                _nw_txt = _fut2.result(timeout=3)
                            import re as _re2
                            _nw2 = [l.strip() for l in _nw_txt.split(chr(10))
                                    if _re2.search(r'\[\d{4}-\d{2}-\d{2}\]', l)][:5]
                        except Exception:
                            pass
                        g2 = game_engine_full(ind2, {}, _flow2, _chip2, _nw2, {})
                        game_total = int(g2.get('total_score', 0)) if g2 else 0
                        score_now = int(s2.get('score', 0))
                        # 错杀: 博弈≥30(资金/消息没恶化) 且 评分仍≥60(趋势没破)
                        if game_total >= 30 and score_now >= 60:
                            is_missell = True
                            diag_reason = f"博弈{game_total}+评分{score_now}→错杀回调"
                        else:
                            diag_reason = f"博弈{game_total}+评分{score_now}→恶化"
                except Exception:
                    diag_reason = "诊断异常→按恶化处理"
                if is_missell:
                    # 错杀型: 暂停止损, 记录为"待加仓"机会(反弹前不割肉)
                    triggered.append({
                        "symbol": sym, "type": "错杀暂缓",
                        "reason": f"跌破-8%但{diag_reason}, 暂停止损等待反弹, 可考虑加仓",
                        "pnl_pct": round(pnl * 100, 1),
                    })
                else:
                    avail = p.available_shares
                    if avail > 0:
                        r = self.sell(sym, avail, price, f"止损-8%({diag_reason})")
                        triggered.append({**r, "type": "止损"})
                    else:
                        triggered.append({"symbol": sym, "type": "止损", "error": f"T+1锁定，无法止损"})
            # ===== -12% 无条件硬止损 (黑天鹅保护, 错杀型也不等了) =====
            elif pnl <= -0.12:
                avail = p.available_shares
                if avail > 0:
                    r = self.sell(sym, avail, price, "硬止损-12%(黑天鹅保护)")
                    triggered.append({**r, "type": "硬止损"})
                else:
                    triggered.append({"symbol": sym, "type": "硬止损", "error": f"T+1锁定，无法止损"})
        self._save()  # 持久化 trail_peak
        return triggered

    def update_prices(self, prices):
        for sym, price in prices.items():
            if sym in self.positions and self.positions[sym].total_shares > 0:
                pass  # 价格通过 _sina_quote 实时获取，不存 current_price
        self._save()

    def snapshot(self, benchmark_value=None, date_str=None):
        """记录快照 — 同日去重(盘中巡检更新当天最新值, 不堆积)
        注意: 从后往前找同日快照覆盖(保留最早的初始快照), 避免污染历史"""
        d = date_str or datetime.now().strftime('%Y-%m-%d')
        # 从后往前找同日快照: 覆盖最新一条, 保留初始快照
        for i in range(len(self.snapshots) - 1, -1, -1):
            if self.snapshots[i].get('date') == d:
                self.snapshots[i] = {
                    'date': d, 'total_value': self.total_value(), 'cash': self.cash,
                    'benchmark': benchmark_value if benchmark_value is not None else self.snapshots[i].get('benchmark')
                }
                self._save()
                return
        self.snapshots.append({
            'date': d, 'total_value': self.total_value(), 'cash': self.cash,
            'benchmark': benchmark_value
        })
        self._save()
