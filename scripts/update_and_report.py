"""
增量更新 + 飞书Markdown报告 — cron集成脚本
用法: python quant/scripts/update_and_report.py [--full]
"""
import sys, os, time
sys.path.insert(0, '.')

def incremental_update():
    """增量更新market.db"""
    from quant.data_engine import update_all, get_db_stats
    stats_before = get_db_stats()
    print('[{}] 开始增量更新 ({}只/{:.0f}MB)'.format(
        time.strftime('%H:%M:%S'), stats_before['stocks'], stats_before['db_size_mb']))

    update_all(force=False)
    stats_after = get_db_stats()
    rows_added = stats_after['total_rows'] - stats_before['total_rows']
    print('[{}] 完成: +{}行 ({:.0f}MB)'.format(
        time.strftime('%H:%M:%S'), rows_added, stats_after['db_size_mb']))

    return rows_added


def generate_markdown_report(symbols: list = None) -> str:
    """生成飞书友好的Markdown分析报告"""
    from quant.analyze_full import _sina_quote, _db_kline, _calc_indicators
    from quant.chip import chip_analysis
    from quant.retail_guard import chip_warning
    from quant.predict import forecast

    if symbols is None:
        import sqlite3
        conn = sqlite3.connect('quant/data/market.db')
        symbols = [r[0] for r in conn.execute('SELECT DISTINCT symbol FROM daily ORDER BY RANDOM() LIMIT 3').fetchall()]
        conn.close()

    lines = []
    lines.append('# 📊 A股智能分析报告')
    lines.append('> {} 自动生成'.format(time.strftime('%Y-%m-%d %H:%M')))
    lines.append('')

    for sym in symbols:
        try:
            q = _sina_quote(sym)
            df = _db_kline(sym)
            chip = chip_analysis(df=df)
            pred = forecast(df=df, days=2)

            lines.append('## {} ({})'.format(q.get('name', sym), sym))
            lines.append('')
            lines.append('| 项目 | 数值 |')
            lines.append('|------|------|')
            lines.append('| 现价 | ¥{:.2f} |'.format(q['price']))
            lines.append('| 涨跌 | {:+.2f}% |'.format((q['price']/q['prev_close']-1)*100))
            lines.append('| 筹码获利 | {:.0f}% |'.format(chip.get('profit_ratio', 0)))
            lines.append('| 平均成本 | ¥{:.2f} |'.format(chip.get('avg_cost', 0)))
            lines.append('')
            lines.append('> {}'.format(chip_warning(chip)))

            if pred.get('predictions'):
                lines.append('')
                lines.append('**预测**: D+1 ¥{}'.format(pred['predictions'][0]['prediction']))

            lines.append('')
        except Exception as e:
            lines.append('## {} - 数据异常'.format(sym))
            lines.append('')
            lines.append('> 错误: {}'.format(str(e)[:60]))
            lines.append('')

    lines.append('---')
    lines.append('*⚠️ 仅供参考，不构成投资建议*')
    return '\n'.join(lines)


if __name__ == '__main__':
    if '--full' in sys.argv:
        rows = incremental_update()
        print()
    
    report = generate_markdown_report()
    print(report)
