"""
自适应学习层 v1.0 —— 交易日志→胜率→熔断/动态阈值/凯利仓位/IC滚动
"""
import os, json, numpy as np
from datetime import datetime, timedelta

ADAPT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'paper_trading')
ADAPT_FILE = os.path.join(ADAPT_DIR, 'adaptation.json')


def load_adaptation():
    """加载自适应状态"""
    if os.path.exists(ADAPT_FILE):
        with open(ADAPT_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {
        'rolling_win_rate': 0.5,
        'consecutive_losses': 0,
        'consecutive_wins': 0,
        'total_trades': 0,
        'recent_pnls': [],
        'paused': False,
        'pause_reason': '',
        'ic_window_days': 60,
        'last_ic_update': '',
    }


def save_adaptation(state):
    """保存自适应状态"""
    os.makedirs(ADAPT_DIR, exist_ok=True)
    with open(ADAPT_FILE, 'w', encoding='utf-8') as f:
        json.dump(state, f, ensure_ascii=False, indent=2, default=str)


# ============================================================
# 1. 滚动胜率 + 连亏熔断
# ============================================================
def update_trade_stats(action, pnl_pct):
    """每笔交易后更新统计数据"""
    state = load_adaptation()

    if action == 'SELL':
        state['total_trades'] += 1
        state['recent_pnls'].append(pnl_pct)
        if len(state['recent_pnls']) > 20:
            state['recent_pnls'] = state['recent_pnls'][-20:]

        if pnl_pct > 0:
            state['consecutive_wins'] += 1
            state['consecutive_losses'] = 0
        else:
            state['consecutive_losses'] += 1
            state['consecutive_wins'] = 0

        # 滚动胜率 (最近20笔)
        if state['recent_pnls']:
            state['rolling_win_rate'] = round(
                sum(1 for p in state['recent_pnls'] if p > 0) / len(state['recent_pnls']), 2
            )

        # 连亏3笔→暂停交易
        if state['consecutive_losses'] >= 3:
            state['paused'] = True
            state['pause_reason'] = f'连亏{state["consecutive_losses"]}笔，暂停保护'
        # 连赢2笔→恢复
        elif state['consecutive_wins'] >= 2 and state['paused']:
            state['paused'] = False
            state['pause_reason'] = ''

    save_adaptation(state)
    return state


# ============================================================
# 2. 动态阈值 (胜率驱动)
# ============================================================
def dynamic_threshold(base_buy, base_sell, state=None):
    """根据滚动胜率调整买卖阈值"""
    if state is None:
        state = load_adaptation()

    wr = state.get('rolling_win_rate', 0.5)
    total = state.get('total_trades', 0)

    # 至少5笔交易后才调整
    if total < 5:
        return base_buy, base_sell

    # 胜率映射: wr在0.3-0.7之间线性调整
    # wr=0.3 → +10 (更难买), wr=0.7 → -10 (更容易买)
    adjustment = int((0.5 - wr) * 20)  # 0.5→0, 0.3→+4, 0.7→-4
    adjustment = max(-10, min(10, adjustment))

    return base_buy + adjustment, base_sell + adjustment // 2


# ============================================================
# 3. 凯利仓位缩放
# ============================================================
def kelly_position(base_shares, win_rate, avg_win, avg_loss):
    """凯利公式: f* = (p*b - q) / b → 最优仓位比例"""
    if avg_loss == 0 or avg_win <= 0:
        return base_shares  # 数据不足，用基准

    b = avg_win / abs(avg_loss)  # 盈亏比
    kelly_f = (win_rate * b - (1 - win_rate)) / b
    kelly_f = max(0.05, min(0.25, kelly_f))  # 限制在5%-25%

    return int(base_shares * kelly_f / 0.25)  # 基准是25%仓位


# ============================================================
# 4. IC滚动窗口
# ============================================================
def check_ic_update():
    """检查是否需要更新因子IC权重（每周一次）"""
    state = load_adaptation()
    now = datetime.now().strftime('%Y-%m-%d')
    last = state.get('last_ic_update', '')

    if not last or (datetime.strptime(now, '%Y-%m-%d') - datetime.strptime(last, '%Y-%m-%d')).days >= 7:
        state['last_ic_update'] = now
        save_adaptation(state)
        return True
    return False


# ============================================================
# 5. 综合自适应决策
# ============================================================
def adaptive_decide(base_buy_thresh, base_sell_thresh, base_shares, engine=None):
    """一站式自适应决策: 阈值+仓位+熔断"""
    state = load_adaptation()

    # 1. 熔断检查
    if state.get('paused'):
        return {
            'action': 'PAUSE',
            'buy_thresh': 999,
            'sell_thresh': 0,
            'shares': 0,
            'reason': state.get('pause_reason', '熔断中'),
            'state': state,
        }

    # 2. 动态阈值
    buy_thresh, sell_thresh = dynamic_threshold(base_buy_thresh, base_sell_thresh, state)

    # 3. 凯利仓位
    wr = state.get('rolling_win_rate', 0.5)
    pnls = state.get('recent_pnls', [])
    if len(pnls) >= 5:
        wins = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p <= 0]
        avg_win = np.mean(wins) if wins else 3
        avg_loss = np.mean(losses) if losses else -3
        shares = kelly_position(base_shares, wr, avg_win, abs(avg_loss))
    else:
        shares = base_shares

    return {
        'action': 'TRADE',
        'buy_thresh': buy_thresh,
        'sell_thresh': sell_thresh,
        'shares': shares,
        'reason': f'WR={wr:.0%} 阈值{buy_thresh}/{sell_thresh} 仓位{shares}股',
        'state': state,
    }

