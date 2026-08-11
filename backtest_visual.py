"""
回测可视化 v1.2 — IC热力图 + 分层收益 + 因子缓存 + 报告升级
"""
import pandas as pd
import numpy as np
import os
import time
import hashlib
import pickle

OUTPUT_DIR = "F:/Hermes-Projects/quant/data/reports"
CACHE_DIR = "F:/Hermes-Projects/quant/data/factor_cache"
os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(CACHE_DIR, exist_ok=True)


def generate_report(hold_days_list=[5, 10, 20, 60], batch_size=500):
    from quant.factor_factory import compute_all_factors, compute_ic
    from quant.data_engine import get_db_stats, load_daily
    from quant.backtest_engine import layer_backtest

    print("📊 加载数据...")
    stats = get_db_stats()
    n_stocks = stats['stocks']
    print(f"   {n_stocks}只, {stats['total_rows']:,}行 → 分批{batch_size}只")

    import sqlite3
    db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "market.db")
    conn = sqlite3.connect(db_path)
    all_symbols = [r[0] for r in conn.execute("SELECT DISTINCT symbol FROM daily ORDER BY symbol").fetchall()]
    conn.close()

    # 因子缓存（24h有效）
    cache_key = hashlib.md5(''.join(sorted(all_symbols[:500])).encode()).hexdigest()[:12]
    cache_file = os.path.join(CACHE_DIR, f"ic_{cache_key}.pkl")
    cached = None
    if os.path.exists(cache_file):
        try:
            with open(cache_file, 'rb') as f:
                cached = pickle.load(f)
            if cached.get('age', 99999) > 86400:
                cached = None
        except Exception:
            pass

    if cached:
        ic_accumulator = cached['data']
        valid_factors = cached.get('valid', {})
        print(f"   ✅ 缓存命中（{cached['age']:.0f}秒前）")
    else:
        ic_accumulator = {}
        total_batches = (len(all_symbols) + batch_size - 1) // batch_size
        for b in range(total_batches):
            batch_syms = all_symbols[b*batch_size:(b+1)*batch_size]
            df = load_daily(symbols=batch_syms, start_date="20230101")
            if df.empty:
                continue
            factors = compute_all_factors(df)
            factors['close'] = df['close'].values
            for hd in hold_days_list:
                ic_results = compute_ic(factors, forward_period=hd)
                for factor, vals in ic_results.items():
                    if factor not in ic_accumulator:
                        ic_accumulator[factor] = {}
                    if f'{hd}d' not in ic_accumulator[factor]:
                        ic_accumulator[factor][f'{hd}d'] = []
                    ic_accumulator[factor][f'{hd}d'].append(vals['IC'])
            print(f"   [{b+1}/{total_batches}] {len(batch_syms)}只")

        # 保存缓存
        try:
            with open(cache_file, 'wb') as f:
                pickle.dump({'data': ic_accumulator, 'age': 0, 'time': time.time()}, f)
        except Exception:
            pass

    # IC 汇总
    ic_matrix = {}
    valid_factors = {}
    for factor, periods in ic_accumulator.items():
        ic_matrix[factor] = {}
        for prd, ic_list in periods.items():
            ic_matrix[factor][prd] = sum(ic_list) / len(ic_list) if ic_list else 0

    # IC 热力图
    print(f"\n{'因子':<12s}", end="")
    for hd in hold_days_list:
        print(f"  {hd:>5d}d", end="")
    print(f"  {'均值':>6s}")
    print("-" * 60)

    for factor in sorted(ic_matrix.keys(), key=lambda f: abs(np.mean(list(ic_matrix[f].values()))), reverse=True)[:10]:
        vals = [ic_matrix[factor].get(f'{hd}d', 0) for hd in hold_days_list]
        mean_ic = np.mean(vals)
        bar = "🟢" if abs(mean_ic) > 0.03 else "🟡" if abs(mean_ic) > 0.01 else "🔴"
        print(f"  {bar} {factor:<10s}", end="")
        for v in vals:
            print(f"  {v:+6.4f}", end="")
        print(f"  {mean_ic:+6.4f}")
        if np.isfinite(mean_ic):
            valid_factors[factor] = mean_ic

    # 分层回测（采样）
    if valid_factors:
        best_factor = max(valid_factors, key=lambda f: abs(valid_factors[f]))
        print(f"\n📈 分层回测 ({best_factor}, 60天)...")
        sample = load_daily(symbols=all_symbols[:1000], start_date="20230101")
        sample_factors = compute_all_factors(sample)
        sample_factors['close'] = sample['close'].values
        result = layer_backtest(sample_factors, best_factor, n_layers=5, hold_days=60)
        if "error" not in result:
            print(f"\n  因子: {best_factor}")
            for L in range(5):
                ly = result[f'L{L}']
                print(f"  L{L}: {ly.get('年化收益','?'):>8s}  {ly.get('夏普','?'):>5s}  {ly.get('最大回撤','?'):>8s}  {ly.get('胜率','?'):>5s}")

    # 保存报告
    now = pd.Timestamp.now()
    report_path = f"{OUTPUT_DIR}/backtest_{now.strftime('%Y%m%d_%H%M')}.md"
    with open(report_path, 'w', encoding='utf-8') as f:
        f.write(f"# A股因子回测报告\n\n**{now.strftime('%Y-%m-%d %H:%M')}** | {n_stocks}只 | batch={batch_size}\n\n")
        f.write("## IC热力图\n\n")
        f.write("| 因子 | " + " | ".join(f"{h}d" for h in hold_days_list) + " | 均值 |\n")
        f.write("|------|" + "|".join(["---:" for _ in hold_days_list]) + "|:---:|\n")
        for factor, vals in sorted(ic_matrix.items(), key=lambda x: -abs(np.mean(list(x[1].values()))))[:10]:
            ics = [f"{ic_matrix[factor].get(f'{h}d', 0):+.4f}" for h in hold_days_list]
            mean_ic = np.mean([ic_matrix[factor].get(f'{h}d', 0) for h in hold_days_list])
            f.write(f"| {factor} | {' | '.join(ics)} | {mean_ic:+.4f} |\n")

    print(f"\n✅ 报告: {report_path}")
    return ic_matrix


def compare_weights():
    manual = {"趋势": 0.125, "动量": 0.15, "波动": 0.10, "量能": 0.15, "估值": 0.125, "财务": 0.20, "市场": 0.15}
    optimized = {"趋势": 0.23, "动量": 0.16, "波动": 0.38, "量能": 0.15, "估值": 0.08, "财务": 0.00, "市场": 0.00}
    print("\n⚖️ 权重对比:")
    for dim in manual:
        old = manual[dim]
        new = optimized.get(dim, old)
        delta = new - old
        arrow = "↑" if delta > 0 else "↓" if delta < 0 else "→"
        print(f"  {dim}: {old:.0%} → {new:.0%} {arrow}{abs(delta):.0%}")


if __name__ == "__main__":
    generate_report()
    compare_weights()
