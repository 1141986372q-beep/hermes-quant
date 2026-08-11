"""
自动交易决策引擎 v2.0 — 接入 v5.5 全量化分析管线
分析→评分→信号→市场状态→风控→仓位→执行
"""
import sys, os
sys.path.insert(0, '.')
import numpy as np, pandas as pd
from datetime import datetime
from typing import Dict, List, Tuple

from quant.analyze_full import _sina_quote, _calc_indicators
from quant.data_engine import load_daily
from quant.strategies import strategy_report
from quant.chip import chip_analysis
from quant.patterns import pattern_summary
from quant.retail_guard import signal_conflict, quality_filter, chip_warning
from quant.predict_helper import short_term_forecast
from quant.paper_engine import PaperEngine

# === v5.5 新增 ===
from quant.financial import get_financial_summary, _get_yahoo, get_financial_panel
from quant.advanced import detect_regime, stress_test, ic_weighted_score
from quant.metrics import compute_enhanced_metrics
from quant.factor_factory import compute_all_factors
from quant.score import compute_score
from quant.models import garch_forecast, monte_carlo_sim, kalman_trend, factor_decomposition, cointegration_test, factor_beta_alpha
from quant.debate import bull_bear_debate, timing_game_engine
from quant.adaptation import adaptive_decide, update_trade_stats, update_strategy_scores, cached_model
from quant.adaptation import adaptive_position_size


