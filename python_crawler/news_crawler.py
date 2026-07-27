# -*- coding: utf-8 -*-
"""
WorkBuddy 资讯采集脚本 - 本地独立 Python 程序
==================================================
功能：
  1. RSS + 网页抓取（双数据源）
  2. 外文自动翻译为简体中文
  3. 自动生成 80~150 字摘要
  4. 自动分类打标（供应链/合规认证/物流/新品动态/外贸行情）
  5. 标题+URL 双重去重
  6. 自动分层存储 JSON 文件
  7. 定时调度 (09:10 / 18:40) — misfire_grace_time=0
  8. 微信文件传输助手推送
  9. 双业务隔离：手机硬件 / 穆斯林跨境服饰

运行模式：
  - 常驻挂机：等待定时自动执行
  - 手动即时：立即完整跑一遍

依赖：pip install -r requirements.txt
"""

import configparser
import hashlib
import json
import logging
import os
import random
import re
import sys
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

# Windows 终端编码修复
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')

SCRIPT_DIR = Path(__file__).parent.resolve()
EXPORT_DIR = SCRIPT_DIR / "资讯导出"
LOG_DIR = SCRIPT_DIR / "logs"
CONFIG_FILE = SCRIPT_DIR / "config.ini"

for d in [EXPORT_DIR / "手机硬件资讯", EXPORT_DIR / "穆斯林服饰资讯", LOG_DIR]:
    d.mkdir(parents=True, exist_ok=True)

# ========== 日志系统 ==========
log_file = LOG_DIR / f"crawler_{datetime.now().strftime('%Y%m%d')}.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(str(log_file), encoding='utf-8'),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("news_crawler")

# ========== UA 池 ==========
UA_POOL = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36 Edg/119.0.0.0",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Safari/605.1.15",
]

# ========== 业务分类 ==========
INDUSTRIES = {
    "phone": {
        "label": "手机硬件",
        "folder": EXPORT_DIR / "手机硬件资讯",
    },
    "clothes": {
        "label": "穆斯林跨境服饰",
        "folder": EXPORT_DIR / "穆斯林服饰资讯",
    },
}

# ========== 自动分类标签（与前端 tag 字段对齐）==========
TAG_RULES = {
    "供应链": {
        "zh": ["供应链", "元器件", "芯片", "MCU", "传感器", "电池", "屏幕", "触控", "模组",
               "封装", "代工", "晶圆", "光刻", "PWB", "PCB", "原材料", "供应", "产能",
               "产量", "价格", "涨价", "降价", "短缺", "过剩", "交货期", "交期", "库存",
               "备货", "采购", "半导体", "集成电路", "IC", "SoC", "存储", "DRAM", "NAND",
               "电阻", "电容", "连接器", "结构件", "组件", "零部件"],
        "en": ["supply chain", "component", "chip", "microcontroller", "sensor", "battery",
               "display", "screen", "module", "package", "assembly", "wafer", "lithography",
               "PCB", "raw material", "rare earth", "supply", "capacity", "production",
               "price", "hike", "surge", "shortage", "oversupply", "lead time", "inventory",
               "stock", "procurement", "semiconductor", "integrated circuit", "memory",
               "DRAM", "NAND", "manufacturing", "fabrication", "foundry", "TSMC", "component"]
    },
    "合规认证": {
        "zh": ["认证", "合规", "CE", "FCC", "RoHS", "FDA", "UL", "CCC", "质检", "标准",
               "检测", "审核", "许可", "牌照", "备案", "注册", "资质", "证书", "GCC",
               "SASO", "SONCAP", "INMETRO", "ANATEL", "认证"],
        "en": ["certification", "compliance", "CE", "FCC", "RoHS", "FDA", "UL", "CCC",
               "certification", "standard", "testing", "approval", "license", "registration",
               "qualification", "GCC", "SASO", "SONCAP", "INMETRO", "ANATEL", "regulation"]
    },
    "物流": {
        "zh": ["物流", "海运", "空运", "快递", "货运", "报关", "清关", "关税", "港口",
               "航线", "货代", "船期", "运费", "运输", "仓储", "配送", "交付", "时效",
               "延误", "拥堵", "集装箱", "FCL", "LCL", "CIF", "FOB", "DDP"],
        "en": ["logistics", "shipping", "air freight", "express", "freight", "customs",
               "clearance", "tariff", "port", "shipping line", "freight forwarder",
               "freight rate", "transport", "warehouse", "delivery", "delay", "congestion",
               "container", "FCL", "LCL", "CIF", "FOB", "DDP", "shipping cost"]
    },
    "新品动态": {
        "zh": ["发布", "推出", "上市", "新品", "首发", "亮相", "揭幕", "发布会上",
               "新款", "旗舰", "Pro", "Max", "Ultra", "Mini", "Plus", "版本", "迭代",
               "升级", "改进", "优化", "设计", "外观", "参数", "规格", "配置",
               "release", "launch", "unveil", "debut", "announce", "introduce"],
        "en": ["release", "launch", "unveil", "debut", "announce", "introduce", "new product",
               "product launch", "flagship", "Pro", "Max", "Ultra", "Mini", "Plus", "version",
               "upgrade", "redesign", "design", "specification", "spec", "feature"]
    },
    "外贸行情": {
        "zh": ["出口", "外销", "海外", "全球", "国际", "市场", "需求", "订单", "客户",
               "美国", "欧盟", "欧洲", "日本", "韩国", "东南亚", "中东", "拉美", "非洲",
               "贸易", "跨境", "电商", "B2B", "B2C", "亚马逊", "Amazon", "eBay",
               "外贸", "行情", "走势", "预测", "增长", "下滑", "波动", "需求"],
        "en": ["export", "overseas", "global", "international", "market", "demand", "order",
               "customer", "US", "EU", "European", "Japanese", "Korean", "Southeast Asian",
               "Middle East", "Latin America", "African", "trade", "cross-border",
               "e-commerce", "Amazon", "eBay", "wholesale", "retail", "foreign trade",
               "trend", "forecast", "growth", "decline", "fluctuation"]
    },
}

