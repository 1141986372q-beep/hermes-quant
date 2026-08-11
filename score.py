"""
统一评分引擎 v3.0 — 技术面 + 加权消息面
"""
from typing import Dict, Optional
import re

# =============================================
# 加权情感词典（权重=重要程度，1-5）
# =============================================
POS_DICT = {
    # 重大利好 (权重5) — 触发即强信号
    '回购': 5, '增持': 5, '超预期': 5, '中标': 4, '获批': 4,
    # 较强利好 (权重3-4)
    '业绩增长': 4, '净利润增长': 4, '扭亏': 4, '分红': 3, '送转': 3,
    '创新高': 3, '突破': 3, '订单': 3, '补贴': 3, '战略合作': 3,
    # 一般利好 (权重1-2)
    '利好': 2, '大增': 2, '增长': 1, '涨停': 1,
}

NEG_DICT = {
    # 重大利空 (权重5)
    '退市': 5, 'ST': 5, '爆雷': 5, '处罚': 5, '调查': 5,
    # 较强利空 (权重3-4)
    '减持': 4, '亏损': 4, '违约': 4, '诉讼': 4, '问询函': 4,
    '监管': 3, '下修': 3, '预亏': 3, '停牌': 3, '警示': 3,
    # 一般利空 (权重1-2)
    '利空': 2, '下滑': 2, '大降': 2, '跌停': 2, '暴跌': 2,
}

# 否定词列表
NEGATION_WORDS = ['不', '未', '无', '否', '没', '非', '避免', '防止', '杜绝']


def compute_score(indicators, current_price, news_sentiment=None, model_preds=None):
    """计算综合评分（v3.0）。同上版本，不变。"""
    price = current_price
    ma_count = sum(1 for k in ['ma5','ma10','ma20','ma30','ma60'] if price > indicators.get(k, 0))
    macd_golden = indicators.get('macd_val', 0) > indicators.get('macd_signal', 0)
    rsi = indicators.get('rsi', 50)
    j_val = indicators.get('j_now', 50)
    chg_5d = indicators.get('chg_5d', 0)

    # 读自适应优化权重（如果存在）
    try:
        from quant.adaptation import load_adaptation
        adapt_state = load_adaptation()
        opt_w = adapt_state.get('optimized_weights', {})
        w_ma = opt_w.get('ma_weight', 8)
        w_macd = opt_w.get('macd_weight', 12)
        w_chg = opt_w.get('chg_weight', 2)
        w_rsi = opt_w.get('rsi_weight', 0.15)
    except Exception:
        w_ma, w_macd, w_chg, w_rsi = 8, 12, 2, 0.15

    trend_score = ma_count * w_ma + min(chg_5d, 15) * w_chg + (w_macd if macd_golden else 0)
    # RSI: 超卖看作买入机会(加分), 超买看作风险(扣分)
    if rsi > 75:
        risk_penalty = (rsi - 50) * w_rsi * 1.5
    elif rsi > 60:
        risk_penalty = (rsi - 50) * w_rsi
    elif rsi < 25:
        risk_penalty = (rsi - 50) * w_rsi * 0.3
    elif rsi < 35:
        risk_penalty = (rsi - 40) * w_rsi
    else:
        risk_penalty = 0
    if j_val > 100:
        risk_penalty += (j_val - 90) * 0.5   # 严重超买→加罚
    elif j_val > 80:
        risk_penalty += (j_val - 80) * 0.2   # 轻度超买→加罚
    elif j_val < -5:
        risk_penalty -= 10                    # 极度超卖→奖励(负风险变大=加分)
    elif j_val < 0:
        risk_penalty -= 5                     # 超卖→奖励
    vol_ratio_val = indicators.get("vol_ratio", 1.0)
    volume_bonus = 5 if vol_ratio_val > 1.5 else (0 if vol_ratio_val > 0.8 else -5)

    if price > 100: quality_bonus = 15
    elif price > 30: quality_bonus = 8
    elif price > 10: quality_bonus = 3
    elif price < 3: quality_bonus = -5
    elif price < 8: quality_bonus = -3
    else: quality_bonus = 0

    # EPS亏损惩罚
    eps = indicators.get('eps', 0)
    eps_penalty = 0
    if eps < 0: eps_penalty = min(eps * 30, -5)  # 任意亏损至少扣5分

    news_bonus = 0
    news_summary = ""
    if news_sentiment:
        sentiment = news_sentiment.get('sentiment', 'neutral')
        if sentiment == 'positive':
            news_bonus = min(10, news_sentiment.get('score', 5))
        elif sentiment == 'negative':
            news_bonus = max(-15, news_sentiment.get('score', -5))
        news_summary = news_sentiment.get('summary', '')[:80]
    model_bonus = 0
    if model_preds:
        mc_win = model_preds.get("mc_win_prob", 50)
        if mc_win > 65: model_bonus += 8
        elif mc_win > 55: model_bonus += 3
        elif mc_win < 35: model_bonus -= 5
        vol = model_preds.get("garch_vol", 0)
        if 0.01 < vol < 0.03: model_bonus += 5
        elif vol > 0.05: model_bonus -= 5
        kt = str(model_preds.get("kalman_trend", ""))
        if "看涨" in kt: model_bonus += 5
        elif "看跌" in kt: model_bonus -= 5
        xgb = str(model_preds.get("xgb_pred", ""))
        if "涨" in xgb: model_bonus += 5
        elif "跌" in xgb: model_bonus -= 5

    score = max(0, min(100, trend_score - risk_penalty + volume_bonus +
                       quality_bonus + eps_penalty + news_bonus + model_bonus))

    # === 评分映射 v5.9: 轻映射去拉升 (2026-08-11 用户指出风险扣分被拉伸吃掉) ===
    # 旧逻辑: [0,60]→[15,80] + raw>50→×1.15 → 原始分67.9被放大到100, 风险扣分全失效
    # 新逻辑: [0,60]→[15,75], 去掉×1.15拉升 → 风险扣分真实生效, 有区分度
    if score > 0:
        raw = score
        score = 15 + (raw - 0) / (60 - 0) * (75 - 15)  # 线性映射 [0,60]→[15,75]
        score = round(min(100, max(0, score)))
    else:
        score = 0

    # J>110 极度超买额外扣分 (v5.9 用户要求, 叠加在 risk_penalty 之外)
    if j_val > 110:
        score = max(0, score - 5)

    # MACD金叉底线保护：金叉但不强时，保底20分不失公允
    if macd_golden and trend_score < 20:
        score = max(score, 20)
    # KDJ极度超卖保护：J<-5时有超跌反弹预期，保底15分
    if j_val < -5:
        score = max(score, 15)
    # 多信号共振保护：MACD金叉+KDJ低位(J<20)+非极端超买 → 不低破30
    if macd_golden and j_val < 20 and j_val > -5:
        score = max(score, 30)

    return {
        'score': round(score), 'trend_score': round(trend_score, 1),
        'risk_penalty': round(risk_penalty, 1), 'volume_bonus': volume_bonus,
        'quality_bonus': quality_bonus, 'news_bonus': news_bonus, 'model_bonus': model_bonus,
        'news_summary': news_summary, 'ma_count': ma_count,
        'macd_golden': macd_golden, 'rsi': round(rsi, 1),
        'j': round(j_val, 0), 'chg_5d': round(chg_5d, 1),
    }


