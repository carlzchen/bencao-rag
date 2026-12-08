# -*- coding: utf-8 -*-
"""
药材图片本地缓存：把 daquan.com 等外站图片下载到 data/media/herbs/，前端统一从本站读取。
外站 HTTPS 偶发握手失败时浏览器不会重试，直接显示破图；服务器端带重试下载一次即可长期稳定。
herb_image.url 始终保留原始网址(出处)，local_url 记录本地副本。
"""
from __future__ import annotations

import hashlib
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from sqlalchemy import select

from app.config import get_settings
from app.db.models import HerbImage
from app.db.mysql import SessionLocal

logger = logging.getLogger(__name__)

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
MAX_BYTES = 10 * 1024 * 1024


def _ext(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG"):
        return ".png"
    if data.startswith(b"GIF8"):
        return ".gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


def local_path(local_url: str) -> str:
    return os.path.join(get_settings().media_dir, local_url[len("/api/media/"):])


def download(url: str, retries: int = 4) -> bytes | None:
    """带退避重试；只接受真实图片字节，403/404 不再重试。"""
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(url, headers={"User-Agent": UA, "Referer": "https://www.daquan.com/"}, timeout=20)
            if r.status_code == 200 and len(r.content) <= MAX_BYTES and _ext(r.content):
                return r.content
            if r.status_code in (403, 404, 410):
                return None
        except requests.RequestException as exc:
            logger.info("[image_cache] 第%s次下载失败 %s: %s", attempt, url, exc)
        time.sleep(1.5 * attempt)
    return None


def store(url: str, data: bytes) -> str:
    name = hashlib.sha1(url.encode("utf-8")).hexdigest()[:20] + _ext(data)
    folder = os.path.join(get_settings().media_dir, "herbs")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    if not os.path.exists(path):
        tmp = f"{path}.{os.getpid()}.part"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    return f"/api/media/herbs/{name}"


def ensure_local(image_id: int) -> str:
    """返回本地文件路径；缺失时现场下载。LookupError=无此图，ConnectionError=外站取不到。"""
    with SessionLocal() as session:
        img = session.get(HerbImage, image_id)
        if img is None:
            raise LookupError("图片不存在")
        if img.local_url and os.path.exists(local_path(img.local_url)):
            return local_path(img.local_url)
        if not img.url.startswith("http"):
            raise LookupError("非外站图片")
        data = download(img.url)
        if data is None:
            raise ConnectionError(f"原图暂时无法获取: {img.url}")
        img.local_url = store(img.url, data)
        session.commit()
        return local_path(img.local_url)


def cache_missing(workers: int = 8) -> dict:
    """批量补齐所有尚无本地副本(或副本文件丢失)的外站图片，同一网址只下载一次。"""
    with SessionLocal() as session:
        rows = session.execute(select(HerbImage.id, HerbImage.url, HerbImage.local_url)).all()
    todo = {}
    for r in rows:
        if r.url.startswith("http") and not (r.local_url and os.path.exists(local_path(r.local_url))):
            todo.setdefault(r.url, []).append(r.id)

    def fetch(url):
        data = download(url)
        return url, (store(url, data) if data else None)

    ok, failed = 0, []
    with ThreadPoolExecutor(workers) as ex:
        results = list(ex.map(fetch, todo))
    with SessionLocal() as session:
        for url, local_url in results:
            if local_url is None:
                failed.append(url)
                continue
            for img_id in todo[url]:
                session.get(HerbImage, img_id).local_url = local_url
            ok += len(todo[url])
        session.commit()
    return {"total_images": len(rows), "needed": sum(len(v) for v in todo.values()),
            "cached": ok, "failed": failed}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    print(cache_missing())