# ========== 额外过滤关键词 ==========
EXCLUDE_KW = [
    "明星", "电影", "电视剧", "综艺", "选秀", "体育", "足球", "篮球",
    "娱乐", "八卦", "绯闻", "weather", "sports", "entertainment", "movie",
    "actor", "actress", "game score", "live stream", "Kardashian", "Grammy",
]


def load_config():
    cp = configparser.ConfigParser(allow_no_value=True)
    if CONFIG_FILE.exists():
        cp.read(str(CONFIG_FILE), encoding='utf-8')
    return cp


def get_rss_feeds(config, industry):
    feeds = []
    section = f"RSS_{industry.upper()}"
    if config.has_section(section):
        for name, url in config.items(section):
            if url and url.strip():
                feeds.append((name.strip(), url.strip()))
    return feeds


def get_web_urls(config, industry):
    urls = []
    section = f"WEB_{industry.upper()}"
    if config.has_section(section):
        for name, url in config.items(section):
            if url and url.strip():
                urls.append((name.strip(), url.strip()))
    return urls


# ========== 翻译模块（免费，直接 HTTP 请求 Google Translate）==========
def translate_to_chinese(text, max_retries=3):
    if not text or not text.strip():
        return text

    # 检测是否已是中文
    chinese_ratio = sum(1 for c in text if '\u4e00' <= c <= '\u9fff') / max(len(text), 1)
    if chinese_ratio > 0.3:
        return text  # 超过30%中文，保持原文

    import requests
    for attempt in range(max_retries):
        try:
            url = "https://translate.googleapis.com/translate_a/single"
            params = {
                "client": "gtx",
                "sl": "auto",
                "tl": "zh-CN",
                "dt": "t",
                "q": text[:4500],  # Google 免费接口限制
            }
            headers = {"User-Agent": random.choice(UA_POOL)}
            resp = requests.get(url, params=params, headers=headers, timeout=15)
            if resp.status_code == 200:
                result = resp.json()
                if result and result[0]:
                    translated = ''.join(part[0] for part in result[0] if part[0])
                    return translated
        except Exception as e:
            log.debug(f"翻译尝试 {attempt+1} 失败: {e}")
            if attempt < max_retries - 1:
                time.sleep(random.uniform(2, 5))
    log.warning(f"翻译失败，保留原文: {text[:50]}...")
    return text


# ========== 摘要生成（基于 sumy 或本地抽取式）==========
def generate_summary(text, target_chars=120):
    """生成 80~150 字摘要"""
    if not text:
        return ""

    try:
        from sumy.parsers.plaintext import PlaintextParser
        from sumy.nlp.tokenizers import Tokenizer
        from sumy.summarizers.lsa import LsaSummarizer

        parser = PlaintextParser.from_string(text, Tokenizer("zh"))
        summarizer = LsaSummarizer()
        sentences = summarizer(parser.document, 3)
        summary = ''.join(str(s) for s in sentences)
        if len(summary) < 80:
            sentences = summarizer(parser.document, 5)
            summary = ''.join(str(s) for s in sentences)
        return _trim_summary(summary, target_chars)
    except ImportError:
        log.debug("sumy 不可用，使用本地抽取式摘要")
        return _local_summary(text, target_chars)
    except Exception as e:
        log.debug(f"sumy 异常: {e}，使用本地摘要")
        return _local_summary(text, target_chars)