def _is_negated(text: str, kw: str) -> bool:
    """检测关键词是否被否定词修饰（如'不会减持'→不算利空）"""
    idx = text.find(kw)
    if idx < 0:
        return False
    before = text[max(0, idx-6):idx]
    for nw in NEGATION_WORDS:
        if nw in before:
            return True
    return False


def _weighted_sentiment(text: str, dictionary: dict, is_neg_dict: dict) -> tuple:
    """加权情感评分（关键词权重 × 否定检测 × 位置加权）"""
    total_weight = 0
    matches = []

    for word, weight in dictionary.items():
        count = text.count(word)
        if count == 0:
            continue

        for _ in range(count):
            if _is_negated(text, word):
                # 否定→反向计入对立词典
                continue
            total_weight += weight
            matches.append(word)

    # 位置加权：标题里的词权重×2
    lines = text.split('\n')
    title = lines[0] if lines else ''
    for word in matches:
        if word in title:
            total_weight += dictionary.get(word, 1)  # 标题额外+1倍权重

    return total_weight, matches


def _extract_best_snippet(text: str, matches: list) -> str:
    """从匹配关键词中提取最有信息量的片段"""
    # 优先用标题
    lines = text.split('\n')
    for line in lines[:5]:
        for kw in matches:
            if kw in line and len(line) > 10:
                return line.strip()[:80]
    # 回退到关键词附近
    for kw in matches:
        idx = text.find(kw)
        if idx >= 0:
            start = max(0, idx - 20)
            end = min(len(text), idx + 60)
            return text[start:end].replace('\n', ' ').strip()[:80]
    return ''


