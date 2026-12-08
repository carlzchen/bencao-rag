# -*- coding: utf-8 -*-
"""
精排(Reranker)封装：对 (query, 候选文本块) 用交叉编码器重打分。
作用范围：RRF 粗排后的有限候选块集合，不影响 Dense/Sparse/RRF 主线演示。
"""
from __future__ import annotations

from typing import Iterable

from app.services.embedding import RerankerService


def rerank_chunks(query: str, fused_chunks: Iterable[dict], top_n: int = 20) -> list[dict]:
    """取 RRF 前 top_n 块打分并重排，保留原 rrf_score 便于对比。"""
    candidates = list(fused_chunks)[:top_n]
    if not candidates:
        return []
    texts = [c.get("text", "") for c in candidates]
    scores = RerankerService().score(query, texts)
    for row, sc in zip(candidates, scores):
        row["rerank_score"] = float(sc)
    ordered = sorted(candidates, key=lambda r: r.get("rerank_score", 0.0), reverse=True)
    return ordered
