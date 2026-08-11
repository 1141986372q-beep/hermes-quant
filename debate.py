"""
多空辩论模块 v1.0 — 基于具体数据的牛熊双方论点生成
"""
import os
from typing import Dict, List, Optional


def bull_bear_debate(
    symbol: str,
    score_result: dict,
    financial_data: Optional[dict] = None,
    indicators: Optional[dict] = None
) -> dict:
    """
    多空辩论：生成牛方/熊方各3-5条基于具体数据的论点，并给出综合结论。

    Args:
        symbol: 股票代码（如 '000001'）
        score_result: compute_score() 返回的评分结果
        financial_data: 财务数据 dict（PE/PB 等），可选
        indicators: 技术指标 dict（MA/MACD/RSI/KDJ/量比 等），可选

    Returns:
        dict:
            - symbol: 股票代码
            - score: 综合评分
            - bull_points: 牛方论点列表 [{point, data, weight}]
            - bear_points: 熊方论点列表 [{point, data, weight}]
            - bull_score: 牛方加权总得分
            - bear_score: 熊方加权总得分
            - conclusion: 买入/持有/卖出
            - summary: 一句话总结
    """
    if financial_data is None:
        financial_data = {}
    if indicators is None:
        indicators = {}

    # ── 提取评分数据 ──
    score = score_result.get('score', 50)
    trend_score_val = score_result.get('trend_score', 0)
    risk_penalty_val = score_result.get('risk_penalty', 0)
    volume_bonus_val = score_result.get('volume_bonus', 0)
    quality_bonus_val = score_result.get('quality_bonus', 0)
    news_bonus_val = score_result.get('news_bonus', 0)
    ma_count = score_result.get('ma_count', 0)
    macd_golden = score_result.get('macd_golden', False)
    rsi_val = score_result.get('rsi', 50)
    j_val = score_result.get('j', 50)
    chg_5d_val = score_result.get('chg_5d', 0)

    # ── 提取财务数据 ──
    pe_val = financial_data.get('pe')
    pb_val = financial_data.get('pb')
    # 也支持 get_financial_summary 的键名
    pe_val_str = financial_data.get('pe_val')
    pb_val_str = financial_data.get('pb_val')
    if pe_val is None and pe_val_str is not None:
        try:
            pe_val = float(str(pe_val_str).replace('--', ''))
        except (ValueError, TypeError):
            pass
    if pb_val is None and pb_val_str is not None:
        try:
            pb_val = float(str(pb_val_str).replace('--', ''))
        except (ValueError, TypeError):
            pass
    eps_val = financial_data.get('eps')
    roe_val = financial_data.get('roe')
    revenue_growth = financial_data.get('revenue_growth')
    market_cap = financial_data.get('market_cap')

    # ── 提取技术指标 ──
    ma5 = indicators.get('ma5', 0)
    ma10 = indicators.get('ma10', 0)
    ma20 = indicators.get('ma20', 0)
    ma30 = indicators.get('ma30', 0)
    ma60 = indicators.get('ma60', 0)
    macd_val = indicators.get('macd_val', 0)
    macd_signal = indicators.get('macd_signal', 0)
    vol_ratio = indicators.get('vol_ratio', 1.0)
    bb_pos = indicators.get('bb_pos', 0.5)
    bb_upper = indicators.get('bb_upper', 0)
    bb_lower = indicators.get('bb_lower', 0)
    k_now = indicators.get('k_now', 50)
    d_now = indicators.get('d_now', 50)
    j_now = indicators.get('j_now', 50)
    adx_14 = indicators.get('adx_14', 0)
    atr14 = indicators.get('atr14', 0)
    recent_high = indicators.get('recent_high', 0)
    recent_low = indicators.get('recent_low', 0)
    chg_5d_ind = indicators.get('chg_5d', 0)

    # 使用评分结果中的值优先
    if chg_5d_val == 0 and chg_5d_ind != 0:
        chg_5d_val = chg_5d_ind

    bull_points = []
    bear_points = []

    # ============================================================
    #  牛方论点
    # ============================================================

    # ── 1. 估值优势 ──
    if pe_val is not None and pe_val > 0:
        if pe_val < 15:
            pe_s = 'PE=' + str(round(pe_val, 1))
            bull_points.append({
                'point': '低估值优势：当前PE处于历史低位，安全边际充足',
                'data': pe_s + '，低于A股均值(≈18)，具备估值修复空间',
                'weight': 3 if pe_val < 10 else 2,
            })
        elif pe_val < 20:
            pe_s = 'PE=' + str(round(pe_val, 1))
            bull_points.append({
                'point': '估值合理：PE处于合理区间，下行空间有限',
                'data': pe_s + '，接近A股均值(≈18)，估值安全',
                'weight': 1,
            })

    if pb_val is not None and pb_val > 0:
        if pb_val < 1.0:
            pb_s = 'PB=' + str(round(pb_val, 2))
            bull_points.append({
                'point': '破净或接近破净：PB极低，资产价值被低估',
                'data': pb_s + '，低于1倍净资产，具备资产重估潜力',
                'weight': 3,
            })
        elif pb_val < 1.5:
            pb_s = 'PB=' + str(round(pb_val, 2))
            bull_points.append({
                'point': 'PB处于历史低位，估值具备吸引力',
                'data': pb_s + '，低于行业平均水平',
                'weight': 2,
            })

    # ── 2. 趋势与动量 ──
    if ma_count >= 4:
        ma_names = []
        for name, val in [('MA5', ma5), ('MA10', ma10), ('MA20', ma20),
                          ('MA30', ma30), ('MA60', ma60)]:
            if val > 0:
                ma_names.append(name)
        ma_s = '均线多头排列(' + '/'.join(ma_names) + ')，趋势强劲'
        bull_points.append({
            'point': '均线多头排列：价格站稳多条均线上方，趋势明确',
            'data': ma_s + '，ma_count=' + str(ma_count) + '/5',
            'weight': 3 if ma_count >= 5 else 2,
        })
    elif ma_count >= 2:
        bull_points.append({
            'point': '短期均线支撑有效：价格站稳短期均线上方',
            'data': 'MA5=' + str(round(ma5, 2)) + ' MA10=' + str(round(ma10, 2)) +
                   '，短期趋势向好，ma_count=' + str(ma_count) + '/5',
            'weight': 1,
        })

    # ── 3. MACD 金叉 ──
    if macd_golden:
        macd_diff = round(macd_val - macd_signal, 4)
        macd_s = 'MACD_DIF=' + str(round(macd_val, 4)) + \
                 ' > MACD_DEA=' + str(round(macd_signal, 4))
        bull_points.append({
            'point': 'MACD金叉信号：短期动能转强，多头趋势确立',
            'data': macd_s + '，差值=' + str(macd_diff),
            'weight': 3,
        })
    elif macd_val > macd_signal:
        # indicators say golden but score says no (edge case)
        bull_points.append({
            'point': 'MACD柱转正：空头动能衰减，有望形成金叉',
            'data': 'DIF=' + str(round(macd_val, 4)) +
                   ' DEA=' + str(round(macd_signal, 4)) + '，差值收窄中',
            'weight': 1,
        })

    # ── 4. RSI 健康区间 ──
    if 30 <= rsi_val <= 70:
        rsi_s = 'RSI=' + str(round(rsi_val, 1))
        if rsi_val < 40:
            bull_points.append({
                'point': 'RSI接近超卖区间：技术性反弹概率增大',
                'data': rsi_s + '（30~40为偏弱区，反弹动能积蓄中）',
                'weight': 2,
            })
        elif rsi_val < 55:
            bull_points.append({
                'point': 'RSI处于中性偏强区间：上行动能充足',
                'data': rsi_s + '（40~55为健康上行区，无超买风险）',
                'weight': 1,
            })

    # ── 5. 量价配合 ──
    if vol_ratio > 1.2:
        vol_s = '量比=' + str(round(vol_ratio, 2))
        bull_points.append({
            'point': '放量上涨：成交量显著放大，资金积极入场',
            'data': vol_s + '（>1.2为放量），量价配合良好',
            'weight': 3 if vol_ratio > 1.5 else 2,
        })
    elif vol_ratio > 0.8:
        vol_s = '量比=' + str(round(vol_ratio, 2))
        bull_points.append({
            'point': '成交量平稳：换手充分但不过热，筹码交换健康',
            'data': vol_s + '（0.8~1.2为正常量能）',
            'weight': 1,
        })

    # ── 6. 布林下轨超卖 ──
    if bb_pos < 0.2 and bb_lower > 0:
        bb_s = '布林位置=' + str(round(bb_pos * 100, 1)) + '%'
        bull_points.append({
            'point': '触及布林下轨：严重超卖，技术性反弹概率高',
            'data': bb_s + '（<20%为下轨区域），下轨=' + str(round(bb_lower, 2)),
            'weight': 3,
        })

    # ── 7. 消息面利好 ──
    if news_bonus_val > 0:
        bull_points.append({
            'point': '消息面偏暖：近期利好因素支撑股价',
            'data': '消息面加成+' + str(news_bonus_val) + '分',
            'weight': 2 if news_bonus_val >= 5 else 1,
        })

    # ── 8. 5日涨幅正向 ──
    if chg_5d_val > 3:
        chg_s = '5日涨幅=' + str(round(chg_5d_val, 1)) + '%'
        bull_points.append({
            'point': '短期动能强劲：5日涨幅显著，多头主导',
            'data': chg_s + '，短线趋势向好',
            'weight': 2,
        })

    # ============================================================
    #  熊方论点
    # ============================================================

    # ── 1. 估值过高 ──
    if pe_val is not None and pe_val > 0:
        if pe_val > 100:
            pe_s = 'PE=' + str(round(pe_val, 1))
            bear_points.append({
                'point': '估值严重偏高：PE远超合理范围，泡沫风险显著',
                'data': pe_s + '，远超A股均值(≈18)，高估值难以为继',
                'weight': 3,
            })
        elif pe_val > 50:
            pe_s = 'PE=' + str(round(pe_val, 1))
            bear_points.append({
                'point': '估值偏高：PE处于历史高位，回调压力大',
                'data': pe_s + '，高于行业均值，估值回归风险不可忽视',
                'weight': 2,
            })
        elif pe_val > 30:
            pe_s = 'PE=' + str(round(pe_val, 1))
            bear_points.append({
                'point': '估值偏贵：PE高于市场平均，上行空间受限',
                'data': pe_s + '，需业绩高增长支撑当前估值',
                'weight': 1,
            })

    if pb_val is not None and pb_val > 0 and pb_val > 10:
        pb_s = 'PB=' + str(round(pb_val, 2))
        bear_points.append({
            'point': 'PB过高：净资产溢价严重，资产安全边际不足',
            'data': pb_s + '，远超行业均值，资产泡沫风险',
            'weight': 3 if pb_val > 15 else 2,
        })

    # ── 2. MACD 死叉 ──
    if not macd_golden and macd_val < macd_signal:
        macd_diff = round(macd_signal - macd_val, 4)
        macd_s = 'MACD_DIF=' + str(round(macd_val, 4)) + \
                 ' < MACD_DEA=' + str(round(macd_signal, 4))
        bear_points.append({
            'point': 'MACD死叉/空头排列：下跌动能持续，趋势偏空',
            'data': macd_s + '，差值=' + str(macd_diff) + '，空头占优',
            'weight': 3,
        })

    # ── 3. RSI 超买 ──
    if rsi_val > 70:
        rsi_s = 'RSI=' + str(round(rsi_val, 1))
        bear_points.append({
            'point': 'RSI超买：短期涨幅过大，技术性回调压力显著',
            'data': rsi_s + '（>70为超买区），获利盘抛压增大',
            'weight': 3 if rsi_val > 80 else 2,
        })
    elif rsi_val > 60:
        rsi_s = 'RSI=' + str(round(rsi_val, 1))
        bear_points.append({
            'point': 'RSI接近超买：上行空间收窄，追高风险增大',
            'data': rsi_s + '（60~70为偏强区），注意回调风险',
            'weight': 1,
        })

    # ── 4. KDJ 超买 ──
    if j_now > 100:
        j_s = 'J=' + str(round(j_now, 0))
        bear_points.append({
            'point': 'KDJ严重超买：J值破百，短期严重过热',
            'data': j_s + ' K=' + str(round(k_now, 0)) +
                   ' D=' + str(round(d_now, 0)) + '，回调风险极大',
            'weight': 3,
        })
    elif j_now > 80:
        j_s = 'J=' + str(round(j_now, 0))
        bear_points.append({
            'point': 'KDJ超买：J值偏高，短期有调整需求',
            'data': j_s + '（>80为超买区），高位钝化风险',
            'weight': 2,
        })

    # ── 5. 量价背离 ──
    if vol_ratio < 0.6:
        vol_s = '量比=' + str(round(vol_ratio, 2))
        bear_points.append({
            'point': '缩量严重：交投清淡，缺乏资金关注',
            'data': vol_s + '（<0.6为严重缩量），流动性风险增大',
            'weight': 3,
        })
    elif vol_ratio < 0.8:
        vol_s = '量比=' + str(round(vol_ratio, 2))
        bear_points.append({
            'point': '量能萎缩：成交量低于5日均量，上攻乏力',
            'data': vol_s + '（<0.8为缩量），资金参与度不足',
            'weight': 1,
        })

    # ── 6. 布林上轨超买 ──
    if bb_pos > 0.85 and bb_upper > 0:
        bb_s = '布林位置=' + str(round(bb_pos * 100, 1)) + '%'
        bear_points.append({
            'point': '触及布林上轨：价格处于通道上沿，回调概率高',
            'data': bb_s + '（>85%为上轨区域），上轨=' + str(round(bb_upper, 2)),
            'weight': 3 if bb_pos > 0.95 else 2,
        })

    # ── 7. 5日跌幅 ──
    if chg_5d_val < -5:
        chg_s = '5日涨幅=' + str(round(chg_5d_val, 1)) + '%'
        bear_points.append({
            'point': '短期跌幅显著：5日内急跌，空头趋势明显',
            'data': chg_s + '，短线趋势向空，抄底需谨慎',
            'weight': 2,
        })
    elif chg_5d_val < -2:
        chg_s = '5日涨幅=' + str(round(chg_5d_val, 1)) + '%'
        bear_points.append({
            'point': '短期走势偏弱：5日小幅下跌，空方略占优',
            'data': chg_s + '，短线弱势震荡',
            'weight': 1,
        })

    # ── 8. 均线空头 ──
    if ma_count <= 1 and ma20 > 0:
        ma_s = 'MA20=' + str(round(ma20, 2))
        bear_points.append({
            'point': '均线空头排列：价格运行于多数均线下方',
            'data': ma_s + '，ma_count=' + str(ma_count) + '/5，趋势偏空',
            'weight': 2 if ma_count == 0 else 1,
        })

    # ── 9. 风险惩罚大 ──
    if risk_penalty_val > 10:
        rp_s = '风险扣分=' + str(round(risk_penalty_val, 1))
        bear_points.append({
            'point': '风险指标高企：技术面风险积累，波动加剧',
            'data': rp_s + '，RSI偏离+KDJ超买/超卖等因素叠加',
            'weight': 2,
        })

    # ── 10. 消息面利空 ──
    if news_bonus_val < 0:
        bear_points.append({
            'point': '消息面偏空：近期利空因素压制股价',
            'data': '消息面扣分' + str(news_bonus_val) + '分',
            'weight': 2 if news_bonus_val <= -8 else 1,
        })

    # ── 11. 基本面亏损 ──
    if eps_val is not None and eps_val < 0:
        eps_s = 'EPS=' + str(round(eps_val, 3))
        bear_points.append({
            'point': '基本面亏损：公司处于亏损状态，投资风险高',
            'data': eps_s + '，负EPS意味着盈利能力不足',
            'weight': 3,
        })

    # ============================================================
    #  裁剪到3-5条（按权重排序取前5）
    # ============================================================
    bull_points.sort(key=lambda x: -x['weight'])
    bear_points.sort(key=lambda x: -x['weight'])
    bull_points = bull_points[:5]
    bear_points = bear_points[:5]

    # ============================================================
    #  确保牛方至少有3条（用循环补充到3条）
    # ============================================================
    _bull_fallbacks = [
        {
            'cond': lambda: score >= 40,
            'point': '评分处于中性区间上方：综合评估具备一定投资价值',
            'data': '综合评分=' + str(score) + '/100' +
                   ('，趋势得分=' + str(round(trend_score_val, 1))
                    if trend_score_val > 0 else ''),
            'weight': 1,
        },
        {
            'cond': lambda: 20 <= rsi_val <= 55,
            'point': '技术指标未过热：RSI处于安全区域，无超买风险',
            'data': 'RSI=' + str(round(rsi_val, 1)) + '，技术上仍有上行空间',
            'weight': 1,
        },
        {
            'cond': lambda: adx_14 > 25,
            'point': 'ADX确认趋势：市场存在明确方向性行情',
            'data': 'ADX(14)=' + str(round(adx_14, 1)) + '（>25为趋势市），利于趋势策略',
            'weight': 1,
        },
        {
            'cond': lambda: quality_bonus_val > 0,
            'point': '基本面溢价：股价区间赋予一定安全边际',
            'data': '基本面加成+' + str(quality_bonus_val) + '分',
            'weight': 1,
        },
        {
            'cond': lambda: j_now < 30,
            'point': 'KDJ超卖：J值低位，技术性反弹可期',
            'data': 'J=' + str(round(j_now, 0)) + '（<30为超卖），超跌反弹概率高',
            'weight': 1,
        },
        {
            'cond': lambda: True,  # 保底
            'point': '技术形态中性：无极端超买信号，震荡市中具备波段机会',
            'data': 'RSI=' + str(round(rsi_val, 1)) + ' J=' + str(round(j_now, 0)),
            'weight': 1,
        },
    ]
    while len(bull_points) < 3:
        existing = set(p['point'] for p in bull_points)
        added = False
        for fb in _bull_fallbacks:
            if fb['point'] in existing:
                continue
            if fb['cond']():
                bull_points.append({
                    'point': fb['point'],
                    'data': fb['data'],
                    'weight': fb['weight'],
                })
                added = True
                break
        if not added:
            break  # 安全阀

    # ============================================================
    #  确保熊方至少有3条（用循环补充到3条）
    # ============================================================
    _bear_fallbacks = [
        {
            'cond': lambda: score < 60,
            'point': '综合评分偏低：整体评估未达强势标准',
            'data': '综合评分=' + str(score) + '/100，需等待更强信号',
            'weight': 1,
        },
        {
            'cond': lambda: rsi_val > 50,
            'point': 'RSI中性偏上：追高需谨慎，存在回调可能',
            'data': 'RSI=' + str(round(rsi_val, 1)) + '，上方空间与风险需权衡',
            'weight': 1,
        },
        {
            'cond': lambda: j_now > 60,
            'point': 'KDJ中性偏高：短期技术指标偏热',
            'data': 'J=' + str(round(j_now, 0)) + '，注意短期回调',
            'weight': 1,
        },
        {
            'cond': lambda: quality_bonus_val <= 0,
            'point': '缺乏基本面溢价：股价区间未提供额外安全边际',
            'data': '基本面加成=' + str(quality_bonus_val) + '（≤0无加分）',
            'weight': 1,
        },
        {
            'cond': lambda: chg_5d_val > 5,
            'point': '短期涨幅偏大：5日涨幅较高，获利盘有兑现需求',
            'data': '5日涨幅=' + str(round(chg_5d_val, 1)) + '%，短线追高风险',
            'weight': 1,
        },
        {
            'cond': lambda: vol_ratio > 2.0,
            'point': '放量过猛：量比异常偏高，需警惕天量天价',
            'data': '量比=' + str(round(vol_ratio, 2)) + '（>2.0为异常放量）',
            'weight': 1,
        },
        {
            'cond': lambda: True,  # 保底
            'point': '市场不确定性：任何技术指标均有失效可能，需控制仓位',
            'data': '趋势得分=' + str(round(trend_score_val, 1)) +
                   ' 风险扣分=' + str(round(risk_penalty_val, 1)),
            'weight': 1,
        },
    ]
    while len(bear_points) < 3:
        existing = set(p['point'] for p in bear_points)
        added = False
        for fb in _bear_fallbacks:
            if fb['point'] in existing:
                continue
            if fb['cond']():
                bear_points.append({
                    'point': fb['point'],
                    'data': fb['data'],
                    'weight': fb['weight'],
                })
                added = True
                break
        if not added:
            break  # 安全阀

    # 再排序
    bull_points.sort(key=lambda x: -x['weight'])
    bear_points.sort(key=lambda x: -x['weight'])

    # ============================================================
    #  计算牛熊加权得分
    # ============================================================
    bull_score = sum(p['weight'] for p in bull_points)
    bear_score = sum(p['weight'] for p in bear_points)

    # ============================================================
    #  综合结论
    # ============================================================
    # 评分阈值对齐 quant-code-standards:
    # 🟢 买入(≥80) | 🔵 增持(65-79) | ⚪ 观望(45-64) | 🟡 减持(30-44) | 🔴 卖出(<30)
    if score >= 80:
        conclusion = '买入'
        verdict = '强势看多'
    elif score >= 65:
        conclusion = '买入'
        verdict = '偏多，可适度参与'
    elif score >= 45:
        conclusion = '持有'
        verdict = '中性观望，已有仓位持有'
    elif score >= 30:
        conclusion = '卖出'
        verdict = '偏空，建议减仓'
    else:
        conclusion = '卖出'
        verdict = '弱势，建议离场'

    # 牛熊得分比修正（极端情况调整）
    if bull_score > bear_score * 2 and conclusion == '持有':
        conclusion = '买入'
    elif bear_score > bull_score * 2 and conclusion == '持有':
        conclusion = '卖出'

    # 生成一句话总结
    bull_count = len(bull_points)
    bear_count = len(bear_points)
    top_bull = bull_points[0]['point'] if bull_points else ''
    top_bear = bear_points[0]['point'] if bear_points else ''

    summary_parts = []
    summary_parts.append(symbol)
    summary_parts.append(' 评分' + str(score))
    summary_parts.append(' | ' + verdict)
    summary_parts.append(' | 牛方' + str(bull_count) + '条' +
                         '(得分' + str(bull_score) + ')')
    summary_parts.append(' 熊方' + str(bear_count) + '条' +
                         '(得分' + str(bear_score) + ')')
    summary = ''.join(summary_parts)

    return {
        'symbol': symbol,
        'score': score,
        'bull_points': bull_points,
        'bear_points': bear_points,
        'bull_score': bull_score,
        'bear_score': bear_score,
        'conclusion': conclusion,
        'verdict': verdict,
        'summary': summary,
    }