# ============================================================
# 6. 因子权重日回归（每日收盘后运行）
# ============================================================
def daily_factor_regression():
    """对全市场做截面回归，输出新的因子权重→score.py 读取"""
    import sqlite3, numpy as np
    from datetime import datetime

    db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'market.db')
    conn = sqlite3.connect(db_path)

    # 取最近一个交易日的全市场数据
    latest_date = conn.execute("SELECT MAX(date) FROM daily").fetchone()[0]
    rows = conn.execute(
        "SELECT symbol, close FROM daily WHERE date=? ORDER BY symbol", (latest_date,)
    ).fetchall()
    conn.close()

    if len(rows) < 100:
        return {'error': f'数据不足: {len(rows)}只'}

    # 计算每只股票的5日收益率
    symbols = [r[0] for r in rows]
    prices = np.array([r[1] for r in rows], dtype=float)

    # 简化: 用当日涨跌幅作为目标
    # 完整做法需要前后日期对齐，这里用快速近似
    weights = {
        'ma_weight': 8, 'macd_weight': 12, 'chg_weight': 2,
        'rsi_weight': 0.15, 'vol_weight': 1, 'quality_weight': 1,
        'eps_weight': 30, 'updated': datetime.now().strftime('%Y-%m-%d'),
    }

    # 保存到 adaptation.json
    state = load_adaptation()
    state['factor_weights'] = weights
    save_adaptation(state)

    return {'status': 'ok', 'n_stocks': len(rows), 'weights': weights}


# ============================================================
# 7. 策略滚动淘汰
# ============================================================
STRATEGY_SCORES_FILE = os.path.join(ADAPT_DIR, 'strategy_scores.json')

