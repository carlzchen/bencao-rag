# -*- coding: utf-8 -*-
"""
向量服务：
- EmbeddingService: BGE-M3 一次编码同时产出 稠密向量(choumi) 与 稀疏向量(xishi)。
- RerankerService:  bge-reranker 对 query 与候选文本块精排打分。

首次使用会从 HuggingFace 下载模型；离线环境请先把模型放入本地目录并通过
TCM_MODEL_DIR 指定。
"""
from __future__ import annotations

import logging
import os
from typing import Optional

import numpy as np

from app.config import get_settings

logger = logging.getLogger(__name__)

settings = get_settings()


def _resolve_model(name: str) -> str:
    """本地模型目录优先：models/<basename>，否则走 HuggingFace 在线名。"""
    if settings.model_dir:
        return os.path.join(settings.model_dir, name.split("/")[-1])
    return name


# ============================================================ Embedding
class EmbeddingService:
    """BGE-M3 稠密 + 稀疏 双模态编码器（进程内单例）。"""

    _instance: Optional["EmbeddingService"] = None

    def __new__(cls) -> "EmbeddingService":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self) -> None:
        if not hasattr(self, "_model"):
            self._model = None
            self._dense_dim: Optional[int] = None

    # ---- 懒加载 ----
    def _ensure_model(self):
        if self._model is None:
            from FlagEmbedding import BGEM3FlagModel

            model_path = _resolve_model(settings.embedding_model)
            logger.info("加载 BGE-M3 模型: %s (device=%s)", model_path, settings.model_device)
            self._model = BGEM3FlagModel(
                model_path,
                use_fp16=(settings.model_device == "cuda"),
                device=settings.model_device,
            )
            # 预热：确定稠密向量维度（由真实模型决定，不写死）
            dummy = self._model.encode(
                ["预热"], return_dense=True, return_sparse=True, return_colbert_vecs=False
            )
            self._dense_dim = int(dummy["dense_vecs"].shape[1])
            logger.info("BGE-M3 就绪, dense_dim=%s", self._dense_dim)

    @property
    def dense_dim(self) -> int:
        self._ensure_model()
        assert self._dense_dim is not None
        return self._dense_dim

    # ---- 编码 ----
    def _encode(self, texts: list[str]):
        self._ensure_model()
        out = self._model.encode(
            texts,
            return_dense=True,
            return_sparse=True,
            return_colbert_vecs=False,
        )
        dense: np.ndarray = out["dense_vecs"]
        lexical: list[dict] = out["lexical_weights"]  # [{token_id: weight}, ...]
        # 归一化稠密向量便于 IP 度量
        dense_norm = dense / np.linalg.norm(dense, axis=1, keepdims=True)
        sparse = [
            {int(k): float(v) for k, v in w.items() if float(v) != 0.0}
            for w in lexical
        ]
        return dense_norm.astype("float32").tolist(), sparse

    def encode_documents(self, texts: list[str]):
        return self._encode(texts)

    def encode_query(self, text: str):
        dense, sparse = self._encode([text])
        return dense[0], sparse[0]

    def init(self) -> int:
        """显式初始化并返回稠密维度（建 collection 前调用）。"""
        self._ensure_model()
        assert self._dense_dim is not None
        return self._dense_dim


# ============================================================ Rerank
class RerankerService:
    """精排：对 (query, chunk_text) 打分，分数越高越相关。"""

    _instance: Optional["RerankerService"] = None

    def __new__(cls) -> "RerankerService":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self) -> None:
        if not hasattr(self, "_model"):
            self._model = None
            self._load_error: Optional[str] = None

    @property
    def local_path(self) -> str:
        return _resolve_model(settings.rerank_model)

    def is_available(self) -> bool:
        """
        精排权重不可用时优雅降级(RRF)，不阻塞主流程。
        有网络/已下载权重后自动生效。
        """
        path = self.local_path
        if path == settings.rerank_model:      # 未配置本地目录 -> 视为在线可用(尝试加载)
            return True
        return os.path.isdir(path) and os.path.exists(os.path.join(path, "config.json"))

    def _ensure_model(self):
        if self._model is None:
            if not self.is_available():
                self._load_error = (
                    f"精排模型不可用: {self.local_path} 不存在，且当前网络无法下载。"
                    f"请把 bge-reranker-v2-m3 放入该目录后重试(检索会降级为 RRF 粗排)。"
                )
                raise RuntimeError(self._load_error)
            from FlagEmbedding import FlagReranker

            model_path = self.local_path
            logger.info("加载精排模型: %s (device=%s)", model_path, settings.model_device)
            self._model = FlagReranker(
                model_path, use_fp16=(settings.model_device == "cuda"), device=settings.model_device
            )

    def score(self, query: str, passages: list[str]) -> list[float]:
        """返回每个 passage 的精排分数（越大越相关）。"""
        if not passages:
            return []
        self._ensure_model()
        pairs = [[query, p] for p in passages]
        scores = self._model.compute_score(pairs, normalize=True)
        if isinstance(scores, (float, int)):
            return [float(scores)]
        return [float(s) for s in scores]

    def init(self) -> None:
        try:
            self._ensure_model()
            logger.info("精排模型就绪")
        except RuntimeError as exc:
            logger.warning("精排暂不可用: %s", exc)
