
"""交易日守卫 — 猴子补丁给 PaperEngine 加交易日校验"""
from quant.trading_calendar import is_trading_day, trading_status

def check_can_trade():
    is_td, reason = is_trading_day()
    if not is_td:
        return False, reason
    return True, ""

def wrap_engine(engine_class):
    """给 PaperEngine 的 buy/sell 加交易日拦截"""
    orig_buy = engine_class.buy
    orig_sell = engine_class.sell

    def guarded_buy(self, *args, **kwargs):
        ok, reason = check_can_trade()
        if not ok:
            return {"error": reason}
        return orig_buy(self, *args, **kwargs)

    def guarded_sell(self, *args, **kwargs):
        ok, reason = check_can_trade()
        if not ok:
            return {"error": reason}
        return orig_sell(self, *args, **kwargs)

    engine_class.buy = guarded_buy
    engine_class.sell = guarded_sell
    return engine_class
