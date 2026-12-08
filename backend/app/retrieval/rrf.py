# -*- coding: utf-8 -*-
"""
RRF(Reciprocal Rank Fusion) 粗排：
  RRF(d) = Σ 1 / (k + rank_i(d))
只在某一路出现的候选仍参与融合；两路都靠前的会得到更高综合分。
"""
from __future__ import annotations

from typing import Iterable


def rrf_fusion(
    ranked_lists: list[list[dict]],
    k: int = 60,
    key: str = "milvus_id",
) -> list[dict]:
    """ranked_lists: 各路候选列表(已按相关性降序)。返回按 RRF 分降序的去重行。"""
    scores: dict = {}
    rows: dict = {}
    for one_list in ranked_lists:
        for rank, row in enumerate(one_list, start=1):
            rid = row[key]
            scores[rid] = scores.get(rid, 0.0) + 1.0 / (k + rank)
            # 保留第一次出现的行作为代表(分数稍后覆盖)
            rows.setdefault(rid, {**row, "rrf_score": 0.0})
    out = []
    for rid, score in scores.items():
        row = rows[rid]
        row["rrf_score"] = score
        out.append(row)
    out.sort(key=lambda r: r["rrf_score"], reverse=True)
    return out


def aggregate_by_herb(fused_chunks: Iterable[dict], score_key: str = "rrf_score") -> list[dict]:
    """
    文本块级结果按 herb_id 聚合成药材级结果：
    每味药材保留 score_key 分最高的一块作为证据片段。
    """
    best: dict = {}
    for row in fused_chunks:
        hid = row["herb_id"]
        cur = best.get(hid)
        if cur is None or row.get(score_key, 0.0) > cur.get(score_key, 0.0):
            best[hid] = row
    herbs = sorted(best.values(), key=lambda r: r.get(score_key, 0.0), reverse=True)
    for i, h in enumerate(herbs, start=1):
        h["herb_rank"] = i
    return herbs