def _local_summary(text, target_chars=120):
    """本地抽取式摘要：取前 N 个有意义的句子"""
    sentences = re.split(r'[。！？!?.;；\n]+', text)
    sentences = [s.strip() for s in sentences if len(s.strip()) > 10]

    if not sentences:
        return text[:target_chars]

    summary = ""
    for s in sentences:
        if len(summary) + len(s) > 150:
            break
        summary += s + "。"

    if len(summary) < 80:
        summary = text[:150]

    return _trim_summary(summary, target_chars)


def _trim_summary(summary, target_chars=120):
    summary = summary.strip()
    if len(summary) > 150:
        summary = summary[:147] + "..."
    elif len(summary) < 80 and len(summary) > 0:
        # 补充更多内容
        pass
    return summary


# ========== 分类打标 ==========
def auto_tag(text):
    """根据内容自动匹配标签"""
    text_lower = text.lower()
    scores = {}
    for tag, rules in TAG_RULES.items():
        score = 0
        for kw in rules["zh"]:
            if kw.lower() in text_lower:
                score += 2
        for kw in rules["en"]:
            if kw.lower() in text_lower:
                score += 1
        scores[tag] = score

    if max(scores.values()) == 0:
        return "外贸行情"  # 默认标签

    return max(scores, key=scores.get)


def is_excluded(text):
    text_lower = text.lower()
    for kw in EXCLUDE_KW:
        if kw.lower() in text_lower:
            return True
    return False


# ========== RSS 抓取 ==========
def fetch_rss_feed(url, timeout=15):
    import requests
    try:
        headers = {
            "User-Agent": random.choice(UA_POOL),
            "Accept": "application/rss+xml, application/xml, text/xml, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        }
        resp = requests.get(url, headers=headers, timeout=timeout)
        if resp.status_code == 200:
            return resp.text
        else:
            log.debug(f"RSS HTTP {resp.status_code}: {url}")
    except Exception as e:
        log.debug(f"RSS 抓取失败 {url}: {e}")
    return None


def parse_rss(xml_text, source_name):
    import xml.etree.ElementTree as ET
    items = []
    try:
        root = ET.fromstring(xml_text)
        # RSS 2.0
        for item in root.iter("item"):
            title = _clean_html(item.findtext("title", ""))
            link = item.findtext("link", "").strip()
            pub_date = item.findtext("pubDate", "").strip()
            description = _clean_html(item.findtext("description", ""))
            if not description:
                ns = {"content": "http://purl.org/rss/1.0/modules/content/"}
                content_el = item.find("content:encoded", ns)
                if content_el is not None and content_el.text:
                    description = _clean_html(content_el.text)
            if not title or len(title.strip()) < 4:
                continue
            items.append({
                "title": title.strip(),
                "link": link,
                "pub_date": pub_date,
                "description": description[:600] if description else "",
                "source": source_name,
            })
    except ET.ParseError:
        # Atom format
        try:
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            root2 = ET.fromstring(xml_text)
            for entry in root2.iter("{http://www.w3.org/2005/Atom}entry"):
                title = _clean_html(entry.findtext("{http://www.w3.org/2005/Atom}title", ""))
                link_el = entry.find("{http://www.w3.org/2005/Atom}link")
                link = link_el.get("href", "") if link_el is not None else ""
                pub_date = entry.findtext("{http://www.w3.org/2005/Atom}published", "")
                description = _clean_html(entry.findtext("{http://www.w3.org/2005/Atom}summary", ""))
                if not title or len(title.strip()) < 4:
                    continue
                items.append({
                    "title": title.strip(), "link": link, "pub_date": pub_date,
                    "description": description[:600] if description else "",
                    "source": source_name,
                })
        except Exception:
            pass
    return items


def _clean_html(raw):
    if not raw:
        return ""
    text = re.sub(r"<[^>]+>", " ", raw)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&[a-z]+;", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


# ========== 网页抓取 ==========
def fetch_web_page(url, timeout=15):
    import requests
    try:
        headers = {
            "User-Agent": random.choice(UA_POOL),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        }
        resp = requests.get(url, headers=headers, timeout=timeout)
        if resp.status_code == 200:
            resp.encoding = resp.apparent_encoding or 'utf-8'
            return resp.text
    except Exception as e:
        log.debug(f"网页抓取失败 {url}: {e}")
    return None


def parse_web_article(html_text, source_name, base_url=""):
    """从网页提取正文"""
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html_text, 'lxml')

        # 移除 script/style/nav/footer
        for tag in soup.find_all(['script', 'style', 'nav', 'footer', 'header', 'aside']):
            tag.decompose()

        # 尝试找 article 标签
        article = soup.find('article') or soup.find('div', class_=re.compile(r'article|content|post|entry', re.I))
        if article:
            text = article.get_text(separator='\n', strip=True)
        else:
            body = soup.find('body')
            text = body.get_text(separator='\n', strip=True) if body else soup.get_text(separator='\n', strip=True)

        # 取标题
        title_tag = soup.find('meta', property='og:title') or soup.find('title')
        title = title_tag.get('content', '') if title_tag.get('content') else (title_tag.text if title_tag else '')
        title = _clean_html(title)

        text = _clean_html(text)
        if not title or len(title) < 4:
            return []

        return [{
            "title": title.strip(),
            "link": base_url,
            "pub_date": "",
            "description": text[:800],
            "source": source_name,
        }]
    except ImportError:
        # 回退到简单提取
        text = _clean_html(html_text)
        title_match = re.search(r'<title[^>]*>(.*?)</title>', html_text, re.I | re.S)
        title = _clean_html(title_match.group(1)) if title_match else ""
        if title and len(title) >= 4:
            return [{
                "title": title.strip(),
                "link": base_url,
                "pub_date": "",
                "description": text[:800],
                "source": source_name,
            }]
    except Exception as e:
        log.debug(f"网页解析失败: {e}")
    return []


