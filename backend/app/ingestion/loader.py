# -*- coding: utf-8 -*-
"""
加载与条件路由：
- load_source(): 按来源类型取回原始内容
- route_decision(): 显式“判断”节点，供 LangGraph 条件边使用
"""
from __future__ import annotations

import logging
import os
import tempfile
from typing import Optional

import requests

from app.config import get_settings

logger = logging.getLogger(__name__)

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


def load_source(
    source_type: str,
    source_ref: str,
    content_bytes: Optional[bytes] = None,
) -> dict:
    """
    返回 {'type': ..., 'html'|'text': ..., 'local_path': ...}
    html: 直接返回文本; pdf/docx: 落盘返回路径。
    """
    source_type = (source_type or "").lower()
    if source_type == "html":
        if content_bytes:
            return {"type": "html", "html": content_bytes.decode("utf-8", errors="ignore")}
        s = get_settings()
        resp = requests.get(source_ref, headers={"User-Agent": UA}, timeout=s.crawl_timeout)
        resp.raise_for_status()
        # requests 在缺失/不精确的 Content-Type charset 时会退化为 ISO-8859-1，
        # 对中文页面必须按 apparent_encoding(chardet) 校正，否则中文全部乱码。
        resp.encoding = resp.apparent_encoding or "utf-8"
        return {"type": "html", "html": resp.text}

    if source_type in ("pdf", "docx"):
        tmp_dir = os.path.join(get_settings().raw_dir, "uploads")
        os.makedirs(tmp_dir, exist_ok=True)
        suffix = ".pdf" if source_type == "pdf" else ".docx"
        if content_bytes:
            path = os.path.join(tmp_dir, f"upload_{os.getpid()}_{len(content_bytes)}{suffix}")
            with open(path, "wb") as f:
                f.write(content_bytes)
        else:
            path = source_ref
        return {"type": source_type, "local_path": path, "text": ""}

    raise ValueError(f"不支持的来源类型: {source_type}")


def route_decision(source_type: str) -> str:
    """条件路由(判断节点): html | pdf | docx"""
    st = (source_type or "").lower()
    if st in ("html", "url", "web"):
        return "html"
    if st == "pdf":
        return "pdf"
    if st == "docx":
        return "docx"
    raise ValueError(f"无法路由的类型: {source_type}")


def save_raw_html(url: str, html: str, key: str | None = None) -> str:
    """爬虫/入库时保存原始 HTML 便于溯源。"""
    raw_dir = get_settings().raw_dir
    os.makedirs(raw_dir, exist_ok=True)
    slug = key or re_slug(url)
    path = os.path.join(raw_dir, f"{slug}.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)
    return path


def re_slug(url: str) -> str:
    import re

    m = re.search(r"/post/(\d+)\.html", url)
    return f"post_{m.group(1)}" if m else str(abs(hash(url)))
