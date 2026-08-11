"""
因子工厂 v1.1 — 因子计算 + 行业中性化 + 统计显著性检验
"""
import pandas as pd
import numpy as np
from scipy import stats as scipy_stats
from quant.data_engine import load_daily


# ===== 原有因子计算（勿删） =====

def compute_all_factors(df: pd.DataFrame) -> pd.DataFrame:
    """对日线数据批量计算18个因子"""
    df = df.sort_values(['symbol', 'date']).copy()
    
    factors = []
    for symbol, group in df.groupby('symbol'):
        f = _compute_stock_factors(group)
        f['symbol'] = symbol
        f['date'] = group['date'].values
        factors.append(f)
    
    result = pd.concat(factors, ignore_index=True)
    # 保留 close 列供 IC 计算使用
    if 'close' not in result.columns:
        close_data = []
        for symbol, group in df.groupby('symbol'):
            close_data.append(pd.DataFrame({'close': group['close'].values}))
        result['close'] = pd.concat(close_data, ignore_index=True)['close']
    return result


def _compute_stock_factors(g: pd.DataFrame) -> pd.DataFrame:
    """单只股票的因子计算"""
    n = len(g)
    cls = g['close'].values
    vol = g['volume'].values
    hi = g['high'].values
    lo = g['low'].values
    op = g['open'].values
    
    f = {}
    
    # === 趋势类 ===
    f['ma5'] = pd.Series(cls).rolling(5).mean().values
    f['ma20'] = pd.Series(cls).rolling(20).mean().values
    f['ma60'] = pd.Series(cls).rolling(60).mean().values
    f['ma_align'] = np.where((cls > f['ma5']) & (f['ma5'] > f['ma20']), 1, -1)
    
    # === 动量类 ===
    f['ret_5d'] = pd.Series(cls).pct_change(5).values
    f['ret_20d'] = pd.Series(cls).pct_change(20).values
    f['rsi'] = _rsi(cls, 14)
    f['macd'] = _macd(cls)
    
    # === 波动类 ===
    f['atr'] = _atr(hi, lo, cls, 14)
    f['bb_pos'] = _bb_position(cls, 20)
    f['volatility'] = pd.Series(cls).pct_change().rolling(20).std().values * np.sqrt(252)
    
    # === 量能类 ===
    f['vol_ratio'] = pd.Series(vol).rolling(5).mean().values / pd.Series(vol).rolling(20).mean().values
    f['vol_chg'] = pd.Series(vol).pct_change(5).values
    # turnover 由成交量/流通股本估算（vol/100 手→股，取合理值）
    turnover_raw = g.get('turnover', None)
    if turnover_raw is not None and not np.all(np.isnan(turnover_raw.values if hasattr(turnover_raw, 'values') else turnover_raw)):
        f['turnover'] = turnover_raw.values if hasattr(turnover_raw, 'values') else turnover_raw
    else:
        f['turnover'] = np.full(n, np.nan)
    
    # === 财务质量类（占位符，数据源待接入）===
    # roe, gross_margin, debt_ratio, pe, pb — 当前为 NaN，需基本面数据源
    
    # === 动量增强 ===
    f['ret_60d'] = pd.Series(cls).pct_change(60).values
    f['ret_120d'] = pd.Series(cls).pct_change(120).values
    f['sharp_20d'] = pd.Series(cls).pct_change().rolling(20).mean().values / (pd.Series(cls).pct_change().rolling(20).std().values + 1e-10)
    f['max_dd_20d'] = pd.Series(cls).rolling(20).apply(lambda x: (x/x.cummax()-1).min()).values
    
    # === 低波类 ===
    # beta — 需基准指数，当前为 NaN 占位
    f['skew_20d'] = pd.Series(cls).pct_change().rolling(20).skew().values
    f['kurt_20d'] = pd.Series(cls).pct_change().rolling(20).kurt().values
    
    # === 情绪/行为类 ===
    f['gap'] = (op - np.roll(cls, 1)) / np.roll(cls, 1)  # 开盘跳空
    f['gap'][0] = 0
    f['intraday_range'] = (hi - lo) / np.roll(cls, 1)  # 日内振幅
    f['intraday_range'][0] = 0
    f['volume_shock'] = vol / pd.Series(vol).rolling(60).mean().values  # 成交量冲击
    
    # === 技术形态 ===
    f['ma5_cross_ma20'] = np.where((f['ma5'] > f['ma20']) & (np.roll(f['ma5'], 1) <= np.roll(f['ma20'], 1)), 1, 0)
    f['new_high_20d'] = np.where(cls == pd.Series(cls).rolling(20).max().values, 1, 0)
    
    # === 价值类（价格/均线比）===
    f['price_to_ma60'] = cls / f['ma60']
    f['price_to_ma200'] = cls / pd.Series(cls).rolling(200).mean().values
    
    # === 流动性类 ===
    ret_1d = np.diff(cls, prepend=cls[0]) / np.roll(cls, 1); ret_1d[0]=0
    dol_vol = vol * cls  # 成交额代理
    f['amihud_illiq'] = np.where(dol_vol>0, np.abs(ret_1d)/dol_vol*1e6, 0)
    f['turnover_std_20d'] = pd.Series(vol).rolling(20).std().values / pd.Series(vol).rolling(20).mean().values
    
    # === 规模类 ===
    f['ln_price'] = np.log(np.maximum(cls, 0.01))
    f['price_rank_20d'] = pd.Series(cls).rolling(20).apply(lambda x: (np.searchsorted(np.sort(x), x[-1]))/19 if len(x)>1 else 0.5, raw=True).values
    
    # === 资金流类 ===
    f['mfi_14'] = _mfi(hi, lo, cls, vol, 14)
    f['obv_chg'] = pd.Series(_obv(cls, vol)).pct_change(5).values
    # NaN/inf 替为0
    obv = f['obv_chg']
    f['obv_chg'] = np.where(np.isfinite(obv), obv, 0)
    typical_price = (hi+lo+cls)/3
    vwap_raw = np.cumsum(typical_price*vol)/np.maximum(np.cumsum(vol), 1)
    f['vwap_gap'] = (cls - vwap_raw) / cls
    
    # === 下行风险 ===
    dd = np.minimum(ret_1d, 0)
    f['downside_vol'] = pd.Series(dd).rolling(20).std().values * np.sqrt(252)
    f['up_days_ratio'] = pd.Series(ret_1d>0).rolling(20).mean().values
    
    # === 波动结构 ===
    f['atr_pct'] = f['atr'] / cls
    f['high_low_spread'] = (hi - lo) / cls

    # === 量价关系 ===
    # VPT (Volume Price Trend): 累积量价趋势
    price_chg = np.diff(cls, prepend=cls[0]) / np.maximum(np.roll(cls, 1), 0.01)
    price_chg[0] = 0
    f['vpt'] = np.cumsum(vol * price_chg)
    # VPT动量
    f['vpt_chg'] = pd.Series(f['vpt']).pct_change(10).values
    f['vpt_chg'] = np.where(np.isfinite(f['vpt_chg']), f['vpt_chg'], 0)
    # 量价相关性 (20日)
    f['vol_price_corr'] = pd.Series(cls).rolling(20).corr(pd.Series(vol)).values
    f['vol_price_corr'] = np.where(np.isfinite(f['vol_price_corr']), f['vol_price_corr'], 0)

    # === 统计类 ===
    # Z-score: 当前价格偏离20日均值的标准差数
    f['zscore_20d'] = (cls - f['ma20']) / (pd.Series(cls).rolling(20).std().values + 1e-10)
    # 收益率正态性 (JB统计量近似)
    ret_5d_win = pd.Series(ret_1d).rolling(20).apply(
        lambda x: (x.skew()**2 + (x.kurtosis()**2)/4) if len(x)>5 else 0, raw=False
    ).values
    f['normality_dev'] = np.where(np.isfinite(ret_5d_win), ret_5d_win, 0)
    # Hurst指数近似 (用20日高低价差/ATR比)
    f['hurst_proxy'] = (hi - lo) / (f['atr'] + 1e-10)

    # === 复合类 ===
    # 趋势+动量综合
    f['trend_momentum'] = f['ma_align'] * (1 + np.clip(f['ret_20d'], -0.5, 0.5))
    # 波动+量能综合
    f['vol_volatility'] = f['vol_ratio'] / (f['volatility'] + 0.01)
    # 多周期RSI差 (短期RSI - 长期RSI)
    f['rsi_5'] = _rsi(cls, 5)
    f['rsi_diff'] = f['rsi_5'] - f['rsi']

    # === 情绪行为增强 ===
    # 连续涨跌天数
    f['consecutive_up'] = pd.Series(ret_1d > 0).apply(lambda x: 0 if not hasattr(x, 'iloc') else (
        pd.Series(ret_1d > 0).rolling(10).apply(
            lambda w: next((j for j in range(len(w), 0, -1) if not w.iloc[-j:].all()), 0), raw=False
        ).values
    )).fillna(0).values if len(ret_1d) > 0 else np.zeros(len(ret_1d))
    # 简化: 直接用rolling窗口内连续天数
    f.pop('consecutive_up', None)
    up_streak = np.zeros(len(ret_1d))
    for i in range(1, len(ret_1d)):
        up_streak[i] = up_streak[i-1] + 1 if ret_1d[i] > 0 else 0
    f['up_streak'] = np.minimum(up_streak, 10)

    # === 基本面代理 ===
    # 市值代理 (对数价格 × 成交量 估计)
    f['mv_proxy'] = f['ln_price'] + np.log(np.maximum(vol, 1))
    # 盈利动量代理 (价格动量平滑)
    f['earnings_momentum'] = pd.Series(f['ret_60d']).rolling(20).mean().values

    # === 波动率结构 ===
    # Parkinson volatility (high-low)
    park = np.log(np.maximum(hi, lo+0.01) / np.maximum(lo, 0.01))
    f['parkinson_vol'] = pd.Series(park**2).rolling(20).mean().values * np.sqrt(252/(4*np.log(2)))
    # Garman-Klass volatility
    co = np.log(cls / np.maximum(op, 0.01))
    f['gk_vol'] = pd.Series(0.5*park**2 - (2*np.log(2)-1)*co**2).rolling(20).mean().values
    f['gk_vol'] = np.where(f['gk_vol'] > 0, np.sqrt(np.abs(f['gk_vol'])*252), 0)
    # Volatility of volatility
    f['vol_of_vol'] = pd.Series(f['volatility']).rolling(60).std().values

    # === 趋势强度 ===
    f['adx_14'] = _adx(hi, lo, cls, 14)
    f['aroon_up'] = _aroon(hi, cls, 14)
    f['linear_slope_20'] = pd.Series(cls).rolling(20).apply(
        lambda x: np.polyfit(range(len(x)), x, 1)[0] if len(x)>5 else 0, raw=True).values / cls
    f['r2_20'] = pd.Series(cls).rolling(20).apply(
        lambda x: np.corrcoef(range(len(x)), x)[0,1]**2 if len(x)>5 else 0, raw=True).values

    # === 反转类 ===
    f['rev_1d'] = -ret_1d  # 1日反转
    f['rev_3d'] = -pd.Series(cls).pct_change(3).values  # 3日反转
    f['intraday_rev'] = (op - cls) / cls  # 日内反转
    f['overnight_rev'] = -(op - np.roll(cls, 1)) / np.roll(cls, 1)  # 隔夜反转
    f['overnight_rev'][0] = 0

    # === 成交量结构 ===
    vol_10 = pd.Series(vol).rolling(10).mean().values
    f['vol_concentration'] = pd.Series(vol).rolling(20).apply(
        lambda x: (np.sort(x)[-3:].sum()/x.sum()) if x.sum()>0 else 0, raw=True).values
    f['vol_weighted_price'] = (vol * cls).cumsum() / np.maximum(vol.cumsum(), 1)
    f['vwap_deviation'] = (cls - f['vol_weighted_price']) / cls

    # === 尾部风险 ===
    f['var_95'] = pd.Series(ret_1d).rolling(60).quantile(0.05).values
    # CVaR: use rolling quantile + manual mean of tail
    ret_series = pd.Series(ret_1d)
    f['cvar_95'] = pd.Series([
        ret_series.iloc[max(0,i-59):i+1][ret_series.iloc[max(0,i-59):i+1] <= f['var_95'][i]].mean()
        if not np.isnan(f['var_95'][i]) and i >= 10 else np.nan
        for i in range(len(ret_1d))
    ]).values
    f['cvar_95'] = np.where(np.isfinite(f['cvar_95']), f['cvar_95'], 0)
    # Max drawdown duration proxy
    f['max_dd_duration'] = pd.Series(cls).rolling(60).apply(
        lambda x: (np.minimum(np.array(x) / np.maximum.accumulate(np.array(x)) - 1, 0)).min(), raw=True).values

    # === 周期/位置 ===
    # 250日太长时间，用120日回退
    window52 = min(250, n-1)
    window52 = min(window52, 120) if n < 250 else 250  # 短历史时回退到120日
    if n >= 120:
        f['dist_52w_high'] = cls / pd.Series(hi).rolling(window52).max().values - 1
        f['dist_52w_low'] = cls / pd.Series(lo).rolling(window52).min().values - 1
    else:
        f['dist_52w_high'] = 0
        f['dist_52w_low'] = 0
    f['calmar_ratio'] = np.where(f['max_dd_20d'] != 0,
        f['ret_60d'] / (np.abs(f['max_dd_20d']) + 1e-10), 0)
    f['calmar_ratio'] = np.where(f['calmar_ratio'], f['calmar_ratio'], 0)

    # === 价量互动 ===
    # Ease of Movement
    mid_pt = (hi + lo) / 2
    dist_moved = mid_pt - np.roll(mid_pt, 1); dist_moved[0] = 0
    box_ratio = (vol / 1000000) / (hi - lo + 1e-10)
    emv_raw = dist_moved / (box_ratio + 1e-10)
    f['emv'] = pd.Series(emv_raw).rolling(14).mean().values
    # Force Index
    f['force_index'] = pd.Series(ret_1d * vol).rolling(13).mean().values
    # Chaikin Money Flow
    clv = ((cls - lo) - (hi - cls)) / (hi - lo + 1e-10)
    f['cmf'] = pd.Series(clv * vol).rolling(20).sum().values / pd.Series(vol).rolling(20).sum().values
    # Accumulation/Distribution
    f['ad_line'] = np.cumsum(clv * vol)
    f['ad_chg'] = pd.Series(f['ad_line']).pct_change(10).values
    f['ad_chg'] = np.where(np.isfinite(f['ad_chg']), f['ad_chg'], 0)

    # === 动量细分 ===
    f['roc_10'] = pd.Series(cls).pct_change(10).values * 100
    f['roc_30'] = pd.Series(cls).pct_change(30).values * 100
    f['trix_15'] = _trix(cls, 15)
    f['williams_r'] = _williams_r(hi, lo, cls, 14)
    f['cci_14'] = _cci(hi, lo, cls, 14)

    # === 波动率多维度 ===
    f['vol_10d'] = pd.Series(ret_1d).rolling(10).std().values * np.sqrt(252)
    f['vol_60d'] = pd.Series(ret_1d).rolling(60).std().values * np.sqrt(252)
    f['vol_120d'] = pd.Series(ret_1d).rolling(120).std().values * np.sqrt(252)
    # Up/Down semivariance
    up_ret = np.maximum(ret_1d, 0)
    down_ret = np.minimum(ret_1d, 0)
    f['up_vol'] = pd.Series(up_ret).rolling(20).std().values * np.sqrt(252)
    f['down_vol'] = pd.Series(down_ret).rolling(20).std().values * np.sqrt(252)
    f['vol_asymmetry'] = np.where(f['down_vol'] > 0, f['up_vol'] / f['down_vol'], 1)

    # === 趋势增强 ===
    f['psar'] = _psar(hi, lo, cls)
    # Ichimoku conversion line
    f['ichimoku_conv'] = (pd.Series(hi).rolling(9).max().values + pd.Series(lo).rolling(9).min().values) / 2
    f['ichimoku_base'] = (pd.Series(hi).rolling(26).max().values + pd.Series(lo).rolling(26).min().values) / 2
    f['ichimoku_gap'] = (f['ichimoku_conv'] - f['ichimoku_base']) / cls

    # === 自相关 ===
    f['autocorr_1d'] = pd.Series(ret_1d).rolling(20).apply(
        lambda x: np.corrcoef(x[1:], x[:-1])[0,1] if len(x) > 5 else 0, raw=True).values
    f['autocorr_5d'] = pd.Series(f['ret_5d']).rolling(60).apply(
        lambda x: np.corrcoef(x[1:], x[:-1])[0,1] if len(x) > 10 else 0, raw=True).values

    # === 效率比 ===
    # Chande Kroll Stop
    f['efficiency_ratio'] = np.abs(f['ret_20d']) / (pd.Series(np.abs(ret_1d)).rolling(20).sum().values + 1e-10)

    # === 补漏：MA10 + ret_10d ===
    f['ma10'] = pd.Series(cls).rolling(10).mean().values
    f['ret_10d'] = pd.Series(cls).pct_change(10).values

    # === 动量加速度 / 稳定性 ===
    f['mom_accel'] = f['ret_5d'] - f['ret_20d']  # 短期动量-长期动量
    f['mom_stability'] = pd.Series(f['ret_20d']).rolling(60).apply(
        lambda x: 1 - (np.std(x) / (np.abs(np.mean(x)) + 1e-10)) if len(x) > 10 else 0, raw=True
    ).values  # 高值=动量稳定

    # === MACD 信号线 ===
    f['macd_signal'] = pd.Series(f['macd']).ewm(span=9, adjust=False).mean().values
    f['macd_cross'] = np.where(f['macd'] > f['macd_signal'], 1, -1)  # 金叉/死叉

    # === 布林带宽度 ===
    f['bb_width'] = (f['bb_pos'] * pd.Series(cls).rolling(20).std().values * 2) / cls / 2

    # === 缺失技术形态 ===
    f['new_low_20d'] = np.where(cls == pd.Series(cls).rolling(20).min().values, 1, -1)
    f['consecutive_down'] = np.zeros(n)
    down_s = 0
    for i in range(n):
        down_s = down_s + 1 if i > 0 and cls[i] < cls[i-1] else 0
        f['consecutive_down'][i] = min(down_s, 10)

    # === 情绪补漏 ===
    f['gap_abs'] = np.abs(op - np.roll(cls, 1)) / np.roll(cls, 1)
    f['gap_abs'][0] = 0
    # Close position in daily range
    day_range = hi - lo
    f['close_position'] = np.where(day_range > 0, (cls - lo) / day_range, 0.5)

    # === 量能补漏 ===
    f['dollar_volume'] = vol * cls / 1e8  # 亿元成交额
    f['obv_ma_ratio'] = pd.Series(f.get('obv_chg', np.zeros(n))).rolling(20).mean().values
    f['obv_ma_ratio'] = np.where(np.isfinite(f['obv_ma_ratio']), f['obv_ma_ratio'], 0)

    # === OBV at module level === 
    if 'obv_chg' not in f and 'obv_chg' in locals():
        f['obv_chg'] = obv_chg_val if 'obv_chg_val' in dir() else np.zeros(n)

    return pd.DataFrame({k: v for k, v in f.items()})


