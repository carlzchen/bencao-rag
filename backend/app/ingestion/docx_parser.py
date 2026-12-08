# -*- coding: utf-8 -*-
"""DOCX 解析：段落 + 表格文字，以及正文内嵌图片(按文中出现顺序)。"""
from __future__ import annotations

import logging
import os

from app.ingestion.doc_media import ImageSink, detect_name
from app.ingestion.field_extractor import build_markdown, extract_fields

logger = logging.getLogger(__name__)


def _read_text(document) -> str:
    lines = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                lines.append(" | ".join(cells))
    return "\n".join(lines)


def _iter_images(document):
    """先按正文内联图片顺序，再补上浮动图片等其余图片关系。"""
    part = document.part
    order = []
    for shape in document.inline_shapes:
        try:
            order.append(shape._inline.graphic.graphicData.pic.blipFill.blip.embed)
        except AttributeError:
            continue
    order += [rid for rid, rel in part.rels.items() if "image" in rel.reltype and rid not in order]
    for rid in order:
        rel = part.rels.get(rid)
        if rel is not None and not rel.is_external:
            yield rel.target_part.blob, str(rel.target_part.partname)


def parse_docx(path: str, name_hint: str | None = None) -> dict:
    import docx

    document = docx.Document(path)
    text = _read_text(document).strip()
    if not text:
        raise ValueError("Word 文档中没有可提取的文字")

    sink = ImageSink()
    try:
        for blob, partname in _iter_images(document):
            sink.add(blob, partname)
    except Exception as exc:  # noqa: BLE001
        logger.warning("DOCX 图片抽取失败(跳过): %s", exc)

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
