import json

path = 'quant/data/paper_trading/account.json'
with open(path, encoding='utf-8') as f:
    acc = json.load(f)

# 修复被污染的 snapshots:
# [0] 初始快照被误覆盖为 49769/benchmark=-0.53 → 恢复为 50000
# [1] benchmark=0 是错误值(当天初始无基准) → 改 None
# [2] benchmark=None 保留
# [3] benchmark=4694.44 是正确的沪深300点位, 保留
acc['snapshots'] = [
    {'date': '2026-08-11', 'total_value': 50000.0, 'cash': 50000.0, 'benchmark': None},
    {'date': '2026-08-11', 'total_value': 49999.220400000006, 'cash': 32202.220400000006, 'benchmark': None},
    {'date': '2026-08-11', 'total_value': 49990.51920000001, 'cash': 25189.519200000006, 'benchmark': None},
    {'date': '2026-08-11', 'total_value': 50199.52, 'cash': 25189.52, 'benchmark': 4694.44},
]

with open(path, 'w', encoding='utf-8') as f:
    json.dump(acc, f, ensure_ascii=False, indent=2)

print('快照已修复:')
for i, s in enumerate(acc['snapshots']):
    print(f'  [{i}] total=¥{s["total_value"]:,.0f} benchmark={s["benchmark"]}')
print(f'\n现金: ¥{acc["cash"]:,.2f} | 交易: {len(acc["trades"])}笔 | 持仓: {len(acc["positions"])}只')
