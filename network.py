"""
HTTP 网络层 — 绕过 Windows 系统代理，直连国内金融 API
用 aiohttp（独立 TLS 栈）替代 requests（走系统代理+schannel）
"""
import asyncio
import json
from typing import Optional, Dict

import aiohttp


async def _get(session: aiohttp.ClientSession, url: str, params: dict = None,
               headers: dict = None, timeout: int = 15) -> str:
    """异步 GET，返回原始文本"""
    timeout_obj = aiohttp.ClientTimeout(total=timeout)
    async with session.get(url, params=params, headers=headers, timeout=timeout_obj) as resp:
        return await resp.text()


def get(url: str, params: dict = None, headers: dict = None, timeout: int = 15) -> str:
    """同步 GET，返回原始文本"""
    async def _run():
        connector = aiohttp.TCPConnector(ssl=False, force_close=True)
        async with aiohttp.ClientSession(connector=connector) as session:
            return await _get(session, url, params, headers, timeout)
    return asyncio.run(_run())


def get_json(url: str, params: dict = None, headers: dict = None, timeout: int = 15) -> dict:
    """同步 GET，返回 JSON"""
    text = get(url, params, headers, timeout)
    return json.loads(text) if text else {}


# ===== 东方财富 =====

EM_BASE = "https://push2his.eastmoney.com"
EM_QT_BASE = "https://push2.eastmoney.com"

def eastmoney_klines(symbol: str, days: int = 120, end_date: str = None) -> Optional[dict]:
    """东方财富 K 线"""
    from datetime import datetime
    if end_date is None:
        end_date = datetime.now().strftime("%Y%m%d")
    params = {
        "secid": f"0.{symbol}",
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
        "klt": "101",
        "fqt": "1",
        "end": end_date,
        "lmt": str(days),
    }
    return get_json(f"{EM_BASE}/api/qt/stock/kline/get", params=params,
                    headers={"Referer": "https://quote.eastmoney.com/"})


def eastmoney_quote(symbol: str) -> Optional[dict]:
    """东方财富实时行情"""
    fields = "f43,f44,f45,f46,f47,f48,f50,f57,f58,f60,f116,f162,f168,f169,f170"
    params = {"secid": f"0.{symbol}", "fields": fields}
    return get_json(f"{EM_QT_BASE}/api/qt/stock/get", params=params,
                    headers={"Referer": "https://quote.eastmoney.com/"})


def eastmoney_spot() -> Optional[dict]:
    """东方财富全市场行情（前5000只）"""
    params = {
        "pn": "1", "pz": "5000", "po": "1", "np": "1",
        "fltt": "2", "invt": "2", "fid": "f3",
        "fs": "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23",
        "fields": "f2,f3,f12,f13,f14,f15,f16,f17,f18,f20",
    }
    return get_json(f"{EM_QT_BASE}/api/qt/clist/get", params=params,
                    headers={"Referer": "https://quote.eastmoney.com/"})


# ===== 新浪财经 =====

def sina_quote(symbol: str) -> Optional[dict]:
    """新浪财经实时行情"""
    prefix = "sh" if symbol.startswith(("6", "9")) else "sz"
    code = f"{prefix}{symbol}"
    text = get(f"https://hq.sinajs.cn/list={code}",
               headers={"Referer": "https://finance.sina.com.cn"})
    if not text:
        return None
    # 解析: var hq_str_sz001308="名称,今开,昨收,现价,最高,最低,..."
    import re
    match = re.search(r'"(.+)"', text)
    if not match:
        return None
    parts = match.group(1).split(",")
    if len(parts) < 32:
        return None
    return {
        "名称": parts[0], "今开": float(parts[1]), "昨收": float(parts[2]),
        "最新价": float(parts[3]), "最高": float(parts[4]), "最低": float(parts[5]),
        "成交量": float(parts[8]), "成交额": float(parts[9]),
        "涨跌额": float(parts[31]) if len(parts) > 31 else float(parts[3]) - float(parts[2]),
        "涨跌幅": float(parts[32]) if len(parts) > 32 else (float(parts[3]) / float(parts[2]) - 1) * 100,
    }


# ===== 腾讯财经 =====

def tencent_quote(symbol: str) -> Optional[dict]:
    """腾讯财经实时行情"""
    prefix = "sh" if symbol.startswith(("6", "9")) else "sz"
    code = f"{prefix}{symbol}"
    text = get(f"https://qt.gtimg.cn/q={code}",
               headers={"Referer": "https://gu.qq.com/"})
    if not text:
        return None
    parts = text.strip().split("~")
    if len(parts) < 50:
        return None
    return {
        "名称": parts[1], "最新价": float(parts[3]), "昨收": float(parts[4]),
        "今开": float(parts[5]), "最高": float(parts[33]), "最低": float(parts[34]),
        "成交量": float(parts[6]), "成交额": float(parts[37]),
        "涨跌额": float(parts[31]), "涨跌幅": float(parts[32]),
        "换手率": float(parts[38]), "PE": float(parts[39]),
    }


if __name__ == "__main__":
    # 逐个测试
    print("=== 新浪财经 ===")
    print(sina_quote("001308"))

    print("\n=== 腾讯财经 ===")
    print(tencent_quote("001308"))

    print("\n=== 东方财富 ===")
    print(eastmoney_quote("001308"))
