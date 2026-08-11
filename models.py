"""
数学模型模块 — GARCH / Monte Carlo / Kalman / Factor Decomposition
"""
import numpy as np
import pandas as pd
from scipy.optimize import minimize

# ============================================================
# 1. GARCH(1,1) 波动率预测
# ============================================================
def garch_forecast(returns, forecast_days=5):
    """GARCH(1,1)拟合+预测N日波动率。
    返回: {vol_daily, vol_Nday, model_params, converged}
    """
    r = np.asarray(returns, dtype=float)
    r = r[~np.isnan(r)]
    if len(r) < 63:  # 至少3个月数据
        return {'vol_daily': np.std(r) if len(r) > 0 else 0.02,
                'vol_Nday': 0, 'converged': False, 'error': '数据不足(<63日)'}

    r_demean = r - np.mean(r)
    omega0 = np.var(r_demean) * 0.1
    alpha0 = 0.1
    beta0 = 0.8

    def neg_loglik(params):
        omega, alpha, beta = params
        if omega <= 0 or alpha < 0 or beta < 0 or alpha + beta >= 1:
            return 1e10
        n = len(r_demean)
        sigma2 = np.zeros(n)
        sigma2[0] = np.var(r_demean)
        for t in range(1, n):
            sigma2[t] = omega + alpha * r_demean[t-1]**2 + beta * sigma2[t-1]
        return 0.5 * np.sum(np.log(sigma2) + r_demean**2 / sigma2)

    try:
        res = minimize(neg_loglik, [omega0, alpha0, beta0],
                       bounds=[(1e-6, None), (0, 0.5), (0, 0.99)],
                       method='L-BFGS-B')
        omega, alpha, beta = res.x
        converged = res.success
    except Exception:
        return {'vol_daily': np.std(r), 'vol_Nday': 0, 'converged': False,
                'error': 'optimization failed'}

    # 向前预测
    n = len(r_demean)
    sigma2 = np.zeros(n)
    sigma2[0] = np.var(r_demean)
    for t in range(1, n):
        sigma2[t] = omega + alpha * r_demean[t-1]**2 + beta * sigma2[t-1]
    sigma_latest = sigma2[-1]

    # 预测 N 天
    predicted_vols = []
    sig2 = sigma_latest
    for _ in range(forecast_days):
        sig2 = omega + (alpha + beta) * sig2
        predicted_vols.append(np.sqrt(sig2))

    vol_daily = predicted_vols[0]
    vol_Nday = vol_daily * np.sqrt(forecast_days)

    return {
        'vol_daily': round(float(vol_daily), 4),
        'vol_Nday': round(float(vol_Nday), 4),
        'params': {'omega': round(float(omega), 8), 'alpha': round(float(alpha), 4),
                   'beta': round(float(beta), 4), 'persistence': round(float(alpha + beta), 4)},
        'converged': converged,
    }


# ============================================================
# 2. 蒙特卡洛路径模拟
# ============================================================
def monte_carlo_sim(price, daily_vol, days=5, n_sim=5000, stop_loss_pct=-8, take_profit_pct=15):
    """模拟 N 条路径，返回触及止损/止盈的概率。
    返回: {stop_prob, target_prob, range_prob, exp_return, worst5_pct, best5_pct}
    """
    if daily_vol <= 0 or price <= 0:
        return {'error': 'invalid input'}

    sl_price = price * (1 + stop_loss_pct / 100)
    tp_price = price * (1 + take_profit_pct / 100)

    hits_sl = 0
    hits_tp = 0
    terminal_prices = []

    for _ in range(n_sim):
        path = price
        hit_sl = False
        hit_tp = False
        for _ in range(days):
            shock = np.random.normal(0, daily_vol * price)
            path += shock
            if path <= sl_price:
                hit_sl = True; break
            if path >= tp_price:
                hit_tp = True; break
        if hit_sl: hits_sl += 1
        elif hit_tp: hits_tp += 1
        terminal_prices.append(path)

    tp = np.array(terminal_prices)
    return {
        'stop_prob': round(hits_sl / n_sim * 100, 1),
        'target_prob': round(hits_tp / n_sim * 100, 1),
        'range_prob': round((1 - (hits_sl + hits_tp) / n_sim) * 100, 1),
        'exp_return': round((np.mean(tp) / price - 1) * 100, 2),
        'worst5_pct': round((np.percentile(tp, 5) / price - 1) * 100, 2),
        'best5_pct': round((np.percentile(tp, 95) / price - 1) * 100, 2),
    }


