# -*- coding: utf-8 -*-
"""
HTML 解析：同时支持 daquan.com 药材详情页与通用网页。
产出结构化字段 + 统一 Markdown + 图片 URL 列表。
"""
from __future__ import annotations

import logging
import re
from typing import Optional
from urllib.parse import urljoin

import markdownify
from bs4 import BeautifulSoup

from app.ingestion.field_extractor import build_markdown, extract_fields, guess_title

logger = logging.getLogger(__name__)

# 可能的正文容器，按优先级尝试
_CONTENT_SELECTORS = [
    "div.artCon",
    "div.article-content",
    "div.post-content",
    "div.content",
    "div.article",
    "div#content",
    "div.view-content",
    "article",
]

# 装饰性图片关键词必须是独立的路径/文件名片段：旧规则按子串匹配，"ad" 会误杀
# uploads/(正文图目录)、madouling(马兜铃)、badou(巴豆) 等真实药材图
_IMG_BLACKLIST = re.compile(
    r"(?:^|[/_.\-])(logo|icon|avatar|banner|ads?|weixin|wechat|qrcode|button|btn|bg|spacer|loading|placeholder)"
    r"(?=[/_.\-\d]|$)",
    re.I,
)

_POST_LINK = re.compile(r"/post/\d+\.html")
_THUMB_SUFFIX = re.compile(r"-(?:50|lp)(\.\w+)$", re.I)


def _clean_title(text: str) -> str:
    """“入地老鼠(中药材植物名:紫茉莉)(植物科目:紫茉莉科) - 中药大全” -> “入地老鼠”"""
    t = re.split(r"[\(（]| - ", text.strip())[0].strip()
    t = t.replace(" - 中药大全", "").replace("_中药大全", "").strip()
    return t or text.strip()


def _pick_content(soup: BeautifulSoup) -> BeautifulSoup | None:
    for sel in _CONTENT_SELECTORS:
        node = soup.select_one(sel)
        if node and len(node.get_text(strip=True)) > 50:
            return node
    # 兜底：取 <body> 中文本最长的一层容器
    best, best_len = None, 0
    for div in soup.find_all(["div", "article", "section"]):
        n = len(div.get_text(strip=True))
        if n > best_len:
            best, best_len = div, n
    if best is not None and best_len > 50:
        return best
    return soup.body or soup


def _extract_images(content: BeautifulSoup | None, base_url: str | None) -> list[str]:
    if content is None:
        return []
    urls: list[str] = []
    seen = set()
    for img in content.find_all("img"):
        src = img.get("src") or img.get("data-src") or img.get("data-original")
        if not src:
            continue
        if base_url:
            src = urljoin(base_url, src)
        if not src.startswith("http") or _IMG_BLACKLIST.search(src):
            continue
        # 跳过“相关药材/上一篇”等包在 /post/xx.html 链接里的缩略图
        anchor = img.find_parent("a")
        if anchor and anchor.get("href") and _POST_LINK.search(anchor.get("href") or ""):
            continue
        clean = src.split("?")[0]
        if clean not in seen:
            seen.add(clean)
            urls.append(clean)
    # 站点常把同一张图再存一份缩略版(文件名以 -50 / -lp 结尾)；原图也在时只保留原图
    return [u for u in urls if not (_THUMB_SUFFIX.search(u) and _THUMB_SUFFIX.sub(r"\1", u) in seen)]


def _extract_title(content: BeautifulSoup | None, soup: BeautifulSoup) -> Optional[str]:
    if content:
        for tag in content.find_all(["h1", "h2"], limit=3):
            t = _clean_title(tag.get_text(strip=True))
            if t:
                return t
    if soup.title and soup.title.get_text(strip=True):
        return _clean_title(soup.title.get_text(strip=True))
    return None


def parse_html(html: str, url: Optional[str] = None) -> dict:
    """
    返回:
      {
        name, alias, source, origin, plant_name, growth_environment, distribution,
        medicinal_part, collection_period, collection_location, taste, function_text,
        indication,
        text: 规范化全文(纯文本), markdown: 统一Markdown,
        image_urls: [..], title
      }
    """
    soup = BeautifulSoup(html, "lxml")
    for bad in soup.find_all(["script", "style", "noscript", "iframe"]):
        bad.decompose()

    content = _pick_content(soup)
    title = _extract_title(content, soup)
    raw_text = "\n".join(
        ln.strip() for ln in content.get_text("\n").splitlines() if ln.strip()
    ) if content else ""

    fields = extract_fields(raw_text)
    host = ""
    if url:
        from urllib.parse import urlparse

        host = urlparse(url).netloc
    name = guess_title(title, raw_text.splitlines()[0] if raw_text else None)
    fields["source"] = fields.get("source") or (host or None)

    # HTML 正文转换 Markdown(markdownify), 失败则退化为纯文本
    try:
        body_md = markdownify.markdownify(str(content), heading_style="ATX") if content else ""
        body_md = re.sub(r"\n{3,}", "\n\n", body_md).strip()
    except Exception as exc:  # noqa: BLE001
        logger.warning("markdownify 失败, 退化为纯文本: %s", exc)
        body_md = raw_text

    if not body_md:
        body_md = raw_text

    markdown = build_markdown(fields, name, raw_text or body_md)

    return {
        **fields,
        "name": name,
        "text": raw_text or body_md,
        "markdown": markdown,
        "image_urls": _extract_images(content, url),
        "source_url": url,
    }
