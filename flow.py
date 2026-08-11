"""
quant/flow.py — 龙虎榜 + 北向资金 + 个股资金流模块 v1.2

数据源:
  - 龙虎榜:       Sina VIP (vip.stock.finance.sina.com.cn) — HTML 解析
  - 北向资金:     东方财富 push2his API (kamt.kline, SSL绕过)
  - 个股资金流:   新浪财经 MoneyFlow API (ssl_qsfx_lscjfb) — 日度四档净额

东方财富 CDN 的 TLS 指纹检测通过自定义 SSL Context 绕过。
新浪接口直连，无需代理。若网络环境特殊需要代理时使用 ProxyGuard。

v1.2 变更: 个股资金流 get_stock_fund_flow 从东方财富 push2his 切换至新浪
MoneyFlow.ssl_qsfx_lscjfb 端点。东方财富 CDN 封锁 push2his 域名，
新浪接口不封 IP 且返回相同的四档 (超大/大/中/小单) 净流入数据。
name 字段新浪不提供，输出中以 symbol 替代。
"""

import urllib.request
import ssl
import json
import re
import time
from datetime import datetime, timedelta
from functools import lru_cache


# ═══════════════════════════════════════════════════
#  SSL Context (绕过东方财富 TLS 指纹)
# ═══════════════════════════════════════════════════

_ssl_ctx = None


def _get_ssl_ctx():
    """创建不验证证书的 SSL Context，绕过东方财富 CDN TLS 指纹检测"""
    global _ssl_ctx
    if _ssl_ctx is None:
        _ssl_ctx = ssl.create_default_context()
        _ssl_ctx.check_hostname = False
        _ssl_ctx.verify_mode = ssl.CERT_NONE
    return _ssl_ctx


# ═══════════════════════════════════════════════════
#  HTTP 工具
# ═══════════════════════════════════════════════════

def _http_get(url: str, headers: dict = None, timeout: int = 15,
              decode: str = 'utf-8', use_ssl_ctx: bool = False,
              use_proxy: bool = False) -> str:
    """HTTP GET 请求，返回解码后的文本"""
    default_headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    }
    if headers:
        default_headers.update(headers)

    req = urllib.request.Request(url, headers=default_headers)
    kwargs = {'timeout': timeout}
    if use_ssl_ctx:
        kwargs['context'] = _get_ssl_ctx()

    if use_proxy:
        from quant.proxy_manager import ProxyGuard
        with ProxyGuard():
            resp = urllib.request.urlopen(req, **kwargs)
    else:
        resp = urllib.request.urlopen(req, **kwargs)

    return resp.read().decode(decode, errors='ignore')


def _get_json(url: str, headers: dict = None, timeout: int = 15,
              use_ssl_ctx: bool = False, use_proxy: bool = False) -> dict:
    """HTTP GET 并解析 JSON"""
    text = _http_get(url, headers=headers, timeout=timeout,
                     use_ssl_ctx=use_ssl_ctx, use_proxy=use_proxy)
    return json.loads(text)


def _try_request(url: str, headers: dict = None, timeout: int = 15,
                 decode: str = 'utf-8', use_ssl_ctx: bool = False) -> str:
    """
    尝试请求，SSL绕过失败时自动降级到代理。
    返回 (text, source) 元组，source 为 'ssl' 或 'proxy'。
    """
    # 先尝试 SSL 绕过
    try:
        text = _http_get(url, headers=headers, timeout=timeout,
                         decode=decode, use_ssl_ctx=use_ssl_ctx, use_proxy=False)
        return text
    except Exception:
        pass

    # SSL 失败，尝试代理
    try:
        text = _http_get(url, headers=headers, timeout=timeout,
                         decode=decode, use_ssl_ctx=False, use_proxy=True)
        return text
    except Exception:
        pass

    # 都失败，再试一次 SSL 绕过
    time.sleep(1)
    return _http_get(url, headers=headers, timeout=timeout,
                     decode=decode, use_ssl_ctx=use_ssl_ctx, use_proxy=False)


