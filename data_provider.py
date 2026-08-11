"""多源数据提供层 v1 - Sina(主) + LocalDB(备) + 衍生计算(兜底)"""
import pandas as pd
import numpy as np
import time
import hashlib
import os

CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'api_cache')
os.makedirs(CACHE_DIR, exist_ok=True)
_memory_cache = {}

def _cache_key(*args):
    return hashlib.md5(str(args).encode()).hexdigest()[:12]

class DataProvider:
    def __init__(self):
        self.stats = {"sina": 0, "localdb": 0, "derived": 0, "cache": 0}

    def get_realtime_quote(self, symbol):
        key = "quote_" + _cache_key(symbol)
        now = time.time()
        if key in _memory_cache:
            when, data = _memory_cache[key]
            if now - when < 60:
                self.stats["cache"] += 1
                return data

        try:
            from quant.analyze_full import _sina_quote
            data = _sina_quote(symbol)
            if 'error' not in data:
                self.stats["sina"] += 1
                _memory_cache[key] = (now, data)
                return data
        except Exception:
            pass

        try:
            from quant.data_engine import load_daily
            df = load_daily(symbols=[symbol], start_date='20260101')
            if not df.empty:
                row = df.iloc[-1]
                data = {
                    'name': 'DB:' + symbol,
                    'price': round(row['close'], 2),
                    'prev_close': round(row['close'], 2),
                    'high': round(row['high'], 2),
                    'low': round(row['low'], 2),
                    'open': round(row['open'], 2),
                    'volume': int(row.get('volume', 0)),
                    'date': str(row['date'])[:10],
                    'time': '00:00:00',
                    'source': 'localdb'
                }
                self.stats["localdb"] += 1
                return data
        except Exception:
            pass

        self.stats["derived"] += 1
        return {'error': '所有数据源不可用', 'price': 0}

    def get_fund_flow_proxy(self, df):
        if df is None or df.empty:
            return {'error': '无数据'}
        recent = df.tail(20)
        cls = recent['close'].values
        vol = recent['volume'].values
        op = recent['open'].values
        buy_vol = vol[cls > op].sum() if (cls > op).any() else 0
        sell_vol = vol[cls < op].sum() if (cls < op).any() else 0
        total_vol = vol.sum()
        avg_vol = vol.mean()
        big_mask = vol > avg_vol * 2
        big_buy = vol[big_mask & (cls > op)].sum() if (big_mask & (cls > op)).any() else 0
        big_sell = vol[big_mask & (cls < op)].sum() if (big_mask & (cls < op)).any() else 0
        net_flow = buy_vol - sell_vol
        net_flow_pct = round(net_flow / total_vol * 100, 1) if total_vol > 0 else 0
        # 限制极端值：单边行情最多±30%
        net_flow_pct = max(-30, min(30, net_flow_pct))
        return {
            'source': '量价推算',
            'buy_volume': int(buy_vol),
            'sell_volume': int(sell_vol),
            'net_flow': int(net_flow),
            'net_flow_pct': net_flow_pct,
            'big_order_buy': int(big_buy),
            'big_order_sell': int(big_sell),
            'big_order_net': int(big_buy - big_sell),
            'trend': '主力流入' if net_flow > 0 else '主力流出',
            'avg_volume': int(avg_vol),
        }

_provider = None
def get_provider():
    global _provider
    if _provider is None:
        _provider = DataProvider()
    return _provider