# ============================================================
#  便捷函数：从各种数据源直接生成辩论
# ============================================================
def debate_from_analysis(symbol: str) -> dict:
    """
    一站式多空辩论：自动获取行情、技术指标、评分、财务数据，
    生成完整的多空辩论结果。需要网络连接。

    用法:
        result = debate_from_analysis('000001')
        print(result['summary'])
        for p in result['bull_points']:
            print('  ✅', p['point'], '|', p['data'])
        for p in result['bear_points']:
            print('  ❌', p['point'], '|', p['data'])
        print('结论:', result['conclusion'])
    """
    result = {
        'symbol': symbol,
        'score': 50,
        'bull_points': [],
        'bear_points': [],
        'bull_score': 0,
        'bear_score': 0,
        'conclusion': '持有',
        'verdict': '数据不足',
        'summary': symbol + ' 数据获取失败，无法生成辩论',
    }

    try:
        from quant.analyze_full import _sina_quote, _db_kline, _calc_indicators
        from quant.score import compute_score
        from quant.financial import get_financial_panel

        q = _sina_quote(symbol)
        if 'error' in q:
            result['summary'] = symbol + ' 行情获取失败: ' + str(q['error'])[:40]
            return result

        live_price = q['price']
        df = _db_kline(symbol)
        if df.empty:
            cls = __import__('pandas').Series([live_price])
            hi = __import__('pandas').Series([q['high']])
            lo = __import__('pandas').Series([q['low']])
            vol = __import__('pandas').Series([q['volume']])
        else:
            cls = df['close'].copy()
            hi = df['high'].copy()
            lo = df['low'].copy()
            vol = df['volume'].copy()
            cls.iloc[-1] = live_price
            hi.iloc[-1] = max(q['high'], hi.iloc[-1])
            lo.iloc[-1] = min(q['low'], lo.iloc[-1])

        indicators = _calc_indicators(cls, hi, lo, vol, live_price)
        score_result = compute_score(indicators, live_price)
        financial_data = get_financial_panel(symbol) or {}

        return bull_bear_debate(symbol, score_result, financial_data, indicators)

    except Exception as e:
        result['summary'] = symbol + ' 辩论生成异常: ' + str(e)[:60]
        return result


