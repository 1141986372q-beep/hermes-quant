"""
量化分析 — 新闻与公告模块
多渠道检索：公司官网、深交所公告、东方财富股吧(论坛)、微信公众号
来源可靠性分级：★ 官方公告 | ▲ 公司官网 | ? 财经论坛(非官方)
"""
import re
import json
import urllib.request
import urllib.parse
from datetime import datetime


def fetch_news(symbol: str, max_items: int = 30) -> dict:
    """
    从东方财富股吧获取个股最新消息 — HTTP直抓版（无需浏览器，<2秒）
    股吧页面HTML内嵌 var article_list={...} JSON数据
    
    Args:
        symbol: 股票代码，如 '001308'
        max_items: 最多提取条数
    
    Returns:
        {'利好': [...], '利空': [...], '公告': [...], '其他': [...], 'market_sentiment': '...'}
    """
    items = []
    url = f"https://guba.eastmoney.com/list,{symbol}.html"
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'text/html',
        'Accept-Language': 'zh-CN,zh;q=0.9',
    }
    
    try:
        req = urllib.request.Request(url, headers=headers)
        text = urllib.request.urlopen(req, timeout=15).read().decode('utf-8', errors='ignore')
        
        # 提取内嵌JSON: var article_list={"re":[{...}]}
        match = re.search(r'var article_list\s*=\s*(\{.*?\});\s*var', text, re.DOTALL)
        if not match:
            match = re.search(r'article_list\s*=\s*(\{.*?\});', text, re.DOTALL)
        
        if match:
            try:
                data = json.loads(match.group(1))
                posts = data.get('re', [])
                
                for post in posts[:max_items]:
                    title = post.get('post_title', '')
                    date_str = str(post.get('post_publish_time', ''))
                    if len(date_str) >= 10:
                        date = date_str[:10]
                    elif len(date_str) > 0:
                        date = date_str
                    else:
                        date = ""
                    
                    if title and len(title) >= 4:
                        items.append({
                            "title": title,
                            "author": post.get('user_nickname', ''),
                            "date": date,
                        })
            except json.JSONDecodeError:
                return {"error": "JSON解析失败", "raw_length": len(text)}
        
        if not items:
            return {"error": "未提取到任何消息", "raw_length": len(text)}
        
    except Exception as e:
        return {"error": f"HTTP请求失败: {e}"}
    
    # 分类
    positive = []; negative = []; announcements = []; others = []
    positive_keywords = ["利好", "大涨", "涨停", "突破", "回购", "增长", "新品", "签约", "合作", "战投", "配售", "上市", "浮盈", "分红"]
    negative_keywords = ["利空", "下跌", "跌停", "减持", "亏损", "下滑", "退市", "风险", "担保", "问询", "诉讼", "腰斩", "垃圾"]
    announcement_keywords = ["公告", "资讯", "研报", "披露", "问董秘", "业绩", "财报", "年报"]
    
    for item in items[:max_items]:
        t = item["title"]
        if any(kw in t for kw in announcement_keywords):
            announcements.append(item)
        elif any(kw in t for kw in positive_keywords):
            positive.append(item)
        elif any(kw in t for kw in negative_keywords):
            negative.append(item)
        else:
            others.append(item)
    
    pos_count = len(positive); neg_count = len(negative)
    sentiment = "偏多" if pos_count > neg_count * 2 else ("偏空" if neg_count > pos_count * 2 else "中性")
    
    return {
        "symbol": symbol,
        "fetch_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total_items": len(items),
        "利好": positive[:8], "利空": negative[:8], "公告": announcements[:8], "其他": others[:6],
        "market_sentiment": sentiment,
        "sentiment_score": f"{pos_count}好 / {neg_count}坏 / {len(announcements)}公告",
    }


def news_summary(symbol: str) -> str:
    """生成新闻摘要报告"""
    data = fetch_news(symbol)
    
    if "error" in data:
        return f"❌ 新闻获取失败: {data['error']}"
    
    lines = []
    lines.append(f"📰 康冠科技 {symbol} 最新消息 ({data['fetch_time']})")
    lines.append(f"市场情绪: {data['market_sentiment']} ({data['sentiment_score']})")
    lines.append("=" * 55)
    
    if data["利好"]:
        lines.append("\n🟢 【利好】")
        for item in data["利好"]:
            lines.append(f"  [{item['date']}] {item['title'][:60]}")
    
    if data["利空"]:
        lines.append("\n🔴 【利空/风险】")
        for item in data["利空"]:
            lines.append(f"  [{item['date']}] {item['title'][:60]}")
    
    if data["公告"]:
        lines.append("\n📋 【公告/资讯】")
        for item in data["公告"]:
            lines.append(f"  [{item['date']}] {item['title'][:60]}")
    
    return "\n".join(lines)