# ═══════════════════════════════════════════════════
#  工具函数
# ═══════════════════════════════════════════════════

def _to_float(s: str) -> float:
    """安全转换为浮点数"""
    try:
        s = s.replace(',', '').replace('%', '').replace('万', '').strip()
        if s in ('', '-', '--', '—', 'null', 'None'):
            return 0.0
        return float(s)
    except (ValueError, TypeError):
        return 0.0


# ═══════════════════════════════════════════════════
#  1. 龙虎榜 — 新浪财经 HTML 解析
# ═══════════════════════════════════════════════════

def get_dragon_tiger(date: str = None) -> list[dict]:
    """
    获取龙虎榜数据（新浪财经）。

    参数:
        date: 日期字符串 'YYYY-MM-DD'，默认最近交易日

    返回:
        list[dict]: 每条上榜记录包含:
            - symbol: 股票代码 (6位)
            - name: 股票名称
            - close: 收盘价
            - pct_chg: 涨跌幅/偏离值(%)
            - volume: 成交量(万股)
            - amount: 成交额(万元)
            - reason: 上榜原因
            - buy_dept: 买方营业部明细 [{name, buy, sell, net}]
            - sell_dept: 卖方营业部明细 [{name, buy, sell, net}]
            - total_buy: 龙虎榜总买入(万元)
            - total_sell: 龙虎榜总卖出(万元)
            - net_amount: 净买入(万元)
            - date: 日期
    """
    if date is None:
        date = datetime.now().strftime('%Y-%m-%d')

    url = (f'https://vip.stock.finance.sina.com.cn/q/go.php/'
           f'vInvestConsult/kind/lhb/index.phtml?tradedate={date}')

    try:
        html = _http_get(url, headers={'Referer': 'https://finance.sina.com.cn/'},
                         decode='gbk', use_proxy=False, timeout=20)
    except Exception as e:
        return [{'error': f'请求失败: {str(e)[:100]}', 'date': date}]

    if len(html) < 500:
        return [{'error': '龙虎榜数据为空（非交易日或数据未更新）', 'date': date}]

    return _parse_lhb_html(html, date)


def _parse_lhb_html(html: str, date: str) -> list[dict]:
    """解析新浪龙虎榜 HTML 页面"""

    # 规范化空白
    html_norm = re.sub(r'\s+', ' ', html)

    # ── 步骤1: 提取股票汇总信息 ──
    stock_map = {}  # code -> summary dict

    stock_pattern = (
        r'<tr class="head">.*?'
        r'<a[^>]*>(\d{6})</a>.*?'        # group 1: 股票代码
        r'<a[^>]*>([^<]+)</a>.*?'         # group 2: 股票名称
        r'color[^>]*>([^<]+)</td>.*?'     # group 3: 收盘价 (带颜色)
        r'color[^>]*>([^<]+)</td>.*?'     # group 4: 偏离值(%) (带颜色)
        r'text-align:right">([^<]+)</td>.*?'  # group 5: 成交量(万股)
        r'text-align:right">([^<]+)</td>'     # group 6: 成交额(万元)
    )

    for m in re.finditer(stock_pattern, html_norm, re.DOTALL):
        code = m.group(1)
        stock_map[code] = {
            'symbol': code,
            'name': m.group(2),
            'close': _to_float(m.group(3)),
            'pct_chg': _to_float(m.group(4)),
            'volume': _to_float(m.group(5)),
            'amount': _to_float(m.group(6)),
            'reason': '',
            'buy_dept': [],
            'sell_dept': [],
            'total_buy': 0,
            'total_sell': 0,
            'net_amount': 0,
            'date': date,
        }

    if not stock_map:
        return []

    # ── 步骤2: 提取营业部明细（隐藏行） ──
    # 隐藏行格式: <tr style="display:none" id="stockXX_CODE">
    hidden_rows = re.findall(
        r'<tr style="display:none" id="stock\d+_(\d{6})">(.*?)</tr>',
        html_norm, re.DOTALL
    )

    for code, detail_html in hidden_rows:
        if code not in stock_map:
            continue

        stock = stock_map[code]

        # 提取上榜原因
        reason_match = re.search(r'上榜原因：([^<&]+)', detail_html)
        if reason_match:
            stock['reason'] = reason_match.group(1).strip()

        # 提取买方营业部
        buy_match = re.search(
            r'买入金额最大的营业所</div>\s*<table[^>]*>(.*?)</table>',
            detail_html, re.DOTALL
        )
        if buy_match:
            stock['buy_dept'] = _parse_dept_table(buy_match.group(1))
            stock['total_buy'] = sum(d['buy'] for d in stock['buy_dept'])

        # 提取卖方营业部
        sell_match = re.search(
            r'卖出金额最大的营业所</div>\s*<table[^>]*>(.*?)</table>',
            detail_html, re.DOTALL
        )
        if sell_match:
            stock['sell_dept'] = _parse_dept_table(sell_match.group(1))
            stock['total_sell'] = sum(d['sell'] for d in stock['sell_dept'])

        # 计算净买入
        stock['net_amount'] = round(stock['total_buy'] - stock['total_sell'], 2)

    # 返回列表，按股票代码排序
    return sorted(stock_map.values(), key=lambda x: x['symbol'])