# ============================================================
#  CLI 入口
# ============================================================
if __name__ == '__main__':
    import sys
    import json

    symbol = sys.argv[1] if len(sys.argv) > 1 else '000001'

    result = debate_from_analysis(symbol)

    # 输出 JSON 方便管道处理
    if '--json' in sys.argv:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print('=' * 60)
        print('  多空辩论 — ' + symbol)
        print('=' * 60)
        print()
        print('  综合评分:', result['score'], '/ 100')
        print('  结论:', result['conclusion'], '(' + result['verdict'] + ')')
        print()
        print('  【牛方论点】(' + str(len(result['bull_points'])) + '条，得分' +
              str(result['bull_score']) + ')')
        for i, p in enumerate(result['bull_points'], 1):
            print('    ' + str(i) + '. ✅ ' + p['point'])
            print('       📊 ' + p['data'])
        print()
        print('  【熊方论点】(' + str(len(result['bear_points'])) + '条，得分' +
              str(result['bear_score']) + ')')
        for i, p in enumerate(result['bear_points'], 1):
            print('    ' + str(i) + '. ❌ ' + p['point'])
            print('       📊 ' + p['data'])
        print()
        print('  📝 ' + result['summary'])
        print('=' * 60)


# ═══════════════════════════════════════════════════════════
# 博弈引擎 v2.0 — 买入时机三维拆解
# ═══════════════════════════════════════════════════════════

