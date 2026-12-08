# -*- coding: utf-8 -*-
"""药材名规范化与拼音：百科 A-Z 索引、同名药材判重、答案润色时的展示名共用。"""
from __future__ import annotations

import re

_SUFFIX = re.compile(r"(图片|的功效与作用|功效与作用|的功效|的作用|的药用价值|及食用方法|的副作用).*$")


def clean_herb_name(name: str | None) -> str:
    """'甘草图片_甘草的功效与作用' -> '甘草'；'入地老鼠(中药材植物名:紫茉莉)' -> '入地老鼠'"""
    if not name:
        return ""
    n = re.split(r"[_（(]", name.strip())[0]
    n = _SUFFIX.sub("", n).strip()
    return n or name.strip()


def pinyin_of(name: str) -> tuple[str, str]:
    """返回 (全拼, 首字母)。整词取音以减少多音字误读；非中文、非字母开头归入 '#'。"""
    from pypinyin import lazy_pinyin

    if not name:
        return "", "#"
    syllables = lazy_pinyin(name)
    full = " ".join(syllables)
    head = (syllables[0][:1] if syllables else "").upper()
    return full, head if "A" <= head <= "Z" else "#"