def _parse_dept_table(table_html: str) -> list[dict]:
    """解析营业部表格"""
    depts = []
    rows = re.findall(r'<tr[^>]*>(.*?)</tr>', table_html, re.DOTALL)

    for row in rows:
        # 跳过表头
        if '交易营业所' in row or 'background-color' in row:
            continue

        cells = re.findall(r'<td[^>]*>(.*?)</td>', row, re.DOTALL)
        clean = [re.sub(r'<[^>]+>', '', c).strip() for c in cells]

        if len(clean) >= 4 and clean[0]:
            depts.append({
                'name': clean[0],
                'buy': _to_float(clean[1]),
                'sell': _to_float(clean[2]),
                'net': _to_float(clean[3]),
            })

    return depts


# ═══════════════════════════════════════════════════
#  2. 北向资金 — 东方财富 API (SSL 绕过)
# ═══════════════════════════════════════════════════

def get_north_flow(days: int = 10) -> list[dict]:
    """
    获取北向资金每日流向（东方财富 kamt.kline API）。

    参数:
        days: 返回最近 N 个交易日数据（默认 10）

    返回:
        list[dict]: 每日北向资金流向，每条包含:
            - date: 日期 'YYYY-MM-DD'
            - hk2sh_net: 沪股通净流入(万元)
            - hk2sh_quota: 沪股通剩余额度(万元)
            - hk2sh_balance: 沪股通累计余额(万元)
            - hk2sz_net: 深股通净流入(万元)
            - hk2sz_quota: 深股通剩余额度(万元)
            - hk2sz_balance: 深股通累计余额(万元)
            - sh2hk_net: 港股通(沪)净流入(万元)
            - sz2hk_net: 港股通(深)净流入(万元)
            - south_net: 南向合计净流入(万元)
            - total_net: 北向合计净流入(万元)
    """
    url = (
        'https://push2his.eastmoney.com/api/qt/kamt.kline/get'
        '?fields1=f1,f2,f3,f4'
        '&fields2=f51,f52,f53,f54'
        f'&klt=101&lmt={max(days, 5)}'
    )

    try:
        text = _try_request(url, headers={
            'Referer': 'https://data.eastmoney.com/',
        }, use_ssl_ctx=True)
        data = json.loads(text)
    except Exception as e:
        return [{'error': f'北向资金获取失败: {str(e)[:80]}'}]

    if data.get('rc') != 0 or 'data' not in data:
        return [{'error': '北向资金数据异常'}]

    raw = data['data']

    # 解析各方数据
    hk2sh = _parse_kline(raw.get('hk2sh', []))
    hk2sz = _parse_kline(raw.get('hk2sz', []))
    sh2hk = _parse_kline(raw.get('sh2hk', []))
    sz2hk = _parse_kline(raw.get('sz2hk', []))

    # 按日期合并
    date_map = {}
    for item in hk2sh:
        d = item['date']
        date_map.setdefault(d, {})['hk2sh'] = item
    for item in hk2sz:
        d = item['date']
        date_map.setdefault(d, {})['hk2sz'] = item
    for item in sh2hk:
        d = item['date']
        date_map.setdefault(d, {})['sh2hk'] = item
    for item in sz2hk:
        d = item['date']
        date_map.setdefault(d, {})['sz2hk'] = item

    result = []
    for date_str in sorted(date_map.keys(), reverse=True):
        entry = date_map[date_str]
        h2s = entry.get('hk2sh', {})
        h2z = entry.get('hk2sz', {})
        s2h = entry.get('sh2hk', {})
        z2h = entry.get('sz2hk', {})

        result.append({
            'date': date_str,
            'hk2sh_net': h2s.get('net', 0),
            'hk2sh_quota': h2s.get('quota', 0),
            'hk2sh_balance': h2s.get('balance', 0),
            'hk2sz_net': h2z.get('net', 0),
            'hk2sz_quota': h2z.get('quota', 0),
            'hk2sz_balance': h2z.get('balance', 0),
            'sh2hk_net': s2h.get('net', 0),
            'sz2hk_net': z2h.get('net', 0),
            'south_net': round(s2h.get('net', 0) + z2h.get('net', 0), 2),
            'total_net': round(h2s.get('net', 0) + h2z.get('net', 0), 2),
        })

    return result[:days]