# ============================================================
# 3. 卡尔曼滤波趋势跟踪
# ============================================================
def kalman_trend(prices):
    """卡尔曼滤波估计真实价格趋势。比 MA 滞后更小。
    返回: {trend, trend_slope, signal, filter_output}
    """
    p = np.asarray(prices, dtype=float)
    p = p[~np.isnan(p)]
    if len(p) < 20:
        return {'error': '数据不足(<20日)', 'trend': p[-1] if len(p) > 0 else 0}

    # 状态: [price, trend_slope]
    # 观测: price only
    n = len(p)

    # 初始状态
    x = np.array([p[0], 0.0])
    P = np.eye(2) * 100

    # 状态转移: local linear trend
    F = np.array([[1, 1], [0, 1]])
    H = np.array([[1, 0]])

    # 噪声协方差
    Q = np.diag([np.var(np.diff(p)) * 0.01 if len(p) > 1 else 0.01, 0.001])
    R = np.array([[np.var(p) * 0.1]])

    states = np.zeros((n, 2))
    for t in range(n):
        # Predict
        x = F @ x
        P = F @ P @ F.T + Q
        # Update
        y = p[t] - H @ x
        S = H @ P @ H.T + R
        K = P @ H.T @ np.linalg.inv(S)
        x = x + K @ y
        P = (np.eye(2) - K @ H) @ P
        states[t] = x

    latest_price = p[-1]
    kalman_price = states[-1, 0]
    slope = states[-1, 1]

    # 信号: 价格在滤波趋势上方且斜率为正
    signal = '🟢看涨' if latest_price > kalman_price and slope > 0 else (
        '🔴看跌' if latest_price < kalman_price and slope < 0 else '⚪中性')

    return {
        'kalman_price': round(float(kalman_price), 2),
        'actual_price': round(float(latest_price), 2),
        'deviation_pct': round((latest_price / kalman_price - 1) * 100, 2),
        'trend_slope': round(float(slope), 4),
        'slope_annualized': round(float(slope * 252), 2),
        'signal': signal,
    }


# ============================================================
# 4. 因子暴露分解
# ============================================================
def factor_decomposition(factors_df, score_dict, top_n=5):
    """将评分分解到因子层面——解释分数从哪来。
    返回: [{factor, contribution_pct, ic, explanation}]
    """
    from quant.score import compute_score as _cs  # for reference

    cols = [c for c in factors_df.columns if c not in ('symbol', 'date', 'close')]
    if len(cols) < 10 or not score_dict:
        return []

    # 利用因子值与IC的加权
    shifts = factors_df.get('close', pd.Series([0] * len(factors_df))).pct_change().shift(-5).values
    ics = {}
    for c in cols:
        fv = factors_df[c].values
        rv = shifts
        mask = ~(np.isnan(fv) | np.isnan(rv) | np.isinf(fv) | np.isinf(rv))
        if mask.sum() > 20:
            ic = np.corrcoef(fv[mask], rv[mask])[0, 1]
            if not np.isnan(ic):
                ics[c] = ic

    # 取最新一期的因子值
    latest = {}
    for c in cols:
        vals = factors_df[c].dropna().values
        latest[c] = vals[-1] if len(vals) > 0 else 0

    # 标准化因子值→贡献
    contributions = {}
    for c, ic in ics.items():
        val = latest.get(c, 0)
        mu = np.nanmean(factors_df[c].values)
        sg = np.nanstd(factors_df[c].values) + 1e-10
        z_score = (val - mu) / sg
        contributions[c] = z_score * ic

    sorted_contrib = sorted(contributions.items(), key=lambda x: -abs(x[1]))
    total = sum(abs(v) for _, v in sorted_contrib[:top_n]) + 1e-10

    result = []
    for factor, contrib in sorted_contrib[:top_n]:
        pct = abs(contrib) / total * 100
        direction = '正向驱动' if contrib > 0 else '负向拖累'
        result.append({
            'factor': factor,
            'contribution_pct': round(pct, 1),
            'direction': direction,
            'ic': round(ics.get(factor, 0), 4),
        })

    return result

