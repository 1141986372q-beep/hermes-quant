"""
多线程K线下载器 — 腾讯数据源 + 20线程并发
用法: python quant/scripts/fast_update.py [--days 5] [--threads 20]
"""
import sqlite3, urllib.request, json, time, os, sys
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'market.db')

def get_prefix(symbol: str) -> str:
    """判断交易所前缀"""
    if symbol.startswith(('60', '68', '90')):
        return 'sh'
    return 'sz'

def download_one(symbol: str, days: int = 5) -> list:
    """下载单只股票K线，返回 [(date,open,close,high,low,volume)]"""
    prefix = get_prefix(symbol)
    code = f'{prefix}{symbol}'
    url = f'http://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={code},day,,,{days},qfq'
    try:
        req = urllib.request.Request(url, headers={'Referer': 'https://gu.qq.com'})
        text = urllib.request.urlopen(req, timeout=8).read().decode('utf-8')
        data = json.loads(text)
        klines = data.get('data', {}).get(code, {}).get('qfqday', []) or \
                 data.get('data', {}).get(code, {}).get('day', [])
        result = []
        for row in klines:
            if len(row) >= 6:
                # [date, open, close, high, low, volume]
                result.append((
                    row[0],  # date
                    float(row[1]),  # open
                    float(row[2]),  # close
                    float(row[3]),  # high
                    float(row[4]),  # low
                    float(row[5])   # volume
                ))
        return result
    except Exception as e:
        return []

def update_db(conn, symbol: str, rows: list):
    """批量写入数据库（按日期去重）"""
    if not rows:
        return 0
    conn.execute('CREATE TABLE IF NOT EXISTS daily ('
                 'symbol TEXT, date TEXT, open REAL, close REAL, '
                 'high REAL, low REAL, volume REAL, '
                 'PRIMARY KEY(symbol, date))')
    data = [(symbol, r[0], r[1], r[2], r[3], r[4], r[5]) for r in rows]
    before = conn.total_changes
    conn.executemany(
        'INSERT OR IGNORE INTO daily(symbol,date,open,close,high,low,volume) VALUES(?,?,?,?,?,?,?)',
        data
    )
    conn.commit()
    return conn.total_changes - before

def get_stock_list() -> list:
    """从现有数据库获取股票列表"""
    conn = sqlite3.connect(DB_PATH)
    syms = [r[0] for r in conn.execute('SELECT DISTINCT symbol FROM daily').fetchall()]
    conn.close()
    return syms

def fast_update(days: int = 5, threads: int = 20, limit: int = None):
    """多线程批量更新"""
    symbols = get_stock_list()
    if limit:
        symbols = symbols[:limit]

    total = len(symbols)
    print(f'[{datetime.now().strftime("%H:%M:%S")}] 开始更新 {total} 只股票, {threads}线程, 最近{days}天')
    t0 = time.time()

    conn = sqlite3.connect(DB_PATH)
    conn.execute('PRAGMA journal_mode=WAL')
    conn.execute('PRAGMA synchronous=OFF')

    added = 0
    done = 0
    errors = 0

    def worker(sym):
        rows = download_one(sym, days)
        return (sym, rows)

    with ThreadPoolExecutor(max_workers=threads) as executor:
        futures = {executor.submit(worker, sym): sym for sym in symbols}
        for future in as_completed(futures):
            sym = futures[future]
            try:
                sym, rows = future.result()
                if rows:
                    added += update_db(conn, sym, rows)
                else:
                    errors += 1
            except Exception:
                errors += 1
            done += 1
            if done % 500 == 0:
                elapsed = time.time() - t0
                eta = (elapsed / done) * (total - done) if done > 0 else 0
                print(f'  [{done}/{total}] +{added}行 {errors}失败 ETA:{eta:.0f}s', end='\r')

    elapsed = time.time() - t0
    conn.execute('PRAGMA optimize')
    conn.close()

    print(f'\n[{datetime.now().strftime("%H:%M:%S")}] 完成: +{added}行, {errors}失败, 耗时{elapsed:.0f}s')
    return added

if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--days', type=int, default=5, help='下载天数')
    parser.add_argument('--threads', type=int, default=20, help='并发线程数')
    parser.add_argument('--limit', type=int, default=None, help='限制股票数(调试用)')
    args = parser.parse_args()

    fast_update(days=args.days, threads=args.threads, limit=args.limit)
