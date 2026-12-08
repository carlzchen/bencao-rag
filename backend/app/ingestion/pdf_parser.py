# -*- coding: utf-8 -*-
"""PDF 解析：逐页抽取文字与内嵌图片，产出与 HTML 一致的字段结构。"""
from __future__ import annotations

import logging
import os
import re
import unicodedata

from app.ingestion.doc_media import ImageSink, detect_name
from app.ingestion.field_extractor import build_markdown, extract_fields

logger = logging.getLogger(__name__)

# macOS/部分排版工具导出的 PDF 会用「康熙部首」「部首补充」码位代替常用汉字(如 ⾦→金、⻩→黄)，
# 肉眼无差别，但检索、拼音、同名判重都会失配。NFKC 能还原康熙部首，部首补充区需手工映射。
_RADICAL_SUPPLEMENT = str.maketrans({
    "⻩": "黄", "⻓": "长", "⻔": "门", "⻢": "马", "⻉": "贝", "⻋": "车", "⻅": "见", "⻆": "角",
    "⻝": "食", "⻥": "鱼", "⻦": "鸟", "⻬": "齐", "⻮": "齿", "⻚": "页", "⻛": "风", "⻜": "飞",
    "⻨": "麦", "⻤": "鬼", "⻘": "青", "⻰": "龙", "⻳": "龟", "⻊": "足", "⻣": "骨", "⻄": "西",
})


def _normalize(text: str) -> str:
    # 只对康熙部首区(U+2F00-2FDF)做 NFKC；全文 NFKC 会把中文全角标点「，：；」改成半角
    text = re.sub(r"[\u2F00-\u2FDF]", lambda m: unicodedata.normalize("NFKC", m.group()), text)
    text = text.translate(_RADICAL_SUPPLEMENT)
    return "\n".join(re.sub(r"[ \t\u3000]+$", "", ln) for ln in text.splitlines())


def parse_pdf(path: str, name_hint: str | None = None) -> dict:
    from pypdf import PdfReader

    reader = PdfReader(path)
    sink = ImageSink()
    pages = []
    for page in reader.pages:
        pages.append(page.extract_text() or "")
        try:
            for img in page.images:
                sink.add(img.data, img.name)
        except Exception as exc:  # noqa: BLE001
            logger.warning("PDF 图片抽取失败(跳过该页图片): %s", exc)
    text = _normalize("\n".join(pages)).strip()
    if not text:
        raise ValueError("PDF 中没有可提取的文字（可能是扫描件，暂不支持 OCR）")

    fields = extract_fields(text)
    fields["source"] = fields.get("source") or (os.path.basename(name_hint) if name_hint else None)
    name = detect_name(text, name_hint)
    return {
        **fields,
        "name": name,
        "text": text,
        "markdown": build_markdown(fields, name, text),
        "image_urls": sink.urls,
        "source_url": None,
    }