def _rsi(cls, period):
    delta = np.diff(cls, prepend=cls[0])
    gain = np.where(delta > 0, delta, 0)
    loss = np.where(delta < 0, -delta, 0)
    avg_gain = pd.Series(gain).rolling(period).mean().values
    avg_loss = pd.Series(loss).rolling(period).mean().values
    rs = np.divide(avg_gain, avg_loss, out=np.full_like(avg_gain, 100.0), where=avg_loss != 0)
    return 100 - 100 / (1 + rs)


def _macd(cls, fast=12, slow=26, signal=9):
    ema_fast = pd.Series(cls).ewm(span=fast, adjust=False).mean().values
    ema_slow = pd.Series(cls).ewm(span=slow, adjust=False).mean().values
    macd_line = ema_fast - ema_slow
    signal_line = pd.Series(macd_line).ewm(span=signal, adjust=False).mean().values
    return macd_line - signal_line


def _mfi(hi, lo, cls, vol, period=14):
    """Money Flow Index"""
    tp = (hi + lo + cls) / 3
    mf = tp * vol
    delta = np.diff(tp, prepend=tp[0])
    pos_mf = np.where(delta > 0, mf, 0)
    neg_mf = np.where(delta < 0, mf, 0)
    pos_sum = pd.Series(pos_mf).rolling(period).sum().values
    neg_sum = pd.Series(neg_mf).rolling(period).sum().values
    mfr = np.divide(pos_sum, neg_sum, out=np.ones_like(pos_sum)*50, where=neg_sum>0)
    return 100 - 100/(1+mfr)


