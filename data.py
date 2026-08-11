"""
量化分析 — 数据获取模块 v2
新浪财经 + aiohttp 为主（绕过 Windows 系统代理），东方财富为备选
"""
import os
import sys
import json
import re
import pandas as pd
from datetime import datetime, timedelta
from functools import lru_cache

# 清除代理环境变量
for k in list(os.environ):
    if k.lower().endswith('_proxy'):
        del os.environ[k]

from quant.network import get, get_json

CACHE_DIR = os.path.join(os.path.dirname(__file__), "cache")
os.makedirs(CACHE_DIR, exist_ok=True)


def _cache_path(name: str) -> str:
    return os.path.join(CACHE_DIR, f"{name}_{datetime.now().strftime('%Y%m%d')}.csv")


# ===== 实时行情 =====

def get_stock_quote(symbol: str) -> dict:
    """新浪财经实时行情"""
    prefix = "sh" if symbol.startswith(("6", "9")) else "sz"
    code = f"{prefix}{symbol}"
    text = get(f"https://hq.sinajs.cn/list={code}",
               headers={"Referer": "https://finance.sina.com.cn"})

    if not text:
        return {"error": "无响应"}

    match = re.search(r'"(.+)"', text)
    if not match:
        return {"error": "解析失败"}

    parts = match.group(1).split(",")
    if len(parts) < 32:
        return {"error": "数据不完整"}

    price = float(parts[3])
    prev = float(parts[2])
    return {
        "名称": parts[0],
        "日期": parts[30],
        "最新价": price,
        "涨跌额": round(price - prev, 2),
        "涨跌幅": round((price / prev - 1) * 100, 2),
        "今开": float(parts[1]),
        "昨收": prev,
        "最高": float(parts[4]),
        "最低": float(parts[5]),
        "成交量(手)": int(int(parts[8]) // 100),
        "成交额(万)": round(float(parts[9]) / 10000, 2),
    }


def get_stock_history(symbol: str, period: str = "daily", days: int = 250) -> pd.DataFrame:
    """新浪财经 K 线"""
    prefix = "sh" if symbol.startswith(("6", "9")) else "sz"
    code = f"{prefix}{symbol}"

    scale_map = {"daily": 240, "weekly": 1200, "monthly": 7200}
    scale = scale_map.get(period, 240)

    url = (f"https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
           f"CN_MarketData.getKLineData?symbol={code}&scale={scale}&ma=no&datalen={days}")

    text = get(url, headers={"Referer": "https://finance.sina.com.cn"})
    if not text:
        return None

    data = json.loads(text)
    if not data:
        return None

    df = pd.DataFrame(data)
    df.rename(columns={
        "day": "日期", "open": "开盘", "high": "最高", "low": "最低",
        "close": "收盘", "volume": "成交量"
    }, inplace=True)

    for col in ["开盘", "最高", "最低", "收盘", "成交量"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df["日期"] = pd.to_datetime(df["日期"])
    df.set_index("日期", inplace=True)
    df = df.dropna()
    return df


def get_a_spot() -> pd.DataFrame:
    """全市场行情（腾讯财经接口，快速）"""
    # 腾讯批量接口
    try:
        # 先拿热门板块股票
        codes = [
            "sh000001", "sz399001", "sz399006", "sh000688",  # 指数
        ]
        # 补充常用股票列表
        text = get("https://qt.gtimg.cn/q=" + ",".join(codes),
                   headers={"Referer": "https://gu.qq.com/"})
        if not text:
            return pd.DataFrame()

        rows = []
        for line in text.strip().split("\n"):
            if "~" not in line:
                continue
            parts = line.split("~")
            if len(parts) < 50:
                continue
            try:
                rows.append({
                    "名称": parts[1],
                    "代码": parts[2],
                    "最新价": float(parts[3]),
                    "昨收": float(parts[4]),
                    "今开": float(parts[5]),
                    "成交量": float(parts[6]),
                    "涨跌额": float(parts[31]),
                    "涨跌幅": float(parts[32]),
                    "最高": float(parts[33]),
                    "最低": float(parts[34]),
                    "成交额": float(parts[37]),
                    "换手率": float(parts[38]),
                })
            except (ValueError, IndexError):
                continue
        return pd.DataFrame(rows)
    except Exception:
        return pd.DataFrame()


def get_market_overview() -> dict:
    """市场概况（从新浪获取）"""
    # 从指数推市场情绪
    indices = {
        "sh000001": "上证指数",
        "sz399001": "深证成指",
        "sz399006": "创业板指",
        "sh000688": "科创50",
    }

    result = {}
    codes_str = ",".join(indices.keys())
    text = get(f"https://hq.sinajs.cn/list={codes_str}",
               headers={"Referer": "https://finance.sina.com.cn"})

    if not text:
        return {"error": "无数据"}

    up = down = 0
    for line in text.strip().split("\n"):
        if not line.strip():
            continue
        match = re.search(r'"(.+)"', line)
        if not match:
            continue
        parts = match.group(1).split(",")
        if len(parts) < 4:
            continue
        name = parts[0]
        price = float(parts[3])
        prev = float(parts[2])
        chg = (price / prev - 1) * 100

        arrow = "🔴" if chg > 0 else "🟢" if chg < 0 else "➖"
        result[name] = f"{arrow} {price:.2f} ({chg:+.2f}%)"
        if chg > 0:
            up += 1
        elif chg < 0:
            down += 1

    if up > down:
        mood = "😊 偏乐观" if up >= 3 else "📈 上涨"
    elif down > up:
        mood = "😟 偏悲观" if down >= 3 else "📉 下跌"
    else:
        mood = "😐 震荡"

    result["市场情绪"] = mood
    result["更新时间"] = datetime.now().strftime("%H:%M:%S")
    return result


def get_hot_sectors(top_n: int = 10) -> pd.DataFrame:
    """热门行业板块（腾讯源优先，akshare/新浪备用）"""
    # 1. 腾讯板块排行（免key，稳定）
    try:
        import urllib.request
        url = 'https://proxy.finance.qq.com/ifzqgtimg/appstock/app/mktHs/rank?l=40&p=1&t=01/averatio&o=0'
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Referer': 'https://gu.qq.com/'})
        resp = urllib.request.urlopen(req, timeout=8)
        data = json.loads(resp.read().decode('utf-8', errors='ignore'))
        rows = []
        for item in data.get('data', []):
            name = item.get('bd_name', '')
            zdf = float(item.get('bd_zdf', 0) or 0)
            if name:
                rows.append({'板块名称': name, '涨跌幅': zdf})
        if rows:
            df = pd.DataFrame(rows).sort_values('涨跌幅', ascending=False).head(top_n)
            df = df[df['涨跌幅'] != 0] if not df.empty else df
            return df
    except Exception:
        pass
    # 2. 备用：akshare
    try:
        import akshare as ak
        df = ak.stock_board_industry_name_em()
        if not df.empty:
            df = df.rename(columns={"板块名称": "板块名称", "最新价": "最新价", "涨跌幅": "涨跌幅"})
            if "领涨股票" in df.columns:
                return df.nlargest(top_n, "涨跌幅")[["板块名称", "涨跌幅", "领涨股票"]]
            return df.nlargest(top_n, "涨跌幅")[["板块名称", "涨跌幅"]]
    except Exception:
        pass
    # 3. 备用：新浪接口
    text = get("https://vip.stock.finance.sina.com.cn/q/go.php/vIndustryRank/kind/sshy/p/1/num/40/sort/changepercent/asc/0.js",
               headers={"Referer": "https://finance.sina.com.cn/"})
    if not text or "var" not in text:
        return pd.DataFrame([{"提示": "板块数据暂不可用"}])
    data = text.split("={")[1].split("};\n")[0]
    items = data.split("symbol")
    rows = []
    for item in items[1:]:
        try:
            parts = item.split('"')
            code = parts[1]
            name = parts[3]
            chg_match = re.search(r'"changepercent","([^"]+)"', item)
            if chg_match:
                rows.append({"板块名称": name, "涨跌幅": float(chg_match.group(1))})
        except Exception:
            continue
    return pd.DataFrame(rows).sort_values("涨跌幅", ascending=False).head(top_n)


def get_hot_concepts(top_n: int = 10) -> pd.DataFrame:
    """热门概念板块（akshare）"""
    try:
        import akshare as ak
        df = ak.stock_board_concept_name_em()
        if not df.empty:
            return df.nlargest(top_n, "涨跌幅")[["板块名称", "涨跌幅"]]
    except Exception:
        pass
    # 备用：新浪概念板块
    text = get("https://vip.stock.finance.sina.com.cn/q/go.php/vIndustryRank/kind/gnhy/p/1/num/40/sort/changepercent/asc/0.js",
               headers={"Referer": "https://finance.sina.com.cn/"})
    if not text or "var" not in text:
        return pd.DataFrame([{"提示": "概念板块数据暂不可用"}])
    data = text.split("={")[1].split("};\n")[0]
    items = data.split("symbol")
    rows = []
    for item in items[1:]:
        try:
            parts = item.split('"')
            name = parts[3]
            chg_match = re.search(r'"changepercent","([^"]+)"', item)
            if chg_match:
                rows.append({"板块名称": name, "涨跌幅": float(chg_match.group(1))})
        except Exception:
            continue
    return pd.DataFrame(rows).sort_values("涨跌幅", ascending=False).head(top_n)


def get_limit_up_pool(date: str = None) -> pd.DataFrame:
    """涨停板池（akshare）"""
    try:
        import akshare as ak
        if date is None:
            date = datetime.now().strftime("%Y%m%d")
        df = ak.stock_zt_pool_em(date=date)
        if not df.empty:
            return df
    except Exception:
        pass
    return pd.DataFrame([{"提示": "涨停数据暂不可用"}])


def fund_flow_rank(top_n: int = 20) -> pd.DataFrame:
    """个股资金流向排名（akshare）"""
    try:
        import akshare as ak
        df = ak.stock_individual_fund_flow_rank(indicator="今日")
        if not df.empty:
            return df.head(top_n)
    except Exception:
        pass
    return pd.DataFrame([{"提示": "资金流向暂不可用"}])


def get_index_spot() -> pd.DataFrame:
    """主要指数实时行情"""
    indices = {
        "sh000001": "上证指数", "sz399001": "深证成指",
        "sz399006": "创业板指", "sh000688": "科创50",
        "sh000300": "沪深300", "sh000016": "上证50",
        "sz399005": "中小100", "sz399967": "中证军工",
    }
    text = get(f"https://hq.sinajs.cn/list={','.join(indices.keys())}",
               headers={"Referer": "https://finance.sina.com.cn"})
    rows = []
    if text:
        for line in text.strip().split("\n"):
            if not line.strip():
                continue
            match = re.search(r'"(.+)"', line)
            if not match:
                continue
            parts = match.group(1).split(",")
            if len(parts) < 4:
                continue
            price = float(parts[3])
            prev = float(parts[2])
            chg = (price / prev - 1) * 100
            rows.append({"名称": parts[0], "最新价": price, "涨跌幅": chg,
                         "今开": float(parts[1]), "最高": float(parts[4]), "最低": float(parts[5])})
    return pd.DataFrame(rows) if rows else pd.DataFrame([{"提示": "指数数据暂不可用"}])

# ===== 缓存读取 =====

def read_cached(keyword: str):
    import glob
    pattern = os.path.join(CACHE_DIR, f"{keyword}_*.csv")
    files = sorted(glob.glob(pattern), reverse=True)
    for f in files:
        try:
            df = pd.read_csv(f)
            if not df.empty:
                return df
        except Exception:
            continue
    return None


if __name__ == "__main__":
    print("=== 市场概况 ===")
    for k, v in get_market_overview().items():
        print(f"  {k}: {v}")

    print("\n=== 康冠科技行情 ===")
    print(get_stock_quote("001308"))

    print("\n=== K线测试 ===")
    df = get_stock_history("001308", days=5)
    if df is not None:
        print(df.tail())
