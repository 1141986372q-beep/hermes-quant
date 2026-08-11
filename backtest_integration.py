"""
回测集成 v1.0 — 回测结果 → 七维评分权重优化
"""
import json
import os
from datetime import datetime

CACHE_FILE = "F:/Hermes-Projects/quant/data/backtest_cache.json"


def run_backtest_if_needed(force: bool = False) -> dict:
    """运行回测（如果缓存过期或强制）"""
    if not force and os.path.exists(CACHE_FILE):
        mtime = os.path.getmtime(CACHE_FILE)
        age_hours = (datetime.now().timestamp() - mtime) / 3600
        if age_hours < 168:  # 一周内有效
            with open(CACHE_FILE, 'r') as f:
                return json.load(f)
    
    try:
        from quant.backtest_engine import full_backtest, optimize_weights
        from quant.factor_factory import compute_ic
        from quant.data_engine import load_daily
        
        print("🔄 运行回测...")
        results_df = full_backtest(start_date="20240101", hold_days=5)
        
        if results_df.empty:
            return {"error": "回测数据不足"}
        
        # 提取IC结果用于权重优化
        ic_dict = {}
        for _, row in results_df.iterrows():
            ic_dict[row['因子']] = {'IC': row['IC'], 'ICIR': row['ICIR']}
        
        weights = optimize_weights(ic_dict)
        
        cache = {
            "timestamp": datetime.now().isoformat(),
            "n_stocks": len(results_df),
            "top_factors": results_df.head(10)[['因子', 'IC', 'ICIR']].to_dict('records'),
            "optimized_weights": weights,
            "summary": {
                "best_factor": results_df.iloc[0]['因子'],
                "best_IC": round(results_df.iloc[0]['IC'], 4),
                "best_ICIR": round(results_df.iloc[0]['ICIR'], 4),
                "mean_abs_IC": round(results_df['IC'].abs().mean(), 4),
            }
        }
        
        with open(CACHE_FILE, 'w') as f:
            json.dump(cache, f, ensure_ascii=False, indent=2)
        
        return cache
    except Exception as e:
        return {"error": str(e)}


def get_optimized_weights() -> dict:
    """获取优化后的维度权重（无回测数据则返回默认权重）"""
    cache = run_backtest_if_needed()
    
    if "error" not in cache and "optimized_weights" in cache:
        return cache["optimized_weights"]
    
    return {
        "趋势": 0.125, "动量": 0.15, "波动": 0.10,
        "量能": 0.15, "估值": 0.125, "财务": 0.20, "市场": 0.15
    }


def get_factor_ranking() -> list:
    """获取因子IC排名"""
    cache = run_backtest_if_needed()
    if "error" not in cache:
        return cache.get("top_factors", [])
    return []


if __name__ == "__main__":
    result = run_backtest_if_needed(force=True)
    if "error" in result:
        print(f"❌ {result['error']}")
    else:
        print(f"✅ 回测完成")
        print(f"  最优因子: {result['summary']['best_factor']} (IC={result['summary']['best_IC']})")
        print(f"  平均|IC|: {result['summary']['mean_abs_IC']}")
        print(f"  优化权重: {result['optimized_weights']}")