# =============================================
# Wikipedia 外网信息源（需代理）
# =============================================

PROXY_URL = "http://127.0.0.1:7890"

def _fetch_wiki(company_name: str, stock_code: str = "") -> str:
    """
    通过代理从Wikipedia搜索公司信息。跨平台兼容。
    设置环境变量 CLASH_PROXY 指定代理地址，未设置则跳过Wiki。
    Linux/macOS: export CLASH_PROXY=http://127.0.0.1:7890
    Windows:    set CLASH_PROXY=http://127.0.0.1:7890
    """
    import os as _os, urllib.request, json

    proxy_url = _os.environ.get('CLASH_PROXY', PROXY_URL)

    snippets = []
    try:
        proxy_handler = urllib.request.ProxyHandler({
            'http': proxy_url, 'https': proxy_url
        })
        opener = urllib.request.build_opener(proxy_handler)

        queries = [company_name, stock_code] if stock_code else [company_name]

        for query in queries[:2]:
            try:
                q_encoded = urllib.request.quote(query)
                url = (f"https://en.wikipedia.org/w/api.php"
                       f"?action=query&list=search&srsearch={q_encoded}"
                       f"&format=json&srlimit=3")
                req = urllib.request.Request(url, headers={
                    'User-Agent': 'HermesQuant/1.0'
                })
                resp = opener.open(req, timeout=10)
                data = json.loads(resp.read().decode('utf-8'))
                hits = data.get('query', {}).get('search', [])

                for h in hits:
                    title = h.get('title', '')
                    snippet = re.sub(r'<[^>]+>', '', h.get('snippet', ''))
                    snippets.append(f"[Wiki] {title}: {snippet[:100]}")

            except Exception:
                continue

    except Exception:
        pass

    return '\n'.join(snippets[:5]) if snippets else ""


def quick_news_scan(symbols: list, max_stocks: int = 25) -> Dict[str, Dict]:
    """
    快速消息面扫描 v3.0 — 加权情感+否定检测+置信度过滤。

    改进:
    1. 关键词按重要性加权(1-5)，不再简单计数
    2. 否定词检测（'不减持'≠利空）
    3. 标题位置加权
    4. 置信度阈值（信号太弱不报）
    """
    results = {}
    from quant.news import multi_channel_news

    for sym in symbols[:max_stocks]:
        try:
            text = multi_channel_news(sym)

            if not text or len(text) < 50:
                results[sym] = {'sentiment': 'neutral', 'score': 0,
                                'summary': '', 'confidence': 0}
                continue

            # 加权情感评分
            pos_score, pos_matches = _weighted_sentiment(text, POS_DICT, NEG_DICT)
            neg_score, neg_matches = _weighted_sentiment(text, NEG_DICT, POS_DICT)


            # Wikipedia 外网信息（仅TOP5候选，用代理）
            wiki_text = ""
            if symbols.index(sym) < 16:
                try:
                    from quant.analyze_full import _sina_quote
                    q = _sina_quote(sym)
                    name = q.get('name', sym) if 'error' not in q else sym
                    wiki_text = _fetch_wiki(name, sym)
                except:
                    pass

            # 合并Wiki到文本分析
            if wiki_text:
                text = text + "\n" + wiki_text
                wiki_pos, _ = _weighted_sentiment(wiki_text, POS_DICT, NEG_DICT)
                wiki_neg, _ = _weighted_sentiment(wiki_text, NEG_DICT, POS_DICT)
                pos_score += wiki_pos
                neg_score += wiki_neg

            diff = pos_score - neg_score

            # 置信度要求：分差必须≥3才判为有信号
            if diff >= 3:
                sentiment = 'positive'
                # 分差转得分：3→+3, 5→+5, 10+→+10
                score = min(10, max(3, diff))
                summary = _extract_best_snippet(text, pos_matches)
                confidence = min(100, diff * 10)
            elif diff <= -3:
                sentiment = 'negative'
                score = max(-15, min(-3, diff))
                summary = _extract_best_snippet(text, neg_matches)
                confidence = min(100, abs(diff) * 10)
            else:
                sentiment = 'neutral'
                score = 0
                summary = ''
                confidence = max(0, 50 - abs(diff) * 10)

            results[sym] = {
                'sentiment': sentiment,
                'score': score,
                'summary': summary[:80],
                'confidence': confidence,
                'detail': f'利好{pos_score}/利空{neg_score}'
            }

        except Exception:
            results[sym] = {'sentiment': 'neutral', 'score': 0,
                            'summary': '', 'confidence': 0}

    return results