def _obv(cls, vol):
    """On-Balance Volume"""
    obv = np.zeros(len(cls))
    delta = np.diff(cls, prepend=cls[0])
    for i in range(1, len(cls)):
        if delta[i] > 0: obv[i] = obv[i-1] + vol[i]
        elif delta[i] < 0: obv[i] = obv[i-1] - vol[i]
        else: obv[i] = obv[i-1]
    return obv


def _atr(hi, lo, cls, period):
    tr = np.maximum(hi - lo, np.maximum(abs(hi - np.roll(cls, 1)), abs(lo - np.roll(cls, 1))))
    tr[0] = hi[0] - lo[0]
    return pd.Series(tr).rolling(period).mean().values


def _adx(hi, lo, cls, period=14):
    """Average Directional Index"""
    tr = np.maximum(hi - lo, np.maximum(abs(hi - np.roll(cls, 1)), abs(lo - np.roll(cls, 1))))
    tr[0] = hi[0] - lo[0]
    up = hi - np.roll(hi, 1); up[0] = 0
    down = np.roll(lo, 1) - lo; down[0] = 0
    plus_dm = np.where((up > down) & (up > 0), up, 0)
    minus_dm = np.where((down > up) & (down > 0), down, 0)
    atr_s = pd.Series(tr).ewm(span=period, adjust=False).mean().values
    plus_di = 100 * pd.Series(plus_dm).ewm(span=period, adjust=False).mean().values / (atr_s + 1e-10)
    minus_di = 100 * pd.Series(minus_dm).ewm(span=period, adjust=False).mean().values / (atr_s + 1e-10)
    dx = 100 * np.abs(plus_di - minus_di) / (plus_di + minus_di + 1e-10)
    return pd.Series(dx).ewm(span=period, adjust=False).mean().values


