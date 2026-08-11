"""
行业分类 v1 — 申万行业映射 + 精准中性化
数据源：sina板块映射 + 代码前缀启发式
"""
import pandas as pd
import numpy as np
import json
import os

_MAP_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'sw_industry_map.json')

# 申万一级行业预映射（基于知名权重股代码）
_SW_INDUSTRY_STOCK_MAP = {
    "食品饮料": ["600519","000858","002304","000568","600809","600887","002568","603288"],
    "医药生物": ["300760","600276","000538","002007","300122","300347","600196","600085"],
    "电子": ["002475","603501","002049","600703","002415","002371","300433","688981"],
    "计算机": ["002230","300033","600570","002410","688111","300454","002439","688561"],
    "电力设备": ["300750","002129","601012","600438","002459","688599","300274","002202"],
    "汽车": ["600104","002594","601238","000625","601689","002920","600741","300428"],
    "机械设备": ["300124","600031","002008","688012","002747","002527","300024","002595"],
    "化工": ["600309","002601","600352","002648","000301","002493","600989","002254"],
    "有色金属": ["600111","002460","603799","000831","600549","002240","603993","000975"],
    "银行": ["600036","601398","000001","600016","601166","002142","600919","601838"],
    "非银金融": ["601318","300059","600030","000776","601688","600958","002673","601211"],
    "房地产": ["000002","001979","600048","600383","600606","002146","600325","000069"],
    "建筑装饰": ["601668","601800","601669","002051","601618","600170","601186","603098"],
    "交通运输": ["601111","600029","600009","601006","002352","601816","603885","601021"],
    "公用事业": ["600900","601985","600795","600011","600886","600025","601991","003816"],
    "钢铁": ["600019","600010","000932","000709","600282","002110","600808","600022"],
    "煤炭": ["601088","601225","600188","601898","000983","600348","601699","600985"],
    "农林牧渔": ["002714","000876","300498","002311","002385","600438","000998","002041"],
    "国防军工": ["600760","002025","600893","002179","600862","600150","300034","688239"],
    "通信": ["600050","601728","300394","002123","002396","600498","688036","688313"],
    "传媒": ["002027","300413","002555","300058","002602","603444","300251","300133"],
    "家用电器": ["000651","002050","000333","600690","002032","603486","002959","002429"],
    "商贸零售": ["601888","002024","600415","002127","600859","002251","600655","002091"],
    "社会服务": ["002607","300144","002186","600754","000888","600138","000524","300662"],
    "建筑材料": ["600585","000786","002271","601636","300715","600802","000401","603737"],
    "纺织服饰": ["300979","002291","603808","002832","603116","002563","002612","601566"],
    "环保": ["300070","002340","300266","603588","000967","002672","600323","603568"],
    "轻工制造": ["002572","603833","603899","603208","002078","002511","002014","002705"],
    "美容护理": ["300957","603605","002094","300896","600315","002243","688363","301367"],
}

def get_sw_industry(code: str) -> str:
    """获取股票申万一级行业（从 JSON 映射文件，fallback 到前缀启发式）"""
    code = str(code).zfill(6)
    
    # 1. 优先查 JSON 映射
    global _industry_cache
    if not _industry_cache:
        _load_industry_cache()
    
    if code in _industry_cache:
        return _industry_cache[code]
    
    # 2. 前缀启发式 fallback（不精确，仅作最后兜底）
    if code.startswith('688'):
        return '电子'
    elif code.startswith(('601','603','605')):
        return '工业'
    elif code.startswith('600'):
        return '综合'
    elif code.startswith('000'):
        return '综合'
    elif code.startswith('002'):
        return '电子'
    elif code.startswith('300'):
        return '信息技术'
    return '综合'


_industry_cache = {}

def _load_industry_cache():
    """从 JSON 文件加载行业映射为 code→industry 字典"""
    global _industry_cache
    import json
    if os.path.exists(_MAP_PATH):
        with open(_MAP_PATH, 'r', encoding='utf-8') as f:
            data = json.load(f)
        for ind, codes in data.items():
            for c in codes:
                _industry_cache[str(c).zfill(6)] = ind
    # 已加载标志
    _industry_cache['__loaded__'] = True


def load_industry_map() -> dict:
    """加载行业→股票列表映射"""
    mapping = {}
    if os.path.exists(_MAP_PATH):
        with open(_MAP_PATH, 'r') as f:
            mapping = json.load(f)
    
    # 补充静态映射
    for ind, stocks in _SW_INDUSTRY_STOCK_MAP.items():
        if ind not in mapping:
            mapping[ind] = stocks
    
    return mapping


def save_industry_map(symbol_industry: dict):
    """保存行业映射到磁盘"""
    # 反转：industry → [codes]
    ind_map = {}
    for code, ind in symbol_industry.items():
        if ind not in ind_map:
            ind_map[ind] = []
        ind_map[ind].append(code)
    
    os.makedirs(os.path.dirname(_MAP_PATH), exist_ok=True)
    with open(_MAP_PATH, 'w') as f:
        json.dump(ind_map, f, ensure_ascii=False, indent=2)


def neutralize_by_sw_industry(factor_df: pd.DataFrame, factor_col: str) -> pd.Series:
    """申万行业中性化：因子值减去同行业均值"""
    df = factor_df.copy()
    df['_industry'] = df['symbol'].astype(str).apply(get_sw_industry)
    
    group_mean = df.groupby('_industry')[factor_col].transform('mean')
    neutralized = df[factor_col] - group_mean
    return neutralized


def build_industry_mapping_from_db(db_path: str = None) -> dict:
    """从数据库构建行业映射（基于已知股票）"""
    import sqlite3
    if db_path is None:
        db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'market.db')
    
    if not os.path.exists(db_path):
        return {}
    
    conn = sqlite3.connect(db_path)
    symbols = [r[0] for r in conn.execute('SELECT DISTINCT symbol FROM daily').fetchall()]
    conn.close()
    
    result = {}
    for sym in symbols:
        result[sym] = get_sw_industry(sym)
    
    save_industry_map(result)
    return result


if __name__ == '__main__':
    # 从数据库构建并保存行业映射
    mapping = build_industry_mapping_from_db()
    print(f'已映射 {len(mapping)} 只股票的申万行业分类')
    
    # 统计行业分布
    from collections import Counter
    dist = Counter(mapping.values())
    for ind, count in dist.most_common(10):
        print(f'  {ind}: {count}只')
