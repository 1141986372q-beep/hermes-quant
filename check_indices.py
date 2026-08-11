"""获取三大指数实时行情"""
import urllib.request
import re

indices = {
    's_sh000001': '上证指数',
    's_sz399001': '深证成指',
    's_sz399006': '创业板指',
    's_sh000688': '科创50',
    's_sh000300': '沪深300',
}

url = 'https://hq.sinajs.cn/list=' + ','.join(indices.keys())
req = urllib.request.Request(url, headers={'Referer': 'https://finance.sina.com.cn'})
text = urllib.request.urlopen(req, timeout=15).read().decode('gbk')

for line in text.strip().split('\n'):
    m = re.search(r'var hq_str_(.+)=\"(.+)\"', line)
    if m:
        code = m.group(1)
        parts = m.group(2).split(',')
        name = indices.get(code, parts[0])
        if len(parts) >= 4:
            price = float(parts[3]) if parts[3] != '' else float(parts[1])
            yest = float(parts[2]) if parts[2] != '' else float(parts[1])
            pct = round((price / yest - 1) * 100, 2)
            amount = float(parts[9]) / 1e8 if len(parts) > 9 and parts[9] else 0
            emoji = "🟢" if pct > 0 else "🔴" if pct < 0 else "⚪"
            print(f"{emoji} {name}: {price:.2f}  {pct:+.2f}%  成交{amount:.0f}亿")