def _get_company_name(symbol: str) -> str:
    """通过新浪API获取股票代码对应的公司名称"""
    code = f"sz{symbol}" if symbol.startswith(("0", "3")) else f"sh{symbol}"
    try:
        url = f'https://hq.sinajs.cn/list={code}'
        req = urllib.request.Request(url, headers={'Referer': 'https://finance.sina.com.cn'})
        text = urllib.request.urlopen(req, timeout=10).read().decode('gbk')
        name = re.search(r'"([^"]+)"', text).group(1).split(',')[0]
        return name
    except Exception:
        return f"股票{symbol}"


def _search_company_website(company_name: str) -> str:
    """通过Bing搜索公司官网，验证页面标题确保匹配"""
    try:
        query = urllib.parse.quote(f"{company_name} 官网")
        url = f"https://cn.bing.com/search?q={query}"
        req = urllib.request.Request(url, headers={
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        })
        text = urllib.request.urlopen(req, timeout=10).read().decode('utf-8', errors='ignore')
        
        # 收集候选URL
        urls = re.findall(r'<cite>([^<]+)</cite>', text)
        skip_domains = ['baidu.com', 'eastmoney.com', 'sina.com', 'qq.com', 
                      '163.com', 'sohu.com', 'zhihu.com', 'wikipedia', 'csrc.gov',
                      'aiqicha.baidu.com', 'news.qq.com']
        # 第三方平台域名特征（子域名托管类）
        platform_hosts = ['ces.cn', '51sole.com', 'china.cn', 'b2b', 'made-in-china',
                         '1688.com', 'alibaba.com', 'globalsources.com']
        # 非官网子域名特征
        non_corp_subdomains = ['job.', 'career.', 'zhaopin.', 'hr.', 'mail.', 'bbs.',
                              'forum.', 'shop.', 'store.', 'mall.', 'm.']
        
        candidates = []
        for u in urls:
            u = u.strip()
            if any(s in u for s in skip_domains):
                continue
            if any(s in u for s in platform_hosts):
                continue
            if any(u.startswith('https://' + s) or u.startswith('http://' + s) for s in non_corp_subdomains):
                continue
            if '.' in u and not u.startswith('http'):
                u = 'https://' + u
            # 清理特殊字符（Bing cite 中可能含 › 等）
            u = re.sub(r'\s*[›»>]\s*', '/', u)
            # 标准化为域名
            domain = u.split('/')[0] + '/' + u.split('/')[1] + '/' + u.split('/')[2] if '/' in u.replace('https://', '', 1) else u
            if domain not in candidates:
                candidates.append(domain)
            if len(candidates) >= 3:
                break
        
        if not candidates:
            return ""
        
        # 验证：检查页面标题是否包含公司全名（至少前4字）
        company_keywords = company_name[:4]  # 取公司名前4字
        company_full = company_name  # 完整公司名
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        
        for candidate in candidates:
            try:
                req = urllib.request.Request(candidate, headers=headers)
                html = urllib.request.urlopen(req, timeout=5).read().decode('utf-8', errors='ignore')
                title_match = re.search(r'<title>([^<]+)</title>', html)
                if title_match:
                    title = title_match.group(1)
                    # 要求标题包含公司名前4字（如"中兴通讯"匹配"中兴通讯"）
                    if company_keywords in title or company_full in title:
                        return candidate
            except Exception:
                continue
        
        # 验证失败则返回第一个候选
        return candidates[0]
    except Exception:
        return ""


