#!/usr/bin/env python
"""Generate dashboard HTML — clean template approach v4"""
import json, os, sys, re
from datetime import datetime

_PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(_PROJ))
DATA_PATH = os.path.join(_PROJ, "data", "paper_trading", "account.json")
TEMPLATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard_template.html")
OUTPUT = os.path.join(_PROJ, "dashboard.html")

with open(DATA_PATH, "r", encoding="utf-8") as f:
    raw = json.load(f)

cash = raw.get("cash", 50000)
positions_raw = raw.get("positions", {})
trades_raw = raw.get("trades", [])

# ── Chip label map ──
CN_MAP = {
    "current_price": "当前价", "avg_cost": "平均成本", "profit_ratio": "获利比例",
    "trapped_ratio": "套牢比例", "trapped_avg_cost": "套牢均价", "concentration": "集中度",
    "chip_90_range": "90%筹码区间", "chip_70_range": "70%筹码区间",
    "chip_width_90": "筹码宽度90", "chip_width_70": "筹码宽度70",
    "support": "支撑位", "resistance": "压力位", "suggestion": "综合建议",
}

# ── Live prices + analysis ──
live = {}
analysis = {}
try:
    from quant.analyze_full import _sina_quote, _db_kline, _calc_indicators
    from quant.score import compute_score
    from quant.financial import get_financial_summary, get_financial_panel
    from quant.chip import chip_analysis
    from quant.news import multi_channel_news
    from quant.proxy_manager import ProxySession

    # 批量代理会话: 所有持仓的消息面+Yahoo只开一次代理
    with ProxySession():
        for sym in positions_raw:
            q = _sina_quote(sym)
            if "error" not in q:
                live[sym] = {"price": q.get("price", 0), "change_pct": q.get("change_pct", 0)}

        a = {}
        try:
            df = _db_kline(sym)
            ind = _calc_indicators(df['close'], df['high'], df['low'], df['volume'], q.get('price', 0))
            fins = get_financial_summary(sym)
            if fins and fins.get('eps'): ind['eps'] = fins['eps']
            sr = compute_score(ind, q.get('price', 0))
            fin = get_financial_panel(sym)
            a.update({
                "score": int(sr.get('score', 0)), "rsi": round(float(ind.get('rsi', 50)), 1),
                "macd_val": round(float(ind.get('macd_val', 0)), 3),
                "macd_signal": round(float(ind.get('macd_signal', 0)), 3),
                "j_now": round(float(ind.get('j_now', 50)), 1),
                "ma60_above": bool(ind.get('ma60', 0) > 0),
                "pe": round(float(fin.get('pe', 0)), 1) if fin else 0,
                "pb": round(float(fin.get('pb', 0)), 2) if fin else 0,
                "roe": round(float(fins.get('roe', 0)), 1) if fins else 0,
                "trend_score": round(float(sr.get('trend_score', 0)), 1),
                "risk_penalty": round(float(sr.get('risk_penalty', 0)), 1),
                "volume_bonus": int(sr.get('volume_bonus', 0)),
                "quality_bonus": int(sr.get('quality_bonus', 0)),
                "eps_penalty": int(sr.get('eps_penalty', 0)),
            })
            # Chip (translated)
            try:
                chip = chip_analysis(symbol=sym, df=df)
                if chip:
                    a["chip"] = {}
                    for k, v in chip.items():
                        if v and k not in ('profit_zone', 'loss_zone'):
                            a["chip"][CN_MAP.get(k, k)] = str(v)[:200]
            except: pass
            # News (date-filtered)
            try:
                with ProxyGuard():
                    news_text = multi_channel_news(sym)
                raw_lines = news_text.split("\n")
                date_items = [l.strip() for l in raw_lines if re.search(r'\[\d{4}-\d{2}-\d{2}\]', l)]
                if not date_items:
                    date_items = [l.strip() for l in raw_lines if l.strip() and len(l) > 30
                                  and not any(l.startswith(p) for p in ('━', '★', '=', '📰'))
                                  and '多渠道' not in l and '来源可靠性' not in l]
                a["news"] = date_items[:6]
            except: pass
            # Fund flow (for dashboard)
            try:
                from quant.flow import get_stock_fund_flow
                ff = get_stock_fund_flow(sym)
                if ff and len(ff) >= 1:
                    a['fund_flow'] = {k: round(v,2) if isinstance(v,float) else v 
                                     for k, v in ff[0].items() 
                                     if k in ('main_net','main_pct','trend','data_source')}
            except: pass
            # Debate
            try:
                from quant.debate import bull_bear_debate
                from quant.financial import get_financial_panel
                debate = bull_bear_debate(sym, sr, get_financial_panel(sym) or {}, ind)
                a['debate'] = debate
            except: pass
        except: pass
        analysis[sym] = a