def _parse_kline(items: list) -> list[dict]:
    """解析东方财富 K 线数据: 'date,net,quota,balance'"""
    result = []
    for item in items:
        if isinstance(item, str) and item:
            parts = item.split(',')
            if len(parts) >= 4:
                result.append({
                    'date': parts[0],
                    'net': _to_float(parts[1]),
                    'quota': _to_float(parts[2]) if len(parts) > 2 else 0,
                    'balance': _to_float(parts[3]) if len(parts) > 3 else 0,
                })
    return result


# ═══════════════════════════════════════════════════
#  3. 个股资金流 — 新浪财经 API (东财 push2his 被封后替换)
# ═══════════════════════════════════════════════════
#
# 数据源: 新浪财经 MoneyFlow.ssl_qsfx_lscjfb (历史成交分布)
# 原东方财富 push2his.eastmoney.com CDN 封锁，改用新浪接口。
# 新浪不封 IP，无需 SSL 绕过，直连即可。
#
# 新浪字段 → 输出字段映射:
#   r0_net → super_large_net (超大单净流入)
#   r1_net → large_net        (大单净流入)
#   r2_net → medium_net       (中单净流入)
#   r3_net → retail_net       (小单净流入)
#   r0_net+r1_net → main_net / main_force_net (主力净流入)
#   注: name 字段新浪不提供，用 symbol 替代；如需名称可另调行情接口。

