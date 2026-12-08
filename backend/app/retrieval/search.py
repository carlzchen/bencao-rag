# -*- coding: utf-8 -*-
"""
检索服务：查询预处理 -> Dense + Sparse 双路 -> RRF 粗排 -> (可选)精排 -> Top5
-> MySQL 回填图片/详情。
"""
from __future__ import annotations

import logging
import time
from typing import Optional

from app.config import get_settings
from app.db.milvus import MilvusRepo
from app.db.mysql import SessionLocal
from app.services.embedding import EmbeddingService, RerankerService
from app.services import mysql_repo as repo
from app.services import cache as cache_service
from app.services import metrics
from app.retrieval.rrf import aggregate_by_herb, rrf_fusion
from app.retrieval.reranker import rerank_chunks

logger = logging.getLogger(__name__)


def _normalize_query(query: str) -> str:
    return " ".join(query.split())


def _hit_to_candidate(hit: dict) -> dict:
    ent = hit["entity"]
    return {
        "milvus_id": hit["milvus_id"],
        "herb_id": ent["herb_id"],
        "chunk_index": ent["chunk_index"],
        "title": ent.get("title", ""),
        "alias": ent.get("alias", ""),
        "source": ent.get("source", ""),
        "origin": ent.get("origin", ""),
        "text": ent.get("text", ""),
        "score": hit["score"],
    }


def _summary(herb_rows: list[dict], session) -> list[dict]:
    """聚合后药材 -> 详情 + 图片回填。"""
    ids = [r["herb_id"] for r in herb_rows]
    img_map = repo.get_images_by_herb_ids(session, ids) if ids else {}
    out = []
    for pos, r in enumerate(herb_rows, start=1):
        score = r.get("rerank_score", r.get("rrf_score", r.get("score", 0.0)))
        method = "rerank" if "rerank_score" in r else "rrf"
        out.append(
            {
                "rank": pos,
                "milvus_id": r["herb_id"],            # 对外统一用药材级ID
                "id": str(r["herb_id"]),              # 字符串 ID：19 位整数超出 JS 安全整数范围
                "name": r.get("title") or r.get("name"),
                "alias": r.get("alias"),
                "snippet": (r.get("text") or "")[:300],
                "context": r.get("text") or "",  # 完整证据块(供 RAG 生成/RAGAS 评估使用)
                "score": round(float(score), 6),
                "score_method": method,
                "images": img_map.get(r["herb_id"], []),
            }
        )
    return out


class SearchService:
    def __init__(self):
        self.settings = get_settings()
        self.repo = MilvusRepo()
        self.embedding = EmbeddingService()

    def ensure_ready(self) -> None:
        dim = self.embedding.init()
        self.repo.ensure_collection(dim)

    def search(self, query: str, enable_rerank: bool = False, top_k: Optional[int] = None):
        t0 = time.time()
        query = _normalize_query(query)
        top_k = top_k or self.settings.top_k
        if not query:
            raise ValueError("查询不能为空")

        # 0) 多级缓存：命中直接返回，跳过 ~100s 的 CPU 编码/精排
        cache_key = cache_service.make_key("search:v2", query, enable_rerank, top_k)
        cache_level, cached = cache_service.get(cache_key)
        if cached is not None:
            cached = dict(cached)
            cached["cache_hit"] = cache_level
            cached["timing_ms"] = round((time.time() - t0) * 1000, 2)
            metrics.search_cache_total.labels(level=cache_level).inc()
            metrics.search_duration_seconds.labels(rerank=str(bool(enable_rerank)).lower()).observe(time.time() - t0)
            return cached

        self.ensure_ready()

        # 1) 双路检索
        dense_vec, sparse_vec = self.embedding.encode_query(query)
        dense_hits = self.repo.search_dense(dense_vec, self.settings.dense_top_k)
        sparse_hits = self.repo.search_sparse(sparse_vec, self.settings.sparse_top_k)
        dense_rows = [_hit_to_candidate(h) for h in dense_hits]
        sparse_rows = [_hit_to_candidate(h) for h in sparse_hits]

        # 2) RRF 粗排(文本块级 -> 药材级)
        fused = rrf_fusion([dense_rows, sparse_rows], k=self.settings.rrf_k)
        coarse_herbs = aggregate_by_herb(fused)

        # 3) 精排(可选): 对 RRF 前 N 块交叉编码重打分后再次聚合药材
        #    精排权重缺失/不可用时自动降级为 RRF，不阻塞主流程
        final_rows = coarse_herbs
        method_label = "RRF(粗排)"
        rerank_note = None
        if enable_rerank:
            if RerankerService().is_available():
                reranked = rerank_chunks(query, fused, self.settings.rerank_candidates)
                reranked_herbs = aggregate_by_herb(reranked, score_key="rerank_score")
                final_rows = reranked_herbs
                method_label = "RRF+精排"
            else:
                rerank_note = "精排模型未就绪，本次展示 RRF 粗排结果（配置好 reranker 后自动生效）"
        final_herbs = final_rows[:top_k]

        # 4) 回填图片与详情
        with SessionLocal() as session:
            summaries = _summary(final_herbs, session)

        payload = {
            "query": query,
            "enable_rerank": bool(enable_rerank),
            "method": method_label,
            "rerank_note": rerank_note,
            "top_k": top_k,
            "channels": {
                "dense": [
                    {"herb_id": r["herb_id"], "name": r["title"], "score": r["score"]}
                    for r in dense_rows[:5]
                ],
                "sparse": [
                    {"herb_id": r["herb_id"], "name": r["title"], "score": r["score"]}
                    for r in sparse_rows[:5]
                ],
            },
            "rrf_coarse_top": [
                {"rank": r["herb_rank"], "milvus_id": r["herb_id"], "name": r["title"],
                 "rrf_score": round(r["rrf_score"], 6)}
                for r in coarse_herbs[:top_k]
            ],
            "results": summaries,
            "candidate_stats": {"dense": len(dense_rows), "sparse": len(sparse_rows),
                                "fused": len(fused), "herbs": len(coarse_herbs)},
        }
        cache_service.set(cache_key, payload)
        payload = dict(payload)
        payload["cache_hit"] = "MISS"
        payload["timing_ms"] = round((time.time() - t0) * 1000, 2)
        metrics.search_cache_total.labels(level="MISS").inc()
        metrics.search_duration_seconds.labels(rerank=str(bool(enable_rerank)).lower()).observe(time.time() - t0)
        return payload