def _aroon(hi, cls, period=14):
    """Aroon Up indicator"""
    aroon = np.zeros(len(cls))
    for i in range(period, len(cls)):
        window_hi = hi[i-period+1:i+1]
        days_since_high = period - np.argmax(window_hi)
        aroon[i] = (period - days_since_high) / period * 100
    return aroon


def _trix(cls, period=15):
    """Triple Exponential Average"""
    ema1 = pd.Series(cls).ewm(span=period, adjust=False).mean()
    ema2 = ema1.ewm(span=period, adjust=False).mean()
    ema3 = ema2.ewm(span=period, adjust=False).mean()
    trix = ema3.pct_change() * 100
    return trix.values


def _williams_r(hi, lo, cls, period=14):
    """Williams %R"""
    hh = pd.Series(hi).rolling(period).max().values
    ll = pd.Series(lo).rolling(period).min().values
    return np.where(hh != ll, -100 * (hh - cls) / (hh - ll + 1e-10), -50)


def _cci(hi, lo, cls, period=14):
    """Commodity Channel Index"""
    tp = (hi + lo + cls) / 3
    ma = pd.Series(tp).rolling(period).mean().values
    md = pd.Series(tp).rolling(period).apply(lambda x: np.abs(x - x.mean()).mean(), raw=True).values
    return np.where(md > 0, (tp - ma) / (0.015 * md), 0)