# ═══════════════════════════════════════════════════════════
# Debate Score vs Quant Score 关系说明
# ─────────────────────────────────────────────────────────
# Debate得分 (game_engine_full): 六维博弈打分, 范围0-250+
#   用于解释"为什么现在买入", 越高分=越多维度共振
#   85+ = 高置信买入, 60+ = 买入, 30+ = 观望偏多
#
# Quant得分 (compute_score): 选股评分, 范围0-100
#   用于股票间横向对比, 越高分=越优质
#   60+ = 买入信号, <35 = 卖出信号
#
# 换算: Debate/3 ≈ Quant  (粗略, 供跨模块参考)
#   例: Debate=180 → ~60 Quant (共振强劲)
#       Debate=60  → ~20 Quant (单一信号)
# ═══════════════════════════════════════════════════════════

def timing_game_engine(indicators: dict, financial: dict, fund_flow: dict = None) -> dict:
    """
    三维博弈分析：为什么是现在买入？
    
    维度1: 技术面时机 — 超卖/支撑/反转信号
    维度2: 资金面时机 — 主力是否在流入
    维度3: 情绪面时机 — 消息面是否改善
    """
    signals = {'tech': [], 'fund': [], 'sentiment': [], 'score': 0}
    
    rsi = indicators.get('rsi', 50)
    j_val = indicators.get('j_now', 50)
    macd_v = indicators.get('macd_val', 0)
    macd_s = indicators.get('macd_signal', 0)
    
    # === 维度1: 技术面时机 ===
    tech_score = 0
    
    # 超卖反弹
    if rsi < 30:
        signals['tech'].append(f'RSI={rsi:.0f}，严重超卖，均值回归概率高')
        tech_score += 25
    elif rsi < 40:
        signals['tech'].append(f'RSI={rsi:.0f}，偏弱，但接近超卖区域')
        tech_score += 10
    
    # KDJ极端
    if j_val < 0:
        signals['tech'].append(f'KDJ-J={j_val:.1f}，极度超卖，次日反弹概率>60%')
        tech_score += 30
    elif j_val < 20:
        signals['tech'].append(f'KDJ-J={j_val:.1f}，超卖区域')
        tech_score += 15
    
    # MACD金叉
    if macd_v > macd_s:
        diff = macd_v - macd_s
        if diff > 0.05:
            signals['tech'].append(f'MACD金叉确认(diff={diff:.2f})，趋势转多')
            tech_score += 20
        else:
            signals['tech'].append(f'MACD金叉形成中(diff={diff:.2f})，关注确认')
            tech_score += 5
    
    # PE低估
    pe = financial.get('pe', 0)
    if 0 < pe < 15:
        signals['tech'].append(f'PE={pe:.1f}，低于15倍，估值安全边际高')
        tech_score += 10
    elif pe > 60:
        tech_score -= 10
    
    # === 维度2: 资金面时机 ===
    fund_score = 0
    if fund_flow:
        main_net = fund_flow.get('main_net', 0)
        trend = fund_flow.get('trend', '')
        if '流入' in str(trend) and main_net > 0:
            signals['fund'].append(f'主力净流入 ¥{main_net/10000:.0f}万，大资金在买')
            fund_score += 30
        elif '流出' in str(trend):
            signals['fund'].append(f'主力净流出 ¥{abs(main_net)/10000:.0f}万，大资金在撤')
            fund_score -= 15
        elif main_net > 0:
            fund_score += 15
    else:
        signals['fund'].append('暂无资金流数据')
    
    # === 维度3: 情绪面时机 ===
    sent_score = 0
    # Based on general market context
    if indicators.get('ma60_above', False):
        signals['sentiment'].append('价格在MA60上方，中期趋势向好')
        sent_score += 10
    else:
        sent_score -= 5
    
    # === 综合博弈决策 ===
    total_score = tech_score + fund_score + sent_score
    signals['score'] = total_score
    
    # 决策矩阵
    if total_score >= 50:
        signals['decision'] = '买入'
        signals['confidence'] = '高' if total_score >= 70 else '中'
        signals['reason'] = f'技术面{tech_score}分+资金面{fund_score}分+情绪面{sent_score}分，多方占优'
    elif total_score >= 20:
        signals['decision'] = '观望偏多'
        signals['confidence'] = '低'
        signals['reason'] = f'部分信号共振(累计{total_score}分)，但未达到买入阈值50分'
    elif total_score >= -10:
        signals['decision'] = '观望'
        signals['reason'] = f'信号不明(累计{total_score}分)，多空力量均衡'
    else:
        signals['decision'] = '回避'
        signals['reason'] = f'空方占优(累计{total_score}分)，等待更好的入场时机'
    
    signals['breakdown'] = {
        'tech': tech_score,
        'fund': fund_score,
        'sentiment': sent_score,
    }
    
    return signals


