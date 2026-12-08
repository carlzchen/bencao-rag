# -*- coding: utf-8 -*-
"""
Milvus 访问封装（MilvusClient 高层 API）。

Collection 字段设计（以文本块为检索单元）:
  milvus_id     INT64  主键, 每个文本块唯一
  herb_id       INT64  药材级ID, 与 MySQL.herb.milvus_id 一致
  chunk_index   INT64  块序号
  title/alias/source/origin/text   标量字段
  choumi_vector FLOAT_VECTOR        稠密向量
  xishi_vector  SPARSE_FLOAT_VECTOR 稀疏向量

向量维度/索引/度量由实际加载的 embedding 模型决定(见 ensure_collection(dim))。
"""
from __future__ import annotations

import logging
from typing import Any

import pymilvus
from pymilvus import DataType, MilvusClient

from app.config import get_settings

logger = logging.getLogger(__name__)

_client: MilvusClient | None = None
_IS_V3 = int(pymilvus.__version__.split(".")[0]) >= 3  # pymilvus>=3 配套 Milvus 3.x


def get_milvus_client() -> MilvusClient:
    global _client
    if _client is None:
        s = get_settings()
        _client = MilvusClient(uri=s.milvus_uri, timeout=60)
    return _client


class MilvusRepo:
    """负责 collection 的创建、写入、检索与删除。"""

    def __init__(self, client: MilvusClient | None = None):
        self.client = client or get_milvus_client()
        self.collection = get_settings().milvus_collection

    # ---------- DDL ----------
    def ensure_collection(self, dense_dim: int) -> None:
        if not self.client.has_collection(self.collection):
            schema = self.client.create_schema(auto_id=False, enable_dynamic_field=False)
            schema.add_field("milvus_id", DataType.INT64, is_primary=True)
            schema.add_field("herb_id", DataType.INT64)
            schema.add_field("chunk_index", DataType.INT64)
            schema.add_field("title", DataType.VARCHAR, max_length=256)
            schema.add_field("alias", DataType.VARCHAR, max_length=1024)
            schema.add_field("source", DataType.VARCHAR, max_length=256)
            schema.add_field("origin", DataType.VARCHAR, max_length=512)
            schema.add_field("text", DataType.VARCHAR, max_length=65535)
            schema.add_field("choumi_vector", DataType.FLOAT_VECTOR, dim=dense_dim)
            schema.add_field("xishi_vector", DataType.SPARSE_FLOAT_VECTOR)
            self.client.create_collection(self.collection, schema=schema)
            # 向量索引：稠密 IP、稀疏 IP(AUTOINDEX)
            if _IS_V3:
                ip = self.client.prepare_index_params()
                ip.add_index(field_name="choumi_vector", index_type="AUTOINDEX", metric_type="IP")
                ip.add_index(field_name="xishi_vector", index_type="AUTOINDEX", metric_type="IP")
                self.client.create_index(self.collection, ip)
            else:
                self.client.create_index(
                    self.collection,
                    "choumi_vector",
                    {"index_type": "AUTOINDEX", "metric_type": "IP", "params": {}},
                )
                self.client.create_index(
                    self.collection,
                    "xishi_vector",
                    {"index_type": "AUTOINDEX", "metric_type": "IP", "params": {}},
                )
            logger.info("Milvus collection '%s' 已创建, dense_dim=%s", self.collection, dense_dim)
        # 加载到内存后 query/search 才可用（v2/v3 通用，幂等）
        try:
            self.client.load_collection(self.collection)
        except Exception as exc:  # noqa: BLE001
            logger.warning("load_collection 失败(通常已加载): %s", exc)

    def drop_collection(self) -> None:
        if self.client.has_collection(self.collection):
            self.client.drop_collection(self.collection)

    # ---------- 写入 / 删除 ----------
    def insert_chunks(self, rows: list[dict[str, Any]]) -> None:
        """rows: [{milvus_id, herb_id, chunk_index, title, alias, source, origin,
                  text, choumi_vector(list[float]), xishi_vector({int: float})}, ...]"""
        if not rows:
            return
        self.client.insert(self.collection, rows)

    def delete_by_herb(self, herb_id: int) -> None:
        # Milvus v3 标量过滤需 in 表达式（== 不生效）
        self.client.delete(self.collection, filter=f"herb_id in [{herb_id}]")

    def count_chunks(self, herb_id: int) -> int:
        # 注意：v3 下 output_fields 仅含主键时查询返回空，需附带标量字段
        res = self.client.query(
            self.collection,
            filter=f"herb_id in [{herb_id}]",
            output_fields=["milvus_id", "herb_id"],
        )
        return len(res)

    def get_by_milvus_id(self, milvus_id: int) -> dict | None:
        res = self.client.query(
            self.collection,
            filter=f"milvus_id in [{milvus_id}]",
            output_fields=["milvus_id", "herb_id", "title", "text"],
        )
        return res[0] if res else None

    # ---------- 检索 ----------
    def _search(self, data, anns_field: str, limit: int) -> list[dict]:
        res = self.client.search(
            self.collection,
            data=[data],
            anns_field=anns_field,
            limit=limit,
            search_params={"metric_type": "IP", "params": {}},
            output_fields=[
                "milvus_id", "herb_id", "chunk_index",
                "title", "alias", "source", "origin", "text",
            ],
        )
        out = []
        for hit in res[0]:  # 单 query
            # pymilvus v2 顶层键为 id；v3 为 PK 字段名(milvus_id)
            hid = hit.get("id", hit.get("milvus_id"))
            out.append(
                {
                    "milvus_id": hid,
                    "score": hit["distance"],
                    "entity": hit["entity"],
                }
            )
        return out

    def search_dense(self, dense_vec: list[float], limit: int) -> list[dict]:
        return self._search(dense_vec, "choumi_vector", limit)

    def search_sparse(self, sparse_vec: dict, limit: int) -> list[dict]:
        return self._search(sparse_vec, "xishi_vector", limit)
