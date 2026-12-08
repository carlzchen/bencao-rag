# -*- coding: utf-8 -*-
"""
Markdown 切分：
优先保持标题分段；单段过长时按字符窗口 + 重叠切分，避免切断语义。
"""
from __future__ import annotations

import re


def _split_text_window(text: str, size: int, overlap: int) -> list[str]:
    text = text.strip()
    if len(text) <= size:
        return [text] if text else []
    parts = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        piece = text[start:end]
        if piece.strip():
            parts.append(piece.strip())
        if end >= len(text):
            break
        start = end - overlap
    return parts


def split_markdown(markdown: str, chunk_size: int = 600, overlap: int = 80) -> list[dict]:
    """返回 [{index, text, heading}]，heading 供调试展示。"""
    chunks: list[dict] = []
    lines = markdown.splitlines()

    # 先按 # 标题聚合为段落，避免跨标题拼接
    sections: list[tuple[str, str]] = []  # (heading, body)
    cur_heading = ""
    cur_lines: list[str] = []
    for ln in lines:
        if re.match(r"^#+\s", ln):
            if cur_lines:
                sections.append((cur_heading, "\n".join(cur_lines)))
            cur_heading = ln
            cur_lines = []
        else:
            cur_lines.append(ln)
    if cur_lines or not sections:
        sections.append((cur_heading, "\n".join(cur_lines)))

    idx = 0
    for heading, body in sections:
        block = (heading + "\n" + body).strip() if heading else body.strip()
        if not block:
            continue
        for piece in _split_text_window(block, chunk_size, overlap):
            chunks.append({"index": idx, "text": piece, "heading": heading or ""})
            idx += 1
    return chunks