def _extract_news_from_homepage(html: str, max_items: int = 8) -> list:
    """
    从任意公司官网首页提取新闻——多策略匹配
    支持多种日期格式和布局
    """
    items = []
    seen = set()
    
    # 策略1: 中文日期 "X月X日" + 后续链接
    pattern1 = re.compile(
        r'(?:(\d{4})[年-])?(\d{1,2})月(\d{1,2})日[^\n]{0,200}?'
        r'<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
        re.DOTALL
    )
    for m in pattern1.finditer(html):
        year_str = m.group(1)
        month = int(m.group(2))
        day = int(m.group(3))
        link = m.group(4)
        title = re.sub(r'<[^>]+>', '', m.group(5)).strip()
        
        if len(title) < 6:
            continue
        key = title[:30]
        if key in seen:
            continue
        seen.add(key)
        
        now = datetime.now()
        year = int(year_str) if year_str else (now.year if month <= now.month else now.year - 1)
        
        items.append({"title": title[:100], "date": f"{year}-{month:02d}-{day:02d}"})
        if len(items) >= max_items:
            return items
    
    # 策略2: ISO日期 "YYYY-MM-DD" + 链接
    pattern2 = re.compile(
        r'(\d{4}-\d{2}-\d{2})[^\n]{0,150}?'
        r'<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
        re.DOTALL
    )
    for m in pattern2.finditer(html):
        date = m.group(1)
        title = re.sub(r'<[^>]+>', '', m.group(3)).strip()
        
        if len(title) < 6:
            continue
        key = title[:30]
        if key in seen:
            continue
        seen.add(key)
        
        items.append({"title": title[:100], "date": date})
        if len(items) >= max_items:
            return items
    
    # 策略3: 中文日期 + 长文本 + 尾部链接（如 ktc.cn 格式）
    # 例: "6月11日，...获奖...双项榜单。 <a href=\"/news/4408.html\">"
    pattern3 = re.compile(
        r'(\d{1,2})月(\d{1,2})日[，,\s]*(.{50,400}?)'
        r'<a[^>]*href=\"([^\"]+)\"[^>]*>',
        re.DOTALL
    )
    for m in pattern3.finditer(html):
        month = int(m.group(1))
        day = int(m.group(2))
        desc = re.sub(r'<[^>]+>', '', m.group(3)).strip()
        link = m.group(4)
        
        if len(desc) < 10:
            continue
        # 截取到合适长度
        for cut_char in ['。', '；']:
            idx = desc[:120].rfind(cut_char)
            if idx > 20:
                desc = desc[:idx+1]
                break
        
        key = desc[:30]
        if key in seen:
            continue
        seen.add(key)
        
        now = datetime.now()
        year = now.year if month <= now.month else now.year - 1
        
        items.append({"title": desc[:120], "date": f"{year}-{month:02d}-{day:02d}"})
        if len(items) >= max_items:
            return items
    
    # 策略4: 直接找日期文本 + 邻近链接
    date_matches = list(re.finditer(r'(\d{4}-\d{2}-\d{2}|\d{1,2}月\d{1,2}日)', html))
    link_matches = list(re.finditer(r'<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', html, re.DOTALL))
    
    if date_matches and link_matches:
        for lm in link_matches[:max_items * 3]:
            link_pos = lm.start()
            title = re.sub(r'<[^>]+>', '', lm.group(2)).strip()
            if len(title) < 6:
                continue
            
            # 找最近的日期
            closest_date = None
            min_dist = 1000
            for dm in date_matches:
                dist = abs(dm.start() - link_pos)
                if dist < min_dist:
                    min_dist = dist
                    closest_date = dm.group(1)
            
            if closest_date and min_dist < 500:
                key = title[:30]
                if key in seen:
                    continue
                seen.add(key)
                
                # 统一日期格式
                date = closest_date
                m_cn = re.match(r'(\d{1,2})月(\d{1,2})日', date)
                if m_cn:
                    now = datetime.now()
                    month = int(m_cn.group(1))
                    day = int(m_cn.group(2))
                    year = now.year if month <= now.month else now.year - 1
                    date = f"{year}-{month:02d}-{day:02d}"
                
                items.append({"title": title[:100], "date": date})
                if len(items) >= max_items:
                    return items
    
    return items