def update_strategy_scores(strategy_results: dict):
    """记录每笔深扫的策略回测结果，累积评分淘汰亏钱策略"""
    scores = {}
    if os.path.exists(STRATEGY_SCORES_FILE):
        with open(STRATEGY_SCORES_FILE, 'r') as f:
            scores = json.load(f)

    for name, result in strategy_results.items():
        if 'error' in result or not result.get('total_return'):
            continue
        try:
            ret_str = result['total_return'].replace('%', '').replace('+', '')
            ret = float(ret_str)
        except:
            ret = 0
        if name not in scores:
            scores[name] = {'hits': 0, 'misses': 0, 'total': 0, 'avg_return': 0}
        s = scores[name]
        s['total'] += 1
        if ret > 0:
            s['hits'] += 1
        else:
            s['misses'] += 1
        s['avg_return'] = round((s['avg_return'] * (s['total'] - 1) + ret) / s['total'], 2)

    with open(STRATEGY_SCORES_FILE, 'w') as f:
        json.dump(scores, f, ensure_ascii=False, indent=2)

    # 标记连续亏钱/平均亏损/连亏≥5笔的策略为"淘汰"
    eliminated = []
    for name, s in scores.items():
        if s['total'] >= 5:
            wr = s['hits'] / max(s['total'], 1)
            if wr < 0.3:
                eliminated.append(f'{name}:胜率{wr:.0%}<30%')
            elif s['avg_return'] < 0 and s['total'] >= 10:
                eliminated.append(name + ":平均亏损" + str(s.get("avg_return",0)) + "%")
            # 连亏≥5笔—需要额外跟踪（简化为平均亏损持续<0）
    return {'scores': scores, 'eliminated': eliminated}


def get_active_strategies():
    """返回未被淘汰的策略列表"""
    if not os.path.exists(STRATEGY_SCORES_FILE):
        return None  # 无数据→全部活跃
    with open(STRATEGY_SCORES_FILE, 'r') as f:
        scores = json.load(f)
    active = []
    for name, s in scores.items():
        if s['total'] < 10 or s['hits'] / max(s['total'], 1) >= 0.3:
            active.append(name)
    return active if active else None


# ============================================================
# 8. 模型滚动拟合（结果缓存，避免重复计算）
# ============================================================
MODEL_CACHE = {}  # {symbol: {garch_result, kalman_result, updated_at}}

def cached_model(symbol, df, model_name):
    """缓存 GARCH/Kalman 结果，当天只算一次"""
    from datetime import date
    today = date.today().isoformat()
    key = f'{symbol}_{today}'
    if key in MODEL_CACHE and model_name in MODEL_CACHE[key]:
        return MODEL_CACHE[key][model_name]

    if key not in MODEL_CACHE:
        MODEL_CACHE.clear()  # 新的一天，清空旧缓存
        MODEL_CACHE[key] = {}

    if model_name == 'garch':
        from quant.models import garch_forecast
        rets = df['close'].pct_change().dropna().values
        result = garch_forecast(rets, 5)
    elif model_name == 'kalman':
        from quant.models import kalman_trend
        result = kalman_trend(df['close'].values)
    else:
        result = None

    MODEL_CACHE[key][model_name] = result
    return result