def get_stock_fund_flow(symbol: str, days: int = 10) -> list[dict]:
    """
    获取个股资金流向（新浪财经 MoneyFlow API，日度四档净额）。

    参数:
        symbol: 6位股票代码，如 '600519'
        days: 返回最近 N 个交易日数据（默认 10）

    返回:
        list[dict]: 每日资金流向，每条包含:
            - date: 日期 'YYYY-MM-DD'
            - main_net: 主力净流入(万元) = 超大单+大单净流入
            - retail_net: 散户(小单)净流入(万元)
            - medium_net: 中单净流入(万元)
            - large_net: 大单净流入(万元)
            - super_large_net: 超大单净流入(万元)
            - main_force_net: 主力净流入(= 超大单+大单, 万元)
            - net_flow: 总净流入(万元)
            - main_pct: 主力净流入占比(%)
            - retail_pct: 散户净流入占比(%)
            - symbol: 股票代码
            - name: 股票名称（新浪不提供，用代码替代）
            - trend: '主力流入' or '主力流出'
            - data_source: 'sina' 标记数据来源
    """
    # 确定市场前缀: sh=上海, sz=深圳, bj=北交所
    if symbol.startswith(('92', '8')):
        prefix = 'bj'
    elif symbol.startswith(('6', '9')):
        prefix = 'sh'
    else:
        prefix = 'sz'

    url = (
        'https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/'
        'MoneyFlow.ssl_qsfx_lscjfb'
        f'?page=1&num={max(days, 5)}&sort=opendate&asc=0'
        f'&daima={prefix}{symbol}'
    )

    try:
        text = _http_get(url, headers={
            'Referer': 'https://finance.sina.com.cn/',
        }, decode='utf-8', use_proxy=False, timeout=20)
    except Exception as e:
        return [{'error': f'个股资金流获取失败(Sina): {str(e)[:80]}', 'symbol': symbol}]

    if not text or len(text) < 20:
        return [{'error': '个股资金流返回空(Sina)', 'symbol': symbol}]

    # 解析 JSON（不带外层 callback 包裹，直接是数组）
    try:
        raw_data = json.loads(text)
    except json.JSONDecodeError:
        return [{'error': '个股资金流JSON解析失败(Sina)', 'symbol': symbol}]

    if not isinstance(raw_data, list) or len(raw_data) == 0:
        return [{'error': '个股资金流无数据(Sina)', 'symbol': symbol}]

    results = []
    for item in raw_data:
        date_str = item.get('opendate', '')
        if not date_str:
            continue

        # 新浪字段 (金额单位: 元):
        #   r0_net = 超大单净流入, r1_net = 大单净流入
        #   r2_net = 中单净流入,   r3_net = 小单净流入
        #   r0/r1/r2/r3 = 各档成交总额 (用于计算占比)
        super_net = _to_float(item.get('r0_net', '0'))
        large_net = _to_float(item.get('r1_net', '0'))
        medium_net = _to_float(item.get('r2_net', '0'))
        retail_net = _to_float(item.get('r3_net', '0'))

        # 主力 = 超大单 + 大单
        main_force = super_net + large_net

        # 总净流入 = 四档净额之和 (等价于 netamount)
        total_net = main_force + medium_net + retail_net

        # 计算占比 (分母 = 四档成交总额)
        r0_gross = _to_float(item.get('r0', '0'))
        r1_gross = _to_float(item.get('r1', '0'))
        r2_gross = _to_float(item.get('r2', '0'))
        r3_gross = _to_float(item.get('r3', '0'))
        total_gross = r0_gross + r1_gross + r2_gross + r3_gross

        if total_gross > 0:
            main_pct = round(main_force / total_gross * 100, 2)
            retail_pct = round(retail_net / total_gross * 100, 2)
        else:
            main_pct = 0.0
            retail_pct = 0.0

        results.append({
            'date': date_str,
            'main_net': round(main_force, 2),
            'retail_net': round(retail_net, 2),
            'medium_net': round(medium_net, 2),
            'large_net': round(large_net, 2),
            'super_large_net': round(super_net, 2),
            'main_force_net': round(main_force, 2),
            'net_flow': round(total_net, 2),
            'main_pct': main_pct,
            'retail_pct': retail_pct,
            'symbol': symbol,
            'name': symbol,  # 新浪不提供名称，用代码替代
            'trend': '主力流入' if main_force > 0 else '主力流出',
            'data_source': 'sina',
        })

    return results[-days:] if results else results


# ═══════════════════════════════════════════════════
#  便捷汇总函数
# ═══════════════════════════════════════════════════

