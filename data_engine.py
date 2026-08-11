"""
数据引擎 v1.0 — 全A股日线下载 + SQLite 存储 + 增量更新
"""
import sqlite3
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import os
import time

import os as _os
DB_PATH = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "data", "market.db")
_os.makedirs(_os.path.dirname(DB_PATH), exist_ok=True)


def get_connection():
    return sqlite3.connect(DB_PATH)


def init_db():
    """建表"""
    conn = get_connection()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS daily (
            symbol TEXT NOT NULL,
            date TEXT NOT NULL,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            volume REAL,
            amount REAL,
            turnover REAL,
            PRIMARY KEY (symbol, date)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS stock_list (
            symbol TEXT PRIMARY KEY,
            name TEXT,
            industry TEXT,
            list_date TEXT
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_date ON daily(date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_symbol ON daily(symbol)")
    conn.commit()
    conn.close()


def get_stock_list() -> pd.DataFrame:
    """获取全A股列表（Sina分页）"""
    conn = get_connection()
    existing = pd.read_sql("SELECT symbol FROM stock_list", conn) if os.path.exists(DB_PATH) else pd.DataFrame()
    conn.close()
    
    if len(existing) > 500:
        return pd.read_sql("SELECT * FROM stock_list", get_connection())
    
    print("📋 获取全A股列表（Sina 沪深分页）...")
    import urllib.request, json
    
    stocks_list = []
    for node in ['sh_a', 'sz_a']:  # 上海A股 + 深圳A股
        for page in range(1, 51):
            try:
                url = f"http://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData?page={page}&num=100&sort=symbol&asc=1&node={node}"
                req = urllib.request.Request(url, headers={'User-Agent':'Mozilla/5.0'})
                data = json.loads(urllib.request.urlopen(req, timeout=15).read())
                if not data:
                    break
                for item in data:
                    sym = item['symbol']
                    # 去掉sh/sz前缀
                    sym = sym.replace('sh', '').replace('sz', '')
                    stocks_list.append((sym, item['name']))
                if page % 10 == 0:
                    print(f"  {node} 第{page}页, 累计{len(stocks_list)}只")
            except Exception:
                break
    
    if not stocks_list:
        # Fallback到预置列表
        print("  ⚠️ Sina分页失败，使用预置列表")
        stocks_list = _preset_stocks()
    
    stocks = pd.DataFrame(stocks_list, columns=['symbol', 'name'])
    
    conn = get_connection()
    for _, row in stocks.iterrows():
        conn.execute("INSERT OR REPLACE INTO stock_list (symbol, name) VALUES (?, ?)",
                    (row['symbol'], row['name']))
    conn.commit()
    conn.close()
    
    print(f"  ✅ 共 {len(stocks)} 只股票")
    return stocks


def _preset_stocks():
    """预置热门股票列表（fallback）"""
    return [
        ("000001", "平安银行"), ("000002", "万科A"), ("000063", "中兴通讯"),
        ("000333", "美的集团"), ("000651", "格力电器"), ("000725", "京东方A"),
        ("000858", "五粮液"), ("001308", "康冠科技"), ("002007", "华兰生物"),
        ("002142", "宁波银行"), ("002230", "科大讯飞"), ("002352", "顺丰控股"),
        ("002415", "海康威视"), ("002460", "赣锋锂业"), ("002475", "立讯精密"),
        ("002594", "比亚迪"), ("002714", "牧原股份"), ("300014", "亿纬锂能"),
        ("300015", "爱尔眼科"), ("300059", "东方财富"), ("300122", "智飞生物"),
        ("300124", "汇川技术"), ("300274", "阳光电源"), ("300498", "温氏股份"),
        ("300750", "宁德时代"), ("300760", "迈瑞医疗"), ("600000", "浦发银行"),
        ("600009", "上海机场"), ("600028", "中国石化"), ("600030", "中信证券"),
        ("600031", "三一重工"), ("600036", "招商银行"), ("600048", "保利发展"),
        ("600085", "同仁堂"), ("600104", "上汽集团"), ("600111", "北方稀土"),
        ("600150", "中国船舶"), ("600276", "恒瑞医药"), ("600309", "万华化学"),
        ("600406", "国电南瑞"), ("600436", "片仔癀"), ("600438", "通威股份"),
        ("600519", "贵州茅台"), ("600570", "恒生电子"), ("600585", "海螺水泥"),
        ("600690", "海尔智家"), ("600809", "山西汾酒"), ("600887", "伊利股份"),
        ("600900", "长江电力"), ("601012", "隆基绿能"), ("601088", "中国神华"),
        ("601166", "兴业银行"), ("601288", "农业银行"), ("601318", "中国平安"),
        ("601398", "工商银行"), ("601601", "中国太保"), ("601628", "中国人寿"),
        ("601668", "中国建筑"), ("601688", "华泰证券"), ("601728", "中国电信"),
        ("601857", "中国石油"), ("601888", "中国中免"), ("601899", "紫金矿业"),
        ("601939", "建设银行"), ("601985", "中国核电"), ("603259", "药明康德"),
        ("603288", "海天味业"), ("603501", "韦尔股份"), ("603799", "华友钴业"),
        ("603986", "兆易创新"), ("688012", "中微公司"), ("688111", "金山办公"),
        ("688256", "寒武纪"), ("688981", "中芯国际"),
    ]


def download_stock_daily(symbol: str, start_date: str = "20200101") -> pd.DataFrame:
    """下载单只股票日线 — Sina JSON API（稳定，不被限流）"""
    import urllib.request, json
    
    sina_code = f"sz{symbol}" if symbol.startswith(("0", "3")) else f"sh{symbol}"
    
    try:
        url = f"https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData?symbol={sina_code}&scale=240&datalen=1500"
        req = urllib.request.Request(url, headers={
            'User-Agent': 'Mozilla/5.0',
            'Referer': 'https://finance.sina.com.cn/'
        })
        data = json.loads(urllib.request.urlopen(req, timeout=15).read())
        
        if not data:
            return pd.DataFrame()
        
        rows = []
        for item in data:
            d = item['day']
            if d >= start_date:
                rows.append({
                    'date': d,
                    'open': float(item['open']),
                    'high': float(item['high']),
                    'low': float(item['low']),
                    'close': float(item['close']),
                    'volume': float(item['volume']),
                    'amount': float(item.get('amount', 0)),
                    'turnover': 0,
                })
        
        df = pd.DataFrame(rows)
        df['symbol'] = symbol
        return df
    except Exception as e:
        return pd.DataFrame()


def update_all(force: bool = False, max_stocks: int = None):
    """更新全A股日线（增量）"""
    init_db()
    stocks = get_stock_list()
    
    if max_stocks:
        stocks = stocks.head(max_stocks)
    
    conn = get_connection()
    
    # 检查已有数据的最新日期
    latest = pd.read_sql("SELECT symbol, MAX(date) as last_date FROM daily GROUP BY symbol", conn)
    latest_map = dict(zip(latest['symbol'], latest['last_date'])) if not latest.empty else {}
    conn.close()
    
    total = len(stocks)
    new_count = 0
    skip_count = 0
    fail_count = 0
    start_time = time.time()
    
    for i, (_, row) in enumerate(stocks.iterrows()):
        symbol = row['symbol']
        
        # 增量：已有数据且今天已更新则跳过
        today = datetime.now().strftime("%Y-%m-%d")
        last = latest_map.get(symbol, "")
        if not force and last and last >= today:
            skip_count += 1
            if i % 200 == 0:
                elapsed = time.time() - start_time
                eta = (elapsed / (i + 1)) * (total - i - 1) if i > 0 else 0
                print(f"  [{i}/{total}] {symbol} ... 跳过({skip_count}已更新) ETA:{eta:.0f}s", end="\r")
            continue
        
        df = download_stock_daily(symbol)
        if df.empty:
            # 重试一次
            time.sleep(1)
            df = download_stock_daily(symbol)
        if df.empty:
            fail_count += 1
            if fail_count <= 3:
                print(f"  [{i}/{total}] {symbol} ❌ 失败(已{fail_count}次)", end="\r")
            continue
        
        conn = get_connection()
        for _, d in df.iterrows():
            conn.execute("""
                INSERT OR REPLACE INTO daily (symbol, date, open, high, low, close, volume, turnover)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (symbol, d['date'], d['open'], d['high'], d['low'], 
                  d['close'], d['volume'], d.get('turnover', 0)))
        conn.commit()
        conn.close()
        new_count += 1
        fail_count = 0  # 重置失败计数
        
        # 速率控制
        time.sleep(0.15)
        # 每50只休息1秒
        if new_count % 50 == 0:
            time.sleep(1.5)
        
        if i % 10 == 0 or i == total - 1:
            elapsed = time.time() - start_time
            eta = (elapsed / (i + 1)) * (total - i - 1) if i > 0 else 0
            print(f"  [{i}/{total}] {symbol} {row['name']} ✅ 新:{new_count} 缓存:{skip_count} ETA:{eta:.0f}s")
    
    elapsed = time.time() - start_time
    print(f"\n✅ 完成！新增:{new_count} 跳过:{skip_count} 耗时:{elapsed:.0f}s")


def load_daily(symbols: list = None, start_date: str = "20230101") -> pd.DataFrame:
    """从数据库加载日线数据"""
    conn = get_connection()
    # 检查表是否存在
    tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='daily'").fetchall()
    if not tables:
        conn.close()
        return pd.DataFrame()
    
    try:
        if symbols:
            placeholders = ','.join(['?' for _ in symbols])
            df = pd.read_sql(f"""
                SELECT * FROM daily 
                WHERE symbol IN ({placeholders}) AND date >= ?
                ORDER BY symbol, date
            """, conn, params=symbols + [start_date])
        else:
            df = pd.read_sql("""
                SELECT * FROM daily WHERE date >= ? ORDER BY symbol, date
            """, conn, params=[start_date])
    except Exception as e:
        df = pd.DataFrame()
    finally:
        conn.close()
    return df


def get_db_stats() -> dict:
    """数据库统计"""
    conn = get_connection()
    stats = {}
    stats['stocks'] = conn.execute("SELECT COUNT(DISTINCT symbol) FROM daily").fetchone()[0]
    stats['total_rows'] = conn.execute("SELECT COUNT(*) FROM daily").fetchone()[0]
    stats['date_range'] = conn.execute("SELECT MIN(date), MAX(date) FROM daily").fetchone()
    stats['db_size_mb'] = os.path.getsize(DB_PATH) / 1024 / 1024
    conn.close()
    return stats


if __name__ == "__main__":
    init_db()
    stats = get_db_stats()
    print(f"数据引擎状态:")
    print(f"  股票数: {stats['stocks']}")
    print(f"  总行数: {stats['total_rows']:,}")
    print(f"  日期范围: {stats['date_range']}")
    print(f"  数据库大小: {stats['db_size_mb']:.1f} MB")
    
    if stats['stocks'] < 100:
        print("\n⚠️ 数据库为空，开始首次下载...")
        update_all(force=False, max_stocks=200)