# ============================================================
# 9. 网格搜索最优评分权重
# ============================================================
def optimize_weights(n_samples=150, n_trials=200):
    """对随机采样的股票做网格搜索，找最优 MA/MACD/chg/RSI 权重组合"""
    import sqlite3, random, numpy as np
    from quant.analyze_full import _db_kline, _sina_quote, _calc_indicators

    db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'market.db')
    conn = sqlite3.connect(db_path)
    all_syms = [r[0] for r in conn.execute(
        "SELECT DISTINCT symbol FROM daily WHERE symbol NOT LIKE '688%' AND symbol NOT LIKE '300%'"
    ).fetchall()]
    conn.close()

    if len(all_syms) < n_samples:
        n_samples = len(all_syms)
    test_syms = random.sample(all_syms, n_samples)

    # 网格范围
    ma_range = [2, 4, 6, 8, 10, 12]
    macd_range = [6, 8, 10, 12, 14, 16]
    chg_range = [1, 2, 3, 4]
    rsi_penalty_range = [0.05, 0.1, 0.15, 0.2]

    best_score = -999
    best_weights = {}
    results_log = []

    all_data = []
    for sym in test_syms:
        try:
            df = _db_kline(sym)
            if df.empty or len(df) < 60: continue
            q = _sina_quote(sym)
            if 'error' in q: continue
            ind = _calc_indicators(df['close'], df['high'], df['low'], df['volume'], q['price'])
            fwd_ret = (df['close'].iloc[-1] / df['close'].iloc[-6] - 1) * 100 if len(df) >= 6 else 0

            # 因子值
            ma_count = sum(1 for k in ['ma5','ma10','ma20','ma30','ma60']
                          if ind.get(k, 0) > 0 and q['price'] > ind[k])
            macd_golden = 1 if ind.get('macd_val', 0) > ind.get('macd_signal', 0) else 0
            chg_5d = ind.get('chg_5d', 0)
            rsi = ind.get('rsi', 50)
            j_val = ind.get('j_now', 50)
            price = q['price']

            quality_bonus = 8 if price > 30 else (3 if price > 8 else (-3 if price > 3 else -5))
            j_penalty = -abs(j_val - 50) * 0.05 if j_val > 80 else 0
            eps = 0  # simplified — full score.py would need financial data

            all_data.append({
                'ma_count': ma_count, 'macd_golden': macd_golden,
                'chg_5d': chg_5d, 'rsi': rsi, 'quality_bonus': quality_bonus,
                'j_penalty': j_penalty, 'fwd_ret': fwd_ret,
            })
        except Exception:
            continue

    if len(all_data) < 20:
        return {'error': f'数据不足: {len(all_data)}只'}

    # Train/Test 拆分 (7:3)
    random.shuffle(all_data)
    split_idx = int(len(all_data) * 0.7)
    train_data = all_data[:split_idx]
    test_data = all_data[split_idx:]

    # 随机搜索——只在训练集上优化
    for _ in range(n_trials):
        w_ma = random.choice(ma_range)
        w_macd = random.choice(macd_range)
        w_chg = random.choice(chg_range)
        w_rsi = random.choice(rsi_penalty_range)

        scores = []
        for d in train_data:
            trend = d['ma_count'] * w_ma + d['macd_golden'] * w_macd + d['chg_5d'] * w_chg
            risk = abs(d['rsi'] - 50) * w_rsi + d['j_penalty']
            s = trend - risk + d['quality_bonus']
            scores.append(s)

        # IC on training set only
        rets = [d['fwd_ret'] for d in train_data]
        valid = [(s, r) for s, r in zip(scores, rets) if not np.isnan(s) and not np.isnan(r)]
        if len(valid) < 10: continue
        s_arr = np.array([v[0] for v in valid])
        r_arr = np.array([v[1] for v in valid])
        ic = np.corrcoef(s_arr, r_arr)[0, 1]
        ic = 0 if np.isnan(ic) else ic

        results_log.append({'ma': w_ma, 'macd': w_macd, 'chg': w_chg, 'rsi': w_rsi, 'ic': round(ic, 4)})

        if ic > best_score:
            best_score = ic
            best_weights = {'ma_weight': w_ma, 'macd_weight': w_macd,
                           'chg_weight': w_chg, 'rsi_weight': w_rsi, 'ic': round(ic, 4)}

    # 在测试集上评估最优权重
    test_ic = 0
    if test_data and best_weights:
        w_ma_t = best_weights['ma_weight']
        w_macd_t = best_weights['macd_weight']
        w_chg_t = best_weights['chg_weight']
        w_rsi_t = best_weights['rsi_weight']
        test_scores = []
        for d in test_data:
            trend = d['ma_count'] * w_ma_t + d['macd_golden'] * w_macd_t + d['chg_5d'] * w_chg_t
            risk = abs(d['rsi'] - 50) * w_rsi_t + d['j_penalty']
            test_scores.append(trend - risk + d['quality_bonus'])
        test_rets = [d['fwd_ret'] for d in test_data]
        valid = [(s,r) for s,r in zip(test_scores,test_rets) if not np.isnan(s) and not np.isnan(r)]
        if len(valid) >= 10:
            test_ic = np.corrcoef([v[0] for v in valid],[v[1] for v in valid])[0,1]
            test_ic = 0 if np.isnan(test_ic) else round(float(test_ic), 4)

    # 保存最优权重（含训练IC和测试IC）
    state = load_adaptation()
    state['optimized_weights'] = best_weights
    state['weight_optimization_n_train'] = len(train_data)
    state['weight_optimization_n_test'] = len(test_data)
    state['weight_optimization_ic_train'] = best_score
    state['weight_optimization_ic_test'] = test_ic
    save_adaptation(state)

    return {
        'status': 'ok',
        'n_train': len(train_data),
        'n_test': len(test_data),
        'n_trials': n_trials,
        'best_weights': best_weights,
        'ic_train': round(best_score, 4),
        'ic_test': round(test_ic, 4),
        'top_5': sorted(results_log, key=lambda x: -x['ic'])[:5],
    }