def get_dragon_tiger_summary(date: str = None) -> dict:
    """
    获取龙虎榜汇总统计。

    返回:
        dict: {
            'total_count': 上榜股票总数,
            'total_buy': 龙虎榜总买入(万元),
            'total_sell': 龙虎榜总卖出(万元),
            'total_net': 龙虎榜总净买入(万元),
            'top_buy': 净买入前5,
            'top_sell': 净卖出前5,
            'stocks': 所有上榜股票列表,
            'date': 日期,
        }
    """
    stocks = get_dragon_tiger(date)
    if not stocks or 'error' in stocks[0]:
        return {'error': stocks[0].get('error', '无数据'), 'total_count': 0}

    total_buy = sum(s.get('total_buy', 0) for s in stocks)
    total_sell = sum(s.get('total_sell', 0) for s in stocks)
    sorted_net = sorted(stocks, key=lambda x: x.get('net_amount', 0), reverse=True)

    return {
        'total_count': len(stocks),
        'total_buy': round(total_buy, 2),
        'total_sell': round(total_sell, 2),
        'total_net': round(total_buy - total_sell, 2),
        'top_buy': sorted_net[:5],
        'top_sell': sorted_net[-5:][::-1],
        'stocks': stocks,
        'date': date or datetime.now().strftime('%Y-%m-%d'),
    }


def get_north_flow_summary(days: int = 5) -> dict:
    """
    获取北向资金近期汇总。

    返回:
        dict: {
            'latest': 最新交易日数据,
            'recent_flow': 近N日净流入列表,
            'cumulative_net': 累计净流入(万元),
            'trend': '持续流入' | '持续流出' | '震荡',
        }
    """
    flows = get_north_flow(days=max(days, 3))
    if not flows or 'error' in flows[0]:
        return {'error': flows[0].get('error', '无数据')}

    total = sum(f.get('total_net', 0) for f in flows)
    positive_days = sum(1 for f in flows if f.get('total_net', 0) > 0)

    if positive_days >= len(flows) * 0.7:
        trend = '持续流入'
    elif positive_days <= len(flows) * 0.3:
        trend = '持续流出'
    else:
        trend = '震荡'

    return {
        'latest': flows[0] if flows else {},
        'recent_flow': flows,
        'cumulative_net': round(total, 2),
        'trend': trend,
        'positive_days': positive_days,
        'total_days': len(flows),
    }


# ═══════════════════════════════════════════════════
#  自测
# ═══════════════════════════════════════════════════

if __name__ == '__main__':
    print('=' * 60)
    print('量化资金流模块自测 v1.1')
    print('=' * 60)

    # 1. 龙虎榜
    print('\n📊 [1/3] 龙虎榜 (2026-08-07)')
    dt = get_dragon_tiger('2026-08-07')
    if dt and 'error' in dt[0]:
        print(f'  ⚠️ {dt[0]["error"]}')
    else:
        print(f'  ✅ 上榜 {len(dt)} 只股票')
        for s in dt[:3]:
            print(f'    {s["symbol"]} {s["name"]} '
                  f'收盘:{s["close"]} '
                  f'净买入:{s["net_amount"]:.0f}万 '
                  f'原因:{s.get("reason","?")[:30]}')

    # 2. 北向资金
    print('\n💰 [2/3] 北向资金 (近5日)')
    nb = get_north_flow(5)
    if nb and 'error' in nb[0]:
        print(f'  ⚠️ {nb[0]["error"]}')
    else:
        for f in nb[:3]:
            print(f'    {f["date"]} 北向:{f["total_net"]:>10.0f}万 '
                  f'(沪:{f["hk2sh_net"]:.0f} 深:{f["hk2sz_net"]:.0f}) '
                  f'南向:{f["south_net"]:>10.0f}万')

    # 3. 个股资金流
    print('\n💵 [3/3] 个股资金流 (600519 贵州茅台, 近3日)')
    ff = get_stock_fund_flow('600519', 3)
    if ff and 'error' in ff[0]:
        print(f'  ⚠️ {ff[0]["error"]}')
    else:
        for f in ff:
            print(f'    {f["date"]} {f["trend"]}: '
                  f'主力净:{f["main_force_net"]:>10.0f}万 '
                  f'总净:{f["net_flow"]:>10.0f}万 '
                  f'主力比:{f["main_pct"]:.1f}%')

    # 4. 便捷汇总
    print('\n📋 [汇总]')
    summary = get_north_flow_summary(5)
    if 'error' not in summary:
        print(f'  北向资金趋势: {summary["trend"]} '
              f'累计净流入: {summary["cumulative_net"]:.0f}万')

    print('\n✅ 自测完成')