# ============================================================
# 5. 协整检验 —— 配对交易分析
# ============================================================
def cointegration_test(prices_a, prices_b):
    """Engle-Granger协整检验+配对信号。"""
    import numpy as np
    import statsmodels.api as sm

    pa = np.asarray(prices_a, float); pb = np.asarray(prices_b, float)
    n = min(len(pa), len(pb)); pa, pb = pa[-n:], pb[-n:]
    if n < 100: return {'error': '数据不足(<100日)'}

    try:
        X = sm.add_constant(pa); model = sm.OLS(pb, X).fit()
        hedge = model.params[1]; spread = pb - hedge * pa

        from statsmodels.tsa.stattools import adfuller
        adf = adfuller(spread, maxlag=int(n**0.25), autolag='AIC')
        coin = adf[1] < 0.05

        s_lag = spread[:-1]; s_diff = np.diff(spread)
        m2 = sm.OLS(s_diff, sm.add_constant(s_lag)).fit()
        hl = -np.log(2) / m2.params[1] if m2.params[1] < 0 else float('inf')
        hl = min(hl, 365*5)  # cap at 5 years

        mu, sg = np.mean(spread), np.std(spread)
        z = (spread[-1] - mu) / sg if sg > 0 else 0

        if coin and abs(z) > 2.0:
            sig = f'做空B做多A(z={z:.1f})' if z > 0 else f'做多B做空A(z={z:.1f})'
        elif coin: sig = f'价差正常(z={z:.1f})'
        else: sig = '非协整'

        return {'cointegrated': coin, 'hedge_ratio': round(float(hedge),4),
                'half_life': round(float(hl),0), 'spread_zscore': round(float(z),2),
                'signal': sig, 'p_value': round(float(adf[1]),4)}
    except Exception as e: return {'error': str(e)[:80]}


# ============================================================
# 6. Beta/Alpha 因子分解
# ============================================================
def factor_beta_alpha(stock_returns, benchmark_returns):
    """分解为Beta系统性+Alpha超额。"""
    import numpy as np
    sr = np.asarray(stock_returns, float); br = np.asarray(benchmark_returns, float)
    n = min(len(sr), len(br)); sr, br = sr[-n:], br[-n:]
    mask = ~(np.isnan(sr)|np.isnan(br)); sr, br = sr[mask], br[mask]
    if len(sr) < 60: return {'error': '数据不足'}

    beta = np.cov(sr, br)[0,1] / np.var(br) if np.var(br) > 0 else 1.0
    resid = sr - beta * br
    alpha_d = np.mean(resid)
    r2 = 1 - np.var(resid) / np.var(sr) if np.var(sr) > 0 else 0
    ir = alpha_d / np.std(resid) * np.sqrt(252) if np.std(resid) > 0 else 0

    return {'beta': round(float(beta),2), 'alpha_daily_pct': round(float(alpha_d)*100,4),
            'alpha_annual_pct': round(float(alpha_d)*25200,2), 'r_squared': round(float(r2),2),
            'information_ratio': round(float(ir),2)}
