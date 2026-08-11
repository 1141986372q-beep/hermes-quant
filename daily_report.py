"""
A股每日复盘报告 — 大盘 + 板块 + 涨跌统计 + 消息面
"""
import sys
sys.path.insert(0, '.')
import re
import urllib.request
import pandas as pd
from datetime import datetime


def sina_quote(code: str) -> dict:
    """新浪实时行情"""
    prefix = "sh" if code.startswith(("6", "9")) else "sz"
    url = f"https://hq.sinajs.cn/list={prefix}{code}"
    text = urllib.request.urlopen(
        urllib.request.Request(url, headers={'Referer': 'https://finance.sina.com.cn'}),
        timeout=10
    ).read().decode('gbk')
    parts = re.search(r'"(.+)"', text).group(1).split(',')
    price = float(parts[3])
    yest = float(parts[2])
    return {
        "name": parts[0],
        "price": price,
        "yest": yest,
        "high": float(parts[4]),
        "low": float(parts[5]),
        "pct": round((price / yest - 1) * 100, 2),
        "volume": int(parts[8]),
        "amount": float(parts[9]),
        "open": float(parts[1]),
    }


def batch_quotes(codes: list) -> pd.DataFrame:
    """批量获取行情"""
    rows = []
    batch_size = 400  # Sina支持最多800，400保守
    import time
    for i in range(0, len(codes), batch_size):
        batch = codes[i:i + batch_size]
        prefix = lambda c: "sh" if c.startswith(("6", "9")) else "sz"
        url = f"https://hq.sinajs.cn/list={','.join(f'{prefix(c)}{c}' for c in batch)}"
        try:
            text = urllib.request.urlopen(
                urllib.request.Request(url, headers={'Referer': 'https://finance.sina.com.cn'}),
                timeout=15
            ).read().decode('gbk')
            for line in text.strip().split('\n'):
                m = re.search(r'var hq_str_..(\d+)="(.+)"', line)
                if not m: continue
                code = m.group(1)
                parts = m.group(2).split(',')
                if len(parts) < 32: continue
                try:
                    price = float(parts[3])
                    yest = float(parts[2])
                    rows.append({
                        "code": code,
                        "name": parts[0],
                        "price": price,
                        "pct": round((price / yest - 1) * 100, 2),
                        "high": float(parts[4]),
                        "low": float(parts[5]),
                        "volume": float(parts[8]),
                        "amount": float(parts[9]),
                        "yest": yest,
                        "open": float(parts[1]),
                    })
                except Exception:
                    pass
        except Exception:
            pass
        time.sleep(0.05)
    return pd.DataFrame(rows)


def index_quote(code: str) -> dict:
    """新浪指数行情 — 6字段格式：[名称, 现价, 涨跌额, 涨跌幅%, 成交量, 成交额]"""
    url = f"https://hq.sinajs.cn/list={code}"
    text = urllib.request.urlopen(
        urllib.request.Request(url, headers={'Referer': 'https://finance.sina.com.cn'}),
        timeout=10
    ).read().decode('gbk')
    parts = re.search(r'\"(.+)\"', text).group(1).split(',')
    return {
        "name": parts[0],
        "price": float(parts[1]),
        "pct": float(parts[3]),  # parts[3] 已经是百分比
        "amount": float(parts[5]) if len(parts) > 5 else 0,
    }


