"""
历史回放模拟 — 用历史数据模拟N个交易日的自动交易
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
import pandas as pd
from datetime import datetime
from typing import Dict, List

from quant.data_engine import load_daily
from quant.analyze_full import _calc_indicators
from quant.paper_engine import PaperEngine


class HistoricalSimulator:
    """历史回放：模拟真实交易日的分析→决策→执行"""

    def __init__(self, watchlist: List[str], start_date: str, end_date: str):
        self.watchlist = watchlist
        self.start_date = start_date
        self.end_date = end_date
        self.engine = PaperEngine()
        self.engine.reset()
        self.daily_logs: List[dict] = []

    def run(self) -> dict:
        """执行回放"""
        # 加载所有股票的全量数据
        all_data = {}
        for sym in self.watchlist:
            df = load_daily(symbols=[sym], start_date='20230101')
            if not df.empty:
                all_data[sym] = df.set_index('date')

        if not all_data:
            return {"error": "无数据"}

        # 获取交易日列表
        first_sym = list(all_data.keys())[0]
        all_dates = sorted(all_data[first_sym].index)
        sim_dates = [d for d in all_dates
                     if self.start_date <= str(d) <= self.end_date]

        print(f"回放区间: {sim_dates[0]} ~ {sim_dates[-1]} ({len(sim_dates)}个交易日)")
        print(f"初始资金: ¥{self.engine.initial_capital:,.0f}")
        print(f"自选池: {len(self.watchlist)}只")
        print()

        for i, day in enumerate(sim_dates):
            day_str = str(day)
            prices = {}
            signals = []
            executions = []

            for sym in self.watchlist:
                if sym not in all_data:
                    continue
                sym_df = all_data[sym]
                if day not in sym_df.index:
                    continue

                # 只用到当天的数据（防止未来信息泄露）
                hist = sym_df.loc[:day]
                if len(hist) < 60:
                    continue

                row = sym_df.loc[day]
                close = row['close']
                prices[sym] = close

                # 计算指标
                try:
                    ind = _calc_indicators(
                        hist['close'], hist['high'], hist['low'],
                        hist['volume'], close
                    )
                except Exception:
                    continue

                # 评分
                ma_score = sum(1 for m in [ind['ma5'], ind['ma10'], ind['ma20'],
                                            ind['ma30'], ind['ma60']] if close > m)
                macd_g = 1 if ind.get('macd_val', 0) > ind.get('macd_signal', 0) else 0
                trend = ma_score * 8 + min(ind['chg_5d'], 15) * 2 + macd_g * 12
                risk = abs(ind['rsi'] - 50) * 0.3
                if ind['j_now'] > 100: risk += (ind['j_now'] - 90) * 0.5
                elif ind['j_now'] > 80: risk += (ind['j_now'] - 80) * 0.2
                vb = 5 if ind['chg_5d'] > 3 else (0 if ind['chg_5d'] > 0 else -5)
                if close > 100: qb = 15
                elif close > 30: qb = 8
                elif close > 10: qb = 3
                elif close < 3: qb = -5
                elif close < 8: qb = -3
                else: qb = 0
                score = max(0, min(100, trend - risk + vb + qb))

                # 获取名称
                name = row.get('name', sym) if hasattr(row, 'get') else sym
                try:
                    name = sym_df['name'].iloc[0] if 'name' in sym_df.columns else sym
                except:
                    name = sym

                signals.append({
                    "symbol": sym, "name": str(name), "price": close,
                    "score": round(score),
                    "indicators": {k: round(v, 2) if isinstance(v, float) else v
                                   for k, v in ind.items()
                                   if k in ['ma5', 'ma20', 'ma60', 'rsi', 'j_now',
                                            'chg_5d', 'macd_val', 'macd_signal']},
                })

            # 执行交易
            holdings = set(self.engine.positions.keys())

            # 卖出（评分<35）
            for sym in list(holdings):
                sig = next((s for s in signals if s['symbol'] == sym), None)
                if sig and sig['score'] < 35 and sym in prices:
                    pos = self.engine.positions[sym]
                    self.engine.sell(sym, pos.shares, prices[sym],
                                     reason=f"评分过低({sig['score']}分)")
                    executions.append(f"SELL {sym} @{prices[sym]:.2f}")

            # 止损止盈
            self.engine.check_stops(prices)

            # 买入（评分≥60，最多5只）
            buy_candidates = [s for s in signals
                              if s['score'] >= 60
                              and s['symbol'] not in holdings]
            buy_candidates.sort(key=lambda x: x['score'], reverse=True)
            slots = 5 - len(self.engine.positions)

            for sig in buy_candidates[:slots]:
                shares = self.engine.equal_weight_position(sig['price'])
                if shares == 0:
                    continue
                reasons = []
                if sig.get('indicators', {}).get('macd_val', 0) > sig.get('indicators', {}).get('macd_signal', 0):
                    reasons.append("MACD金叉")
                ma_s = sum(1 for m_name in ['ma5', 'ma10', 'ma20', 'ma30', 'ma60']
                           if sig['price'] > sig.get('indicators', {}).get(m_name, 0))
                if ma_s >= 3:
                    reasons.append(f"站上{ma_s}/5均线")
                chg = sig.get('indicators', {}).get('chg_5d', 0)
                if chg > 3:
                    reasons.append(f"5日强势+{chg:.1f}%")

                self.engine.buy(
                    sig['symbol'], sig['name'], shares, sig['price'],
                    score=sig['score'], reasons=reasons,
                    indicators=sig.get('indicators', {}),
                )
                executions.append(f"BUY {sig['symbol']} {shares}股 @{sig['price']:.2f} 评分{sig['score']}")

            # 更新持仓市价
            self.engine.update_prices(prices)

            # 快照（传入历史日期）
            self.engine.snapshot(date_str=day_str)

            # 日志
            total_val = self.engine.total_value
            ret = (total_val / self.engine.initial_capital - 1) * 100
            self.daily_logs.append({
                "date": day_str,
                "value": round(total_val, 2),
                "return": round(ret, 2),
                "positions": len(self.engine.positions),
                "cash": round(self.engine.cash, 2),
                "buys": sum(1 for e in executions if 'BUY' in e),
                "sells": sum(1 for e in executions if 'SELL' in e),
            })

            if executions:
                print(f"📅 {day_str} | 资产¥{total_val:,.0f} | {ret:+.2f}% | "
                      f"持仓{len(self.engine.positions)}只")
                for e in executions:
                    print(f"   → {e}")

        # 最终统计
        print()
        print("=" * 50)
        print("  10轮回放完成")
        print("=" * 50)
        return self._final_stats()

    def _final_stats(self) -> dict:
        engine = self.engine
        ret = engine.total_return_pct
        stats = {
            "模拟区间": f"{self.daily_logs[0]['date']} ~ {self.daily_logs[-1]['date']}",
            "累计收益": f"{ret:+.2f}%",
            "最终资产": f"¥{engine.total_value:,.0f}",
            "最大回撤": f"{engine.max_drawdown:.2f}%",
            "夏普比率": f"{engine.sharpe_ratio:.2f}",
            "总交易": len(engine.trades),
            "胜率": f"{engine.win_rate:.0f}%" if engine.win_rate > 0 else "N/A",
            "当前持仓": len(engine.positions),
        }
        for k, v in stats.items():
            print(f"  {k}: {v}")

        # 净值走势
        if self.daily_logs:
            print()
            print("  【净值走势】")
            for log in self.daily_logs:
                bar = "█" * max(1, int((log['return'] + 10) / 2))
                print(f"  {log['date']} {log['return']:+6.2f}% {bar}")

        return stats


if __name__ == "__main__":
    # 10只自选股覆盖不同行业
    watchlist = [
        "001308",  # 康冠科技
        "600519",  # 贵州茅台
        "000858",  # 五粮液
        "300750",  # 宁德时代
        "002594",  # 比亚迪
        "601857",  # 中国石油
        "600036",  # 招商银行
        "000001",  # 平安银行
        "002415",  # 海康威视
        "600900",  # 长江电力
    ]

    sim = HistoricalSimulator(
        watchlist=watchlist,
        start_date="2026-07-23",
        end_date="2026-08-05",
    )
    sim.run()
