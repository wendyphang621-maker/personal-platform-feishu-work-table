# -*- coding: utf-8 -*-
"""
行业资讯自动化采集脚本
两大业务：手机硬件(phone) / 穆斯林跨境服饰(clothes)，数据物理隔离

使用方法:
  python news_auto.py --fetch       立即抓取（手动即时模式，适配周末临时更新）
  python news_auto.py --watch       常驻挂机模式，等待定时抓取
  python news_auto.py --fetch --serve  抓取后启动HTTP预览服务
  python news_auto.py --serve       仅启动HTTP预览服务（端口8088）

依赖: requests, sumy, lxml, schedule
"""

import json
import os
import re
import sys
import hashlib
import time
import random
import traceback
from datetime import datetime

# ========== Windows 终端编码双重兜底 ==========
if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
    # 兜底: 如果 stdout 编码仍不支持，替换为 ascii 安全模式
    import io as _io
    try:
        if hasattr(sys.stdout, 'encoding') and sys.stdout.encoding and sys.stdout.encoding.lower() not in ('utf-8', 'utf8', 'cp65001'):
            sys.stdout = _io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace', line_buffering=True)
            sys.stderr = _io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace', line_buffering=True)
    except Exception:
        pass

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_BASE = os.path.join(SCRIPT_DIR, "资讯导出")
OUTPUT_PHONE = os.path.join(OUTPUT_BASE, "手机硬件资讯")
OUTPUT_CLOTHES = os.path.join(OUTPUT_BASE, "穆斯林服饰资讯")
SERVER_PORT = 8088
ENABLE_HTTP_PREVIEW = False  # 日常办公默认关闭，仅抓取不占端口
# ========== 端口永久约定 ==========
# 8088 = Python 爬虫 HTTP 服务（仅 JSON 资讯接口，不承载任何前端静态文件）
# 8089 = 前端工作台独立静态服务（index.html / JS / CSS，需要内网访问时启用）
# file:// = 日常主力方式：双击 index.html 打开工作台，无需启动任何端口
# 永远不要用 localhost:8088/index.html 打开工作台（爬虫害不承载前端页面）

os.makedirs(OUTPUT_PHONE, exist_ok=True)
os.makedirs(OUTPUT_CLOTHES, exist_ok=True)

# ========== 飞书 Webhook（用户自行填入） ==========
FEISHU_WEBHOOK = ""

# ========== 一、数据源配置（固化网址，用户可增删，不可改变分区结构） ==========

# 【rss_phone】手机硬件 RSS 源
rss_phone = [
    ("爱范儿", "https://www.ifanr.com/feed"),
    ("IT之家", "https://www.ithome.com/rss"),
    ("驱动之家硬件", "https://rss.mydrivers.com/Rss.aspx?cid=3"),
    ("CNET-Mobile", "https://feed.cnet.com/feed/topics/mobile"),
    ("GSMArena", "https://www.gsmarena.com/rss-news-reviews.php3"),
    ("TheNextWeb-Mobile", "https://www.thenextweb.com/mobile/feed"),
]

# 【web_phone】手机硬件 普通网页源
web_phone = [
    ("爱范儿手机板块", "https://www.ifanr.com/phone"),
    ("cnBeta手机频道", "https://cnBeta.com/phone"),
    ("PCmag手机硬件", "https://www.pcmag.com/categories/mobile-phones"),
]

# 【rss_clothes】穆斯林服饰 RSS（无公开可用源，固定空列表）
rss_clothes = []

# 【web_clothes】穆斯林服饰 普通网页
web_clothes = [
    ("Cifnews跨境服饰", "https://www.cifnews.com/article/124321"),
    ("服装跨境思考", "https://fzthinking.com/article/details/3188"),
    ("HijabStyle穿搭博客", "https://www.hijabstyle.co.uk/blog"),
    ("Halal时尚产业", "https://halalexpo.com/blog/modest-fashion-industry-2026"),
]

# ========== 二、爬虫防爬配置 ==========

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36 Edg/119.0.0.0",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 OPR/120.0.0.0",
]

# 域名请求限速: {domain: [timestamps]}
_domain_tracker = {}
DOMAIN_RATE_LIMIT = 2  # 单域名每分钟请求数上限


def _get_domain(url):
    try:
        from urllib.parse import urlparse
        return urlparse(url).netloc
    except Exception:
        return url


def _throttle_domain(url):
    domain = _get_domain(url)
    now = time.time()
    if domain not in _domain_tracker:
        _domain_tracker[domain] = []
    _domain_tracker[domain] = [t for t in _domain_tracker[domain] if now - t < 60]
    if len(_domain_tracker[domain]) >= DOMAIN_RATE_LIMIT:
        wait = 60 - (now - _domain_tracker[domain][0])
        if wait > 0:
            print(f"    [限速] 域名 {domain} 达上限，等待 {wait:.1f}s...")
            time.sleep(wait)
    _domain_tracker[domain].append(time.time())


