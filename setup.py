"""
量化分析+模拟交易系统 — 部署脚本
运行: python setup.py
"""
import os, sys

print("=" * 55)
print("  量化分析+模拟交易系统 部署")
print("=" * 55)

# 1. 检查 Python 版本
v = sys.version_info
print(f"\n1. Python {v.major}.{v.minor}.{v.micro} — {'✅' if v >= (3,10) else '❌ 需要≥3.10'}")

# 2. 安装依赖
print("\n2. 安装依赖...")
os.system(f"{sys.executable} -m pip install -r requirements.txt -q")

# 3. 初始化数据库
print("\n3. 初始化数据库...")
try:
    from quant.data_engine import init_db
    init_db()
    print("   ✅ 数据库表已创建")
except Exception as e:
    print(f"   ⚠️ {e}")

# 4. 创建目录
for d in ['data/paper_trading', 'data/factor_cache', 'cache']:
    os.makedirs(d, exist_ok=True)

# 5. 下载数据（可选）
print("\n4. 下载全量数据? (约需30分钟, 845MB)")
print("   手动运行: python -c \"from quant.data_engine import download_all; download_all()\"")
print("   或用 akshare 逐步填充: python -c \"from quant.data_engine import update_daily; update_daily()\"")

# 6. 初始化模拟账户
from quant.paper_engine import PaperEngine
engine = PaperEngine()
engine.reset()

print(f"\n5. 模拟账户: ¥{engine.initial_capital:,} 已就绪")

# 7. 生成默认自选池
print("\n6. 生成自选池...")
try:
    from quant.data_engine import get_stock_list
    import json
    s = get_stock_list()
    if not s.empty:
        non = s[~s['name'].str.contains('ST')]
        def is_main(sym):
            return sym.startswith(('600','601','603','605','000','001','003'))
        main = non[non['symbol'].apply(is_main)]
        symbols = list(main.sort_values('symbol')['symbol'])
        with open('quant/data/paper_trading/watchlist.json', 'w') as f:
            json.dump({'symbols': symbols, 'count': len(symbols)}, f)
        print(f"   ✅ {len(symbols)}只主板A股")
    else:
        print("   ⚠️ 数据库为空，请先下载数据")
except Exception as e:
    print(f"   ⚠️ {e}")

print("\n" + "=" * 55)
print("  部署完成!")
print("=" * 55)
print("""
使用方式:
  python -c "from quant.analyze_full import analyze; analyze('001308')"   # 分析单股
  python quant/auto_trader.py                                              # 运行模拟交易
  python quant/review.py                                                   # 查看复盘报告
""")