except Exception as e:
    print("Data error: " + str(e))

# ── Positions ──
positions_js = []
total_value = cash
total_pnl = 0
total_mv = 0
total_cost = 0
for sym, pos in positions_raw.items():
    lots = pos.get("lots", [])
    sh = sum(l.get("shares", 0) for l in lots)
    cost = sum(l.get("shares", 0) * l.get("price", 0) for l in lots)
    avg_cost = cost / sh if sh else 0
    lp = live.get(sym, {})
    price = lp.get("price", avg_cost)
    mv = sh * price
    total_value += mv
    pnl = mv - cost
    total_pnl += pnl
    total_mv += mv
    total_cost += cost
    positions_js.append(dict(
        symbol=sym, name=pos.get("name", sym), shares=sh,
        cost=round(cost, 2), avgCost=round(avg_cost, 2),
        price=round(price, 2), marketValue=round(mv, 2),
        pnl=round(pnl, 2), pnlPct=round(pnl / cost * 100, 2) if cost else 0,
        chgPct=round(lp.get("change_pct", 0), 2),
        analysis=analysis.get(sym, {})
    ))

trades_js = [dict(
    time=t.get("time", ""), action=t.get("action", ""),
    symbol=t.get("symbol", ""), name=t.get("name", ""),
    shares=t.get("shares", 0), price=t.get("price", 0),
    score=t.get("score", 0), pnl=t.get("pnl"),
    reason=t.get("reason", "")
) for t in trades_raw]

buy_scores = [t.get("score", 0) for t in trades_raw if t.get("action") == "BUY"]
realized_pnl = sum(t.get("pnl", 0) or 0 for t in trades_raw if t.get("action") == "SELL")
total_return = round((total_value / 50000 - 1) * 100, 2)
total_pnl_pct = round(total_pnl / total_cost * 100, 2) if total_cost else 0

# ── Template injection ──
with open(TEMPLATE_PATH, "r", encoding="utf-8") as f:
    html = f.read()

now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
html = html.replace("__CASH__", str(cash))
html = html.replace("__TOTAL_VALUE__", str(round(total_value)))
html = html.replace("__TOTAL_RETURN__", str(total_return))
html = html.replace("__TOTAL_PNL__", str(round(total_pnl)))
html = html.replace("__TOTAL_PNL_PCT__", str(total_pnl_pct))
html = html.replace("__TOTAL_MV__", str(round(total_mv)))
html = html.replace("__REALIZED_PNL__", str(round(realized_pnl)))
html = html.replace("__POSITIONS_JSON__", json.dumps(positions_js, ensure_ascii=False))
html = html.replace("__TRADES_JSON__", json.dumps(trades_js, ensure_ascii=False))
html = html.replace("__SNAPSHOTS_JSON__", json.dumps(raw.get("snapshots", [])))
html = html.replace("__BUY_SCORES_JSON__", json.dumps(buy_scores))
# Compute performance metrics
try:
    from quant.report import compute_daily_metrics
    metrics = compute_daily_metrics()
except:
    metrics = {'error': 'report module unavailable'}

html = html.replace("__METRICS_JSON__", json.dumps(metrics, ensure_ascii=False))
html = html.replace("__TIMESTAMP__", now_str)

with open(OUTPUT, "w", encoding="utf-8") as f:
    f.write(html)

print("OK: " + OUTPUT + " (" + str(len(html)) + " bytes, " + str(len(positions_js)) + " positions, " + str(len(analysis)) + " analyzed)")
