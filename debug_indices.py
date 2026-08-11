"""调试指数行情原始返回"""
import urllib.request
import re

codes = ['sh000001', 'sz399001', 'sz399006']
url = 'https://hq.sinajs.cn/list=' + ','.join(codes)
req = urllib.request.Request(url, headers={'Referer': 'https://finance.sina.com.cn'})
text = urllib.request.urlopen(req, timeout=15).read().decode('gbk')

print("=== RAW RESPONSE ===")
for line in text.strip().split('\n')[:10]:
    print(line)

print("\n=== PARSED ===")
for line in text.strip().split('\n'):
    m = re.search(r'var hq_str_(.+)=\"(.+)\"', line)
    if m:
        code = m.group(1)
        parts = m.group(2).split(',')
        print(f"\n{code}: {len(parts)} fields")
        for i, p in enumerate(parts[:15]):
            print(f"  [{i}] = '{p}'")