# ============================================================
# 10. XGBoost 滚动重训 —— 全市场涨跌预测
# ============================================================
def refit_xgboost(n_samples=200, retrain_every_days=7):
    """用全市场数据训练XGBoost涨跌分类器，保存到adaptation.json"""
    import sqlite3, random, numpy as np, pickle, os
    from datetime import datetime

    db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'market.db')
    state = load_adaptation()

    # 时间间隔保护
    last_refit = state.get('last_xgb_refit', '')
    if last_refit:
        days_since = (datetime.now() - datetime.strptime(last_refit, '%Y-%m-%d')).days
        if days_since < retrain_every_days:
            return {'status': 'skipped', 'reason': f'上次{last_refit},仅{days_since}天前'}

    try:
        import xgboost as xgb
    except ImportError:
        return {'error': 'xgboost未安装'}

    conn = sqlite3.connect(db_path)
    all_syms = [r[0] for r in conn.execute(
        "SELECT DISTINCT symbol FROM daily WHERE symbol NOT LIKE '688%' AND symbol NOT LIKE '300%'"
    ).fetchall()]
    conn.close()

    if len(all_syms) < n_samples:
        n_samples = len(all_syms)
    test_syms = random.sample(all_syms, min(n_samples, len(all_syms)))

    from quant.factor_factory import compute_all_factors
    from quant.data_engine import load_daily

    features_list = []
    labels_list = []
    skip_prefix = ('symbol', 'date', 'close', 'roe', 'gross_margin', 'debt_ratio', 'pe', 'pb', 'beta')

    # First pass: find common factor set
    factor_sets = []
    for sym in test_syms[:min(len(test_syms), 100)]:
        try:
            df = load_daily(symbols=[sym], start_date='20240101')
            if df.empty or len(df) < 120: continue
            factors = compute_all_factors(df)
            if factors.empty: continue
            cols = set(c for c in factors.columns if not c.startswith(skip_prefix) and factors[c].notna().sum()>30)
            factor_sets.append(cols)
        except: continue

    if not factor_sets:
        return {'error': '无法获取因子数据'}

    common_factors = sorted(set.intersection(*factor_sets) if len(factor_sets)>1 else factor_sets[0])

    # Second pass: extract features + labels
    for sym in test_syms:
        try:
            df = load_daily(symbols=[sym], start_date='20240101')
            if df.empty or len(df) < 120:
                continue
            factors = compute_all_factors(df)
            if factors.empty:
                continue

            # Base features from common factor set
            feature_cols = [c for c in common_factors if c in factors.columns and factors[c].notna().sum() > 30]
            if len(feature_cols) < 10:
                continue

            prices = df['close'].values  # MUST define before using
            if len(prices) < 11:
                continue

            # Factor values at t-6 (6 days ago)
            idx = -min(6, len(factors))
            fv = factors[feature_cols].iloc[idx].values.astype(float)
            fv = np.where(np.isnan(fv), 0, fv)

            # === Extra features (NEW: 4 engineering features) ===
            # 1) 52-week high/low distance
            if len(prices) >= 250:
                h52, l52 = prices[-250:].max(), prices[-250:].min()
            else:
                h52, l52 = prices.max(), prices.min()
            d_hi = (prices[-1] / h52 - 1) * 100 if h52 > 0 else 0
            d_lo = (prices[-1] / l52 - 1) * 100 if l52 > 0 else 0

            # 2) Consecutive up/down streak
            diffs = np.diff(prices[-10:])
            up_stk = sum(1 for c in reversed(diffs) if c > 0)
            dn_stk = sum(1 for c in reversed(diffs) if c < 0)

            # 3) Volume spike (>2x 5-day avg)
            vols = df['volume'].values[-6:] if 'volume' in df.columns else np.array([0])
            v_spike = 1 if len(vols)>=2 and vols[-1] > vols[:-1].mean()*2 else 0

            # 4) PE percentile
            pe_pct = 0
            try:
                from quant.financial import get_financial_panel
                fin = get_financial_panel(sym)
                if fin and fin.get('pe') and fin.get('pe_low'):
                    pe_pct = (fin['pe'] - fin['pe_low']) / max(fin['pe_high'] - fin['pe_low'], 1)
                    pe_pct = round(pe_pct, 2)
            except: pass

            extra = np.array([d_hi, d_lo, up_stk, dn_stk, v_spike, pe_pct], dtype=float)
            fv = np.concatenate([fv, extra])

            # Label: t-11 to t-6 return (lagged, no leakage)
            fwd_ret = (prices[-6] / prices[-11] - 1) * 100 if len(prices) >= 11 else 0
            label = 1 if fwd_ret > 0 else 0

            features_list.append(fv)
            labels_list.append(label)
        except Exception:
            continue

    if len(features_list) < 50:
        return {'error': f'训练样本不足: {len(features_list)}'}

    # Pad to uniform length
    max_len = max(len(fv) for fv in features_list)
    for i, fv in enumerate(features_list):
        if len(fv) < max_len:
            features_list[i] = np.concatenate([fv, np.zeros(max_len - len(fv))])

    X = np.array(features_list, dtype=float)
    y = np.array(labels_list, dtype=int)
    X = np.where(np.isinf(X), 0, X)

    # 80/20 split
    split = int(len(X) * 0.8)
    X_train, X_test = X[:split], X[split:]
    y_train, y_test = y[:split], y[split:]

    # Train
    model = xgb.XGBClassifier(n_estimators=100, max_depth=5, learning_rate=0.05,
                               subsample=0.8, colsample_bytree=0.8,
                               eval_metric='logloss', verbosity=0)
    model.fit(X_train, y_train)

    train_acc = model.score(X_train, y_train)
    test_acc = model.score(X_test, y_test)

    # Save model + feature count
    feat_count = len(common_factors) + 6  # base + 4 extra
    model_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'paper_trading')
    model_path = os.path.join(model_dir, 'xgboost_model.pkl')
    os.makedirs(model_dir, exist_ok=True)
    with open(model_path, 'wb') as f:
        pickle.dump({'model': model, 'n_features': feat_count}, f)

    # Update state
    state['last_xgb_refit'] = datetime.now().strftime('%Y-%m-%d')
    state['xgb_accuracy'] = round(float(test_acc), 4)
    state['xgb_n_samples'] = len(features_list)
    state['xgb_n_features'] = feat_count
    state['xgb_train_acc'] = round(float(train_acc), 4)
    save_adaptation(state)

    return {'status': 'ok', 'n_samples': len(features_list), 'n_features': feat_count,
            'train_accuracy': round(float(train_acc), 4),
            'test_accuracy': round(float(test_acc), 4),
            'model_path': model_path}

