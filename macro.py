"""
宏观指标 + 板块热度 v1.0 — 数据广度拓展
"""
import os, json, re, sqlite3
import urllib.request, ssl
import numpy as np

_PROJ = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(_PROJ, 'data', 'market.db')


def get_shibor() -> dict:
    """Shibor 隔夜拆借利率（Sina源）"""
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
        url = 'https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/MoneyCenter/SHIBOR'
        resp = urllib.request.urlopen(url, timeout=5, context=ctx)
        data = resp.read().decode('gbk', 'ignore')
        # Parse simple format
        match = re.search(r'"ON".*?"(\d+\.?\d*)"', data)
        if match:
            return {'shibor_on': float(match.group(1)), 'source': 'sina'}
    except Exception:
        pass
    return {'shibor_on': None, 'source': 'unavailable'}


def get_market_breadth() -> dict:
    """涨跌比（从本地DB计算）"""
    try:
        conn = sqlite3.connect(DB_PATH)
        latest = conn.execute("SELECT MAX(date) FROM daily").fetchone()[0]
        rows = conn.execute(
            "SELECT symbol, close, (SELECT close FROM daily d2 WHERE d2.symbol=daily.symbol AND d2.date<daily.date ORDER BY d2.date DESC LIMIT 1) as prev FROM daily WHERE date=?",
            (latest,)
        ).fetchall()
        conn.close()
        up = down = flat = 0
        for sym, close, prev in rows:
            if prev and prev > 0:
                chg = (close / prev - 1) * 100
                if chg > 0.1: up += 1
                elif chg < -0.1: down += 1
                else: flat += 1
        total = up + down + flat
        return {
            'date': latest, 'up': up, 'down': down, 'flat': flat, 'total': total,
            'advance_ratio': round(up / total * 100, 1) if total else 0,
            'market_mood': '🟢 偏多' if up > down * 1.5 else ('🔴 偏空' if down > up * 1.5 else '⚪ 中性'),
        }
    except Exception:
        return {'error': 'data unavailable'}


def get_sector_heat(top_n: int = 10) -> list:
    """行业板块涨跌排行（Sina源）"""
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
        url = 'https://vip.stock.finance.sina.com.cn/q/go.php/vIndustryRank/kind/sshy/p/1/num/40/sort/changepercent/asc/0.js'
        resp = urllib.request.urlopen(url, timeout=5, context=ctx)
        text = resp.read().decode('gbk', 'ignore')
        data = text.split("={")[1].split("};\n")[0]
        items = data.split('"symbol"')
        rows = []
        for item in items[1:]:
            parts = item.split('"')
            if len(parts) >= 6:
                rows.append({
                    'name': parts[3],
                    'change': float(re.search(r'"changepercent","([^"]+)"', item).group(1)) if re.search(r'"changepercent","([^"]+)"', item) else 0
                })
        rows.sort(key=lambda x: -x['change'])
        return rows[:top_n]
    except Exception:
        return []


def get_north_cumulative() -> dict:
    """北向资金累计净流入"""
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
        url = 'https://push2his.eastmoney.com/api/qt/kamt.kline/get?fields1=f1,f2,f3,f4&fields2=f51,f52&klt=101&lmt=60'
        resp = urllib.request.urlopen(url, timeout=5, context=ctx)
        data = json.loads(resp.read())
        if data.get('data') and data['data'].get('hk2sh'):
            lines = data['data']['hk2sh']
            cum = sum(float(l.split(',')[1]) for l in lines if ',' in l)
            return {'cumulative_north_net': round(cum / 100000000, 1), 'unit': '亿元', 'days': len(lines)}
    except Exception:
        pass
    return {'cumulative_north_net': None, 'unit': '亿元'}


def get_macro_snapshot() -> dict:
    """宏观快照（一键获取所有指标）"""
    return {
        'shibor': get_shibor(),
        'breadth': get_market_breadth(),
        'sectors': get_sector_heat(8),
        'north': get_north_cumulative(),
    }