def fetch_company_website_news(symbol: str, max_items: int = 8) -> dict:
    """
    通用公司官网新闻检索：代码→公司名→搜官网→抓新闻
    
    Args:
        symbol: 股票代码，如 '001308'
        max_items: 最多提取条数
    
    Returns:
        {'items': [...], 'source': 'XX官网', 'url': '官网地址'}
    """
    # 1. 获取公司名称
    company_name = _get_company_name(symbol)
    
    # 2. 搜索官网
    website = _search_company_website(company_name)
    if not website:
        return {"error": f"未找到{company_name}官网", "source": "官网检索"}
    
    # 确保有协议前缀
    if not website.startswith('http'):
        website = 'https://' + website
    
    # 3. 抓取首页
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept': 'text/html,application/xhtml+xml',
    }
    
    try:
        req = urllib.request.Request(website, headers=headers)
        html = urllib.request.urlopen(req, timeout=5).read().decode('utf-8', errors='ignore')
    except Exception as e:
        # 尝试去掉www
        try:
            alt = website.replace('://www.', '://')
            req = urllib.request.Request(alt, headers=headers)
            html = urllib.request.urlopen(req, timeout=5).read().decode('utf-8', errors='ignore')
            website = alt
        except Exception:
            return {"error": f"官网访问失败: {e}", "source": company_name, "url": website}
    
    # 4. 提取新闻
    items = _extract_news_from_homepage(html, max_items)
    
    if not items:
        return {"error": "官网首页未提取到新闻（网站可能为JS动态渲染）", 
                "source": f"{company_name}官网", "url": website}
    
    return {"items": items, "source": f"{company_name}官网", "url": website}


def fetch_official_announcements(symbol: str, max_items: int = 10) -> dict:
    """
    从东方财富公告接口获取公司官方公告（数据来源：深交所/上交所）
    
    Args:
        symbol: 股票代码，如 '001308'
        max_items: 最多返回条数
    
    Returns:
        {'items': [...], 'source': '深交所公告(东方财富)'}
    """
    items = []
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Referer': 'https://data.eastmoney.com/',
    }
    
    url = (f'https://np-anotice-stock.eastmoney.com/api/security/ann'
           f'?sr=-1&page_size={max_items}&page_index=1&ann_type=A'
           f'&stock_list={symbol}&f_node=0&s_node=0')
    
    try:
        req = urllib.request.Request(url, headers=headers)
        resp = urllib.request.urlopen(req, timeout=10)
        data = json.loads(resp.read())
        announcements = data.get('data', {}).get('list', [])
        
        for item in announcements:
            items.append({
                "title": item.get('title', ''),
                "date": item.get('notice_date', '')[:10] if item.get('notice_date') else '',
            })
            if len(items) >= max_items:
                break
        
        source = "深交所/上交所公告(东方财富)" if items else "深交所公告(无近期公告)"
        return {"items": items, "source": source}
    except Exception as e:
        return {"error": str(e), "source": "深交所公告"}


def fetch_wechat_articles(symbol: str, max_items: int = 8) -> dict:
    """
    通过搜狗微信搜索获取公司官方公众号文章
    
    Args:
        symbol: 股票代码
        max_items: 最多返回条数
    
    Returns:
        {'items': [...], 'source': '微信公众号(搜狗搜索)'}
    """
    company_name = _get_company_name(symbol)
    items = []
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    }
    
    try:
        query = urllib.parse.quote(company_name)
        url = f"https://weixin.sogou.com/weixin?type=2&query={query}"
        req = urllib.request.Request(url, headers=headers)
        text = urllib.request.urlopen(req, timeout=5).read().decode('utf-8', errors='ignore')
        
        # 反爬检测
        if '验证' in text and '请输入' in text:
            return {"error": "搜狗微信需要验证码", "source": "微信公众号"}
        
        # 提取标题 (h3 > a)
        h3_blocks = re.findall(r'<h3>(.*?)</h3>', text, re.DOTALL)
        # 提取 s-p 块 (含公众号名 + 时间戳)
        sp_blocks = re.findall(r'class="s-p"[^>]*>(.*?)</div>', text, re.DOTALL)
        
        for i in range(min(len(h3_blocks), len(sp_blocks), max_items)):
            # 标题
            title = re.sub(r'<[^>]+>', '', h3_blocks[i]).strip()
            title = title.replace('&ldquo;', '"').replace('&rdquo;', '"').replace('&nbsp;', ' ')
            
            if len(title) < 6:
                continue
            
            # 时间戳 → 日期
            ts_match = re.search(r"timeConvert\('(\d+)'\)", sp_blocks[i])
            date = ""
            if ts_match:
                try:
                    from datetime import datetime
                    ts = int(ts_match.group(1))
                    date = datetime.fromtimestamp(ts).strftime('%Y-%m-%d')
                except:
                    pass
            
            # 公众号名称（s-p 中 timeConvert 之前的文本）
            account = re.sub(r'<[^>]+>', '', sp_blocks[i]).strip()
            account = re.sub(r"document\.write.*", "", account).strip()
            
            items.append({
                "title": title[:100],
                "date": date,
                "account": account,
            })
        
        if not items:
            return {"error": "未搜索到公众号文章", "source": "微信公众号"}
        
        return {"items": items, "source": "微信公众号(搜狗搜索)"}
    except Exception as e:
        return {"error": str(e), "source": "微信公众号"}