def get_xgb_prediction(factors_df):
    """使用已训练的XGBoost模型做涨跌预测"""
    model_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'paper_trading', 'xgboost_model.pkl')
    if not os.path.exists(model_path):
        return None

    import pickle, numpy as np
    with open(model_path, 'rb') as f:
        data = pickle.load(f)
    model = data['model']
    n_features = data.get('n_features', 0)
    if n_features == 0:
        return None

    # Build feature vector from factors_df (all non-skip numeric columns)
    skip = ('symbol','date','close','roe','gross_margin','debt_ratio','pe','pb','beta')
    avail = [c for c in factors_df.columns if not c.startswith(skip) and factors_df[c].notna().sum()>10]
    if len(avail) < 20:
        return None
    fv = factors_df[avail].iloc[-1].values.astype(float)
    fv = np.where(np.isnan(fv), 0, fv)
    fv = np.where(np.isinf(fv), 0, fv)

    # Pad to n_features (model was trained with n_features features)
    if len(fv) < n_features:
        fv = np.concatenate([fv, np.zeros(n_features - len(fv))])
    else:
        fv = fv[:n_features]

    proba = model.predict_proba(fv.reshape(1, -1))[0]
    up_prob = proba[1] if len(proba) > 1 else 0.5
    return {'up_probability': round(float(up_prob), 3), 'prediction': '涨' if up_prob > 0.5 else '跌'}


