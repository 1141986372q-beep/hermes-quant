"""
A股交易日历 v1.0 — 判断交易日/交易时段/休市原因。
周末自动识别，法定节假日需手动维护（每年初更新）。
"""
from datetime import datetime, date, time, timedelta

# =============================================
# 法定节假日休市列表（每年初更新）
# 格式: (date, "说明")
# =============================================
HOLIDAYS_2026 = {
    date(2026, 1, 1):   "元旦",
    date(2026, 1, 2):   "元旦假期",
    date(2026, 2, 16):  "春节除夕",
    date(2026, 2, 17):  "春节",
    date(2026, 2, 18):  "春节",
    date(2026, 2, 19):  "春节",
    date(2026, 2, 20):  "春节",
    date(2026, 2, 21):  "春节假期",
    date(2026, 2, 22):  "春节假期",
    date(2026, 4, 5):   "清明节",
    date(2026, 4, 6):   "清明节假期",
    date(2026, 5, 1):   "劳动节",
    date(2026, 5, 2):   "劳动节假期",
    date(2026, 5, 3):   "劳动节假期",
    date(2026, 5, 4):   "劳动节假期",
    date(2026, 5, 5):   "劳动节假期",
    date(2026, 6, 19):  "端午节",
    date(2026, 6, 20):  "端午节假期",
    date(2026, 6, 21):  "端午节假期",
    date(2026, 9, 25):  "中秋节",
    date(2026, 9, 26):  "中秋节假期",
    date(2026, 9, 27):  "中秋节假期",
    date(2026, 10, 1):  "国庆节",
    date(2026, 10, 2):  "国庆节",
    date(2026, 10, 3):  "国庆节",
    date(2026, 10, 4):  "国庆节",
    date(2026, 10, 5):  "国庆节",
    date(2026, 10, 6):  "国庆节",
    date(2026, 10, 7):  "国庆节",
    date(2026, 10, 8):  "国庆节假期",
}

# 交易时段
MORNING_OPEN  = time(9, 30)
MORNING_CLOSE = time(11, 30)
AFTERNOON_OPEN  = time(13, 0)
AFTERNOON_CLOSE = time(15, 0)


def is_trading_day(d: date = None) -> tuple:
    """判断是否为A股交易日。返回 (True/False, 说明)"""
    if d is None:
        d = date.today()
    
    # 周末
    if d.weekday() >= 5:
        day_name = ["周一","周二","周三","周四","周五","周六","周日"][d.weekday()]
        return False, f"{day_name}休市"
    
    # 法定节假日
    if d in HOLIDAYS_2026:
        return False, f"{HOLIDAYS_2026[d]}休市"
    
    return True, "交易日"


def trading_status(now: datetime = None) -> dict:
    """返回当前交易状态"""
    if now is None:
        now = datetime.now()
    
    d = now.date()
    t = now.time()
    
    is_td, reason = is_trading_day(d)
    
    if not is_td:
        return {
            'status': '休市',
            'reason': reason,
            'is_trading': False,
            'session': None,
            'next_open': _next_trading_day(d),
            'data_freshness': 'stale'  # 数据不新鲜
        }
    
    if t < MORNING_OPEN:
        return {
            'status': '盘前',
            'reason': f'距开盘还有{_minutes_until(MORNING_OPEN, t)}分钟',
            'is_trading': False,
            'session': 'pre_market',
            'next_open': d,
            'data_freshness': 'stale'  # 昨日收盘数据
        }
    elif t <= MORNING_CLOSE:
        return {
            'status': '早盘交易中',
            'reason': '',
            'is_trading': True,
            'session': 'morning',
            'next_open': d,
            'data_freshness': 'live'
        }
    elif t < AFTERNOON_OPEN:
        return {
            'status': '午间休市',
            'reason': f'距下午开盘还有{_minutes_until(AFTERNOON_OPEN, t)}分钟',
            'is_trading': False,
            'session': 'lunch_break',
            'next_open': d,
            'data_freshness': 'live'  # 上午数据仍是今天的
        }
    elif t <= AFTERNOON_CLOSE:
        return {
            'status': '午盘交易中',
            'reason': '',
            'is_trading': True,
            'session': 'afternoon',
            'next_open': d,
            'data_freshness': 'live'
        }
    else:
        return {
            'status': '已收盘',
            'reason': f'今日交易结束',
            'is_trading': False,
            'session': 'after_hours',
            'next_open': _next_trading_day(d + timedelta(days=1)),
            'data_freshness': 'live'  # 今日数据是新鲜的
        }


def _next_trading_day(from_date: date) -> date:
    """找到下一个交易日"""
    d = from_date
    max_lookahead = 14  # 最多找2周
    for _ in range(max_lookahead):
        is_td, _ = is_trading_day(d)
        if is_td:
            return d
        d += timedelta(days=1)
    return from_date  # 极端情况


def _minutes_until(target: time, now: time) -> int:
    """计算距离目标时间还有多少分钟"""
    now_min = now.hour * 60 + now.minute
    target_min = target.hour * 60 + target.minute
    return target_min - now_min


def get_data_freshness_note() -> str:
    """获取数据新鲜度说明，用于标注在行情数据旁"""
    ts = trading_status()
    if ts['data_freshness'] == 'stale':
        if ts['status'] in ('休市', '盘前'):
            return f"⚠️ {ts['reason']}，数据为最近交易日收盘价"
        return f"⚠️ {ts['status']}"
    return ""