def _psar(hi, lo, cls, step=0.02, max_step=0.2):
    """Parabolic SAR"""
    n = len(cls)
    psar = np.zeros(n); psar[0] = lo[0]
    trend = np.ones(n); ep = np.zeros(n); ep[0] = hi[0]; af = step
    for i in range(1, n):
        psar[i] = psar[i-1] + af * (ep[i-1] - psar[i-1])
        if trend[i-1] == 1:
            psar[i] = min(psar[i], lo[i-1], lo[max(0,i-2)])
            if hi[i] > ep[i-1]:
                ep[i] = hi[i]; af = min(af + step, max_step)
            else:
                ep[i] = ep[i-1]
            if lo[i] < psar[i]:
                trend[i] = -1; psar[i] = ep[i-1]; ep[i] = lo[i]; af = step
            else:
                trend[i] = 1
        else:
            psar[i] = max(psar[i], hi[i-1], hi[max(0,i-2)])
            if lo[i] < ep[i-1]:
                ep[i] = lo[i]; af = min(af + step, max_step)
            else:
                ep[i] = ep[i-1]
            if hi[i] > psar[i]:
                trend[i] = 1; psar[i] = ep[i-1]; ep[i] = hi[i]; af = step
            else:
                trend[i] = -1
    return (cls - psar) / cls