def fetch_wikipedia(symbol: str, company_name: str = "", max_items: int = 3) -> dict:
    """Wikipedia 搜索股票/公司相关信息（需要代理）"""
    import urllib.request, urllib.error, json, re, os
    
    if not company_name:
        company_name = _get_company_name(symbol)
    
    search_query = f"{company_name} 公司 股票"
    wiki_url = f"https://zh.wikipedia.org/w/api.php?action=query&list=search&srsearch={urllib.parse.quote(search_query)}&format=json&srlimit=3"
    
    # 尝试从环境变量读取代理
    proxy_url = os.environ.get('CLASH_PROXY', 'http://127.0.0.1:7890')
    
    try:
        req = urllib.request.Request(wiki_url, headers={'User-Agent': 'Hermes-Quant/3.5'})
        if proxy_url:
            proxy_handler = urllib.request.ProxyHandler({'https': proxy_url})
            opener = urllib.request.build_opener(proxy_handler)
            resp = opener.open(req, timeout=12)
        else:
            resp = urllib.request.urlopen(req, timeout=8)
        
        data = json.loads(resp.read().decode('utf-8'))
        items = []
        for result in data.get('query', {}).get('search', [])[:max_items]:
            snippet = re.sub(r'<[^>]+>', '', result.get('snippet', ''))
            items.append({
                'title': result.get('title', ''),
                'content': snippet[:200],
                'url': 'https://zh.wikipedia.org/wiki/' + urllib.parse.quote(result.get('title', '')),
                'source': 'Wikipedia',
            })
        
        if not items:
            return {"error": "未找到Wikipedia条目", "source": "Wikipedia"}
        return {"items": items, "source": "Wikipedia"}
    except urllib.error.HTTPError as e:
        return {"error": f"HTTP {e.code}: 可能需要开启代理", "source": "Wikipedia"}
    except Exception as e:
        return {"error": f"网络不可用: {str(e)[:50]}", "source": "Wikipedia"}


