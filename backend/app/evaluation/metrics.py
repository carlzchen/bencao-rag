# -*- coding: utf-8 -*-
"""
检索指标：
  Hit Rate@K  前K名是否至少命中一个相关项
  Recall@K    |TopK ∩ Relevant| / |Relevant|
  nDCG@K      排序质量（二元标注: 相关=1）
指标均来自实际运行结果，不预填任何数值。
"""
from __future__ import annotations

import math


def _to_set(items) -> set:
    return set(items or [])


def hit_rate_at_k(ranked_ids: list, relevant: set, k: int) -> float:
    top = set(ranked_ids[:k])
    return 1.0 if top & relevant else 0.0


def recall_at_k(ranked_ids: list, relevant: set, k: int) -> float:
    if not relevant:
        return 0.0  # 无标注项不参与分子(由调用方剔除或单独报告)
    top = set(ranked_ids[:k])
    return len(top & relevant) / len(relevant)


def dcg_at_k(ranked_ids: list, relevant: set, k: int) -> float:
    dcg = 0.0
    for i, rid in enumerate(ranked_ids[:k], start=1):
        rel = 1.0 if rid in relevant else 0.0
        dcg += (2 ** rel - 1) / math.log2(i + 1)
    return dcg


def ndcg_at_k(ranked_ids: list, relevant: set, k: int) -> float:
    if not relevant:
        return 0.0
    ideal = [1.0] * min(k, len(relevant))
    idcg = sum((2 ** 1 - 1) / math.log2(i + 1) for i in range(1, len(ideal) + 1))
    if idcg == 0:
        return 0.0
    return dcg_at_k(ranked_ids, relevant, k) / idcg


def evaluate_one(ranked_ids: list, relevant: set, k: int) -> dict:
    """单个 Query 的三项指标。"""
    return {
        "k": k,
        "hit": hit_rate_at_k(ranked_ids, relevant, k),
        "recall": recall_at_k(ranked_ids, relevant, k),
        "ndcg": ndcg_at_k(ranked_ids, relevant, k),
        "relevant_count": len(relevant),
        "top_hit": [i + 1 for i, rid in enumerate(ranked_ids[:k]) if rid in relevant],
    }


def aggregate(per_query: list[dict]) -> dict:
    """整体平均。至少报告 K=5；可附带其他 K。"""
    n = len(per_query)
    if n == 0:
        return {"query_count": 0}
    return {
        "query_count": n,
        "hit_rate": round(sum(p["hit"] for p in per_query) / n, 6),
        "recall": round(sum(p["recall"] for p in per_query) / n, 6),
        "ndcg": round(sum(p["ndcg"] for p in per_query) / n, 6),
        "k": per_query[0]["k"],
    }