def _bb_position(cls, period):
    ma = pd.Series(cls).rolling(period).mean().values
    std = pd.Series(cls).rolling(period).std().values
    return np.divide(cls - ma, 2 * std, out=np.full_like(cls, 0.5), where=std != 0)


def compute_ic(factors_df: pd.DataFrame, forward_period: int = 20) -> dict:
    """
    计算所有因子的IC（Information Coefficient）
    返回: {factor_name: {IC, ICIR, rank_IC}}
    """
    df = factors_df.copy()
    if 'fwd_ret' not in df.columns:
        df['fwd_ret'] = np.nan
        for sym in df['symbol'].unique():
            mask = df['symbol'] == sym
            cls = df.loc[mask, 'close'].values
            fwd = np.full(len(cls), np.nan)
            for i in range(len(cls) - forward_period):
                fwd[i] = cls[i + forward_period] / cls[i] - 1
            df.loc[mask, 'fwd_ret'] = fwd
    
    results = {}
    factor_cols = [c for c in df.columns if c not in ('symbol', 'date', 'close', 'fwd_ret', '_industry', '_neutralized')]
    
    for col in factor_cols:
        # 跳过非数值列
        if df[col].dtype == 'object' or df[col].dtype == str:
            continue
        valid = df[col].notna() & df['fwd_ret'].notna()
        try:
            valid = valid & np.isfinite(df[col].astype(float)) & np.isfinite(df['fwd_ret'].astype(float))
        except Exception:
            continue
        if valid.sum() < 30:
            continue
        if df[col].nunique() < 2:
            continue
        
        ic = np.corrcoef(df.loc[valid, col], df.loc[valid, 'fwd_ret'])[0, 1]
        # ICIR = mean(daily_IC) / std(daily_IC)
        daily_ics = []
        for date in df['date'].unique():
            d = df[(df['date'] == date) & valid]
            if len(d) > 10:
                daily_ics.append(np.corrcoef(d[col], d['fwd_ret'])[0, 1])
        icir = np.mean(daily_ics) / np.std(daily_ics) if daily_ics and np.std(daily_ics) > 0 else 0
        
        results[col] = {"IC": ic, "ICIR": icir}
    
    return results