# ========== 去重（标题+URL 双重校验）==========
def deduplicate(items):
    seen = set()
    result = []
    for item in items:
        title_norm = re.sub(r'\s+', '', item["title"].lower())
        link = item.get("link", "").strip()
        # 双重校验：标题 hash + URL
        key = hashlib.md5((title_norm + "||" + link).encode("utf-8")).hexdigest()
        if key not in seen and len(title_norm) >= 4:
            seen.add(key)
            result.append(item)
    return result


def load_seen_keys(industry):
    """加载历史去重 key 集"""
    history_file = EXPORT_DIR / INDUSTRIES[industry]["folder"].name / "_seen_keys.json"
    if history_file.exists():
        try:
            with open(history_file, "r", encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:
            pass
    return set()


def save_seen_keys(industry, keys):
    history_file = INDUSTRIES[industry]["folder"] / "_seen_keys.json"
    with open(history_file, "w", encoding="utf-8") as f:
        json.dump(list(keys), f, ensure_ascii=False)


# ========== 核心抓取流程 ==========
def run_fetch_for_industry(industry):
    """抓取+处理+导出 某一个业务的资讯"""
    conf = load_config()
    feeds = get_rss_feeds(conf, industry)
    web_urls = get_web_urls(conf, industry)

    label = INDUSTRIES[industry]["label"]
    log.info(f"{'='*60}")
    log.info(f"  开始抓取【{label}】资讯")
    log.info(f"{'='*60}")

    if not feeds and not web_urls:
        log.warning(f"  未配置任何 RSS 源或网页 URL，跳过。请编辑 config.ini 添加。")
        return None

    seen_keys = load_seen_keys(industry)
    all_items = []
    domain_last_req = {}

    # --- RSS 抓取 ---
    log.info(f"\n  [1/4] RSS 抓取 ({len(feeds)} 个源)...")
    for name, url in feeds:
        domain = _get_domain(url)
        last_req = domain_last_req.get(domain, 0)
        elapsed = time.time() - last_req
        if elapsed < 30:
            wait = 30 - elapsed + random.uniform(1, 3)
            log.debug(f"    域名限速等待 {wait:.1f}s ({domain})")
            time.sleep(wait)

        log.info(f"    抓取: {name}")
        xml_text = fetch_rss_feed(url)
        if xml_text:
            items = parse_rss(xml_text, name)
            log.info(f"      → {len(items)} 条")
            all_items.extend(items)
        else:
            log.warning(f"      → 失败")

        domain_last_req[domain] = time.time()
        time.sleep(random.uniform(1, 3))

    # --- 网页抓取 ---
    log.info(f"\n  [2/4] 网页抓取 ({len(web_urls)} 个源)...")
    for name, url in web_urls:
        domain = _get_domain(url)
        last_req = domain_last_req.get(domain, 0)
        elapsed = time.time() - last_req
        if elapsed < 30:
            wait = 30 - elapsed + random.uniform(1, 3)
            log.debug(f"    域名限速等待 {wait:.1f}s ({domain})")
            time.sleep(wait)

        log.info(f"    抓取: {name}")
        html = fetch_web_page(url)
        if html:
            items = parse_web_article(html, name, url)
            log.info(f"      → {len(items)} 条")
            all_items.extend(items)
        else:
            log.warning(f"      → 失败")

        domain_last_req[domain] = time.time()
        time.sleep(random.uniform(2, 5))

    raw_count = len(all_items)
    log.info(f"\n  共抓取 {raw_count} 条原始资讯")

    # --- 去重 ---
    all_items = deduplicate(all_items)
    log.info(f"  标题+URL 去重后: {len(all_items)} 条")

    # --- 过滤广告/无效/历史重复 ---
    filtered = []
    skipped_excluded = 0
    skipped_seen = 0

    for item in all_items:
        if is_excluded(item["title"] + " " + item.get("description", "")):
            skipped_excluded += 1
            continue

        title_norm = re.sub(r'\s+', '', item["title"].lower())
        link = item.get("link", "").strip()
        key = hashlib.md5((title_norm + "||" + link).encode("utf-8")).hexdigest()
        if key in seen_keys:
            skipped_seen += 1
            continue
        seen_keys.add(key)
        filtered.append(item)

    log.info(f"  过滤排除: {skipped_excluded} 条 | 历史重复: {skipped_seen} 条")
    log.info(f"  待处理: {len(filtered)} 条")

    # --- AI 处理：翻译 + 摘要 + 分类 ---
    log.info(f"\n  [3/4] AI 处理 (翻译+摘要+打标)...")
    processed = []
    for i, item in enumerate(filtered):
        try:
            title = item["title"]
            desc = item.get("description", "")

            # 翻译（标题+描述）
            translated_title = translate_to_chinese(title)
            translated_desc = translate_to_chinese(desc) if desc else ""

            # 生成摘要
            summary_text = translated_desc if translated_desc else translated_title
            if not summary_text.strip():
                summary_text = translated_title
            summary = generate_summary(summary_text, target_chars=120)

            # 自动打标
            tag_text = translated_title + " " + summary_text
            tag = auto_tag(tag_text)

            processed.append({
                "id": hashlib.md5((title + link).encode("utf-8")).hexdigest()[:12],
                "title": translated_title,
                "tag": tag,
                "desc": summary,
                "link": item.get("link", ""),
                "date": today_cn(),
                "industry": industry,
            })

            if (i + 1) % 10 == 0:
                log.info(f"    处理进度: {i+1}/{len(filtered)}")

        except Exception as e:
            log.error(f"    处理异常 [{item['title'][:30]}]: {e}")

    log.info(f"  AI 处理完成: {len(processed)} 条")

    # --- 导出 JSON ---
    if not processed:
        log.info(f"\n  无新资讯需要导出")
        save_seen_keys(industry, seen_keys)
        return None

    today = datetime.now()
    output_data = {
        "_type": "news_backup",
        "_industry": industry,
        "_exportTime": today.isoformat(),
        "_version": "3.0",
        "items": processed,
    }

    folder = INDUSTRIES[industry]["folder"]
    filename = f"workbuddy_news_{industry}_{today.strftime('%Y%m%d_%H%M%S')}.json"
    filepath = folder / filename

    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(output_data, f, ensure_ascii=False, indent=2)

    log.info(f"\n  [4/4] JSON 已导出")
    log.info(f"    → {filepath}")
    log.info(f"    → 共 {len(processed)} 条资讯")

    # 生成 HTML 简报
    today_str = today.strftime("%Y-%m-%d")
    html_filepath = _generate_html_brief(industry, processed, today_str)
    log.info(f"\n  [5/5] HTML 简报已导出")
    log.info(f"    → {html_filepath}")

    save_seen_keys(industry, seen_keys)

    # 微信推送
    try:
        _wechat_send(filepath, label)
    except Exception as e:
        log.error(f"  微信推送失败: {e}")

    return filepath


def _get_domain(url):
    try:
        from urllib.parse import urlparse
        return urlparse(url).netloc
    except Exception:
        return url


def today_cn():
    now = datetime.now()
    return f"{now.year}年{now.month}月{now.day}日"


# ========== 微信文件传输 ==========
def _wechat_send(filepath, label):
    """将 JSON 文件发送到微信文件传输助手"""
    try:
        from wxauto import WeChat
        wx = WeChat()
        wx.SendFiles(str(filepath), who="文件传输助手")
        log.info(f"  ✅ 微信推送成功: {filepath.name} → 文件传输助手")
    except ImportError:
        log.info(f"  ⚠️  wxauto 未安装，跳过微信推送。请手动发送 {filepath}")
    except Exception as e:
        log.warning(f"  ⚠️ 微信推送异常（可能未登录）: {e}")
        log.info(f"     请手动发送文件: {filepath}")


def _generate_html_brief(industry, items, today_str):
    """生成 HTML 简报文件"""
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

    def source_region(item):
        src = (item.get('source') or '').lower()
        link = (item.get('link') or '').lower()
        cn_domains = ['ifanr', 'ithome', 'mydrivers', 'cnbeta', 'pcmag', 'cifnews', 'fzthinking']
        for d in cn_domains:
            if d in src or d in link:
                return '国内'
        overseas_domains = ['cnet', 'gsmarena', 'thenextweb', 'hijabstyle', 'halalexpo']
        for d in overseas_domains:
            if d in src or d in link:
                return '海外'
        return ''

    def card_html(item):
        meta = tag_meta(item.get('tag'))
        date_str = item.get('date', '')
        region = source_region(item)
        tag = item.get('tag') or '外贸行情'
        title = item.get('title') or '（无标题）'
        desc = item.get('desc') or ''
        link = item.get('link') or ''

        if link:
            link_html = f'<a href="{link}" target="_blank" rel="noopener" style="color:{meta["color"]};font-weight:500;text-decoration:none;">查看原文 →</a>'
        else:
            link_html = '<span style="color:#cbd5e1;cursor:not-allowed;">查看原文（无链接）</span>'

        region_html = f'<span style="color:#94a3b8;font-size:11px;margin-left:8px;">[{region}]</span>' if region else ''

        desc_html = f'{desc}' if desc else '<span style="color:#cbd5e1;font-style:italic;">暂无摘要</span>'

        return f'''
      <div class="news-card" data-tag="{tag}" style="background:#fff;border-radius:12px;padding:18px 20px;box-shadow:0 1px 3px rgba(0,0,0,0.06);border:1px solid #f1f5f9;transition:box-shadow .2s,transform .2s;display:flex;flex-direction:column;gap:8px;">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
          <span style="background:{meta["color"]};color:#fff;padding:3px 10px;border-radius:12px;font-size:12px;font-weight:600;letter-spacing:0.5px;">{meta["cn"]}</span>
          <span style="color:#94a3b8;font-size:12px;">{date_str}</span>
        </div>
        <div style="font-size:15px;font-weight:600;color:#1e293b;line-height:1.5;">{title}</div>
        <div style="font-size:13px;color:#475569;line-height:1.7;">{desc_html}</div>
        <div style="margin-top:auto;padding-top:8px;border-top:1px solid #f1f5f9;font-size:12px;display:flex;justify-content:space-between;align-items:center;">
          {link_html}{region_html}
        </div>
      </div>'''

    def section_html(tag, items_list):
        meta = tag_meta(tag)
        if not items_list:
            return f'''
        <div class="section" data-tag="{tag}" style="margin-bottom:32px;">
          <h2 style="font-size:18px;font-weight:700;color:{meta["color"]};margin:0 0 14px;padding-bottom:10px;border-bottom:2px solid {meta["color"]};">{meta["cn"]}</h2>
          <div style="text-align:center;color:#cbd5e1;padding:24px;font-size:13px;">暂无该分类资讯</div>
        </div>'''
        cards = ''.join(card_html(item) for item in items_list)
        return f'''
        <div class="section" data-tag="{tag}" style="margin-bottom:32px;">
          <h2 style="font-size:18px;font-weight:700;color:{meta["color"]};margin:0 0 14px;padding-bottom:10px;border-bottom:2px solid {meta["color"]};">{meta["cn"]} <span style="font-size:13px;font-weight:400;color:#94a3b8;margin-left:6px;">({len(items_list)} 条)</span></h2>
          <div class="grid">{cards}</div>
        </div>'''

    industry_name = INDUSTRIES[industry]["label"]
    gradient_colors = '#0ea5e9,#8b5cf6' if industry == 'phone' else '#10b981,#f59e0b'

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

    html_content = f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>行业简报 · {industry_name} · {today_str}</title>
<style>
  * {{ margin:0; padding:0; box-sizing:border-box; }}
  body {{
    font-family: "Microsoft YaHei", "PingFang SC", "Segoe UI", Arial, sans-serif;
    background: #f8fafc;
    color: #334155;
    line-height: 1.6;
  }}
  .container {{ max-width: 1200px; margin: 0 auto; padding: 28px 24px 60px; }}
  .grid {{
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 16px;
  }}
  .news-card:hover {{ box-shadow: 0 8px 24px rgba(0,0,0,0.10) !important; transform: translateY(-2px); }}
  .toolbar {{
    position: sticky; top: 0; z-index: 50;
    background: rgba(255,255,255,0.95); backdrop-filter: blur(8px);
    padding: 14px 24px; border-bottom: 1px solid #e2e8f0;
    display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap;
    margin: -28px -24px 24px;
  }}
  .title-area {{ text-align: center; }}
  .title-area h1 {{ font-size: 22px; color: #0f172a; font-weight: 700; }}
  .title-area .date {{ font-size: 13px; color: #64748b; margin-top: 2px; }}
  .action-btns {{ display: flex; gap: 8px; }}
  .action-btn {{
    padding: 7px 14px; border-radius: 8px; border: 1px solid #e2e8f0;
    background: #fff; color: #475569; font-size: 12px; cursor: pointer;
    transition: all .15s;
  }}
  .action-btn:hover {{ background: #f1f5f9; color: #1e293b; }}
  .section {{ margin-bottom: 32px; }}
  @media (max-width: 900px) {{
    .grid {{ grid-template-columns: repeat(2, 1fr); }}
  }}
  @media (max-width: 600px) {{
    .grid {{ grid-template-columns: 1fr; }}
    .container {{ padding: 16px 14px 40px; }}
    .toolbar {{ margin: -16px -14px 20px; padding: 10px 14px; }}
    .title-area h1 {{ font-size: 17px; }}
    .news-card {{ padding: 14px 16px !important; }}
  }}
  @media print {{
    body {{ background: #fff; padding: 0; }}
    .container {{ max-width: 100%; padding: 0; }}
    .toolbar {{ display: none !important; }}
    .news-card {{ box-shadow: none !important; border: 1px solid #e2e8f0 !important; break-inside: avoid; }}
    .news-card:hover {{ transform: none !important; }}
    .grid {{ gap: 10px; }}
    .section {{ margin-bottom: 20px; }}
  }}
</style>
</head>
<body>
<div class="toolbar">
  <div class="title-area">
    <h1>📊 行业资讯简报</h1>
    <div class="date">{today_str} · {industry_name} · 共 {total_count} 条</div>
  </div>
  <div class="action-btns">
    <button class="action-btn" onclick="window.print()">🖨️ 打印</button>
  </div>
</div>
<div class="container">
  <div style="background:linear-gradient(135deg,{gradient_colors});color:#fff;border-radius:12px;padding:20px 24px;margin-bottom:28px;">
    <div style="font-size:20px;font-weight:700;">{industry_name}资讯简报</div>
    <div style="font-size:13px;opacity:0.9;margin-top:4px;">共 {total_count} 条资讯 · 生成日期 {today_str}</div>
  </div>
  {sections if total_count > 0 else '<div style="text-align:center;color:#94a3b8;padding:60px 20px;font-size:14px;">当前业务暂无资讯</div>'}
</div>
</body>
</html>'''

    folder = INDUSTRIES[industry]["folder"]
    html_filename = f"行业简报_{industry_name}_{today_str}.html"
    html_filepath = folder / html_filename

    with open(html_filepath, "w", encoding="utf-8") as f:
        f.write(html_content)

    return html_filepath


# ========== 定时调度 ==========
def start_scheduler():
    """启动 APScheduler，定时 09:10 / 18:40"""
    try:
        from apscheduler.schedulers.blocking import BlockingScheduler
        from apscheduler.triggers.cron import CronTrigger
    except ImportError:
        log.error("缺少 apscheduler，请运行: pip install apscheduler")
        log.error("或者直接用 python news_crawler.py --immediate 手动运行")
        _manual_mode()
        return

    log.info("=" * 60)
    log.info("  常驻挂机模式已启动")
    log.info("  定时抓取: 每日 09:10, 18:40")
    log.info("  misfire_grace_time=0 → 错过不补抓")
    log.info("  电脑关机/关窗口 = 停止调度，不堆积任务")
    log.info("=" * 60)
    log.info("  按 Ctrl+C 退出")

    scheduler = BlockingScheduler()

    for time_str in ["09:10", "18:40"]:
        hour, minute = time_str.split(":")
        trigger = CronTrigger(
            hour=int(hour), minute=int(minute),
            misfire_grace_time=0,
            timezone="Asia/Shanghai",
        )
        scheduler.add_job(
            _scheduled_fetch,
            trigger=trigger,
            id=f"news_fetch_{time_str}",
            replace_existing=True,
            misfire_grace_time=0,
            coalesce=False,
        )
        log.info(f"  已注册定时任务: 每日 {time_str}")

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        log.info("\n  调度器已停止，再见 👋")


def _scheduled_fetch():
    """定时回调"""
    try:
        log.info(f"\n{'#'*60}")
        log.info(f"  ⏰ 定时触发: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        log.info(f"{'#'*60}")

        for industry in INDUSTRIES:
            try:
                run_fetch_for_industry(industry)
            except Exception as e:
                log.error(f"  【{INDUSTRIES[industry]['label']}】抓取异常: {e}")

        log.info(f"\n  ✅ 定时任务完成")
    except Exception as e:
        log.error(f"  定时任务严重错误: {e}")


# ========== 手动即时模式 ==========
def _manual_mode():
    log.info("=" * 60)
    log.info("  手动即时模式 — 立即执行全流程")
    log.info("=" * 60)
    for industry in INDUSTRIES:
        try:
            run_fetch_for_industry(industry)
        except Exception as e:
            log.error(f"  【{INDUSTRIES[industry]['label']}】抓取异常: {e}")
    log.info("\n  ✅ 全部完成！")


# ========== 菜单入口 ==========
def main():
    print()
    print("=" * 60)
    print("  WorkBuddy 资讯采集器 v3.0")
    print("  ============================")
    print(f"  当前时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  配置文件: {CONFIG_FILE}")
    print(f"  导出目录: {EXPORT_DIR}")
    print()
    print("  请选择运行模式:")
    print()
    print("    [1] 常驻挂机 — 等待每日 09:10 / 18:40 定时自动抓取")
    print("    [2] 手动即时 — 立刻完整跑一遍（抓取+翻译+导出+微信推送）")
    print("    [3] 仅抓取手机硬件资讯（即时）")
    print("    [4] 仅抓取穆斯林服饰资讯（即时）")
    print("    [5] 查看配置文件")
    print("    [6] 退出")
    print()

    try:
        choice = input("  请输入选项 [1-6]: ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\n  已退出")
        return

    if choice == "1":
        start_scheduler()
    elif choice == "2":
        _manual_mode()
    elif choice == "3":
        run_fetch_for_industry("phone")
    elif choice == "4":
        run_fetch_for_industry("clothes")
    elif choice == "5":
        print(f"\n  配置文件路径: {CONFIG_FILE}")
        if CONFIG_FILE.exists():
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                print(f.read())
        else:
            print("  配置文件不存在，将使用默认空白配置。")
            print("  请编辑 config.ini 添加 RSS 源和网页 URL。")
        input("\n  按回车返回...")
        main()
    elif choice == "6":
        print("  再见 👋")
    else:
        print("  无效选项，请重新选择")
        time.sleep(1)
        main()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="WorkBuddy 资讯采集器")
    parser.add_argument("--daemon", action="store_true", help="直接进入常驻挂机模式")
    parser.add_argument("--immediate", action="store_true", help="立即执行一次全流程")
    parser.add_argument("--phone", action="store_true", help="仅抓取手机硬件")
    parser.add_argument("--clothes", action="store_true", help="仅抓取穆斯林服饰")
    parser.add_argument("--config", action="store_true", help="查看配置")
    args = parser.parse_args()

    if args.daemon:
        start_scheduler()
    elif args.immediate:
        _manual_mode()
    elif args.phone:
        run_fetch_for_industry("phone")
    elif args.clothes:
        run_fetch_for_industry("clothes")
    elif args.config:
        if CONFIG_FILE.exists():
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                print(f.read())
        else:
            print("配置文件不存在")
    else:
        try:
            main()
        except Exception as e:
            log.error(f"程序异常退出: {e}")
            import traceback
            traceback.print_exc()
            input("\n  按回车退出...")