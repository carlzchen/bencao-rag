# -*- coding: utf-8 -*-
"""
字段抽取工具：从文本中按“键：值”规则抽取药材结构化字段。

设计约定：字段无法稳定识别时保留原文全文，不因追求结构化而删内容。
"""
from __future__ import annotations

import re
from typing import Optional

# 中文键 -> 统一英文字段
FIELD_ALIASES: dict[str, list[str]] = {
    "alias": ["别名"],
    "plant_name": ["植物名"],
    "source": ["来源"],
    "origin": ["产地"],
    "growth_environment": ["生长环境"],
    "distribution": ["分布"],
    "medicinal_part": ["入药部分"],
    "collection_period": ["采集期"],
    "collection_location": ["自采地点"],
    "taste": ["性味"],
    "function_text": ["功能"],
    "indication": ["主治、用量和用法", "主治"],
}

EMPTY_FIELDS = {
    "alias": None,
    "plant_name": None,
    "source": None,
    "origin": None,
    "growth_environment": None,
    "distribution": None,
    "medicinal_part": None,
    "collection_period": None,
    "collection_location": None,
    "taste": None,
    "function_text": None,
    "indication": None,
}

# 反向：中文键 -> 字段
_CN2FIELD = {cn: field for field, cns in FIELD_ALIASES.items() for cn in cns}


def _clean(v: str) -> str:
    v = v.strip().strip("，,。；;").strip()
    return v or None


def extract_fields(text: str) -> dict:
    """从多行文本抽取字段。行优先，其次全文正则兜底。"""
    fields = dict(EMPTY_FIELDS)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    for ln in lines:
        m = re.match(r"^(别名|植物名|来源|产地|生长环境|分布|入药部分|采集期|"
                     r"自采地点|性味|功能|主治、用量和用法|主治)[:：](.*)$", ln)
        if not m:
            continue
        key = _CN2FIELD[m.group(1)]
        if fields.get(key) is None and m.group(2).strip():
            fields[key] = _clean(m.group(2))

    # 兜底：正文中夹带的字段(如 PDF 换行打散)
    for field, cns in FIELD_ALIASES.items():
        if fields.get(field):
            continue
        for cn in cns:
            pat = re.compile(rf"{re.escape(cn)}\s*[:：]\s*([^\n。；;]{{1,200}})")
            m = pat.search(text)
            if m and m.group(1).strip():
                fields[field] = _clean(m.group(1))
                break
    return fields


def guess_title(name: str | None, first_line: str | None = None) -> str:
    """标题缺失时的兜底。"""
    if name:
        return name
    if first_line and len(first_line) <= 30:
        return first_line
    return "未命名药材"


def build_markdown(fields: dict, name: str, body_text: str) -> str:
    """统一 Markdown：基本信息(结构化) + 原文内容(全文，防止丢信息)。"""
    md = [f"# {name}", "", "## 基本信息"]
    ordered = [
        ("alias", "别名"), ("plant_name", "植物名"), ("source", "来源"),
        ("origin", "产地"), ("growth_environment", "生长环境"),
        ("distribution", "分布"), ("medicinal_part", "入药部分"),
        ("collection_period", "采集期"), ("collection_location", "自采地点"),
        ("taste", "性味"), ("function_text", "功能"), ("indication", "主治"),
    ]
    for field, cn in ordered:
        val = fields.get(field)
        if val:
            md.append(f"- {cn}：{val}")
    if len(md) == 2:
        md.append("- (未识别到结构化字段，内容见原文)")
    md += ["", "## 原文内容", "", body_text.strip()]
    return "\n".join(md)
