"""
自选股管理 + 价格预警 + 多股对比
"""
import json, os, time

WATCHLIST_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'watchlist.json')
ALERTS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'price_alerts.json')


# ===== 自选股管理 =====
class Watchlist:
    def __init__(self):
        os.makedirs(os.path.dirname(WATCHLIST_PATH), exist_ok=True)
        self._data = self._load()

    def _load(self):
        if os.path.exists(WATCHLIST_PATH):
            with open(WATCHLIST_PATH, 'r', encoding='utf-8') as f:
                return json.load(f)
        return {'stocks': [], 'groups': {}, 'notes': {}}

    def _save(self):
        with open(WATCHLIST_PATH, 'w', encoding='utf-8') as f:
            json.dump(self._data, f, ensure_ascii=False, indent=2)

    def add(self, symbol: str, note: str = '', group: str = ''):
        if symbol not in self._data['stocks']:
            self._data['stocks'].append(symbol)
        if note:
            self._data['notes'][symbol] = note
        if group:
            if group not in self._data['groups']:
                self._data['groups'][group] = []
            if symbol not in self._data['groups'][group]:
                self._data['groups'][group].append(symbol)
        self._save()

    def remove(self, symbol: str):
        if symbol in self._data['stocks']:
            self._data['stocks'].remove(symbol)
        self._data['notes'].pop(symbol, None)
        for g in self._data['groups'].values():
            if symbol in g:
                g.remove(symbol)
        self._save()

    def list_all(self) -> list:
        return self._data['stocks']

    def list_group(self, group: str) -> list:
        return self._data['groups'].get(group, [])

    def snapshot(self) -> str:
        """自选股行情快照"""
        from quant.analyze_full import _sina_quote
        lines = ["📋 自选股行情", "=" * 45]
        for sym in self._data['stocks']:
            q = _sina_quote(sym)
            if 'error' not in q:
                chg = (q['price'] / q['prev_close'] - 1) * 100
                note = self._data['notes'].get(sym, '')
                note_str = f' ({note})' if note else ''
                bar = '🔴' if chg > 0 else '🟢' if chg < 0 else '⚪'
                lines.append(f'{bar} {q["name"]}({sym}) {q["price"]:.2f} {chg:+.2f}%{note_str}')
        return '\n'.join(lines)


# ===== 价格预警 =====
class PriceAlerts:
    def __init__(self):
        os.makedirs(os.path.dirname(ALERTS_PATH), exist_ok=True)
        self._alerts = self._load()

    def _load(self):
        if os.path.exists(ALERTS_PATH):
            with open(ALERTS_PATH, 'r', encoding='utf-8') as f:
                return json.load(f)
        return []

    def _save(self):
        with open(ALERTS_PATH, 'w', encoding='utf-8') as f:
            json.dump(self._alerts, f, ensure_ascii=False, indent=2)

    def add(self, symbol: str, target_price: float, direction: str = 'above', note: str = ''):
        """添加预警: direction='above'价格突破上方 / 'below'跌破下方"""
        alert = {
            'id': int(time.time() * 1000),
            'symbol': symbol,
            'target': target_price,
            'direction': direction,
            'note': note,
            'active': True,
            'created': time.strftime('%Y-%m-%d %H:%M'),
            'triggered': False,
        }
        self._alerts.append(alert)
        self._save()
        return alert

    def remove(self, alert_id: int):
        self._alerts = [a for a in self._alerts if a['id'] != alert_id]
        self._save()

    def check(self) -> list:
        """检查所有活跃预警"""
        from quant.analyze_full import _sina_quote
        triggered = []
        for alert in self._alerts:
            if not alert['active'] or alert['triggered']:
                continue
            q = _sina_quote(alert['symbol'])
            if 'error' in q:
                continue
            price = q['price']
            if (alert['direction'] == 'above' and price >= alert['target']) or \
               (alert['direction'] == 'below' and price <= alert['target']):
                alert['triggered'] = True
                alert['triggered_at'] = time.strftime('%Y-%m-%d %H:%M')
                alert['triggered_price'] = price
                triggered.append(alert)
        if triggered:
            self._save()
        return triggered

    def list_active(self):
        return [a for a in self._alerts if a['active'] and not a['triggered']]


# ===== 多股对比 =====
def compare_stocks(symbols: list) -> str:
    """多股横向对比"""
    from quant.data_engine import load_daily
    from quant.analyze_full import _sina_quote, _calc_indicators

    results = []
    for sym in symbols:
        q = _sina_quote(sym)
        if 'error' in q:
            continue
        df = load_daily(symbols=[sym], start_date='20240101')
        if df.empty or len(df) < 20:
            continue
        try:
            ind = _calc_indicators(df['close'], df['high'], df['low'], df['volume'], q['price'])
        except Exception:
            continue
        chg = (q['price'] / q['prev_close'] - 1) * 100
        chg_5 = ind['chg_5d']  # 用指标模块的计算（考虑了实时价修正）
        ma_status = sum(1 for n in ['ma5','ma10','ma20','ma30','ma60'] if q['price'] > ind[n])

        results.append({
            'symbol': sym,
            'name': q['name'][:4],
            'price': q['price'],
            'chg': chg,
            'chg_5d': chg_5,
            'ma_score': ma_status,
            'macd': 1 if ind['macd_val'] > ind['macd_signal'] else 0,
            'rsi': ind['rsi'],
            'j': ind['j_now'],
            '_ind': ind,  # 保留完整indicators供compute_score使用
        })

    if not results:
        return "无数据"

    lines = ["=" * 70, "  📊 多股对比", "=" * 70]
    header = f"{'名称':<6s} {'现价':>7s} {'涨跌':>7s} {'5日':>7s} {'均线':>5s} {'MACD':>6s} {'RSI':>5s} {'J':>5s}"
    lines.append(header)
    lines.append("-" * 70)

    for r in results:
        bar = '🔴' if r['chg'] > 0 else '🟢'
        macd_bar = '金叉' if r['macd'] else '死叉'
        lines.append(
            f"{r['name']:<6s} {r['price']:>7.2f} {bar}{r['chg']:>+5.1f}% {r['chg_5d']:>+6.1f}% "
            f"{r['ma_score']}/5 {'金叉' if r['macd'] else '死叉'} {r['rsi']:>4.0f} {r['j']:>4.0f}"
        )

    # 综合排名（使用共享评分引擎）
    from quant.score import compute_score
    scores = {}
    for r in results:
        s = compute_score(r['_ind'], r['price'])
        scores[r['symbol']] = s['score']

    # 按市值分档展示
    lines.append("\n  综合排名（同档可比）:")
    from quant.retail_guard import market_cap_tier
    tiers = {}
    for r in results:
        tier = market_cap_tier(r['price'])
        if tier not in tiers:
            tiers[tier] = []
        tiers[tier].append(r)

    for tier, stocks in tiers.items():
        lines.append("  [{}]".format(tier))
        if len(stocks) == 1:
            r = stocks[0]
            lines.append("    {} ({}) — 同档无对比标的".format(r['name'], scores[r['symbol']]))
        else:
            ranked = sorted(stocks, key=lambda r: -scores[r['symbol']])
            for r in ranked:
                lines.append("    {} ({}分)".format(r['name'], scores[r['symbol']]))
    lines.append(f"\n  ⚠️ 仅供参考")

    return "\n".join(lines)