class AutoTrader:
    """自动交易决策引擎 v2.0"""

    def __init__(self, watchlist: List[str] = None):
        self.engine = PaperEngine()
        self.watchlist = watchlist or []
        self.decisions: List[dict] = []
        self.regime = {}
        self.benchmark_value = 0

    # ========== 核心决策 ==========


    def scan_stock(self, symbol: str) -> dict:
        """深度扫描单只股票 — v5.5全量化 + 五维博弈"""
        from quant.analyze_full import _sina_quote, _db_kline, _calc_indicators
        from quant.score import compute_score
        from quant.financial import get_financial_summary, get_financial_panel
        from quant.advanced import detect_regime, stress_test
        from quant.metrics import compute_enhanced_metrics
        from quant.debate import bull_bear_debate, game_engine_full

        try:
            q = _sina_quote(symbol)
            if "error" in q: return {"symbol": symbol, "error": q["error"]}

            df = _db_kline(symbol)
            if df.empty: return {"symbol": symbol, "error": "无K线数据"}
            if len(df) < 60: return {"symbol": symbol, "error": "数据不足(<60天)"}

            price = q.get("price", 0)
            # 盘前/休市时 price=0，用昨收兜底（9:31开盘后Sina会返回实时价）
            if price <= 0:
                price = q.get("prev_close", 0)
            realtime_vol = q.get("volume", 0) or 0  # 盘中实时成交量(手)，用于量比折算
            ind = _calc_indicators(df["close"], df["high"], df["low"], df["volume"], price,
                                   realtime_vol=realtime_vol)
            fins = get_financial_summary(symbol)
            if fins and fins.get("eps"): ind["eps"] = fins["eps"]

            fin_d = get_financial_panel(symbol) or {}
            regime = detect_regime(df)
            stress = stress_test(df)
            mets = compute_enhanced_metrics(df, None, fins, None, price)

                        # 模型预测 (先算，再传给评分)
            model_preds = {}
            try:
                from quant.models import garch_forecast, monte_carlo_sim, kalman_trend, get_xgb_prediction
                rets = np.diff(np.log(np.array(df["close"].values[-120:])))
                gv = garch_forecast(rets, 5) if len(rets) > 10 else {}
                model_preds["garch_vol"] = gv.get("forecast", 0) if gv else 0
                mc = monte_carlo_sim(df["close"].values[-60:], 100, 5) if len(df) >= 60 else {}
                model_preds["mc_win_prob"] = mc.get("win_prob", 50) if mc else 50
                kt = kalman_trend(df["close"].values[-60:]) if len(df) >= 60 else {}
                model_preds["kalman_trend"] = kt.get("signal", "") if kt else ""
                from quant.factor_factory import compute_all_factors
                factors = compute_all_factors(df)
                xgb = get_xgb_prediction(factors) if factors else {}
                model_preds["xgb_pred"] = xgb.get("prediction", "") if xgb else ""
            except:
                pass
            s = compute_score(ind, price, model_preds=model_preds)
            score = round(s.get("score", 0))

            # === 形态看空扣分 (v5.9 用户要求): 头肩顶/下降三角形等看空形态 -8分 ===
            # 需K线形态数据, 这里先取, 后面pattern_info会再算一次(缓存避免重复)
            try:
                from quant.patterns import pattern_summary as _pat_sum
                _pat = _pat_sum(df=df)
                _pat_txt = str(_pat)
                bearish_patterns = ['头肩顶', '下降三角形', '下降旗形', '看跌吞没', '双顶']
                if any(bp in _pat_txt for bp in bearish_patterns):
                    score = max(0, score - 8)
                    s['pattern_bearish_penalty'] = 8
            except Exception:
                pass
        except Exception as e:
            return {"symbol": symbol, "error": str(e)}

        # === 牛熊辩论 ===
        try:
            debate_result = bull_bear_debate(symbol, s, fin_d, ind)
        except:
            debate_result = {"conclusion": "数据不足", "bull_points": [], "bear_points": []}

        # === 资金流 ===
        try:
            from quant.flow import get_stock_fund_flow
            ff = get_stock_fund_flow(symbol)
            flow_data = ff[0] if ff and len(ff) > 0 else None
        except:
            flow_data = None

        # === 筹码面 ===
        try:
            from quant.chip import chip_analysis
            chip_data = chip_analysis(symbol=symbol, df=df)
        except:
            chip_data = None

        # === 消息面 ===
        try:
            from quant.news import multi_channel_news
            from quant.proxy_manager import ProxyGuard
            with ProxyGuard():
                nw = multi_channel_news(symbol)
            import re
            nw_lines = [l.strip() for l in nw.split(chr(10)) if re.search(r"\[\d{4}-\d{2}-\d{2}\]", l)]
            if not nw_lines:
                nw_lines = [l.strip() for l in nw.split(chr(10)) if l.strip() and len(l) > 20][:6]
        except:
            nw_lines = None

        # === 五维博弈引擎 ===
        try:
            from quant.debate import game_engine_full
            timing = game_engine_full(ind, fin_d, flow_data, chip_data, nw_lines, model_preds)
        except:
            timing = {}

        # === K线形态 (v5.9 补全) ===
        pattern_info = {}
        try:
            from quant.patterns import pattern_summary
            pat = pattern_summary(df=df)
            if isinstance(pat, dict):
                pattern_info = {k: v for k, v in pat.items() if not k.startswith('_')}
            else:
                pattern_info = {'summary': str(pat)[:100]}
        except:
            pattern_info = {}

        # === 六策略回测 (v5.9 补全) ===
        strategy_ret = {}
        try:
            from quant.strategies import strategy_report
            sr = strategy_report(df)
            for k, v in sr.items():
                if k.startswith('_'): continue
                if isinstance(v, dict):
                    strategy_ret[k] = v.get('ret', v.get('total_return', 0))
                elif isinstance(v, (int, float)):
                    strategy_ret[k] = v
        except:
            strategy_ret = {}

        # === 散户守护 (v5.9 补全) ===
        retail_warnings = []
        try:
            from quant.retail_guard import chip_warning, signal_conflict, quality_filter
            if chip_data:
                cw = chip_warning(chip_data)
                if cw: retail_warnings.append(cw)
                qf = quality_filter(chip_data, price)
                if qf: retail_warnings.append(qf)
            sc = signal_conflict(ind)
            if sc: retail_warnings.append(sc)
        except:
            pass

        # === 计算风险指标 ===
        clos = df["close"].values
        vol_annual = float(np.std(np.diff(np.log(clos[-60:]))) * np.sqrt(252) * 100) if len(clos) >= 60 else 30
        stress_worst = stress.get("2sigma_worst", 0) if stress else 0

        return {
            "symbol": symbol, "name": q.get("name", symbol), "price": price,
            "score": round(score),
            "trend_score": round(s.get("trend_score", 0), 1),
            "risk_penalty": round(s.get("risk_penalty", 0), 1),
            "volume_bonus": int(s.get("volume_bonus", 0)),
            "quality_bonus": int(s.get("quality_bonus", 0)),
            "eps_penalty": int(s.get("eps_penalty", 0)),
            "regime": regime.get("regime", "?") if regime else "?",
            "regime_conf": regime.get("confidence", 0) if regime else 0,
            "stress_worst": stress_worst,
            "vol_annual": round(vol_annual, 1),
            "debate": debate_result,
            "timing": timing,
            "models": model_preds,
            "pattern": pattern_info,        # v5.9: K线形态
            "strategy": strategy_ret,       # v5.9: 六策略回测
            "retail_guard": retail_warnings,  # v5.9: 散户守护警告
        }
    def generate_signals(self, max_deep_scan: int = 60) -> List[dict]:
        """v2.0: 市场状态动态阈值 + 轻量预筛 → 只对前N只深扫"""
        holdings = set(self.engine.positions.keys())

        # === 轻量预筛: 热门板块加权 + 量比 + 涨幅 ===
        if max_deep_scan > 0 and len(self.watchlist) > max_deep_scan:
            # 1. 拉取热门行业（一次性，秒级）
            from quant.data import get_hot_sectors
            from quant.industry import get_sw_industry
            from quant.daily_report import batch_quotes
            hot_df = get_hot_sectors(15)
            hot_sectors = {}
            if not hot_df.empty and '涨跌幅' in hot_df.columns:
                for _, row in hot_df.iterrows():
                    sector_name = str(row.get('板块名称', ''))
                    chg = float(row.get('涨跌幅', 0))
                    if sector_name:
                        hot_sectors[sector_name] = chg  # 涨跌幅越大的板块权重越高

            # 2. 批量行情（1次HTTP拉全部，替代逐只_sina_quote）
            bq = batch_quotes(self.watchlist)
            if bq.empty:
                return []
            bq = bq.set_index('code')

            # 3. 批量量比：从DB一次取最近6日成交量
            from quant.data_engine import get_connection
            conn = get_connection()
            vol_map = {}
            try:
                placeholders = ','.join(['?' for _ in self.watchlist])
                df_v = pd.read_sql(
                    f"SELECT symbol, date, volume FROM daily "
                    f"WHERE symbol IN ({placeholders}) "
                    f"ORDER BY symbol, date DESC LIMIT 6",
                    conn, params=self.watchlist)
                if not df_v.empty:
                    for sym, grp in df_v.groupby('symbol'):
                        vols = grp.sort_values('date')['volume'].astype(float).values
                        if len(vols) >= 2:
                            today_v = vols[-1]
                            prev5 = vols[-6:-1] if len(vols) >= 6 else vols[:-1]
                            avg5 = prev5.mean() if len(prev5) and prev5.mean() > 0 else 1
                            vol_map[sym] = today_v / avg5 if avg5 else 1
                        else:
                            vol_map[sym] = 1
            except Exception:
                pass
            finally:
                conn.close()

            pre_scores = []
            for sym in self.watchlist:
                try:
                    if sym not in bq.index:
                        continue
                    row = bq.loc[sym]
                    price = float(row['price'])
                    if price <= 0:
                        price = float(row.get('yest', 0))
                    if price <= 0:
                        continue
                    name = str(row.get('name', sym))
                    chg = float(row.get('pct', 0))
                    # 秒级自选指标：量比 + 涨幅 + 价格合理性
                    vol_ratio = vol_map.get(sym, 1)
                    # 综合分 = 量比*10 + 涨幅绝对值*0.3 + 高价加分 - 极端波动扣分
                    quick_score = vol_ratio * 10 + abs(chg) * 0.3 + (1 if price > 10 else -1 if price < 3 else 0)
                    # 热门板块加分: 板块涨幅越大，股票权重越高（最多+15分）
                    if hot_sectors:
                        ind_name = get_sw_industry(sym)
                        for sname, schg in hot_sectors.items():
                            if sname in ind_name or ind_name in sname:
                                quick_score += schg * 0.5  # 板块涨3%→+1.5分
                                break
                    pre_scores.append((sym, name, price, quick_score))
                except Exception:
                    pass
            pre_scores.sort(key=lambda x: -x[3])
            scan_list = pre_scores[:max_deep_scan]
        else:
            scan_list = [(sym, '', 0, 0) for sym in self.watchlist]

        signals = []
        # === 并行深扫: scan_stock 是主要耗时(消息面+Yahoo~2s/只), 8线程并行 → 60只从~200s降到~30s ===
        from concurrent.futures import ThreadPoolExecutor, as_completed
        scan_syms = [item[0] for item in scan_list]
        results_map = {}
        with ThreadPoolExecutor(max_workers=8) as executor:
            futures = {executor.submit(self.scan_stock, sym): sym for sym in scan_syms}
            for future in as_completed(futures):
                sym = futures[future]
                try:
                    r = future.result()
                    if "error" not in r:
                        results_map[sym] = r
                except Exception:
                    pass

        for sym in scan_syms:
            result = results_map.get(sym)
            if result is None:
                continue

            score = result["score"]
            price = result["price"]
            name = result["name"]
            gates_ok = result.get("gates_ok", True)
            regime_str = result.get("regime", "?")
            analyst_boost = 0
            for r in result.get("reasons", []):
                if "分析师看好" in r: analyst_boost = 5

            # === 市场状态动态阈值 ===
            # 报告评级框架: 买入≥80/增持≥65/观望≥45/减持≥30/卖出<30 (generate_report.py)
            # 交易执行阈值是动态的(市场状态自适应): 牛市放宽、熊市收紧。
            # 映射关系: 震荡60≈增持线, 牛市55≈增持下沿(放宽), 熊市70≈买入线上移(收紧)。
            # 卖出阈值对应减持/卖出区间。
            if "牛市" in regime_str:
                buy_thresh, sell_thresh = 55, 25
            elif "熊市" in regime_str:
                buy_thresh, sell_thresh = 70, 35
            else:
                buy_thresh, sell_thresh = 60, 30

            # === 空仓天数保护: 分数随天数递减 ===
            trade_count = len(self.engine.trades)
            idle_days = max(0, trade_count // 2) if trade_count == 0 else 0
            # 0天=无变化，5天空仓=-5，10天空仓=-10，20天空仓=-20(绝对底线)
            if trade_count == 0:
                from datetime import datetime
                last_snap = self.engine.snapshots[-1] if self.engine.snapshots else None
                if last_snap:
                    idle_days = (datetime.now() - datetime.strptime(last_snap['date'], '%Y-%m-%d')).days
                else:
                    idle_days = 0  # 首次运行不惩罚
            idle_penalty = min(idle_days * 2, 20)  # 每天-2分，最多-20分
            buy_thresh -= idle_penalty
            sell_thresh -= idle_penalty // 2
            if idle_penalty > 0:
                reasons_extra = [f"空仓{idle_days}天,阈值-{idle_penalty}"]

            # === 自适应学习层: 胜率→动态阈值+熔断 ===
            adapt = adaptive_decide(buy_thresh, sell_thresh,
                                     self.engine.equal_weight_position(price) if price > 0 else 0,
                                     self.engine)
            if adapt['action'] == 'PAUSE':
                continue  # 熔断中，跳过这只股票
            buy_thresh = adapt['buy_thresh']
            sell_thresh = adapt['sell_thresh']

            # === 卖出信号 ===
            if sym in holdings:
                if score < sell_thresh:
                    signals.append({
                        "action": "SELL", "symbol": sym, "name": name,
                        "shares": "all", "price": price,
                        "reason": f"评分{score}<{sell_thresh}({regime_str}阈值)",
                        "score": score,
                    })
                elif score < sell_thresh + 10:
                    signals.append({
                        "action": "HOLD_WEAK", "symbol": sym, "name": name,
                        "reason": f"评分偏弱({score})，密切观察", "score": score,
                    })
                continue

            # === 买入信号 (v5.9 四路综合投票, 替代单一阈值判断) ===
            # 用户指出: 单指标一票否决=唯指标至上。改为四路投票, 多数看多才买:
            #   评分≥60 + 博弈≥30 + 辩论牛≥熊 + 形态看多, ≥3票买入 / 2票观察 / <2票不买
            effective_score = score + analyst_boost + result.get("gate_penalties", 0)

            # 四路投票
            votes = []
            vote_reasons = []

            # 票1: 量化评分 (有效分≥买阈值)
            if effective_score >= buy_thresh:
                votes.append('评分')
                vote_reasons.append(f'评分{effective_score}≥{buy_thresh}')

            # 票2: 六维博弈 (总分≥30 = 观望偏多及以上)
            timing = result.get("timing", {})
            game_total = int(timing.get("total_score", 0)) if timing else 0
            if game_total >= 30:
                votes.append('博弈')
                vote_reasons.append(f'博弈{game_total}分')
            else:
                vote_reasons.append(f'博弈{game_total}分(看空)')

            # 票3: 多空辩论 (牛方得分≥熊方)
            debate = result.get("debate", {})
            bull_s = int(debate.get("bull_score", 0) or 0)
            bear_s = int(debate.get("bear_score", 0) or 0)
            if bull_s >= bear_s:
                votes.append('辩论')
                vote_reasons.append(f'辩论牛{bull_s}:熊{bear_s}')
            else:
                vote_reasons.append(f'辩论牛{bull_s}:熊{bear_s}(偏空)')

            # 票4: K线形态 (看多形态: W底/头肩底/上升三角形; 看空: 头肩顶等)
            pattern_txt = str(result.get("pattern", {}).get("summary", ""))
            bullish_pats = ['W底', '头肩底', '上升三角形', '双底', '看涨吞没']
            bearish_pats = ['头肩顶', '下降三角形', '下降旗形', '双顶', '看跌吞没']
            if any(bp in pattern_txt for bp in bullish_pats):
                votes.append('形态')
                vote_reasons.append(f'形态看多:{pattern_txt[:30]}')
            elif any(bp in pattern_txt for bp in bearish_pats):
                vote_reasons.append(f'形态看空:{pattern_txt[:30]}')
            else:
                vote_reasons.append('形态中性')

            vote_count = len(votes)
            if vote_count >= 3 and sym not in holdings and gates_ok:
                signals.append({
                    "action": "BUY", "symbol": sym, "name": name,
                    "price": price, "score": score, "effective_score": effective_score,
                    "reasons": result.get("reasons", []) + [f"四路投票{vote_count}/4({','.join(votes)})"],
                    "indicators": result.get("indicators", {}),
                    "regime": regime_str,
                    "catalysts": result.get("catalysts", []),
                    "risks": result.get("risks", []),
                    "vote_count": vote_count, "vote_reasons": vote_reasons,
                })
            elif vote_count == 2 and sym not in holdings and gates_ok:
                # 2票: 轻仓试探 (v5.9 用户要求: 2票不再放弃, 避免误杀大涨股如风华高科)
                signals.append({
                    "action": "BUY", "symbol": sym, "name": name,
                    "price": price, "score": score, "effective_score": effective_score,
                    "reasons": result.get("reasons", []) + [f"四路投票2/4轻仓试探({','.join(votes)})"],
                    "indicators": result.get("indicators", {}),
                    "regime": regime_str,
                    "catalysts": result.get("catalysts", []),
                    "risks": result.get("risks", []),
                    "vote_count": vote_count, "vote_reasons": vote_reasons,
                })
            elif not gates_ok:
                # 记录被风控拦截的标的
                pass

        signals.sort(key=lambda x: x.get("effective_score", x.get("score", 0)), reverse=True)
        return signals

    # ========== 执行 (市场状态仓位缩放) ==========

    def execute_signals(self, signals: List[dict]) -> List[dict]:
        """v2.0: 市场状态决定仓位大小"""
        executed = []

        # 获取全局市场状态（用持仓中任意股票的regime，或默认震荡）
        global_regime = "震荡"
        if signals:
            global_regime = signals[0].get("regime", "震荡")

        # 仓位系数: 牛=1.0, 熊=0.4, 震荡=0.7
        if "牛市" in global_regime:
            position_mult = 1.0
        elif "熊市" in global_regime:
            position_mult = 0.4
        else:
            position_mult = 0.7

        # 卖出
        for sig in signals:
            if sig["action"] == "SELL" and sig["symbol"] in self.engine.positions:
                pos = self.engine.positions[sig["symbol"]]
                result = self.engine.sell(sig["symbol"], pos.total_shares, sig["price"],
                                          reason=sig["reason"])
                executed.append({**sig, "result": result})

        # 买入
        buy_sigs = [s for s in signals if s["action"] == "BUY"]
        buy_sigs.sort(key=lambda x: x.get("effective_score", x["score"]), reverse=True)
        slots = 5 - len(self.engine.positions)

        for sig in buy_sigs[:slots]:
            # Q-Learning 动态仓位替代凯利公式
            qs = adaptive_position_size({
                "cash_pct": self.engine.cash / 50000,
                "positions_count": len(self.engine.positions),
                "market_regime": sig.get("regime", "震荡"),
                "base_shares": self.engine.equal_weight_position(sig["price"])
            })
            adjusted_shares = int(qs.get("shares", self.engine.equal_weight_position(sig["price"])) / 100) * 100
            # 注: Q-learning sizing 已含市场状态输入(regime), 不再额外乘 position_mult 双重压缩。
            # 原逻辑 base_shares(25%) × sizing(0.75) × mult(0.7) = 13%仓位过保守 → 现金闲置2.5万。

            # === 投票数仓位调节 (v5.9 用户要求: 2票轻仓试探, 避免误杀大涨股) ===
            # 4票=满配(×1.2, 受33%上限约束) / 3票=标准(×1.0) / 2票=轻仓(×0.6)
            vote_count = sig.get("vote_count", 3)
            if vote_count >= 4:
                vote_mult = 1.2
            elif vote_count == 3:
                vote_mult = 1.0
            else:  # 2票
                vote_mult = 0.6
            adjusted_shares = int(adjusted_shares * vote_mult / 100) * 100

            if adjusted_shares < 100:
                continue

            result = self.engine.buy(
                sig["symbol"], sig["name"], adjusted_shares, sig["price"],
                score=sig["score"], reasons=sig.get("reasons", []),
                indicators=sig.get("indicators", {}),
                sizing=f"votes{vote_count}_{global_regime}_{int(position_mult*100)}pct"
            )
            # 动态止损: GARCH波动率×2.5
            if sig.get("models", {}).get("garch", {}).get("vol_daily", 0) > 0:
                dyn_stop = sig["price"] * (1 - sig["models"]["garch"]["vol_daily"] * 2.5)
            else:
                dyn_stop = sig["price"] * 0.93  # 默认-7%
            executed.append({**sig, "result": result, "position_mult": position_mult})

        return executed

    # ========== 日终任务 ==========

    def daily_run(self) -> dict:
        """v2.0: 完整每日管线——交易日校验先行 + 代理批量会话"""
        from quant.paper_engine import _check_can_trade
        from quant.proxy_manager import ProxySession
        can_trade, reason = _check_can_trade()
        if not can_trade:
            return {"date": datetime.now().strftime("%Y-%m-%d"), "status": "跳过",
                    "reason": reason, "signals": 0, "executed": 0, "stops_triggered": 0}

        # 批量代理会话: 深扫60只期间开一次代理, 结束后统一关闭
        with ProxySession():
            signals = self.generate_signals()
            executed = self.execute_signals(signals)

        # benchmark 快照（沪深300指数收盘价）
        try:
            from quant.analyze_full import _sina_quote
            bm_q = _sina_quote('sh000300')
            if 'error' not in bm_q and bm_q.get('price', 0) > 0:
                self.benchmark_value = bm_q['price']
        except Exception:
            pass  # 指数获取失败则保持0（不阻塞交易）
        bm_val = self.benchmark_value

        # 更新持仓市价
        prices = {}
        for sym in self.engine.positions:
            q = _sina_quote(sym)
            if "error" not in q: prices[sym] = q["price"]
        self.engine.update_prices(prices)

        # 止损止盈
        stops = self.engine.check_stops(prices)

        # 快照
        self.engine.snapshot(benchmark_value=bm_val)

        return {
            "date": datetime.now().strftime("%Y-%m-%d"),
            "regime": executed[0].get("regime", "unknown") if executed else "unknown",
            "signals": len(signals),
            "executed": len(executed),
            "stops_triggered": len(stops),
            "position_mult": executed[0].get("position_mult", 1.0) if executed else 1.0,
            "summary": self.engine.summary(),
        }

    def review(self) -> str:
        lines = ["=" * 60, "  📊 模拟交易复盘 v2.0", "=" * 60]
        for k, v in self.engine.summary().items():
            lines.append(f"  {k}: {v}")
        bm_ret = 0  # benchmark
        excess = self.engine.total_return_pct() - bm_ret
        lines.append(f"  基准(沪深300): {bm_ret:+.2f}%")
        lines.append(f"  超额收益: {excess:+.2f}%")
        lines.append("")
        # 最近5笔交易
        for t in self.engine.trades[-5:]:
            lines.append(f"  {t.date} {t.action} {t.symbol} {t.name} {t.shares}股 @{t.price:.2f}")
        return "\n".join(lines)


# ========== 独立入口函数（供cron/外部调用）==========

def daily_run(watchlist_path: str = None) -> dict:
    """独立 daily_run 入口 — cron 任务直接调用
    Args:
        watchlist_path: 自选池文件路径，默认 quant/data/paper_trading/watchlist.json
    Returns:
        dict: {date, status, signals, executed, summary, ...}
    """
    import json

    # 加载自选池
    if watchlist_path is None:
        watchlist_path = os.path.join(os.path.dirname(__file__),
                                      "data", "paper_trading", "watchlist.json")
    if os.path.exists(watchlist_path):
        with open(watchlist_path) as f:
            wl = json.load(f)
        if isinstance(wl, dict):
            watchlist = wl.get("symbols", [])
        elif isinstance(wl, list):
            watchlist = wl
        else:
            watchlist = []
    else:
        # 自选池不存在，从DB直接加载主板全量
        import sqlite3
        db_path = os.path.join(os.path.dirname(__file__), "data", "market.db")
        conn = sqlite3.connect(db_path)
        cur = conn.cursor()
        cur.execute(
            "SELECT symbol FROM stock_list "
            "WHERE substr(symbol,1,3) IN ('600','601','603','605','000','001','003') "
            "ORDER BY symbol"
        )
        watchlist = [r[0] for r in cur.fetchall()]
        conn.close()

    trader = AutoTrader(watchlist)
    return trader.daily_run()
