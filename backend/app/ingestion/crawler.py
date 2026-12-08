# -*- coding: utf-8 -*-
"""
daquan.com 药材爬虫：
  1. discover_post_links(): 从首页/翻页发现 /post/\\d+.html 详情页
  2. crawl_and_save():       只抓取落盘(HTML/Markdown/清单)，不依赖向量库
  3. crawl_and_ingest():     抓取并执行双库入库(Milvus/MySQL 就绪时)
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Callable, Optional
from urllib.parse import urljoin, urlparse

import requests

from app.config import get_settings
from app.ingestion.loader import UA, save_raw_html

logger = logging.getLogger(__name__)

POST_RE = re.compile(r"href=[\"']([^\"']*/post/\d+\.html)[\"']", re.I)
PAGE_RE = re.compile(r"href=[\"']([^\"']*[?&]page=\d+[^\"']*)[\"']", re.I)


def _get(url: str) -> requests.Response:
    s = get_settings()
    resp = requests.get(url, headers={"User-Agent": UA}, timeout=s.crawl_timeout)
    resp.raise_for_status()
    resp.encoding = resp.apparent_encoding or "utf-8"
    return resp


def discover_post_links(start_url: str = "https://www.daquan.com/", max_pages: int = 200) -> list[str]:
    """广度优先收集全部药材详情页 URL(去重)。"""
    s = get_settings()
    found: set[str] = set()
    queue = [start_url]
    visited: set[str] = set()
    hops = 0
    while queue and hops < max_pages:
        url = queue.pop(0)
        if url in visited:
            continue
        visited.add(url)
        try:
            html = _get(url).text
        except Exception as exc:  # noqa: BLE001
            logger.warning("抓取失败 %s: %s", url, exc)
            continue
        for m in POST_RE.finditer(html):
            found.add(urljoin(url, m.group(1)))
        # 继续翻页
        for m in PAGE_RE.finditer(html):
            nxt = urljoin(url, m.group(1))
            if urlparse(nxt).netloc.endswith("daquan.com") and nxt not in visited:
                queue.append(nxt)
        hops += 1
        time.sleep(0.3)  # 礼貌抓取
    order = sorted(found, key=lambda u: int(re.search(r"(\d+)\.html", u).group(1)))
    logger.info("发现详情页 %s 个(遍历 %s 页)", len(order), len(visited))
    return order


def crawl_and_ingest(
    on_each: Optional[Callable[[str], None]] = None,
    limit: Optional[int] = None,
    only_urls: Optional[list[str]] = None,
) -> dict:
    """
    抓取并入库。only_urls 提供时只处理这些页面(用于演示单页)。
    返回统计：{found, ok, failed: [{url, error}], skipped}
    """
    from app.ingestion.graph import run_ingestion

    s = get_settings()
    urls = only_urls or discover_post_links(max_pages=s.crawl_max_pages)
    if limit is not None:
        urls = urls[:limit]

    stats = {"found": len(urls), "ok": 0, "failed": [], "skipped": 0}
    for i, url in enumerate(urls):
        try:
            resp = _get(url)
            save_raw_html(url, resp.text)
            result = run_ingestion("html", url)
            if result.get("status") == "COMMITTED":
                stats["ok"] += 1
                logger.info("[%s/%s] 入库成功: %s", i + 1, len(urls), result.get("name"))
            else:
                stats["failed"].append({"url": url, "error": result.get("error")})
                logger.warning("[%s/%s] 入库失败: %s", i + 1, len(urls), url)
        except Exception as exc:  # noqa: BLE001
            stats["failed"].append({"url": url, "error": str(exc)})
            logger.exception("页面处理异常 %s", url)
        if on_each:
            on_each(url)
        if i < len(urls) - 1:
            time.sleep(s.crawl_delay)
    return stats


def crawl_and_save(
    limit: Optional[int] = None,
    only_urls: Optional[list[str]] = None,
    manifest_path: Optional[str] = None,
    append: bool = False,
) -> dict:
    """
    纯抓取模式：不依赖 Milvus/MySQL，只把资料落盘——
      data/raw/post_<id>.html          原始页面
      data/markdown/<id>_<name>.md     统一 Markdown
      data/crawled_herbs.jsonl         结构字段 + 图片 URL 清单(可据此重建/入库)
    append=True 时向清单追加(用于失败重试)，不覆盖已抓取内容。
    """
    from app.ingestion.html_parser import parse_html

    s = get_settings()
    urls = only_urls or discover_post_links(max_pages=s.crawl_max_pages)
    if limit is not None:
        urls = urls[:limit]

    os.makedirs(s.raw_dir, exist_ok=True)
    os.makedirs(s.markdown_dir, exist_ok=True)
    manifest_path = manifest_path or os.path.join(s.data_dir, "crawled_herbs.jsonl")

    stats = {"found": len(urls), "ok": 0, "failed": []}
    with open(manifest_path, "a" if append else "w", encoding="utf-8") as mf:
        for i, url in enumerate(urls, start=1):
            try:
                resp = _get(url)
                post_id = re.search(r"/post/(\d+)\.html", url)
                pid = post_id.group(1) if post_id else str(i)
                raw_path = save_raw_html(url, resp.text, key=f"post_{pid}")
                parsed = parse_html(resp.text, url)
                name = re.sub(r"[^\w\u4e00-\u9fff-]", "_", parsed["name"])[:50]
                md_path = os.path.join(s.markdown_dir, f"{pid}_{name}.md")
                with open(md_path, "w", encoding="utf-8") as f:
                    f.write(parsed["markdown"])
                mf.write(
                    json.dumps(
                        {
                            "post_id": pid,
                            "url": url,
                            "name": parsed["name"],
                            "alias": parsed.get("alias"),
                            "origin": parsed.get("origin"),
                            "function": parsed.get("function_text"),
                            "image_urls": parsed.get("image_urls") or [],
                            "raw_html": raw_path,
                            "markdown": md_path,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                stats["ok"] += 1
                logger.info("[%s/%s] %s (%s 张图)", i, len(urls), parsed["name"], len(parsed.get("image_urls") or []))
            except Exception as exc:  # noqa: BLE001
                stats["failed"].append({"url": url, "error": str(exc)})
                logger.warning("抓取失败 %s: %s", url, exc)
            if i < len(urls):
                time.sleep(s.crawl_delay)
    stats["manifest"] = manifest_path
    return stats


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    import argparse

    parser = argparse.ArgumentParser(description="爬取 daquan.com 药材(默认落盘模式)")
    parser.add_argument("--url", help="只处理指定详情页", default=None)
    parser.add_argument("--limit", type=int, help="最多处理页数", default=None)
    parser.add_argument("--ingest", action="store_true", help="爬取后直接执行双库入库(需要 Milvus/MySQL)")
    args = parser.parse_args()
    if args.ingest:
        print(crawl_and_ingest(only_urls=[args.url] if args.url else None, limit=args.limit))
    else:
        print(crawl_and_save(only_urls=[args.url] if args.url else None, limit=args.limit))