def _polite_sleep():
    time.sleep(random.uniform(1.0, 5.0))


# ========== 三、HTTP 请求（requests 库） ==========

try:
    import requests
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False
    print("[WARN] 未安装 requests 库，请执行: pip install requests")


def _request_get(url, timeout=20, retries=3):
    """带防爬的 HTTP GET，支持重试，失败返回 None"""
    if not HAS_REQUESTS:
        return None
    for attempt in range(1, retries + 1):
        try:
            _throttle_domain(url)
            _polite_sleep()
            resp = requests.get(
                url,
                headers={
                    "User-Agent": random.choice(USER_AGENTS),
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                    "Accept-Encoding": "gzip, deflate",
                },
                timeout=timeout,
                allow_redirects=True,
            )
            resp.raise_for_status()
            return resp
        except Exception as e:
            print(f"    [重试 {attempt}/{retries}] {url[:60]}... → {e}")
            if attempt < retries:
                time.sleep(random.uniform(2, 5))
            else:
                print(f"    [失败] 超过重试上限，跳过本条")
                return None


# ========== 四、HTML / RSS 解析 ==========

try:
    from lxml import etree
    HAS_LXML = True
except ImportError:
    HAS_LXML = False

try:
    from lxml.html import fromstring as lxml_fromstring
    HAS_LXML_HTML = True
except ImportError:
    HAS_LXML_HTML = False


def clean_html(raw):
    if not raw:
        return ""
    text = re.sub(r"<[^>]+>", " ", raw)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&[a-z]+;", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def parse_rss_items(xml_text, source_name):
    items = []
    try:
        if HAS_LXML:
            root = etree.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)
            for elem in root.iter():
                tag = etree.QName(elem.tag).localname if "}" in str(elem.tag) else elem.tag
                if tag == "item":
                    title = clean_html(elem.findtext("title", ""))
                    link = elem.findtext("link", "").strip()
                    desc = clean_html(elem.findtext("description", ""))
                    if not title or len(title) < 4:
                        continue
                    items.append({
                        "title": title, "link": link,
                        "description": desc[:600] if desc else "",
                        "source": source_name,
                    })
            # Atom fallback
            if not items:
                ns_atom = "http://www.w3.org/2005/Atom"
                for entry in root.iter("{%s}entry" % ns_atom):
                    title = clean_html(entry.findtext("{%s}title" % ns_atom, ""))
                    link_el = entry.find("{%s}link" % ns_atom)
                    link = link_el.get("href", "") if link_el is not None else ""
                    desc = clean_html(entry.findtext("{%s}summary" % ns_atom, ""))
                    if title and len(title) >= 4:
                        items.append({
                            "title": title, "link": link,
                            "description": desc[:600] if desc else "",
                            "source": source_name,
                        })
        else:
            # 纯 Python xml.etree 降级
            import xml.etree.ElementTree as ET
            root = ET.fromstring(xml_text)
            for item in root.iter("item"):
                title = clean_html(item.findtext("title", ""))
                link = item.findtext("link", "").strip()
                desc = clean_html(item.findtext("description", ""))
                if title and len(title) >= 4:
                    items.append({
                        "title": title, "link": link,
                        "description": desc[:600] if desc else "",
                        "source": source_name,
                    })
    except Exception as e:
        print(f"    [WARN] RSS 解析异常: {e}")
    return items


