# -*- coding: utf-8 -*-
"""
评估运行器：与生产一致的检索流程 + 真实指标计算。

对每个 Query 分别评估：
  variant=rrf        Dense+Sparse+RRF(粗排) TopK
  variant=rrf_rerank RRF+精排 TopK
输出报告含配置、整体指标、逐 Query 明细与失败案例，便于复现。
"""
from __future__ import annotations

import datetime
import logging
import os
from typing import Optional

from app.config import get_settings
from app.db.mysql import SessionLocal
from app.evaluation import metrics
from app.evaluation.dataset import load_dataset, resolve_ground_truth
from app.retrieval.search import SearchService

logger = logging.getLogger(__name__)


def run_evaluation(dataset_path: Optional[str] = None, top_k: int = 5) -> dict:
    s = get_settings()
    dataset = load_dataset(dataset_path)
    queries = dataset["queries"] if isinstance(dataset, dict) else dataset
    k = dataset.get("k", top_k) if isinstance(dataset, dict) else top_k

    service = SearchService()
    with SessionLocal() as session:
        resolved = resolve_ground_truth(session, queries)

    variants = {
        "rrf": False,
        "rrf_rerank": True,
    }
    report = {
        "version": {
            "dataset": os.path.basename(dataset_path) if dataset_path else "sample_eval.json",
            "embedding_model": s.embedding_model,
            "rerank_model": s.rerank_model,
            "collection": s.milvus_collection,
            "search": {"dense_top_k": s.dense_top_k, "sparse_top_k": s.sparse_top_k,
                       "rrf_k": s.rrf_k, "top_k": k},
        },
        "run_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "per_query": [],
        "variants": {},
    }

    for idx, item in enumerate(resolved):
        if not item["relevant_ids"]:
            logger.warning("[%s] 无有效标注，跳过: %s", item["id"], item["query"])
            continue
        q_row = {
            "id": item["id"],
            "query": item["query"],
            "relevant_ids": item["relevant_ids"],
            "notes": item["notes"],
            "missing_relevant": item["missing_relevant"],
            "results": {},
        }
        for vname, use_rerank in variants.items():
            result = service.search(item["query"], enable_rerank=use_rerank, top_k=k)
            ranked = [r["milvus_id"] for r in result["results"]]
            scored = metrics.evaluate_one(ranked, set(item["relevant_ids"]), k)
            q_row["results"][vname] = {
                **scored,
                "top_ids": ranked,
                "top_names": [r["name"] for r in result["results"]],
            }
        report["per_query"].append(q_row)

    # 整体汇总
    for vname in variants:
        rows = [q["results"][vname] for q in report["per_query"]]
        report["variants"][vname] = metrics.aggregate(rows)

    report["fail_cases"] = [
        {"id": q["id"], "query": q["query"],
         "relevant_ids": q["relevant_ids"],
         "rrf_top": q["results"]["rrf"]["top_names"],
         "hit": q["results"]["rrf"]["hit"] == 0}
        for q in report["per_query"] if q["results"]["rrf"]["hit"] == 0
    ]
    return report
