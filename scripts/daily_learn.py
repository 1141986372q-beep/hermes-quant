"""
每日学习聚合脚本 — 15:05 数据更新后自动执行

把 adaptation.py 的 3 个定时学习机制统一接线:
  1. check_ic_update()   — 每周检查因子IC权重更新 (轻量, 每次跑)
  2. refit_xgboost()     — 每7天重训XGBoost涨跌分类器 (中等, 内部有时间保护)
  3. optimize_weights()  — 每周日网格搜索最优评分权重 (重, 只在周日跑)

用法: python quant/scripts/daily_learn.py
"""
import os, sys, time

# 路径定位: 兼容项目内 + hermes/scripts 两种部署
_here = os.path.dirname(os.path.abspath(__file__))
_parent = os.path.basename(os.path.dirname(_here))
if _parent == 'quant':
    PROJECT_ROOT = os.path.dirname(os.path.dirname(_here))
elif 'Hermes-Projects' in _here:
    PROJECT_ROOT = _here.split('Hermes-Projects')[0] + 'Hermes-Projects'
else:
    PROJECT_ROOT = os.environ.get('QUANT_ROOT', 'F:/Hermes-Projects')
sys.path.insert(0, PROJECT_ROOT)

from datetime import datetime
from quant.adaptation import check_ic_update, refit_xgboost, optimize_weights, load_adaptation


def main():
    now = datetime.now()
    print(f'[{now.strftime("%Y-%m-%d %H:%M:%S")}] 每日学习开始')
    t0 = time.time()
    results = {}

    # 1. IC 权重更新 (每周一次, 函数内部判断)
    try:
        if check_ic_update():
            results['ic_update'] = '✅ 触发(距上次≥7天)'
        else:
            results['ic_update'] = '⏭️ 未到周期(7天内已更新)'
    except Exception as e:
        results['ic_update'] = f'❌ {e}'

    # 2. XGBoost 重训 (每7天, 函数内部有 retrain_every_days 保护)
    try:
        r = refit_xgboost()
        if r.get('status') == 'skipped':
            results['xgb_refit'] = f'⏭️ {r["reason"]}'
        elif 'error' in r:
            results['xgb_refit'] = f'❌ {r["error"]}'
        else:
            results['xgb_refit'] = f'✅ {r.get("message", "重训完成")}'
    except Exception as e:
        results['xgb_refit'] = f'❌ {e}'

    # 3. 权重网格优化 (只在周日跑, 重任务)
    if now.weekday() == 6:  # 周日
        print('  ⚙️ 周日触发权重网格优化 (150股×200次, 约10分钟)...')
        try:
            w = optimize_weights(n_samples=150, n_trials=200)
            results['weights'] = f'✅ 完成: {w.get("best_weights", {})}'
        except Exception as e:
            results['weights'] = f'❌ {e}'
    else:
        results['weights'] = '⏭️ 非周日, 跳过网格优化'

    elapsed = time.time() - t0
    print(f'[{datetime.now().strftime("%H:%M:%S")}] 每日学习完成 ({elapsed:.0f}s)')
    print(f'  IC更新: {results.get("ic_update")}')
    print(f'  XGBoost: {results.get("xgb_refit")}')
    print(f'  权重优化: {results.get("weights")}')

    # 汇总状态
    state = load_adaptation()
    print(f'  状态: 胜率{state.get("rolling_win_rate", 0):.0%}, '
          f'IC更新={state.get("last_ic_update", "无")}, '
          f'XGB重训={state.get("last_xgb_refit", "无")}')
    return results


if __name__ == '__main__':
    main()
