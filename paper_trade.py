"""
量化分析 — 实盘模拟（Paper Trading）
虚拟账户 + 每日模拟交易 + 业绩跟踪
"""
import json
import os
from datetime import datetime, timedelta
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional


PAPER_ACCOUNT_FILE = os.path.join(os.path.dirname(__file__), "cache", "paper_account.json")


@dataclass
class Position:
    symbol: str
    name: str
    shares: int
    cost_price: float
    current_price: float = 0

    @property
    def cost(self) -> float:
        return self.shares * self.cost_price

    @property
    def market_value(self) -> float:
        return self.shares * self.current_price

    @property
    def pnl(self) -> float:
        return self.market_value - self.cost

    @property
    def pnl_pct(self) -> float:
        return (self.current_price / self.cost_price - 1) * 100 if self.cost_price > 0 else 0


@dataclass
class PaperAccount:
    cash: float = 100000
    positions: Dict[str, Position] = field(default_factory=dict)
    trade_history: List[dict] = field(default_factory=list)
    daily_snapshots: List[dict] = field(default_factory=list)
    created_at: str = ""

    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now().strftime("%Y-%m-%d")

    @property
    def total_value(self) -> float:
        return self.cash + sum(p.market_value for p in self.positions.values())

    @property
    def total_cost(self) -> float:
        return sum(p.cost for p in self.positions.values())

    @property
    def total_pnl(self) -> float:
        return self.total_value - self.total_cost - (100000 - self.cash)  # relative to initial

    @property
    def total_return(self) -> float:
        return self.total_pnl / 100000 * 100


class PaperTrading:
    """实盘模拟引擎"""

    def __init__(self):
        self.account = self._load()

    def _load(self) -> PaperAccount:
        if os.path.exists(PAPER_ACCOUNT_FILE):
            with open(PAPER_ACCOUNT_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                acc = PaperAccount(cash=data["cash"])
                for s, p in data.get("positions", {}).items():
                    acc.positions[s] = Position(**p)
                acc.trade_history = data.get("trade_history", [])
                acc.daily_snapshots = data.get("daily_snapshots", [])
                acc.created_at = data.get("created_at", "")
                return acc
        return PaperAccount()

    def _save(self):
        with open(PAPER_ACCOUNT_FILE, "w", encoding="utf-8") as f:
            d = asdict(self.account)
            d["positions"] = {k: asdict(v) for k, v in self.account.positions.items()}
            json.dump(d, f, ensure_ascii=False, indent=2, default=str)

    # === 操作 ===

    def buy(self, symbol: str, name: str, shares: int, price: float) -> dict:
        cost = shares * price * 1.0003  # 含佣金
        if cost > self.account.cash:
            return {"error": f"资金不足: 需要{cost:.0f}, 可用{self.account.cash:.0f}"}

        self.account.cash -= cost
        if symbol in self.account.positions:
            p = self.account.positions[symbol]
            total_cost = p.cost + cost
            total_shares = p.shares + shares
            p.cost_price = total_cost / total_shares
            p.shares = total_shares
        else:
            self.account.positions[symbol] = Position(
                symbol=symbol, name=name, shares=shares, cost_price=price
            )

        self.account.trade_history.append({
            "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "action": "BUY", "symbol": symbol, "shares": shares,
            "price": price, "cost": cost
        })
        self._save()
        return {"success": True, "action": "BUY", "symbol": symbol, "shares": shares, "price": price}

    def sell(self, symbol: str, shares: int, price: float) -> dict:
        if symbol not in self.account.positions:
            return {"error": "无持仓"}

        p = self.account.positions[symbol]
        shares = min(shares, p.shares)
        proceeds = shares * price * 0.9987  # 含佣金+印花税

        p.shares -= shares
        if p.shares == 0:
            del self.account.positions[symbol]
        self.account.cash += proceeds

        self.account.trade_history.append({
            "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "action": "SELL", "symbol": symbol, "shares": shares,
            "price": price, "proceeds": proceeds
        })
        self._save()
        return {"success": True, "action": "SELL", "symbol": symbol, "shares": shares, "price": price}

    def update_prices(self, prices: Dict[str, float]):
        """更新持仓市价"""
        for symbol, price in prices.items():
            if symbol in self.account.positions:
                self.account.positions[symbol].current_price = price
        self._save()

    def snapshot(self):
        """记录当日快照"""
        self.account.daily_snapshots.append({
            "date": datetime.now().strftime("%Y-%m-%d"),
            "total_value": self.account.total_value,
            "cash": self.account.cash,
            "positions": len(self.account.positions),
            "return_pct": round(self.account.total_return, 2),
        })
        self._save()

    def summary(self) -> dict:
        """账户摘要"""
        acc = self.account
        return {
            "创建日期": acc.created_at,
            "总资产": f"{acc.total_value:,.0f}",
            "现金": f"{acc.cash:,.0f}",
            "持仓市值": f"{acc.total_value - acc.cash:,.0f}",
            "持仓数": len(acc.positions),
            "总收益": f"{acc.total_return:+.2f}%",
            "交易次数": len(acc.trade_history),
            "持仓明细": [
                {"代码": p.symbol, "名称": p.name, "股数": p.shares,
                 "成本": f"{p.cost_price:.2f}", "现价": f"{p.current_price:.2f}",
                 "盈亏": f"{p.pnl_pct:+.2f}%"}
                for p in acc.positions.values()
            ],
        }

    def reset(self):
        self.account = PaperAccount()
        self._save()
        return {"success": True, "message": "账户已重置"}


if __name__ == "__main__":
    pt = PaperTrading()
    print("=== 模拟买入 ===")
    print(pt.buy("000001", "平安银行", 1000, 12.50))
    print(pt.buy("600519", "贵州茅台", 100, 1800.00))
    pt.update_prices({"000001": 13.00, "600519": 1850.00})
    pt.snapshot()
    print("\n=== 账户摘要 ===")
    for k, v in pt.summary().items():
        print(f"  {k}: {v}")
