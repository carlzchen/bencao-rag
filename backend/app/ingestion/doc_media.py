# -*- coding: utf-8 -*-
"""上传文档(PDF/DOCX)的公共处理：内嵌图片落盘、药名识别。"""
from __future__ import annotations

import hashlib
import os
import re
import uuid

from app.config import get_settings
from app.services.herb_names import clean_herb_name

MIN_BYTES = 2048  # 过滤项目符号、分隔线之类的装饰性小图
_EXTS = {".png": ".png", ".jpg": ".jpg", ".jpeg": ".jpg", ".gif": ".gif", ".bmp": ".bmp", ".webp": ".webp"}
_NAME_FIELD = re.compile(r"(?:药名|中药名|药材名|名称)\s*[:：]\s*([^\s，,。；;:：]{1,20})")


class ImageSink:
    """同一份文档的图片落到 data/media/uploads/<批次>/<内容哈希>.<扩展名>，同图去重。"""

    def __init__(self) -> None:
        self.batch = uuid.uuid4().hex[:12]
        self.urls: list[str] = []
        self._seen: set[str] = set()

    def add(self, blob: bytes, filename: str) -> None:
        ext = _EXTS.get(os.path.splitext(str(filename or ""))[1].lower())
        if not ext or not blob or len(blob) < MIN_BYTES:
            return
        digest = hashlib.sha1(blob).hexdigest()[:16]
        if digest in self._seen:
            return
        self._seen.add(digest)
        folder = os.path.join(get_settings().media_dir, "uploads", self.batch)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, digest + ext), "wb") as f:
            f.write(blob)
        self.urls.append(f"/api/media/uploads/{self.batch}/{digest}{ext}")


def detect_name(text: str, filename: str | None) -> str:
    """药名优先级：显式「药名/名称：」字段 > 首行短标题 > 文件名(去扩展名)。"""
    m = _NAME_FIELD.search(text)
    if m:
        return clean_herb_name(m.group(1))
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    first = clean_herb_name(re.sub(r"^#+\s*", "", first))
    if 1 <= len(first) <= 20 and not re.search(r"[:：，,。]", first):
        return first
    stem = os.path.splitext(os.path.basename(filename or ""))[0].strip()
    if stem and not stem.startswith("upload_"):
        return clean_herb_name(stem)
    return "未命名药材"
