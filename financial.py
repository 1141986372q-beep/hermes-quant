"""财务数据模块 v3.2 — 腾讯API + 东方财富利润表 + Yahoo Finance增强（代理自动管理）"""
import urllib.request, urllib.parse, json, re, os
from functools import lru_cache

def _prefix(symbol: str) -> str:
    return 'sh' if symbol.startswith(('60','68','90')) else 'sz'

def _get_yahoo(symbol: str) -> dict:
    """Yahoo Finance数据——ProxyGuard自动管理代理"""
    try:
        from quant.proxy_manager import ProxyGuard
        import yfinance as yf, numpy as np
        sym = symbol + ('.SS' if symbol.startswith(('60','68','90')) else '.SZ')

        with ProxyGuard():
            ticker = yf.Ticker(sym)
            info = ticker.info
            if not info or info.get('trailingPE') is None:
                return {}

            result = {
                'trailingPE': info.get('trailingPE'), 'forwardPE': info.get('forwardPE'),
                'priceToBook': info.get('priceToBook'), 'beta': info.get('beta'),
                'marketCap': info.get('marketCap'), 'dividendYield': info.get('dividendYield'),
                'returnOnEquity': info.get('returnOnEquity'), 'revenueGrowth': info.get('revenueGrowth'),
                'earningsGrowth': info.get('earningsGrowth'),
                'recommendationMean': info.get('recommendationMean'),
                'targetMeanPrice': info.get('targetMeanPrice'),
                'fiftyTwoWeekLow': info.get('fiftyTwoWeekLow'),
                'fiftyTwoWeekHigh': info.get('fiftyTwoWeekHigh'),
                'pegRatio': info.get('pegRatio'), 'debtToEquity': info.get('debtToEquity'),
                'currentRatio': info.get('currentRatio'), 'grossMargins': info.get('grossMargins'),
                'operatingMargins': info.get('operatingMargins'),
                'profitMargins': info.get('profitMargins'),
            }

            bs = ticker.balance_sheet
            if bs is not None and not bs.empty:
                if 'Total Assets' in bs.index: result['total_assets'] = bs.loc['Total Assets'].iloc[0]
                if 'Total Debt' in bs.index: result['total_debt'] = bs.loc['Total Debt'].iloc[0]
                if 'Stockholders Equity' in bs.index:
                    result['equity'] = bs.loc['Stockholders Equity'].iloc[0]
                elif 'Total Equity Gross Minority Interest' in bs.index:
                    result['equity'] = bs.loc['Total Equity Gross Minority Interest'].iloc[0]

            fin_stmt = ticker.financials
            if fin_stmt is not None and not fin_stmt.empty:
                for row in fin_stmt.index:
                    if 'net income' in row.lower() and 'common' in row.lower():
                        vals = fin_stmt.loc[row].dropna()
                        if len(vals) > 0:
                            result['ni_annual'] = {d.strftime('%Y'): v for d, v in vals.items()}
                        break
                if 'Total Revenue' in fin_stmt.index:
                    vals = fin_stmt.loc['Total Revenue'].dropna()
                    result['revenue_annual'] = {d.strftime('%Y'): v for d, v in vals.items()}

            hist = ticker.history(period='5y')
            if hist is not None and len(hist) > 100 and 'ni_annual' in result:
                shares = info.get('marketCap', 0) / info.get('regularMarketPrice', 1) if info.get('regularMarketPrice') else None
                if shares and shares > 0:
                    recent_ni = list(result['ni_annual'].values())[0]
                    eps_val = recent_ni / shares
                    if eps_val > 0:
                        pe_series = hist['Close'] / eps_val
                        pe_series = pe_series[(pe_series > 0) & (pe_series < 500)]
                        if len(pe_series) > 50:
                            result['pe_5y_min'] = round(float(pe_series.quantile(0.05)), 1)
                            result['pe_5y_median'] = round(float(pe_series.median()), 1)
                            result['pe_5y_max'] = round(float(pe_series.quantile(0.95)), 1)
                            result['pe_5y_current'] = round(float(info.get('trailingPE', 0)), 1)

            return result
    except Exception:
        return {}


def _fetch_stockinfo(symbol: str) -> dict:
    url = f'http://web.ifzq.gtimg.cn/appstock/app/stockinfo/jiankuang?code={_prefix(symbol)}{symbol}'
    try:
        req = urllib.request.Request(url, headers={'Referer': 'https://gu.qq.com'})
        text = urllib.request.urlopen(req, timeout=8).read().decode('utf-8')
        return json.loads(text).get('data', {})
    except Exception:
        return {}

def _parse_num(s: str) -> float:
    try: return float(str(s).replace('元','').replace(',','').replace('--','0'))
    except: return 0

def _parse_pct(s: str) -> float:
    try: return float(str(s).replace('%','').replace(',','').replace('--','0'))
    except: return 0

