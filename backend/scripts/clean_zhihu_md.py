# -*- coding: utf-8 -*-
"""清理 zhihu markdown 里的知乎懒加载占位图（data:image/svg+xml）。

这些占位符是知乎前端的懒加载壳，正文里没有信息量，会污染后续切分与向量化。
用法:
    python scripts/clean_zhihu_md.py            # 实际清理
    python scripts/clean_zhihu_md.py --dry-run  # 只统计不修改
"""
from __future__ import annotations

import glob
import os
import re
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
MD_GLOB = os.path.join(REPO_ROOT, "data", "zhihu", "markdown", "*.md")

# 形如 ![](data:image/svg+xml;utf8,<svg ...></svg>)
PLACEHOLDER = re.compile(r"!\[[^\]]*\]\(data:image/svg\+xml;utf8,.*?\)", re.S)


def main() -> int:
    dry = "--dry-run" in sys.argv
    files, hits, before, after = 0, 0, 0, 0
    for path in glob.glob(MD_GLOB):
        text = open(path, encoding="utf-8").read()
        new, n = PLACEHOLDER.subn("", text)
        if n == 0:
            continue
        files += 1
        hits += n
        before += len(text)
        after += len(new)
        if not dry:
            with open(path, "w", encoding="utf-8") as f:
                f.write(new)
    print(f"{'[dry-run] ' if dry else ''}处理文件: {files}，清除占位图: {hits} 处")
    print(f"字符数: {before} -> {after}（减少 {before - after}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