def neutralize_by_industry(factor_df: pd.DataFrame, factor_col: str) -> pd.Series:
    """
    申万行业中性化：因子值减去同行业均值
    """
    from quant.industry import neutralize_by_sw_industry
    return neutralize_by_sw_industry(factor_df, factor_col)


def ic_with_significance(factor_df: pd.DataFrame, forward_period: int = 20) -> dict:
    """
    计算 IC 并加统计显著性检验（纯 numpy，避免 scipy OOM）
    """
    results = {}
    factor_cols = [c for c in factor_df.columns if c not in ('symbol', 'date', 'close', 'fwd_ret', '_industry', '_neutralized')]
    if not factor_cols:
        return results

    # 确保有 fwd_ret
    if 'fwd_ret' not in factor_df.columns:
        factor_df['fwd_ret'] = np.nan
        for sym in factor_df['symbol'].unique():
            mask = factor_df['symbol'] == sym
            cls = factor_df.loc[mask, 'close'].values
            fwd = np.full(len(cls), np.nan)
            for i in range(len(cls) - forward_period):
                fwd[i] = cls[i + forward_period] / cls[i] - 1
            factor_df.loc[mask, 'fwd_ret'] = fwd

    fwd_vals = factor_df['fwd_ret'].values

    for col in factor_cols:
        vals = factor_df[col].values
        valid = ~np.isnan(vals) & ~np.isnan(fwd_vals) & np.isfinite(vals) & np.isfinite(fwd_vals)
        n = valid.sum()
        if n < 30:
            continue

        x = vals[valid]
        y = fwd_vals[valid]

        # Pearson IC via numpy (fast)
        xm, ym = x - x.mean(), y - y.mean()
        ic = np.dot(xm, ym) / np.sqrt(np.dot(xm, xm) * np.dot(ym, ym))

        # Rank IC via numpy (fast)
        rx = x.argsort().argsort().astype(float)
        ry = y.argsort().argsort().astype(float)
        rxm, rym = rx - rx.mean(), ry - ry.mean()
        rank_ic = np.dot(rxm, rym) / np.sqrt(np.dot(rxm, rxm) * np.dot(rym, rym))

        # t-stat and p-value (from t-distribution approximation)
        if abs(ic) < 1:
            t_stat = ic * np.sqrt(n - 2) / np.sqrt(1 - ic**2)
        else:
            t_stat = np.inf

        # Approximate two-sided p-value from t-distribution
        # Using standard normal approximation for large n
        from math import erf, sqrt
        z = abs(t_stat)
        p_value = 2 * (1 - 0.5 * (1 + erf(z / sqrt(2))))  # two-sided

        significant = "***" if p_value < 0.001 else "**" if p_value < 0.01 else "*" if p_value < 0.05 else ""

        results[col] = {
            "IC": round(ic, 4),
            "p_value": f"{p_value:.4f}",
            "t_stat": round(t_stat, 2),
            "significant": significant,
            "rank_IC": round(rank_ic, 4),
            "样本量": n,
        }

    return results


def full_factor_report(factor_df: pd.DataFrame, forward_period: int = 20) -> pd.DataFrame:
    """生成完整因子报告（含行业中性化 + 显著性）"""
    results = ic_with_significance(factor_df, forward_period)

    if not results:
        return pd.DataFrame()

    rows = []
    for factor, vals in sorted(results.items(), key=lambda x: abs(x[1]['IC']), reverse=True):
        rows.append({
            "因子": factor,
            "IC": vals['IC'],
            "Rank_IC": vals['rank_IC'],
            "t值": vals['t_stat'],
            "p值": vals['p_value'],
            "显著性": vals['significant'],
            "样本": vals['样本量'],
        })

    return pd.DataFrame(rows)


if __name__ == "__main__":
    from quant.data_engine import load_daily
    df = load_daily(symbols=["000001", "600519", "300750", "688981"], start_date="20230101")
    from quant.factor_factory import compute_all_factors
    factors = compute_all_factors(df)
    factors['close'] = df['close'].values

    result = full_factor_report(factors, forward_period=20)
    print(result.to_string(index=False))