# ===== COMPREHENSIVE FINANCIAL SUMMARY =====
def get_financial_summary(symbol: str) -> dict:
    data = _fetch_stockinfo(symbol)
    if not data: return None

    zyzb = data.get('zyzb', {})
    detail = zyzb.get('detail', {}) if isinstance(zyzb, dict) else {}

    result = {
        'eps': _parse_num(detail.get('mgsy','')),
        'net_profit': detail.get('jlr','--'),
        'profit_growth': _parse_pct(detail.get('jlrzzl','')),
        'revenue': detail.get('yyzsr','--'),
        'revenue_growth': _parse_pct(detail.get('zsrzzl','')),
        'roe': _parse_pct(detail.get('jzcsyl','')),
        'debt_ratio': _parse_pct(detail.get('zcfzl','')),
        'equity_per_share': _parse_num(detail.get('mgjzc','')),
        'pe_val': detail.get('syl','--'),
        'pb_val': detail.get('sjl','--'),
        'report_date': zyzb.get('date','') if isinstance(zyzb,dict) else '',
    }

    gsjj = data.get('gsjj', {})
    result['company_name'] = gsjj.get('gsmz', '')
    result['business'] = gsjj.get('yw', '')[:200] if gsjj.get('yw') else ''
    result['listed_date'] = gsjj.get('riqi', '')
    result['headquarters'] = gsjj.get('dy', '')

    zysr = data.get('zysr', [])
    latest_sr = zysr[0] if zysr else {}
    result['revenue_breakdown'] = []
    for section in latest_sr.get('detail', []):
        stype = section.get('type', '')
        items = [{'name': d['name'], 'income': d['income'], 'pct': d.get('zb', '')} for d in section.get('detail', [])[:5]]
        if items: result['revenue_breakdown'].append({'type': stype, 'items': items})

    gdgb = data.get('gdgb', {})
    result['total_shares'] = gdgb.get('zgb', '')
    result['shareholders_count'] = gdgb.get('gdrs', '')
    result['inst_holding_pct'] = gdgb.get('gdzb', '')

    fhsp = data.get('fhsp', [])
    result['dividend_history'] = [{'year': d.get('nd',''), 'plan': d.get('content','')} for d in fhsp[:3]]
    if fhsp: result['dividend'] = fhsp[0].get('content', '')

    hydb = data.get('hydb', {})
    stock = hydb.get('stock', {}); hy = hydb.get('hy', {})
    result['industry_name'] = hydb.get('hyname', '')
    result['ind_pe'] = hy.get('f_syl','--'); result['ind_pb'] = hy.get('f_sjl','--')
    result['ind_roe'] = hy.get('f_jzcsyl','--'); result['ind_rev_growth'] = hy.get('f_Fyszs','--')
    result['self_pe'] = stock.get('f_syl','--'); result['self_roe'] = stock.get('f_jzcsyl','--')
    result['self_rev_growth'] = stock.get('f_Fyszs','--')

    hytrend = data.get('hytrend', [])
    result['trend'] = []
    for t in hytrend[:4]:
        result['trend'].append({
            'year': t.get('year', ''), 'revenue_str': t.get('revenue', ''),
            'revenue_growth': t.get('revenue_growth', 0), 'net_profit_str': t.get('net_profit', ''),
            'net_profit_growth': t.get('net_profit_growth', 0),
        })
    return result

# ===== SIMPLE PANEL =====
def get_financial_panel(symbol: str) -> dict:
    """快速PE/PB/市值面板"""
    try:
        prefix = _prefix(symbol)
        url = f'http://qt.gtimg.cn/q={prefix}{symbol}'
        req = urllib.request.Request(url, headers={'Referer': 'https://gu.qq.com'})
        text = urllib.request.urlopen(req, timeout=8).read().decode('gbk')
        parts = text.split('~')
        if len(parts) < 50: return None
        return {
            'pe': float(parts[39]) if parts[39] else None,
            'pb': float(parts[46]) if parts[46] else None,
            'market_cap': float(parts[44]) if parts[44] else None,
            'float_cap': float(parts[45]) if parts[45] else None,
            'high_52w': float(parts[47]) if parts[47] else None,
            'low_52w': float(parts[48]) if parts[48] else None,
        }
    except Exception:
        return None


# ===== PROFIT STATEMENT DETAIL (利润表) =====
# 数据源：东方财富 datacenter-web API（A 股标准利润表数据源；腾讯 jiankuang API 仅提供当期汇总，
# 无季度拆分和毛利率字段，故通过东方财富获取累计利润表后还原单季数据）
_EM_INCOME_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
_EM_INCOME_COLUMNS = ("SECURITY_CODE,NOTICE_DATE,REPORT_DATE,"
                       "TOTAL_OPERATE_INCOME,OPERATE_COST,PARENT_NETPROFIT")