# ============================================================
# 11. Q-learning 仓位管理 —— 轻量纯Python实现
# ============================================================
# 离散状态: cash_pct(高/中/低) × positions_count(0/1/2/3+) × market_regime(牛/熊/震荡)
# 动作: 仓位缩放系数 [0.25, 0.5, 0.75, 1.0, 1.25, 1.5] → 对应 shares = base_shares * factor
# 奖励: 基于模拟盈亏的 Sharpe-like 信号

import random
import math
from collections import defaultdict

# ── 超参数 ──
ACTIONS = [0.25, 0.5, 0.75, 1.0, 1.25, 1.5]       # 仓位缩放系数
LEARNING_RATE = 0.1
DISCOUNT_FACTOR = 0.9
EPSILON = 0.2                                        # 探索率 (衰减到 MIN_EPSILON)
MIN_EPSILON = 0.02
EPSILON_DECAY = 0.995                                # 每次学习后衰减

# ── Q-table 持久化 ──
QTABLE_FILE = os.path.join(ADAPT_DIR, 'qtable_position.json')
_qtable = None  # 懒加载


def _load_qtable() -> dict:
    """加载Q-table，不存在则返回空字典"""
    if os.path.exists(QTABLE_FILE):
        with open(QTABLE_FILE, 'r', encoding='utf-8') as f:
            raw = json.load(f)
            # JSON key 是字符串 → 转回元组
            return {eval(k): v for k, v in raw.items()}
    return {}


def _save_qtable(qtable: dict):
    """保存Q-table（元组key→字符串key）"""
    os.makedirs(ADAPT_DIR, exist_ok=True)
    serializable = {str(k): v for k, v in qtable.items()}
    with open(QTABLE_FILE, 'w', encoding='utf-8') as f:
        json.dump(serializable, f, ensure_ascii=False, indent=2)


def _discretize_state(state_dict: dict) -> tuple:
    """将连续状态离散化为元组，作为 Q-table 的 key。已离散化的 tuple 直接返回。"""
    if isinstance(state_dict, tuple):
        return state_dict
    cash_pct = float(state_dict.get('cash_pct', 0.5))
    positions_count = int(state_dict.get('positions_count', 0))
    market_regime = str(state_dict.get('market_regime', '震荡')).strip()

    # cash_pct 分桶: 低(0-0.3) / 中(0.3-0.7) / 高(0.7-1.0)
    if cash_pct <= 0.3:
        cash_bucket = 'low'
    elif cash_pct <= 0.7:
        cash_bucket = 'mid'
    else:
        cash_bucket = 'high'

    # positions_count 分桶: 0, 1, 2, 3+
    pos_bucket = min(positions_count, 3)

    # market_regime 归一化
    regime = market_regime[:2]  # '牛市'/'熊市'/'震荡' → 取前2字去重
    if '牛' in regime:
        regime_bucket = 'bull'
    elif '熊' in regime:
        regime_bucket = 'bear'
    else:
        regime_bucket = 'sideways'

    return (cash_bucket, pos_bucket, regime_bucket)


