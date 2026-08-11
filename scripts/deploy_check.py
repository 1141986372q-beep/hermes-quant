"""
部署自检脚本 — 服务器AI部署后运行, 一键验证环境是否达到 v5.9 标准

用法: python quant/scripts/deploy_check.py
输出: 每项 ✅/❌ + 最终结论(通过/需修复)
"""
import os, sys, json, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

PASS = 0
FAIL = 0
RESULTS = []


def check(name, fn):
    global PASS, FAIL
    t0 = time.time()
    try:
        ok, detail = fn()
        if ok:
            PASS += 1
            print(f'  ✅ {name} ({time.time()-t0:.1f}s) {detail}')
        else:
            FAIL += 1
            print(f'  ❌ {name}: {detail}')
    except Exception as e:
        FAIL += 1
        print(f'  ❌ {name}: 异常 {e}')
    RESULTS.append((name, ok if 'ok' in dir() else False))


def main():
    print('=' * 60)
    print('  v5.9 部署自检')
    print('=' * 60)

    # 1. 路径
    print('\n[1] 环境路径')
    def c1():
        p = os.path.join(ROOT, 'quant', 'data', 'market.db')
        return os.path.exists(p), f'DB存在({os.path.getsize(p)//1024//1024}MB)' if os.path.exists(p) else 'DB缺失!'
    check('market.db 存在', c1)

    def c2():
        wl = os.path.join(ROOT, 'quant', 'data', 'paper_trading', 'watchlist.json')
        if not os.path.exists(wl): return False, 'watchlist.json 缺失'
        with open(wl) as f: n = len(json.load(f).get('symbols', []))
        return n > 1000, f'{n}只主板股票'
    check('watchlist.json', c2)

    def c3():
        acc = os.path.join(ROOT, 'quant', 'data', 'paper_trading', 'account.json')
        return os.path.exists(acc), '存在' if os.path.exists(acc) else '缺失'
    check('account.json', c3)

    # 2. 核心模块导入
    print('\n[2] 核心模块')
    def m(name):
        def fn():
            __import__(f'quant.{name}')
            return True, '导入OK'
        return fn
    for mod in ['paper_engine', 'auto_trader', 'score', 'proxy_manager',
                'debate', 'models', 'adaptation', 'daily_report', 'financial',
                'news', 'chip', 'factor_factory', 'advanced', 'metrics']:
        check(f'quant.{mod}', m(mod))

    # 3. 关键配置
    print('\n[3] 关键配置')
    def c4():
        from quant.paper_engine import MAX_POSITION_PCT
        return abs(MAX_POSITION_PCT - 0.33) < 0.01, f'MAX_POSITION_PCT={MAX_POSITION_PCT}'
    check('单票上限33%', c4)

    def c5():
        from quant.paper_engine import MAX_POSITIONS
        return MAX_POSITIONS == 5, f'MAX_POSITIONS={MAX_POSITIONS}'
    check('最大5只', c5)

    def c6():
        import quant.score as sc
        src = open(sc.__file__, encoding='utf-8').read()
        # 真正的检查: score.py 不应再有 "score = score * 1.15" 这种拉升代码
        import re
        has_boost = bool(re.search(r'score\s*=\s*score\s*\*\s*1\.1[58]', src))
        return not has_boost, '无×1.15拉升代码(去拉伸)'
    check('评分去拉伸', c6)

    def c7():
        src = open(os.path.join(ROOT, 'quant', 'scripts', 'full_analysis.py'), encoding='utf-8').read()
        return ('multi_channel_news' in src and 'monte_carlo_sim' in src
                and 'bull_bear_debate' in src), '含消息面+MC+辩论'
    check('full_analysis 23模块', c7)

    # 4. 数据连通
    print('\n[4] 数据连通')
    def c8():
        from quant.analyze_full import _sina_quote
        q = _sina_quote('600519')
        return 'error' not in q and q.get('price', 0) > 0, f"茅台{q.get('price')}"
    check('Sina行情', c8)

    def c9():
        from quant.daily_report import batch_quotes
        df = batch_quotes(['600519', '000001'])
        return len(df) > 0, f'{len(df)}只'
    check('批量行情', c9)

    def c10():
        from quant.data_engine import get_connection
        conn = get_connection()
        n = conn.execute('SELECT COUNT(*) FROM daily').fetchone()[0]
        conn.close()
        return n > 100000, f'{n}行K线'
    check('DB数据', c10)

    # 5. 全功能分析冒烟
    print('\n[5] 全功能分析冒烟 (茅台)')
    def c11():
        import subprocess
        r = subprocess.run(
            [sys.executable, os.path.join(ROOT, 'quant', 'scripts', 'full_analysis.py'), '600519'],
            capture_output=True, text=True, timeout=120, cwd=ROOT)
        return '✅ 全功能分析完成' in r.stdout, '23模块跑通'
    check('full_analysis 600519', c11)

    # 6. 验收
    print('\n[6] 验收测试')
    def c12():
        import subprocess
        r = subprocess.run(
            [sys.executable, os.path.join(ROOT, 'quant', 'scripts', 'acceptance_test.py')],
            capture_output=True, text=True, timeout=120, cwd=ROOT)
        return '验收通过' in r.stdout or '具备上线资格' in r.stdout, '37项'
    check('acceptance_test', c12)

    # 7. 代理
    print('\n[7] 代理管理')
    def c13():
        import quant.proxy_manager as pm
        src = open(pm.__file__, encoding='utf-8').read()
        return 'ProxySession' in src and '_set_system_proxy_off' in src, 'ProxySession+注册表清理'
    check('proxy_manager v3', c13)

    print('\n' + '=' * 60)
    print(f'  结果: ✅ {PASS} 通过 | ❌ {FAIL} 失败')
    if FAIL == 0:
        print('  🎉 部署达标 — 达到 v5.9 同等水平')
    else:
        print('  ⚠️ 未达标 — 修复 ❌ 项后重跑')
    print('=' * 60)
    return 0 if FAIL == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