def verify_news(official: dict, website: dict, wechat: dict, guba: dict, wiki: dict = None, company_name: str = "") -> str:
    """
    交叉验证消息真实性：将论坛消息与官方公告、公司官网进行比对
    
    验证规则：
    - 论坛消息中的关键主张能否在官方渠道找到佐证
    - 无法验证的标注为"未经证实"
    - 与官方信息矛盾的标注为"存疑/不实"
    
    Returns:
        真实性判断报告字符串
    """
    lines = []
    lines.append("━" * 40)
    lines.append("🔍 消息真实性交叉验证")
    lines.append("━" * 40)
    
    # 收集所有官方信息
    official_texts = []
    if not official.get("error"):
        for item in official.get("items", []):
            official_texts.append(item.get("title", "") + " " + item.get("date", ""))
    
    website_texts = []
    if not website.get("error"):
        for item in website.get("items", []):
            website_texts.append(item.get("title", "") + " " + item.get("date", ""))
    
    wechat_texts = []
    if not wechat.get("error"):
        for item in wechat.get("items", []):
            wechat_texts.append(item.get("title", "") + " " + item.get("date", "") + " " + item.get("account", ""))
    
    all_official = " ".join(official_texts + website_texts + wechat_texts)
    
    # 提取论坛中的关键主张并逐一验证
    claims = []
    for cat in ['利好', '利空', '公告', '其他']:
        for item in guba.get(cat, []):
            claims.append(item)
    
    if not claims:
        lines.append("  无论坛消息需要验证")
        return "\n".join(lines)
    
    verified_count = 0
    unverified_count = 0
    false_count = 0
    
    # 关键词-验证规则映射
    verification_rules = {
        "嘉立创": {
            "keywords_official": ["嘉立创", "战略配售", "IPO", "战投", "参股", "协同"],
            "claim": "康冠参与嘉立创IPO战略配售",
            "note": "官方公告中无此披露，但公众号可能有发布",
        },
        "涨停": {
            "keywords_official": [],
            "claim": "涨停",
            "note": "需核验实际日线数据（论坛常夸大涨幅为\"涨停\"）",
        },
        "专利": {
            "keywords_official": ["专利"],
            "claim": "专利相关",
            "note": "可在官网新闻中验证",
        },
        "闺蜜机": {
            "keywords_official": ["闺蜜机", "KTC", "新品", "Chinajoy"],
            "claim": "KTC发布AI闺蜜机新品",
            "note": "官网近期新闻（5-6月）中无对应内容，未在官方渠道证实",
        },
        "浮盈": {
            "keywords_official": ["浮盈", "投资收益"],
            "claim": "嘉立创战投浮盈",
            "note": "官方未披露具体浮盈数据",
        },
    }
    
    checked_claims = set()
    for claim_item in claims[:8]:
        title = claim_item.get("title", "")
        
        # 匹配验证规则（跳过不相关的股票专用规则）
        matched_rules = []
        for keyword, rule in verification_rules.items():
            if keyword in title and keyword not in checked_claims:
                # 嘉立创/浮盈/闺蜜机规则仅对康冠科技生效
                if keyword in ("嘉立创", "浮盈", "闺蜜机") and "康冠" not in company_name:
                    continue
                matched_rules.append((keyword, rule))
                checked_claims.add(keyword)
        
        for kw, rule in matched_rules:
            # 检查官方渠道是否有佐证
            found_official = any(
                ok in all_official for ok in rule.get("keywords_official", [])
            )
            
            if found_official:
                lines.append(f"  ✅ [{kw}] {rule['claim']}")
                lines.append(f"     → 官方渠道有佐证")
                verified_count += 1
            elif rule["keywords_official"]:
                lines.append(f"  ❌ [{kw}] {rule['claim']}")
                lines.append(f"     → {rule['note']}")
                false_count += 1
            else:
                lines.append(f"  ⚠️ [{kw}] {rule['claim']}")
                lines.append(f"     → {rule['note']}")
                unverified_count += 1
    
    # 总结
    total = verified_count + unverified_count + false_count
    
    # 通用关键词检测：提取论坛标题中未匹配的显著词，与官方来源比对
    generic_signals = ["回购", "分红", "业绩", "增持", "减持", "重组", "定增", "中标",
                      "合同", "补贴", "处罚", "立案", "问询函", "异常波动", "基药",
                      "创新药", "获批", "注册", "新品", "量产", "扩产", "降价"]
    for claim_item in claims[:8]:
        title = claim_item.get("title", "")
        for sig in generic_signals:
            if sig in title and sig not in checked_claims:
                checked_claims.add(sig)
                found = sig in all_official
                if found:
                    lines.append(f"  ✅ [{sig}] 论坛提及\"{sig}\"")
                    lines.append(f"     → 官方渠道有相关内容")
                    verified_count += 1
                else:
                    lines.append(f"  🔍 [{sig}] 论坛提及\"{sig}\"")
                    lines.append(f"     → 官方渠道未直接匹配，需进一步核实")
                    unverified_count += 1
    
    if total > 0 or verified_count + unverified_count + false_count > total:
        total = verified_count + unverified_count + false_count
    if total > 0:
        lines.append("")
        lines.append(f"  验证结果: ✅{verified_count}条可验证  ❌{false_count}条无佐证/不实  ⚠️{unverified_count}条待核实")
    
    return "\n".join(lines)


# 微信可用性缓存（同一扫描会话中如果微信连续失败则跳过）
_wechat_available = True
_wechat_fail_count = 0