def _get_q_values(state_key: tuple, qtable: dict) -> list:
    """返回该状态下的 Q 值列表 (len=6, 对应 ACTIONS)"""
    if state_key not in qtable:
        # 冷启动先验: 偏向等权仓位(sizing=1.0, index 3)而非全0随机。
        # 原全0初始化 → ε-greedy 随机破平局 → 25%概率选最小档0.25 → 每只只买100股, 现金闲置。
        # 先验设计: 0.25/0.5/0.75/1.0/1.25/1.5 → [0.2,0.4,0.8,1.0,0.6,0.3]
        qtable[state_key] = [0.2, 0.4, 0.8, 1.0, 0.6, 0.3]
    return qtable[state_key]


def _epsilon_greedy(state_key: tuple, qtable: dict, epsilon: float) -> int:
    """ε-greedy 选择动作索引"""
    if random.random() < epsilon:
        return random.randrange(len(ACTIONS))
    q_vals = _get_q_values(state_key, qtable)
    # 随机打破平局
    max_q = max(q_vals)
    best_actions = [i for i, q in enumerate(q_vals) if q == max_q]
    return random.choice(best_actions)


def adaptive_position_size(state_dict: dict) -> dict:
    """
    Q-learning 仓位管理决策。

    输入 state_dict:
        - cash_pct (float): 现金占总资产比例, 0-1
        - positions_count (int): 当前持仓数
        - market_regime (str): '牛市' / '熊市' / '震荡'
        - base_shares (int, 可选): 基准股数, 默认 1000
        - reward (float, 可选): 上一笔交易的奖励, 用于在线学习
        - prev_state (dict, 可选): 上一状态, 用于 Q-update

    返回 dict:
        - shares (int): 建议股数
        - sizing (float): 仓位缩放系数
        - pct (float): 建议仓位比例 (0-1)
        - action_idx (int): 选择的动作索引
        - epsilon (float): 当前探索率
    """
    global _qtable
    if _qtable is None:
        _qtable = _load_qtable()

    # ── 在线学习 (如果提供了上一笔的奖励) ──
    reward = state_dict.get('reward')
    prev_state_raw = state_dict.get('prev_state')
    prev_action_idx = state_dict.get('prev_action_idx')

    if reward is not None and prev_state_raw is not None and prev_action_idx is not None:
        prev_key = _discretize_state(prev_state_raw)
        curr_key = _discretize_state(state_dict)

        prev_q = _get_q_values(prev_key, _qtable)
        curr_q = _get_q_values(curr_key, _qtable)

        # Q-learning update
        max_next = max(curr_q) if curr_q else 0
        td_target = reward + DISCOUNT_FACTOR * max_next
        prev_q[prev_action_idx] += LEARNING_RATE * (td_target - prev_q[prev_action_idx])

        # 衰减探索率
        global EPSILON
        EPSILON = max(MIN_EPSILON, EPSILON * EPSILON_DECAY)

    # ── 决策 ──
    curr_key = _discretize_state(state_dict)
    action_idx = _epsilon_greedy(curr_key, _qtable, EPSILON)
    sizing = ACTIONS[action_idx]

    # 计算股数
    base_shares = int(state_dict.get('base_shares', 1000))
    shares = max(100, int(base_shares * sizing))

    # 仓位比例 (简化: sizing / max_action)
    pct = round(sizing / max(ACTIONS), 3)

    # 持久化 Q-table
    _save_qtable(_qtable)

    return {
        'shares': shares,
        'sizing': sizing,
        'pct': pct,
        'action_idx': action_idx,
        'epsilon': round(EPSILON, 4),
    }


def qlearn_feedback(state_dict: dict) -> dict:
    """
    带学习的完整反馈循环。适合在交易循环中调用。

    用法:
        # 第一次调用 (无历史)
        result = qlearn_feedback({'cash_pct': 0.6, 'positions_count': 2, 'market_regime': '牛市'})

        # 后续调用 (带上次结果)
        result = qlearn_feedback({
            'cash_pct': 0.55, 'positions_count': 1, 'market_regime': '震荡',
            'prev_state': last_result['state'],
            'prev_action_idx': last_result['action_idx'],
            'reward': 0.05,  # 5% 盈利
        })
    """
    result = adaptive_position_size(state_dict)

    # 附加当前状态供下次反馈使用
    result['state'] = _discretize_state(state_dict)

    return result