def _fetch_income_cumulative(symbol: str) -> list:
    """获取累计利润表数据（东方财富），返回按 REPORT_DATE 降序排列的原始行"""
    filter_str = f'(SECURITY_CODE="{symbol}")'
    params = {
        'reportName': 'RPT_DMSK_FN_INCOME',
        'columns': _EM_INCOME_COLUMNS,
        'filter': filter_str,
        'pageSize': '20',
        'sortTypes': '-1',
        'sortColumns': 'REPORT_DATE',
    }
    url = _EM_INCOME_URL + '?' + urllib.parse.urlencode(params)
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        text = urllib.request.urlopen(req, timeout=10).read().decode('utf-8')
        data = json.loads(text)
        if not data.get('success'):
            return []
        return data.get('result', {}).get('data', [])
    except Exception:
        return []


def get_profit_detail(symbol: str) -> dict:
    """获取利润表详细数据。

    返回 dict:
        quarterly_revenue:   [近4季度单季营收，单位：元]
        quarterly_profit:    [近4季度单季归母净利润，单位：元]
        quarterly_labels:    [标签，如 '2026Q1','2025Q4',...]
        quarterly_gross_margin: [近4季度单季毛利率，百分比]
        revenue_ttm:         近12个月营收合计（元）
        profit_ttm:          近12个月净利润合计（元）
        gross_margin:        近12个月毛利率（百分比）
        revenue_yoy:         最新单季营收同比增速（百分比）
        profit_yoy:          最新单季净利润同比增速（百分比）
        data_source:         'eastmoney'
    """
    rows = _fetch_income_cumulative(symbol)
    if not rows:
        return None

    # 1. 按 REPORT_DATE 组织累计数据
    cumulative = {}
    for row in rows:
        rd = row.get('REPORT_DATE', '')[:10]
        if not rd:
            continue
        fy = int(rd[:4])
        cumulative.setdefault(fy, {})
        cumulative[fy][rd] = {
            'revenue': row.get('TOTAL_OPERATE_INCOME', 0) or 0,
            'cost':    row.get('OPERATE_COST', 0) or 0,
            'profit':  row.get('PARENT_NETPROFIT', 0) or 0,
            'report_date': rd,
        }

    # 2. 还原单季数据：同一财年内，当前累计 − 前一累计
    quarterly = []
    for fy in sorted(cumulative.keys(), reverse=True):
        periods = cumulative[fy]
        date_keys = sorted(periods.keys())  # 03-31, 06-30, 09-30, 12-31
        for i, dk in enumerate(date_keys):
            cur = periods[dk]
            if i == 0:
                prev_rev = prev_cost = prev_profit = 0
            else:
                prev = periods[date_keys[i - 1]]
                prev_rev = prev['revenue']
                prev_cost = prev['cost']
                prev_profit = prev['profit']
            q_rev    = cur['revenue'] - prev_rev
            q_cost   = cur['cost'] - prev_cost
            q_profit = cur['profit'] - prev_profit
            quarterly.append({
                'label':       f'{fy}Q{i + 1}',
                'fiscal_year': fy,
                'quarter':     i + 1,
                'revenue':     q_rev,
                'cost':        q_cost,
                'profit':      q_profit,
                'report_date': dk,
            })

    # 按 report_date 降序排列
    quarterly.sort(key=lambda x: x['report_date'], reverse=True)

    if len(quarterly) < 4:
        return None

    latest_4q = quarterly[:4]
    latest = latest_4q[0]

    # 3. 计算毛利率（单季 + TTM）
    for q in latest_4q:
        q['gross_margin'] = round((1 - q['cost'] / q['revenue']) * 100, 2) if q['revenue'] else 0

    ttm_rev    = sum(q['revenue'] for q in latest_4q)
    ttm_cost   = sum(q['cost'] for q in latest_4q)
    ttm_profit = sum(q['profit'] for q in latest_4q)
    ttm_gm     = round((1 - ttm_cost / ttm_rev) * 100, 2) if ttm_rev else 0

    # 4. 同比增速：最新单季 vs 去年同期
    same_q = [q for q in quarterly
              if q['fiscal_year'] == latest['fiscal_year'] - 1
              and q['quarter'] == latest['quarter']]
    rev_yoy = None
    profit_yoy = None
    if same_q:
        prev = same_q[0]
        rev_yoy    = round((latest['revenue'] / prev['revenue'] - 1) * 100, 2) if prev['revenue'] else None
        profit_yoy = round((latest['profit'] / prev['profit'] - 1) * 100, 2) if prev['profit'] else None

    # 5. 组装结果
    return {
        'quarterly_revenue':      [q['revenue'] for q in latest_4q],
        'quarterly_profit':       [q['profit'] for q in latest_4q],
        'quarterly_labels':       [q['label'] for q in latest_4q],
        'quarterly_gross_margin': [q['gross_margin'] for q in latest_4q],
        'revenue_ttm':            int(ttm_rev),
        'profit_ttm':             int(ttm_profit),
        'gross_margin':           ttm_gm,
        'revenue_yoy':            rev_yoy,
        'profit_yoy':             profit_yoy,
        'data_source':            'eastmoney',
    }