# ═══════════════════════════════════════════════════════════
# 博弈引擎 v2.1 — 增加筹码面+消息面两维
# ═══════════════════════════════════════════════════════════
def game_engine_full(indicators: dict, financial: dict, fund_flow: dict = None,
                     chip_data: dict = None, news_summary: list = None, model_preds: dict = None) -> dict:
    """
    五维博弈分析：
    1. 技术面时机  2. 资金面时机  3. 情绪面时机
    4. 筹码面  5. 消息面
    """
    signals = {'tech': [], 'fund': [], 'sentiment': [], 'chip': [], 'news': [], 'model': []}
    
    rsi = indicators.get('rsi', 50)
    j_val = indicators.get('j_now', 50)
    macd_v = indicators.get('macd_val', 0)
    macd_s = indicators.get('macd_signal', 0)
    
    # === 1. 技术面 (不变) ===
    tech_score = 0
    if rsi < 30:
        signals['tech'].append(f'RSI={rsi:.0f}超卖，均值回归概率高')
        tech_score += 25
    elif rsi < 40:
        signals['tech'].append(f'RSI={rsi:.0f}偏弱但接近超卖')
        tech_score += 10
    if j_val < 0:
        signals['tech'].append(f'KDJ-J={j_val:.1f}极度超卖，反弹概率>60%')
        tech_score += 30
    elif j_val < 20:
        signals['tech'].append(f'KDJ-J={j_val:.1f}超卖区域')
        tech_score += 15
    if macd_v > macd_s:
        diff = macd_v - macd_s
        signals['tech'].append(f'MACD金叉(diff={diff:.2f})，趋势转多')
        tech_score += 15 if diff > 0.05 else 5
    pe = financial.get('pe', 0)
    if 0 < pe < 15:
        signals['tech'].append(f'PE={pe:.1f}，估值安全边际高')
        tech_score += 10
    elif pe > 60:
        tech_score -= 10
    
    # === 2. 资金面 ===
    fund_score = 0
    if fund_flow:
        main_net = fund_flow.get('main_net', 0)
        trend = fund_flow.get('trend', '')
        if '流入' in str(trend) and main_net > 0:
            signals['fund'].append(f'主力净流入¥{main_net/10000:.0f}万，大资金在买')
            fund_score += 30
        elif main_net > 0:
            fund_score += 15
        elif '流出' in str(trend):
            signals['fund'].append(f'主力净流出，大资金在撤')
            fund_score -= 15
    else:
        signals['fund'].append('暂无资金流数据')
    
    # === 3. 情绪面 ===
    sent_score = 0
    if indicators.get('ma60_above', False):
        signals['sentiment'].append('价格在MA60上方，中期趋势向好')
        sent_score += 10
    else:
        sent_score -= 5
    
    # === 4. 筹码面 (新增) ===
    chip_score = 0
    if chip_data:
        profit_ratio = 0
        raw_profit = chip_data.get('profit_ratio', chip_data.get('获利比例', '0'))
        try:
            if isinstance(raw_profit, str):
                raw_profit = raw_profit.replace('%', '').replace('📊', '').strip()
            profit_ratio = float(raw_profit)
        except (ValueError, TypeError):
            pass
        
        concentration = str(chip_data.get('concentration', chip_data.get('集中度', '')))
        
        # 获利盘少 = 上方套牢盘多 = 上行压力大
        if profit_ratio > 70:
            signals['chip'].append(f'获利盘{profit_ratio:.0f}%，筹码锁定好，上行阻力小')
            chip_score += 20
        elif profit_ratio > 40:
            signals['chip'].append(f'获利盘{profit_ratio:.0f}%，部分筹码获利，关注抛压')
            chip_score += 5
        else:
            signals['chip'].append(f'获利盘仅{profit_ratio:.0f}%，上方套牢盘重，上行承压')
            chip_score -= 10
        
        # 集中度
        if '高度集中' in concentration:
            signals['chip'].append('筹码高度集中，主力控盘度高')
            chip_score += 15
        elif '中度集中' in concentration:
            signals['chip'].append('筹码中度集中')
            chip_score += 5
        elif '分散' in concentration:
            signals['chip'].append('筹码分散，散户较多')
            chip_score -= 5
        
        # 支撑/压力
        support = chip_data.get('support', chip_data.get('支撑位', 0))
        resistance = chip_data.get('resistance', chip_data.get('压力位', 0))
        try:
            if support and float(support) > 0:
                signals['chip'].append(f'支撑位¥{support}')
        except: pass
        try:
            if resistance and float(resistance) > 0:
                signals['chip'].append(f'压力位¥{resistance}')
        except: pass
    else:
        signals['chip'].append('暂无筹码数据')
    
    # === 5. 消息面 (新增) ===
    news_score = 0
    if news_summary and len(news_summary) > 0:
        positive_keywords = ['增持', '回购', '业绩增长', '中标', '分红', '利好', '预增', '突破', '签约']
        negative_keywords = ['减持', '亏损', '立案', '处罚', '退市', '预亏', '暴雷', '跌停', '诉讼']
        pos_count = sum(1 for n in news_summary if any(kw in str(n) for kw in positive_keywords))
        neg_count = sum(1 for n in news_summary if any(kw in str(n) for kw in negative_keywords))
        
        if pos_count > neg_count:
            signals['news'].append(f'消息面偏多({pos_count}条利好 vs {neg_count}条利空)')
            news_score += 15
        elif neg_count > pos_count:
            signals['news'].append(f'消息面偏空({neg_count}条利空 vs {pos_count}条利好)')
            news_score -= 20
        else:
            signals['news'].append(f'消息面中性({len(news_summary)}条，{pos_count}+/{neg_count}-)')
        
        # Show first news item
        if news_summary:
            signals['news'].append(f'最新：{str(news_summary[0])[:80]}')
    else:
        signals['news'].append('暂无消息面数据')
    
    # === 6. 量化模型预测 ===
    model_score = 0
    if model_preds:
        gv = model_preds.get("garch_vol", 0)
        if gv > 0:
            if gv < 0.02:
                signals["model"].append(f"GARCH波动率{gv*100:.1f}%，低波动利于趋势")
                model_score += 10
            elif gv > 0.04:
                signals["model"].append(f"GARCH波动率{gv*100:.1f}%，高波动需谨慎")
                model_score -= 10
        mc = model_preds.get("mc_win_prob", 50)
        if mc > 70:
            signals["model"].append(f"MC模拟胜率{mc:.0f}%，显著偏多")
            model_score += 20
        elif mc > 55:
            signals["model"].append(f"MC模拟胜率{mc:.0f}%，轻微偏多")
            model_score += 5
        elif mc < 35:
            signals["model"].append(f"MC模拟胜率{mc:.0f}%，统计偏空")
            model_score -= 20
        kt = model_preds.get("kalman_trend", "")
        if "涨" in str(kt):
            signals["model"].append(f"Kalman趋势：{kt}")
            model_score += 10
        elif "跌" in str(kt):
            signals["model"].append(f"Kalman趋势：{kt}")
            model_score -= 10
        xgb = model_preds.get("xgb_pred", "")
        if "涨" in str(xgb):
            signals["model"].append(f"XGBoost预测：{xgb}")
            model_score += 10
        elif "跌" in str(xgb):
            signals["model"].append(f"XGBoost预测：{xgb}")
            model_score -= 10
    else:
        signals["model"].append("暂无模型预测数据")

    # === 综合评分 ===
    total_score = tech_score + fund_score + sent_score + chip_score + news_score + model_score
    
    # 决策矩阵
    if total_score >= 60:
        decision = '买入'
        confidence = '高' if total_score >= 85 else '中'
    elif total_score >= 30:
        decision = '观望偏多'
        confidence = '低'
    elif total_score >= -10:
        decision = '观望'
        confidence = '-'
    else:
        decision = '回避'
        confidence = '-'
    
    return {
        'decision': decision,
        'confidence': confidence,
        'total_score': total_score,
        'reason': f'技术{tech_score}+资金{fund_score}+情绪{sent_score}+筹码{chip_score}+消息{news_score}+模型{model_score}={total_score}分',
        'breakdown': {
            'tech': tech_score, 'fund': fund_score,
            'sentiment': sent_score, 'chip': chip_score, 'news': news_score, 'model': model_score,
        },
        'signals': {k: v for k, v in signals.items() if v},
    }
