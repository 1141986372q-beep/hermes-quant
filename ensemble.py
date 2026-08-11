"""
模型集成 v1 — XGBoost + LightGBM 投票预测
"""
import numpy as np
import pandas as pd


def ensemble_forecast(df: pd.DataFrame, days_ahead: int = 5) -> dict:
    """XGBoost + LightGBM 加权投票"""
    results = {}

    # 1. XGBoost
    try:
        from quant.predict import xgboost_forecast
        xgb = xgboost_forecast(df, days_ahead)
        if 'predictions' in xgb:
            results['xgboost'] = xgb
    except Exception as e:
        results['xgboost_error'] = str(e)[:80]

    # 2. LightGBM
    try:
        import lightgbm as lgb
        from quant.factor_factory import compute_all_factors

        cls = df['close'].values
        if len(cls) >= 120:
            df_sym = df.copy()
            df_sym['symbol'] = 'TEMP'
            factors = compute_all_factors(df_sym)
            skip = ['symbol', 'date', 'roe', 'gross_margin', 'debt_ratio', 'pe', 'pb', 'beta']
            factor_names = [c for c in factors.columns if c not in skip and factors[c].notna().sum() > 30]
            F = factors[factor_names].values.astype(float)
            F = np.where(np.isnan(F), np.nanmedian(F, axis=0), F)

            lgb_preds = []
            for h in range(1, days_ahead + 1):
                y = np.full(len(cls), np.nan)
                for i in range(len(cls) - h):
                    y[i] = (cls[i + h] / cls[i] - 1) * 100
                valid = ~np.isnan(y)
                if valid.sum() < 60:
                    continue
                split = int(valid.sum() * 0.8)
                X_train, y_train = F[valid][:split], y[valid][:split]
                model = lgb.LGBMRegressor(n_estimators=100, max_depth=4, learning_rate=0.05,
                                          subsample=0.8, random_state=42, verbose=-1)
                model.fit(X_train, y_train)
                pred = float(model.predict(F[-1:])[0])
                lgb_preds.append({
                    'day': h,
                    'prediction': round(cls[-1] * (1 + pred / 100), 2),
                    'change': f'{pred:+.1f}%'
                })
            results['lightgbm'] = {
                'current': round(cls[-1], 2),
                'predictions': lgb_preds,
                'method': 'LightGBM',
            }
    except ImportError:
        results['lightgbm_error'] = 'LightGBM未安装'
    except Exception as e:
        results['lightgbm_error'] = str(e)[:80]

    # 3. 投票合并
    xgb_preds = results.get('xgboost', {}).get('predictions', [])
    lgb_preds = results.get('lightgbm', {}).get('predictions', [])

    if xgb_preds and lgb_preds:
        ensemble_preds = []
        for xp, lp in zip(xgb_preds, lgb_preds):
            avg_price = round((xp['prediction'] + lp['prediction']) / 2, 2)
            avg_chg = round((float(xp['change'].rstrip('%')) + float(lp['change'].rstrip('%'))) / 2, 1)
            ensemble_preds.append({
                'day': xp['day'],
                'prediction': avg_price,
                'change': f'{avg_chg:+.1f}%',
                'xgb': xp['prediction'],
                'lgb': lp['prediction'],
            })
        results['ensemble'] = {
            'current': round(cls[-1], 2),
            'predictions': ensemble_preds,
            'method': 'XGBoost+LightGBM投票',
        }
    elif xgb_preds:
        results['ensemble'] = results['xgboost']
    elif lgb_preds:
        results['ensemble'] = results['lightgbm']

    return results


def forecast(symbol: str = None, days: int = 5, df: pd.DataFrame = None) -> dict:
    """统一预测入口（优先集成模型）"""
    if df is None and symbol:
        from quant.data_engine import load_daily
        df = load_daily(symbols=[symbol], start_date='20230101')
    if df is None or df.empty:
        return {'error': '无数据'}

    result = ensemble_forecast(df, days)
    if 'ensemble' in result:
        return result['ensemble']
    return {'error': '所有模型失败', 'details': result}
