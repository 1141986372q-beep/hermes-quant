"""
复盘分析模块 v1.0
收益曲线 + 回撤分析 + 信号质量 + 决策归因
"""
import json
import os
import numpy as np
import pandas as pd
from datetime import datetime
from typing import Dict, List

from quant.paper_engine import PaperEngine

DATA_DIR = os.path.join(os.path.dirname(__file__), "data", "paper_trading")


class PerformanceReview:
    """业绩复盘分析"""

    def __init__(self):
        self.engine = PaperEngine()
        self.benchmark_value = 0

    # ========== 收益曲线 ==========

    def equity_curve(self) -> pd.DataFrame:
        """生成收益曲线数据"""
        if not self.engine.snapshots:
            return pd.DataFrame()

        df = pd.DataFrame(self.engine.snapshots)
        df['date'] = pd.to_datetime(df['date'])
        df = df.sort_values('date')
        df['cum_return'] = (df['total_value'] / self.engine.initial_capital - 1) * 100

        if 'benchmark' in df.columns:
            df['bm_return'] = (df['benchmark'] / self.engine.initial_capital - 1) * 100
            df['excess'] = df['cum_return'] - df['bm_return']

        # 回撤
        df['peak'] = df['total_value'].cummax()
        df['drawdown'] = (df['peak'] - df['total_value']) / df['peak'] * 100

        return df

    # ========== 信号质量分析 ==========

    def signal_quality(self, horizon_days: int = 5) -> dict:
        """分析买入信号的后续表现"""
        buys = [t for t in self.engine.trades if t.action == "BUY"]
        if not buys:
            return {"error": "无买入记录"}

        results = {"total": len(buys), "wins": 0, "losses": 0,
                   "avg_return": 0, "returns": []}

        for trade in buys:
            # 找到对应的卖出记录
            sells = [t for t in self.engine.trades
                     if t.action == "SELL" and t.symbol == trade.symbol
                     and t.date > trade.date]
            if sells:
                sell = sells[0]
                ret = (sell.price / trade.price - 1) * 100
                results["returns"].append(ret)
                if ret > 0:
                    results["wins"] += 1
                else:
                    results["losses"] += 1

        if results["returns"]:
            results["avg_return"] = np.mean(results["returns"])
            results["win_rate"] = results["wins"] / len(results["returns"]) * 100
            results["profit_factor"] = (
                sum(r for r in results["returns"] if r > 0) /
                abs(sum(r for r in results["returns"] if r < 0))
            ) if any(r < 0 for r in results["returns"]) else float('inf')

        return results

    # ========== 评分有效性 ==========

    def score_effectiveness(self) -> dict:
        """分析评分与后续收益的相关性"""
        buys = [t for t in self.engine.trades if t.action == "BUY"]
        sells = [t for t in self.engine.trades if t.action == "SELL"]

        if len(buys) < 3:
            return {"error": "交易次数不足"}

        pairs = []
        for buy in buys:
            matched_sells = [s for s in sells
                            if s.symbol == buy.symbol and s.date > buy.date]
            if matched_sells:
                sell = matched_sells[0]
                ret = (sell.price / buy.price - 1) * 100
                pairs.append({"score": buy.score, "return": ret})

        if not pairs:
            return {"error": "无完整买卖对"}

        df = pd.DataFrame(pairs)
        high_score = df[df['score'] >= 60]
        low_score = df[df['score'] < 60]

        result = {
            "总交易对": len(pairs),
            "高评分(≥60)平均收益": f"{high_score['return'].mean():+.2f}%" if len(high_score) > 0 else "N/A",
            "低评分(<60)平均收益": f"{low_score['return'].mean():+.2f}%" if len(low_score) > 0 else "N/A",
            "高评分胜率": f"{len(high_score[high_score['return']>0])/len(high_score)*100:.0f}%" if len(high_score) > 0 else "N/A",
        }

        # 相关性
        if len(pairs) >= 5:
            corr = df['score'].corr(df['return'])
            result["评分-收益相关性"] = f"{corr:+.3f}"

        return result

    # ========== 完整复盘报告 ==========

    def full_report(self) -> str:
        """生成完整复盘报告"""
        lines = []
        lines.append("=" * 65)
        lines.append("  📊 模拟交易完整复盘报告")
        lines.append("=" * 65)
        lines.append(f"  生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
        lines.append("")

        # 1. 业绩总览
        lines.append("━" * 40)
        lines.append("  一、业绩总览")
        lines.append("━" * 40)
        summary = self.engine.summary()
        for k, v in summary.items():
            lines.append(f"  {k}: {v}")

        # 基准对比
        bm_ret = 0
        excess = self.engine.total_return_pct - bm_ret
        lines.append(f"  基准(沪深300): {bm_ret:+.2f}%")
        lines.append(f"  超额收益: {excess:+.2f}%")
        lines.append("")

        # 2. 收益曲线摘要
        lines.append("━" * 40)
        lines.append("  二、净值曲线")
        lines.append("━" * 40)
        eq = self.equity_curve()
        if not eq.empty:
            lines.append(f"  区间: {eq['date'].min().date()} ~ {eq['date'].max().date()}")
            lines.append(f"  最高净值: {eq['total_value'].max():,.0f}")
            lines.append(f"  最低净值: {eq['total_value'].min():,.0f}")
            lines.append(f"  最大回撤: {eq['drawdown'].max():.2f}%")
        lines.append("")

        # 3. 信号质量
        lines.append("━" * 40)
        lines.append("  三、信号质量分析")
        lines.append("━" * 40)
        sq = self.signal_quality()
        for k, v in sq.items():
            if k != "returns":
                if isinstance(v, float):
                    lines.append(f"  {k}: {v:.2f}")
                else:
                    lines.append(f"  {k}: {v}")
        lines.append("")

        # 4. 评分有效性
        lines.append("━" * 40)
        lines.append("  四、评分体系评估")
        lines.append("━" * 40)
        se = self.score_effectiveness()
        for k, v in se.items():
            lines.append(f"  {k}: {v}")
        lines.append("")

        # 5. 最近交易
        lines.append("━" * 40)
        lines.append("  五、最近交易记录")
        lines.append("━" * 40)
        for t in self.engine.trades[-15:]:
            emoji = "🟢" if t.action == "BUY" else "🔴"
            score_str = f"评分{t.score:.0f}" if t.score else ""
            lines.append(f"  {emoji} {t.date} {t.action} {t.name} "
                        f"{t.shares}股 @{t.price:.2f} {score_str}")
            if t.reasons:
                lines.append(f"     → {'; '.join(t.reasons[:2])}")

        # 6. 持仓
        if self.engine.positions:
            lines.append("")
            lines.append("━" * 40)
            lines.append("  六、当前持仓")
            lines.append("━" * 40)
            for sym, p in self.engine.positions.items():
                emoji = "🟢" if p.pnl_pct > 0 else "🔴"
                lines.append(f"  {emoji} {p.name}({sym}) {p.shares}股 "
                            f"成本{p.cost_price:.2f} → {p.current_price:.2f} "
                            f"({p.pnl_pct:+.2f}%)")

        lines.append("")
        lines.append("  ⚠️ 以上为模拟交易，不构成投资建议")

        return "\n".join(lines)


# ============== CLI ==============

if __name__ == "__main__":
    review = PerformanceReview()
    print(review.full_report())