def extract_web_article(url, source_name):
    """抓取普通网页，尝试提取正文标题和描述"""
    resp = _request_get(url)
    if resp is None:
        return None
    try:
        html = resp.text
        title = ""
        desc = ""
        if HAS_LXML_HTML:
            tree = lxml_fromstring(html)
            # 标题: <title> 或 <h1>
            title_el = tree.find(".//title")
            if title_el is not None and title_el.text:
                title = clean_html(title_el.text)
            if not title:
                h1 = tree.find(".//h1")
                if h1 is not None:
                    title = clean_html(h1.text or "")
            # 描述: meta description
            meta_desc = tree.find(".//meta[@name='description']")
            if meta_desc is not None:
                desc = clean_html(meta_desc.get("content", ""))
            if not desc:
                og_desc = tree.find(".//meta[@property='og:description']")
                if og_desc is not None:
                    desc = clean_html(og_desc.get("content", ""))
            # 正文片段: 取最大的 <p>
            if not desc:
                paragraphs = tree.findall(".//p")
                longest = ""
                for p in paragraphs:
                    ptext = clean_html(p.text or "")
                    if len(ptext) > len(longest):
                        longest = ptext
                desc = longest[:300]
        else:
            # 降级: 正则提取
            m_title = re.search(r"<title[^>]*>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
            if m_title:
                title = clean_html(m_title.group(1))
            m_desc = re.search(r'<meta\s+name="description"\s+content="([^"]*)"', html, re.IGNORECASE)
            if m_desc:
                desc = clean_html(m_desc.group(1))
            if not desc:
                desc = clean_html(re.sub(r"<[^>]+>", " ", html))[:300]

        if not title or len(title) < 4:
            return None
        return {
            "title": title,
            "link": url,
            "description": desc,
            "source": source_name,
        }
    except Exception as e:
        print(f"    [WARN] 网页解析异常: {e}")
        return None


# ========== 五、AI 全链路处理 ==========

# --- 5.1 翻译 ---

def _contains_chinese(text):
    if not text:
        return False
    zh_chars = sum(1 for c in text if '\u4e00' <= c <= '\u9fff')
    return zh_chars / max(len(text), 1) > 0.3


def translate_to_zh(text):
    """谷歌免费 HTTP 翻译接口，不通则保留原文"""
    if not text or not text.strip():
        return text
    if _contains_chinese(text):
        return text
    if not HAS_REQUESTS:
        return text
    try:
        resp = requests.get(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": "auto", "tl": "zh-CN", "dt": "t", "q": text[:1500]},
            headers={"User-Agent": random.choice(USER_AGENTS)},
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json()
            if data and data[0]:
                translated = "".join(seg[0] for seg in data[0] if seg[0])
                if translated:
                    return translated
    except Exception as e:
        print(f"    [WARN] 翻译接口异常: {e}，保留原文")
    return text


# --- 5.2 摘要 ---

try:
    from sumy.nlp.tokenizers import Tokenizer as SumyTokenizer
    from sumy.parsers.plaintext import PlaintextParser
    from sumy.summarizers.lsa import LsaSummarizer
    HAS_SUMY = True
except ImportError:
    HAS_SUMY = False
    print("[WARN] 未安装 sumy 库，摘要将使用本地抽取降级。安装: pip install sumy")


def _fallback_summary(text, max_len=150):
    sentences = re.split(r"[。.!?！？;；\n·]+", text)
    sentences = [s.strip() for s in sentences if len(s.strip()) >= 5]
    summary = " ".join(sentences[:3])
    if len(summary) > max_len:
        summary = summary[:max_len - 3] + "..."
    if not summary:
        summary = text[:max_len - 3] + "..." if len(text) > max_len else text
    return summary


def generate_summary(title, description, max_len=150, min_len=80):
    """sumy LSA 摘要，异常降级为本地抽取，字数锁定 80~150"""
    text = f"{title}。{description}" if description else title
    if not text.strip():
        return title

    summary = ""
    if HAS_SUMY and len(text) > 30:
        try:
            parser = PlaintextParser.from_string(text, SumyTokenizer("chinese"))
            summarizer = LsaSummarizer()
            sents = summarizer(parser.document, 2)
            summary = " ".join(str(s) for s in sents)
        except Exception:
            summary = ""

    if not summary or len(summary) < min_len:
        fb = _fallback_summary(text, max_len)
        if len(fb) >= min_len:
            summary = fb
        else:
            summary = (summary + "。" + fb) if summary else fb

    if len(summary) < min_len:
        raw = description or title
        need = min_len - len(summary)
        extra = raw[:need + 10]
        summary = summary + extra

    if len(summary) > max_len:
        summary = summary[:max_len - 3] + "..."
    return summary


# --- 5.3 标签（5固定标签，中英关键词匹配） ---

TAG_KEYWORDS = {
    "供应链": {
        "zh": ["供应链", "芯片", "元器件", "半导体", "晶圆", "封装", "代工", "PCB", "原材料",
               "涨价", "短缺", "产能", "产量", "库存", "备货", "采购", "交期", "MCU", "传感器",
               "电池", "屏幕", "模组", "光刻", "电阻", "电容"],
        "en": ["supply chain", "chip", "semiconductor", "wafer", "package", "assembly",
               "PCB", "raw material", "hike", "shortage", "capacity", "production",
               "inventory", "procurement", "lead time", "component"]
    },
    "合规认证": {
        "zh": ["认证", "合规", "CE", "FCC", "RoHS", "FDA", "UL", "CCC", "检测", "标准",
               "法规", "指令", "REACH", "WEEE", "电池指令", "包装指令"],
        "en": ["certification", "compliance", "standard", "regulation", "directive",
               "testing", "CE", "FCC", "RoHS", "FDA", "UL", "REACH", "WEEE"]
    },
    "物流": {
        "zh": ["物流", "海运", "空运", "快递", "运输", "仓储", "港口", "关税", "清关",
               "货代", "航运", "包裹", "配送", "FBA", "海外仓"],
        "en": ["logistics", "shipping", "freight", "ocean", "air freight", "express",
               "delivery", "warehouse", "port", "tariff", "clearance", "FBA"]
    },
    "新品动态": {
        "zh": ["新品", "发布", "推出", "亮相", "首发", "上市", "发布会上", "旗舰",
               "新机", "新款", "首发", "debut", "launch", "unveil"],
        "en": ["launch", "release", "unveil", "debut", "new product", "announce",
               "introduction", "flagship"]
    },
    "外贸行情": {
        "zh": ["出口", "外销", "海外市场", "跨境", "电商", "外贸", "订单", "客户",
               "美国", "欧盟", "东南亚", "中东", "拉美", "非洲", "日本", "韩国",
               "关税", "贸易战", "禁令", "限制"],
        "en": ["export", "overseas", "cross-border", "e-commerce", "foreign trade",
               "order", "US market", "EU market", "Southeast Asia", "Middle East",
               "tariff", "trade war", "ban", "restriction", "Amazon", "eBay"]
    },
}

ALL_TAGS = list(TAG_KEYWORDS.keys())


def match_best_tag(title, description=""):
    """5个固定标签，返回最优1个"""
    text = (title + " " + description).lower()
    scores = {}
    for tag, kw in TAG_KEYWORDS.items():
        score = 0
        for kw_zh in kw["zh"]:
            if kw_zh.lower() in text:
                score += 2
        for kw_en in kw["en"]:
            if kw_en.lower() in text:
                score += 1
        scores[tag] = score
    best = max(scores, key=scores.get)
    if scores[best] == 0:
        return "外贸行情"
    return best


# --- 5.4 去重 ---

def _dedup_key(title, link):
    raw = f"{title}|{link}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


# ========== 六、抓取主流程 ==========

def _collect_sources(industry):
    """根据业务返回 (rss_list, web_list)"""
    if industry == "phone":
        return rss_phone, web_phone
    elif industry == "clothes":
        return rss_clothes, web_clothes
    return [], []


def _fetch_industry(industry):
    """抓取单个业务的全部资讯，返回 items 列表"""
    rss_list, web_list = _collect_sources(industry)
    all_items = []

    source_label = "手机硬件" if industry == "phone" else "穆斯林服饰"

    print(f"\n  [{source_label}] RSS 源 ({len(rss_list)} 个)...")
    for name, url in rss_list:
        print(f"    抓取: {name}")
        resp = _request_get(url)
        if resp is None:
            print(f"      → 失败")
            continue
        items = parse_rss_items(resp.text, name)
        print(f"      → {len(items)} 条")
        all_items.extend(items)

    print(f"  [{source_label}] 网页源 ({len(web_list)} 个)...")
    for name, url in web_list:
        print(f"    抓取: {name}")
        item = extract_web_article(url, name)
        if item:
            all_items.append(item)
            print(f"      → 1 条")
        else:
            print(f"      → 失败")

    return all_items


def _process_items(items, industry):
    """对原始 items 执行: 翻译 → 摘要 → 标签 → 去重"""
    processed = []
    seen_hashes = set()
    total = len(items)

    for idx, item in enumerate(items):
        title = item.get("title", "").strip()
        link = item.get("link", "").strip()
        desc = item.get("description", "")
        source = item.get("source", "")

        if not title or len(title) < 4:
            continue

        # 去重检查
        h = _dedup_key(title, link)
        if h in seen_hashes:
            continue
        seen_hashes.add(h)

        # 翻译标题和描述
        title_zh = translate_to_zh(title)
        desc_zh = translate_to_zh(desc) if desc else ""

        # 生成摘要
        summary = generate_summary(title_zh, desc_zh)

        # 匹配标签
        tag = match_best_tag(title_zh, desc_zh)

        processed.append({
            "id": h,
            "title": title_zh,
            "tag": tag,
            "desc": summary,
            "link": link,
            "date": datetime.now().strftime("%Y年%m月%d日"),
            "industry": industry,
        })

        if (idx + 1) % 10 == 0 or idx == total - 1:
            print(f"    处理进度: {idx + 1}/{total}")

    return processed


def _build_news_backup(items, industry):
    """构建工作台 news_backup v3.0 JSON 结构"""
    return {
        "_type": "news_backup",
        "_industry": industry,
        "_exportTime": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "_version": "3.0",
        "items": items,
    }


def _save_news_json(data, industry):
    """保存 JSON 到对应业务目录"""
    today = datetime.now().strftime("%Y%m%d")
    if industry == "phone":
        out_dir = OUTPUT_PHONE
        filename = f"phone_{today}.json"
    else:
        out_dir = OUTPUT_CLOTHES
        filename = f"clothes_{today}.json"

    filepath = os.path.join(out_dir, filename)
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"  💾 已保存: {filepath} ({len(data['items'])} 条)")
    return filepath


def _push_feishu(filepaths):
    """推送 JSON 文件到飞书群"""
    if not FEISHU_WEBHOOK or FEISHU_WEBHOOK.strip() == "":
        print("[推送] 飞书 Webhook 未配置，跳过推送")
        return
    if not HAS_REQUESTS:
        print("[推送] 缺少 requests 库，跳过推送")
        return

    for fp in filepaths:
        try:
            print(f"  [推送] 上传 {os.path.basename(fp)} ...")
            with open(fp, "rb") as f:
                resp = requests.post(
                    FEISHU_WEBHOOK,
                    files={"file": (os.path.basename(fp), f, "application/json")},
                    timeout=30,
                )
            if resp.status_code == 200:
                result = resp.json()
                if result.get("code") == 0 or result.get("StatusCode") == 0:
                    print(f"  ✅ 推送成功")
                else:
                    print(f"  ⚠️ 飞书返回: {result}")
            else:
                print(f"  ⚠️ HTTP {resp.status_code}")
        except Exception as e:
            print(f"  [WARN] 推送失败: {e}，本地JSON文件已生成，可手动转发")


# ========== 七、主抓取入口 ==========

def run_fetch():
    print("=" * 60)
    print(f"  行业资讯自动化抓取 - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)

    filepaths = []

    for industry, label in [("phone", "手机硬件"), ("clothes", "穆斯林服饰")]:
        print(f"\n{'─' * 50}")
        print(f"  ▶ 抓取业务: {label}")
        print(f"{'─' * 50}")

        rss_list, web_list = _collect_sources(industry)
        if not rss_list and not web_list:
            print(f"  ⚠️ {label} 无任何数据源配置，跳过")
            continue

        try:
            raw_items = _fetch_industry(industry)
            print(f"\n  原始抓取: {len(raw_items)} 条")

            items = _process_items(raw_items, industry)
            print(f"  处理后: {len(items)} 条")

            backup = _build_news_backup(items, industry)
            fp = _save_news_json(backup, industry)
            filepaths.append(fp)
        except Exception as e:
            print(f"  [ERROR] {label} 抓取异常: {e}")
            traceback.print_exc()

    # 飞书推送
    if filepaths:
        print(f"\n{'─' * 50}")
        print("  ▶ 飞书推送")
        _push_feishu(filepaths)

    print(f"\n{'=' * 60}")
    print(f"  ✅ 抓取完成 - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'=' * 60}")

    return filepaths


# ========== 八、定时调度 ==========

try:
    import schedule
    HAS_SCHEDULE = True
except ImportError:
    HAS_SCHEDULE = False


def _is_workday():
    return datetime.now().weekday() < 5  # 0=Monday ... 4=Friday


def _scheduled_job():
    """定时触发抓取，非工作日跳过"""
    if not _is_workday():
        print(f"  [定时] 今日非工作日，跳过抓取 ({datetime.now().strftime('%A')})")
        return
    try:
        run_fetch()
    except Exception as e:
        print(f"  [ERROR] 定时抓取异常: {e}")


def run_watch():
    """常驻挂机模式，等待定时触发"""
    if not HAS_SCHEDULE:
        print("[ERROR] 未安装 schedule 库，请执行: pip install schedule")
        print("  降级为轮询模式...")
        _watch_polling()
        return

    schedule.every().day.at("09:05").do(_scheduled_job)
    schedule.every().day.at("18:40").do(_scheduled_job)

    print(f"\n🕐 常驻挂机模式已启动 - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"   定时规则: 周一至周五 09:05 / 18:40 自动抓取")
    print(f"   错过不补抓，电脑关机/休眠不堆积")
    print(f"   按 Ctrl+C 退出")
    print()

    while True:
        try:
            schedule.run_pending()
            time.sleep(20)
        except KeyboardInterrupt:
            print("\n常驻模式已退出")
            break
        except Exception as e:
            print(f"[ERROR] 调度异常: {e}")
            time.sleep(30)


def _watch_polling():
    """无 schedule 库时的降级轮询"""
    last_trigger_key = None
    while True:
        try:
            now = datetime.now()
            if not _is_workday():
                time.sleep(60)
                continue
            current_key = now.strftime("%H:%M")
            if current_key in ("09:05", "18:40") and last_trigger_key != current_key:
                last_trigger_key = current_key
                print(f"\n[{now.strftime('%H:%M:%S')}] 触发定时抓取")
                try:
                    run_fetch()
                except Exception as e:
                    print(f"  [ERROR] 抓取失败: {e}")
            time.sleep(30)
        except KeyboardInterrupt:
            print("\n常驻模式已退出")
            break


# ========== 九、HTTP 预览服务 ==========

def run_serve():
    import http.server
    import socketserver

    class JSONOnlyHandler(http.server.BaseHTTPRequestHandler):
        def end_headers(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            super().end_headers()

        def do_GET(self):
            if self.path.startswith("/news.json"):
                self._serve_news()
                return
            if self.path in ("/", "/health", "/status"):
                self._serve_health()
                return
            self.send_response(404)
            self.end_headers()
            self.wfile.write(json.dumps({"error": "not_found", "hint": "仅支持 /news.json 接口"}, ensure_ascii=False).encode("utf-8"))

        def do_POST(self):
            if self.path == "/push-github":
                self._handle_push_github()
                return
            self.send_response(404)
            self.end_headers()
            self.wfile.write(json.dumps({"error": "not_found"}, ensure_ascii=False).encode("utf-8"))

        def _serve_news(self):
            from urllib.parse import urlparse, parse_qs
            parsed = urlparse(self.path)
            query = parsed.query
            industry = "phone"
            if "industry=clothes" in query or "clothes" in self.path:
                industry = "clothes"

            today = datetime.now().strftime("%Y%m%d")
            out_dir = OUTPUT_PHONE if industry == "phone" else OUTPUT_CLOTHES
            prefix = "phone" if industry == "phone" else "clothes"

            target = os.path.join(out_dir, f"{prefix}_{today}.json")
            if not os.path.exists(target):
                import glob
                files = sorted(glob.glob(os.path.join(out_dir, f"{prefix}_*.json")), reverse=True)
                if files:
                    target = files[0]

            if os.path.exists(target):
                with open(target, "rb") as f:
                    content = f.read()
                self.send_response(200)
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
            else:
                self.send_response(404)
                self.end_headers()
                self.wfile.write(json.dumps({"error": f"{industry} 资讯尚未生成", "hint": "请先运行 python news_auto.py --fetch"}, ensure_ascii=False).encode("utf-8"))

        def _serve_health(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({
                "service": "news_auto",
                "port": SERVER_PORT,
                "endpoints": {
                    "phone": f"http://localhost:{SERVER_PORT}/news.json",
                    "clothes": f"http://localhost:{SERVER_PORT}/news.json?industry=clothes",
                },
                "note": "此端口仅提供 JSON 接口，不承载前端页面。前端请使用 file:// 或独立 8089 端口"
            }, ensure_ascii=False).encode("utf-8"))

        def _handle_push_github(self):
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                body = self.rfile.read(content_length).decode('utf-8')
                data = json.loads(body)

                phone_items = data.get('phoneItems', [])
                clothes_items = data.get('clothesItems', [])
                today = data.get('today', datetime.now().strftime("%Y-%m-%d"))

                html_content = self._build_github_html(today, phone_items, clothes_items)

                output_dir = os.path.join(SCRIPT_DIR, "资讯导出")
                html_path = os.path.join(output_dir, f"行业简报_{today}.html")
                with open(html_path, "w", encoding="utf-8") as f:
                    f.write(html_content)

                result = self._git_push(html_path)

                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))

            except Exception as e:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(json.dumps({
                    "success": False,
                    "message": str(e)
                }, ensure_ascii=False).encode("utf-8"))

        def _build_github_html(self, today, phone_items, clothes_items):
            TAG_META = {
                '供应链': {'color': '#0ea5e9', 'cn': '供应链'},
                '合规认证': {'color': '#10b981', 'cn': '合规认证'},
                '物流': {'color': '#f59e0b', 'cn': '物流'},
                '新品动态': {'color': '#ef4444', 'cn': '新品动态'},
                '外贸行情': {'color': '#8b5cf6', 'cn': '外贸行情'},
            }
            FALLBACK_TAG_META = {'市场动态': {'color': '#3b82f6', 'cn': '市场动态'}, '海外政策': {'color': '#f97316', 'cn': '海外政策'}}

            def tag_meta(tag):
                return TAG_META.get(tag, FALLBACK_TAG_META.get(tag, {'color': '#64748b', 'cn': tag or '其他'}))

            def card_html(item):
                meta = tag_meta(item.get('tag'))
                date_str = item.get('date', '')
                tag = item.get('tag') or '外贸行情'
                title = item.get('title') or '（无标题）'
                desc = item.get('desc') or ''
                link = item.get('link') or ''

                if link:
                    link_html = f'<a href="{link}" target="_blank" rel="noopener" style="color:{meta["color"]};font-weight:500;text-decoration:none;">查看原文 →</a>'
                else:
                    link_html = '<span style="color:#cbd5e1;cursor:not-allowed;">查看原文（无链接）</span>'

                desc_html = desc if desc else '<span style="color:#cbd5e1;font-style:italic;">暂无摘要</span>'

                return f'''
              <div class="news-card" style="background:#fff;border-radius:12px;padding:18px 20px;box-shadow:0 1px 3px rgba(0,0,0,0.06);border:1px solid #f1f5f9;transition:box-shadow .2s,transform .2s;display:flex;flex-direction:column;gap:8px;">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
                  <span style="background:{meta["color"]};color:#fff;padding:3px 10px;border-radius:12px;font-size:12px;font-weight:600;letter-spacing:0.5px;">{meta["cn"]}</span>
                  <span style="color:#94a3b8;font-size:12px;">{date_str}</span>
                </div>
                <div style="font-size:15px;font-weight:600;color:#1e293b;line-height:1.5;">{title}</div>
                <div style="font-size:13px;color:#475569;line-height:1.7;">{desc_html}</div>
                <div style="margin-top:auto;padding-top:8px;border-top:1px solid #f1f5f9;font-size:12px;display:flex;justify-content:space-between;align-items:center;">
                  {link_html}
                </div>
              </div>'''

            def section_html(tag, items_list):
                meta = tag_meta(tag)
                if not items_list:
                    return f'''
                <div style="margin-bottom:32px;">
                  <h2 style="font-size:18px;font-weight:700;color:{meta["color"]};margin:0 0 14px;padding-bottom:10px;border-bottom:2px solid {meta["color"]};">{meta["cn"]}</h2>
                  <div style="text-align:center;color:#cbd5e1;padding:24px;font-size:13px;">暂无该分类资讯</div>
                </div>'''
                cards = ''.join(card_html(item) for item in items_list)
                return f'''
                <div style="margin-bottom:32px;">
                  <h2 style="font-size:18px;font-weight:700;color:{meta["color"]};margin:0 0 14px;padding-bottom:10px;border-bottom:2px solid {meta["color"]};">{meta["cn"]} <span style="font-size:13px;font-weight:400;color:#94a3b8;margin-left:6px;">({len(items_list)} 条)</span></h2>
                  <div class="grid">{cards}</div>
                </div>'''

            def industry_section(industry, items, title, gradient):
                groups = {}
                all_tags = list(TAG_META.keys()) + list(FALLBACK_TAG_META.keys())
                for t in all_tags:
                    groups[t] = []
                for item in items:
                    t = item.get('tag') or '外贸行情'
                    if t not in groups:
                        groups[t] = []
                    groups[t].append(item)
                sections = ''.join(section_html(t, groups.get(t, [])) for t in all_tags)
                total_count = len(items)
                return f'''
              <div style="background:linear-gradient(135deg,{gradient});color:#fff;border-radius:12px;padding:20px 24px;margin-bottom:28px;">
                <div style="font-size:20px;font-weight:700;">{title}资讯简报</div>
                <div style="font-size:13px;opacity:0.9;margin-top:4px;">共 {total_count} 条资讯 · 生成日期 {today}</div>
              </div>
              {sections if total_count > 0 else '<div style="text-align:center;color:#94a3b8;padding:60px 20px;font-size:14px;">当前业务暂无资讯</div>'}'''

            phone_section = industry_section('phone', phone_items, '手机硬件', '#0ea5e9,#8b5cf6')
            clothes_section = industry_section('clothes', clothes_items, '穆斯林服饰', '#10b981,#f59e0b')
            total_count = len(phone_items) + len(clothes_items)

            return f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>行业简报 · {today}</title>
<style>
  * {{ margin:0; padding:0; box-sizing:border-box; }}
  body {{ font-family: "Microsoft YaHei", "PingFang SC", Arial, sans-serif; background: #f8fafc; color: #334155; line-height: 1.6; }}
  .container {{ max-width: 1200px; margin: 0 auto; padding: 28px 24px 60px; }}
  .grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; }}
  .news-card:hover {{ box-shadow: 0 8px 24px rgba(0,0,0,0.10) !important; transform: translateY(-2px); }}
  .toolbar {{ position: sticky; top: 0; z-index: 50; background: rgba(255,255,255,0.95); backdrop-filter: blur(8px); padding: 14px 24px; border-bottom: 1px solid #e2e8f0; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin: -28px -24px 24px; }}
  .title-area h1 {{ font-size: 22px; color: #0f172a; font-weight: 700; }}
  .title-area .date {{ font-size: 13px; color: #64748b; margin-top: 2px; }}
  @media (max-width: 900px) {{ .grid {{ grid-template-columns: repeat(2, 1fr); }} }}
  @media (max-width: 600px) {{ .grid {{ grid-template-columns: 1fr; }} .container {{ padding: 16px 14px 40px; }} .toolbar {{ margin: -16px -14px 20px; padding: 10px 14px; }} .title-area h1 {{ font-size: 17px; }} }}
</style>
</head>
<body>
<div class="toolbar">
  <div class="title-area">
    <h1>📊 行业资讯简报</h1>
    <div class="date">{today} · 手机硬件 & 穆斯林跨境服饰 · 共 {total_count} 条</div>
  </div>
</div>
<div class="container">
  {phone_section}
  {clothes_section}
</div>
</body>
</html>'''

        def _git_push(self, html_path):
            import subprocess
            import shutil

            repo_dir = os.path.join(SCRIPT_DIR, "github_pages")
            os.makedirs(repo_dir, exist_ok=True)

            shutil.copy(html_path, os.path.join(repo_dir, "index.html"))

            try:
                subprocess.run(
                    ["git", "init"],
                    cwd=repo_dir,
                    capture_output=True,
                    text=True,
                    check=True
                )
            except subprocess.CalledProcessError:
                pass

            try:
                subprocess.run(
                    ["git", "config", "user.email", "bot@workbuddy.local"],
                    cwd=repo_dir,
                    capture_output=True,
                    text=True,
                    check=True
                )
                subprocess.run(
                    ["git", "config", "user.name", "WorkBuddy Bot"],
                    cwd=repo_dir,
                    capture_output=True,
                    text=True,
                    check=True
                )
                subprocess.run(
                    ["git", "add", "."],
                    cwd=repo_dir,
                    capture_output=True,
                    text=True,
                    check=True
                )
                subprocess.run(
                    ["git", "commit", "-m", f"Update news briefing {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"],
                    cwd=repo_dir,
                    capture_output=True,
                    text=True,
                    check=True
                )

                remote_url = "https://github.com/wendyphang621/personal-platform-feishu-work-table.git"
                try:
                    subprocess.run(
                        ["git", "remote", "add", "origin", remote_url],
                        cwd=repo_dir,
                        capture_output=True,
                        text=True,
                        check=True
                    )
                except subprocess.CalledProcessError:
                    subprocess.run(
                        ["git", "remote", "set-url", "origin", remote_url],
                        cwd=repo_dir,
                        capture_output=True,
                        text=True,
                        check=True
                    )

                result = subprocess.run(
                    ["git", "push", "-u", "origin", "main", "--force"],
                    cwd=repo_dir,
                    capture_output=True,
                    text=True
                )

                if result.returncode == 0:
                    return {
                        "success": True,
                        "message": "推送成功",
                        "url": "https://wendyphang621.github.io/personal-platform-feishu-work-table/"
                    }
                else:
                    return {
                        "success": False,
                        "message": f"Git push failed: {result.stderr}"
                    }

            except Exception as e:
                return {
                    "success": False,
                    "message": str(e)
                }

        def log_message(self, fmt, *args):
            pass

    try:
        with socketserver.TCPServer(("", SERVER_PORT), JSONOnlyHandler) as httpd:
            print(f"\n📡 JSON 接口服务已启动 (端口: {SERVER_PORT})")
            print(f"   手机硬件: http://localhost:{SERVER_PORT}/news.json")
            print(f"   穆斯林服饰: http://localhost:{SERVER_PORT}/news.json?industry=clothes")
            print(f"   健康检查: http://localhost:{SERVER_PORT}/health")
            print(f"   ⚠️  此端口仅提供 JSON，不承载任何前端页面")
            print(f"   前端请使用: file:// 双击 index.html 或 8089 端口独立服务")
            print(f"   按 Ctrl+C 停止")
            httpd.serve_forever()
    except OSError as e:
        if "address already in use" in str(e).lower():
            print(f"[WARN] 端口 {SERVER_PORT} 已被占用，JSON 接口服务启动失败")
        else:
            raise


# ========== 十、命令行入口 ==========

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="行业资讯自动化采集（手机硬件 / 穆斯林服饰）")
    parser.add_argument("--fetch", action="store_true", help="手动即时模式：立即抓取一次（适配周末临时更新）")
    parser.add_argument("--watch", action="store_true", help="常驻挂机模式：等待定时自动抓取")
    parser.add_argument("--serve", action="store_true", help="仅启动 HTTP 预览服务")
    args = parser.parse_args()

    # 默认行为
    if not any([args.fetch, args.watch, args.serve]):
        args.fetch = True

    if args.fetch:
        run_fetch()
        if ENABLE_HTTP_PREVIEW:
            print("\n  [ENABLE_HTTP_PREVIEW=True] 启动 JSON 接口服务...")
            import threading
            server_thread = threading.Thread(target=run_serve, daemon=True)
            server_thread.start()
            try:
                print("  接口服务在后台运行，按 Ctrl+C 退出...")
                while True:
                    time.sleep(3600)
            except KeyboardInterrupt:
                print("\n  已退出")
        else:
            print("\n  抓取完成。HTTP 预览服务已关闭（ENABLE_HTTP_PREVIEW=False）")
            print("  日常使用：双击 index.html 即可打开工作台导入 JSON")
            print("  如需 JSON 接口：设置 ENABLE_HTTP_PREVIEW=True 或使用 --serve")

    elif args.watch:
        if ENABLE_HTTP_PREVIEW:
            import threading
            server_thread = threading.Thread(target=run_serve, daemon=True)
            server_thread.start()
        run_watch()

    elif args.serve:
        run_serve()