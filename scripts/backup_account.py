"""
模拟交易账户自动备份 — 每日15:05数据更新后执行

备份 quant/data/paper_trading/ 下关键文件到 backups/ 带日期目录:
  - account.json  (交易记录/持仓/快照/现金)
  - adaptation.json (自适应学习状态)
  - qtable_position.json (Q-learning仓位表)
  - watchlist.json (自选池, 可选)

保留策略: 最近 KEEP_DAYS 天(默认30), 自动清理过期备份
用法: python quant/scripts/backup_account.py [--keep 30]
"""
import os, sys, shutil, json, glob
from datetime import datetime, timedelta

# 路径定位: 兼容两种部署位置
#   1. 项目内: F:/Hermes-Projects/quant/scripts/backup_account.py (__file__上两级=项目根)
#   2. hermes cron: F:/hermes/scripts/backup_account.py (回退到环境变量或默认项目路径)
_here = os.path.dirname(os.path.abspath(__file__))
_parent = os.path.basename(os.path.dirname(_here))
if _parent == 'quant':
    # 项目内: .../quant/scripts/ → 项目根 = 上两级
    PROJECT_ROOT = os.path.dirname(os.path.dirname(_here))
elif 'Hermes-Projects' in _here:
    # 含项目名路径(如 F:/Hermes-Projects/... 任意深度)
    PROJECT_ROOT = _here.split('Hermes-Projects')[0] + 'Hermes-Projects'
else:
    # hermes/scripts 下: 回退到环境变量或默认项目路径
    PROJECT_ROOT = os.environ.get('QUANT_ROOT', 'F:/Hermes-Projects')
DATA_DIR = os.path.join(PROJECT_ROOT, 'quant', 'data', 'paper_trading')
BACKUP_ROOT = os.path.join(PROJECT_ROOT, 'quant', 'data', 'paper_trading', 'backups')

# 需要备份的文件
FILES_TO_BACKUP = [
    'account.json',
    'adaptation.json',
    'qtable_position.json',
    'watchlist.json',
]

KEEP_DAYS = 30


def backup(keep_days: int = KEEP_DAYS) -> dict:
    """执行备份, 返回结果统计"""
    today = datetime.now().strftime('%Y-%m-%d')
    backup_dir = os.path.join(BACKUP_ROOT, today)

    # 已备份过则跳过(幂等, 避免同一天重复备份)
    if os.path.exists(backup_dir):
        existing = [f for f in os.listdir(backup_dir) if f.endswith('.json')]
        if existing:
            return {'status': 'skip', 'reason': f'今日已备份({len(existing)}个文件)', 'dir': backup_dir}

    os.makedirs(backup_dir, exist_ok=True)
    copied = []
    missing = []

    for fname in FILES_TO_BACKUP:
        src = os.path.join(DATA_DIR, fname)
        if os.path.exists(src):
            dst = os.path.join(backup_dir, fname)
            shutil.copy2(src, dst)  # copy2 保留修改时间
            copied.append(fname)
        else:
            missing.append(fname)

    # 清理过期备份
    removed = _cleanup_old(keep_days)

    return {
        'status': 'ok',
        'dir': backup_dir,
        'copied': copied,
        'missing': missing,
        'removed': removed,
    }


def _cleanup_old(keep_days: int) -> list:
    """删除超过 keep_days 天的备份目录"""
    cutoff = datetime.now() - timedelta(days=keep_days)
    removed = []
    if not os.path.exists(BACKUP_ROOT):
        return removed
    for d in os.listdir(BACKUP_ROOT):
        dpath = os.path.join(BACKUP_ROOT, d)
        if not os.path.isdir(dpath):
            continue
        try:
            d_date = datetime.strptime(d, '%Y-%m-%d')
            if d_date < cutoff:
                shutil.rmtree(dpath)
                removed.append(d)
        except ValueError:
            continue  # 非日期目录不动
    return removed


def list_backups() -> list:
    """列出所有备份"""
    if not os.path.exists(BACKUP_ROOT):
        return []
    backups = []
    for d in sorted(os.listdir(BACKUP_ROOT), reverse=True):
        dpath = os.path.join(BACKUP_ROOT, d)
        if os.path.isdir(dpath):
            files = os.listdir(dpath)
            backups.append({'date': d, 'files': files, 'count': len(files)})
    return backups


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='模拟交易账户备份')
    parser.add_argument('--keep', type=int, default=KEEP_DAYS, help='保留天数')
    parser.add_argument('--list', action='store_true', help='列出所有备份')
    args = parser.parse_args()

    if args.list:
        bl = list_backups()
        if not bl:
            print('暂无备份')
        else:
            print(f'共 {len(bl)} 个备份:')
            for b in bl:
                print(f'  {b["date"]}: {b["count"]}个文件 {b["files"]}')
        sys.exit(0)

    result = backup(keep_days=args.keep)
    if result['status'] == 'skip':
        print(f'⏭️ {result["reason"]}')
    else:
        print(f'✅ 备份完成 → {result["dir"]}')
        print(f'  已备份: {result["copied"]}')
        if result['missing']:
            print(f'  ⚠️ 缺失(跳过): {result["missing"]}')
        if result['removed']:
            print(f'  已清理过期备份: {result["removed"]}')
        else:
            print(f'  无过期备份需清理')