def multi_channel_news(symbol: str) -> str:
    """
    多渠道消息汇总（并行版）：官方公告 + 公司官网 + 公众号 + 股吧
    4个源同时请求。代理自动管理——用时开启，用后关闭。
    """
    global _wechat_available, _wechat_fail_count
    company_name = _get_company_name(symbol)
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from quant.proxy_manager import ProxyGuard

    # 代理管理：仅在需要时开启
    with ProxyGuard():
        # 并行获取5个源（代理由外层统一管理）
        results = {}
        tasks = {
        'official': (fetch_official_announcements, (symbol,)),
        'website': (fetch_company_website_news, (symbol,)),
        'guba': (fetch_news, (symbol,)),
        'wiki': (fetch_wikipedia, (symbol, company_name)),
    }
    if _wechat_available:
        tasks['wechat'] = (fetch_wechat_articles, (symbol,))

    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {executor.submit(fn, *args): name for name, (fn, args) in tasks.items()}
        for future in as_completed(futures, timeout=12):
            name = futures[future]
            try:
                results[name] = future.result(timeout=8)
            except Exception:
                results[name] = {'error': '请求超时或失败'}

    # 确保4个源都有结果
    for name in tasks:
        if name not in results:
            results[name] = {'error': '未执行'}

    # 微信健康检查：连续3次无结果则自动跳过后续
    if 'wechat' in tasks:
        wc = results.get('wechat', {})
        if wc.get('error') or not wc.get('items'):
            _wechat_fail_count += 1
            if _wechat_fail_count >= 3:
                _wechat_available = False
        else:
            _wechat_fail_count = 0
    
    lines = []
    lines.append(f"📰 {company_name} {symbol} 多渠道消息汇总")
    lines.append("=" * 55)
    lines.append("来源可靠性: ★ 官方公告 > ◆ 公众号 > ▲ 公司官网 > ? 财经论坛 > 🌐 Wikipedia")
    lines.append("")
    
    # 1. 官方公告（★）
    lines.append("━" * 40)
    lines.append("★ 官方公告（深交所 / 上交所）")
    lines.append("━" * 40)
    official = results["official"]
    if "error" in official:
        lines.append(f"  ⚠️ {official['error']}")
    elif not official.get('items'):
        lines.append("  近期无相关公告")
    else:
        for item in official['items']:
            lines.append(f"  [{item['date']}] {item['title'][:70]}")
    
    # 2. 公司官网新闻（▲）
    lines.append("")
    lines.append("━" * 40)
    website = results["website"]
    web_url = website.get('url', '')
    lines.append(f"▲ 公司官网新闻（{web_url or '搜索中...'}）")
    lines.append("━" * 40)
    if "error" in website:
        lines.append(f"  ⚠️ {website['error']}")
    elif not website.get('items'):
        lines.append("  近期无新闻")
    else:
        for item in website['items']:
            lines.append(f"  [{item['date']}] {item['title'][:70]}")
    
    # 3. 微信公众号（◆）
    lines.append("")
    lines.append("━" * 40)
    lines.append("◆ 微信公众号（搜狗微信搜索）")
    lines.append("━" * 40)
    wechat = results.get("wechat", {"error": "微信搜索已跳过（连续超时）"})
    if "error" in wechat:
        lines.append(f"  ⚠️ {wechat['error']}")
    elif not wechat.get('items'):
        lines.append("  未搜索到相关文章")
    else:
        for item in wechat['items']:
            account = item.get('account', '')
            acc_str = f" [{account}]" if account else ""
            lines.append(f"  [{item['date']}] {item['title'][:65]}{acc_str}")
    
    # 4. 股吧论坛（？ - 非官方，仅供参考）
    lines.append("")
    lines.append("━" * 40)
    lines.append("? 东方财富股吧（非官方论坛，仅供参考）")
    lines.append("━" * 40)
    guba = results["guba"]
    if "error" in guba:
        lines.append(f"  ⚠️ {guba['error']}")
    else:
        lines.append(f"  市场情绪: {guba.get('market_sentiment','?')}")
        for cat, label in [('利好', '🟢'), ('利空', '🔴'), ('公告', '📋')]:
            for item in guba.get(cat, [])[:3]:
                lines.append(f"  {label} [{item['date']}] {item['title'][:60]}")
    
    lines.append("")
    lines.append("━" * 40)
    lines.append("⚠️ 以★和▲来源为准，?来源须交叉验证")
    lines.append("")
    
    # 5. Wikipedia 背景资料
    lines.append("━" * 40)
    lines.append("🌐 Wikipedia（背景资料，需代理）")
    lines.append("━" * 40)
    wiki = results.get("wiki", {})
    if "error" in wiki:
        lines.append(f"  ⚠️ {wiki['error']}")
    elif not wiki.get('items'):
        lines.append("  未找到相关条目")
    else:
        for item in wiki['items']:
            lines.append(f"  📖 {item['title'][:60]}")
            if item.get('content'):
                lines.append(f"     {item['content'][:120]}")
    lines.append("")

    # 6. 交叉验证
    lines.append(verify_news(official, website, wechat, guba, wiki, company_name))
    
    return "\n".join(lines)


if __name__ == "__main__":
    print("=== 001308 新闻模块测试 ===")
    result = fetch_news("001308")
    print(json.dumps(result, ensure_ascii=False, indent=2))
