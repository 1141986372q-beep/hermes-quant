"""
量化分析 — 基本面分析模块
PE/PB/ROE/股息率/杜邦分析
"""
import akshare as ak
import pandas as pd


def get_financial_summary(symbol: str) -> dict:
    """获取个股基本面概览"""
    try:
        info = ak.stock_individual_info_em(symbol=symbol)
        result = {}
        for _, row in info.iterrows():
            result[row["item"]] = row["value"]
        return result
    except Exception as e:
        return {"error": str(e)}


def get_valuation(symbol: str) -> dict:
    """估值指标：PE、PB、PS"""
    try:
        df = ak.stock_a_lg_indicator(symbol=symbol)
        if df is not None and not df.empty:
            latest = df.iloc[-1]
            return {
                "股票代码": symbol,
                "PE": latest.get("pe", "N/A"),
                "PE分位": f"{latest.get('pe_百分位', 'N/A')}",
                "PB": latest.get("pb", "N/A"),
                "PB分位": f"{latest.get('pb_百分位', 'N/A')}",
                "PS": latest.get("ps", "N/A"),
                "股息率": f"{latest.get('dividend_yield', 'N/A')}",
                "总市值": latest.get("total_mv", "N/A"),
            }
    except Exception as e:
        return {"error": str(e)}


def get_profitability(symbol: str) -> dict:
    """盈利能力指标：ROE、ROA、毛利率、净利率"""
    try:
        df = ak.stock_profit_forecast_em(symbol=symbol)
        if df is not None and not df.empty:
            row = df.iloc[0]
            return {
                "ROE": row.get("净资产收益率", "N/A"),
                "ROA": row.get("总资产报酬率", "N/A"),
                "毛利率": row.get("销售毛利率", "N/A"),
                "净利率": row.get("销售净利率", "N/A"),
                "营收增长率": row.get("营业收入同比增长", "N/A"),
                "净利增长率": row.get("净利润同比增长", "N/A"),
            }
    except Exception:
        pass
    return {}


def get_growth(symbol: str) -> dict:
    """成长性指标：营收/净利润增长"""
    try:
        df = ak.stock_yjbb_em(date="20260331")  # 最新季报
        row = df[df["股票代码"] == symbol]
        if not row.empty:
            r = row.iloc[0]
            return {
                "营收(亿)": r.get("营业收入-营业收入", "N/A"),
                "营收同比": r.get("营业收入-同比增长", "N/A"),
                "净利(亿)": r.get("净利润-净利润", "N/A"),
                "净利同比": r.get("净利润-同比增长", "N/A"),
            }
    except Exception:
        pass
    return {}


def fundamental_report(symbol: str) -> str:
    """生成基本面分析报告"""
    lines = [f"## {symbol} 基本面分析报告", ""]

    # 公司信息
    info = get_financial_summary(symbol)
    if "error" not in info:
        lines.append("### 公司信息")
        for k, v in info.items():
            lines.append(f"  {k}: {v}")
        lines.append("")

    # 估值
    val = get_valuation(symbol)
    if "error" not in val:
        lines.append("### 估值指标")
        for k, v in val.items():
            lines.append(f"  {k}: {v}")
        lines.append("")

    # 盈利
    profit = get_profitability(symbol)
    if profit:
        lines.append("### 盈利能力")
        for k, v in profit.items():
            lines.append(f"  {k}: {v}")

    return "\n".join(lines)


if __name__ == "__main__":
    print(fundamental_report("000001"))