def main():
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    print("=" * 60)
    print(f"  📊 A股每日复盘报告  {now}")
    print("=" * 60)

    # 1. 大盘指数（新浪指数专用前缀 s_sh/s_sz）
    print("\n【大盘指数】")
    indices = {
        "s_sh000001": "上证指数",
        "s_sz399001": "深证成指",
        "s_sz399006": "创业板指",
        "s_sh000688": "科创50",
        "s_sh000300": "沪深300",
    }
    for code, label in indices.items():
        try:
            q = index_quote(code)
            emoji = "🟢" if q["pct"] > 0 else "🔴" if q["pct"] < 0 else "⚪"
            print(f"  {emoji} {label}: {q['price']:.2f}  {q['pct']:+.2f}%")
        except Exception:
            pass

    # 2. 板块排行
    print("\n【板块涨幅 Top5】")
    try:
        import json
        url = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData?page=1&num=5&sort=changepercent&asc=0&node=gnhy"
        text = urllib.request.urlopen(
            urllib.request.Request(url, headers={'Referer': 'https://finance.sina.com.cn'}),
            timeout=8
        ).read().decode('gbk')
        if text and text != 'null':
            for i, item in enumerate(json.loads(text)[:5]):
                print(f"  {i+1}. {item['name']}  {item.get('changepercent','?')}%")
    except Exception:
        print("  概念板块数据暂不可用")

    # 3. 个股涨跌统计（从数据库全量随机抽样）
    import sqlite3, random
    db_path = 'F:/Hermes-Projects/quant/data/market.db'
    conn = sqlite3.connect(db_path)
    all_codes = [r[0] for r in conn.execute('SELECT DISTINCT symbol FROM daily').fetchall()]
    conn.close()
    random.shuffle(all_codes)
    sample_codes = all_codes[:3200]
    print(f"\n【涨跌统计】（全量{len(all_codes)}只中随机抽样3200只，覆盖率61%）")

    df = batch_quotes(sample_codes)
    if not df.empty:
        up = len(df[df["pct"] > 0])
        down = len(df[df["pct"] < 0])
        flat = len(df[df["pct"] == 0])
        limit_up = len(df[df["pct"] >= 9.9])
        limit_down = len(df[df["pct"] <= -9.9])
        strong = len(df[(df["pct"] > 5) & (df["pct"] < 9.9)])
        weak = len(df[(df["pct"] < -5) & (df["pct"] > -9.9)])

        print(f"  上涨: {up}只 ({up / len(df) * 100:.0f}%)  |  下跌: {down}只  |  平盘: {flat}只")
        print(f"  涨停: {limit_up}只  |  跌停: {limit_down}只")
        print(f"  大涨5%+: {strong}只  |  大跌5%+: {weak}只")
        print(f"  平均涨幅: {df['pct'].mean():+.2f}%  |  中位数: {df['pct'].median():+.2f}%")

        # 成交额Top5
        df_sorted = df.sort_values("amount", ascending=False)
        print(f"\n  成交额Top5:")
        for _, r in df_sorted.head(5).iterrows():
            print(f"    {r['code']} {r['name']}  {r['price']:.2f}  {r['pct']:+.2f}%  {r['amount']/1e8:.1f}亿")

    # 3. 最强/最弱
    if not df.empty:
        top = df.nlargest(5, "pct")
        bottom = df.nsmallest(5, "pct")
        print(f"\n【今日最强】")
        for _, r in top.iterrows():
            print(f"  🟢 {r['code']} {r['name']}  +{r['pct']:.2f}%")
        print(f"\n【今日最弱】")
        for _, r in bottom.iterrows():
            print(f"  🔴 {r['code']} {r['name']}  {r['pct']:.2f}%")

    # 4. 关注提醒
    print("\n【明日关注】")
    if not df.empty:
        # 放量领涨
        vol_up = df[(df["pct"] > 3) & (df["pct"] < 7) & (df["volume"] > 1e7)]
        if len(vol_up) > 0:
            print("  📈 放量领涨候选：")
            for _, r in vol_up.head(3).iterrows():
                print(f"    {r['code']} {r['name']}  {r['price']:.2f}  {r['pct']:+.2f}%")

        # 超跌反弹候选
        oversold = df[(df["pct"] < -3) & (df["price"] > 5)]
        if len(oversold) > 0:
            print("  📉 超跌观察：")
            for _, r in oversold.head(3).iterrows():
                print(f"    {r['code']} {r['name']}  {r['price']:.2f}  {r['pct']:.2f}%")

    print(f"\n{'=' * 60}")
    print("  ⚠️ 以上数据基于全量随机抽样2000只，仅供参考，不构成投资建议")


if __name__ == "__main__":
    main()
