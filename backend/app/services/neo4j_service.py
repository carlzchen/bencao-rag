# -*- coding: utf-8 -*-
"""
Neo4j 知识图谱：
- build_graph_from_mysql(): 从 MySQL 已 COMMITTED 药材重建图谱
- query_common_effects(): 多跳查询(药材→功效←药材)共同功效

图谱模型: (:Herb)-[:HAS_EFFECT]->(:Effect) 等；Herb.milvus_id 与 MySQL/Milvus 一致。
"""
from __future__ import annotations

import logging
import re
from typing import Optional

from app.config import get_settings
from app.db.mysql import SessionLocal
from app.services import mysql_repo as repo

logger = logging.getLogger(__name__)

_SEP = re.compile(r"[、，,。;；\s]+")


def parse_effects(function_text: Optional[str]) -> list[str]:
    """“解毒、除痰火，利尿” -> [解毒, 除痰火, 利尿]"""
    if not function_text:
        return []
    parts = [p.strip() for p in _SEP.split(function_text) if p.strip()]
    out = []
    for p in parts:
        if len(p) < 2 or p in ("用量", "用法", "主治", "用量和用法"):
            continue
        out.append(p)
    return out


def parse_aliases(alias: Optional[str]) -> list[str]:
    if not alias:
        return []
    return [a.strip() for a in re.split(r"[，,、；;]", alias) if a.strip()]


class Neo4jService:
    def __init__(self):
        self.settings = get_settings()
        self._driver = None

    # ---------- 驱动 ----------
    def _ensure_driver(self):
        if self._driver is None:
            try:
                from neo4j import GraphDatabase
            except ImportError as exc:  # noqa: BLE001
                raise RuntimeError("未安装 neo4j 依赖: pip install neo4j") from exc
            logger.info("连接 Neo4j: %s", self.settings.neo4j_uri)
            self._driver = GraphDatabase.driver(
                self.settings.neo4j_uri,
                auth=(self.settings.neo4j_user, self.settings.neo4j_password),
            )
            self._driver.verify_connectivity()
        return self._driver

    def _session(self):
        return self._ensure_driver().session()

    # ---------- 建图 ----------
    def build_graph_from_mysql(self) -> dict:
        with SessionLocal() as session:
            herbs = repo.list_committed_herbs(session)

        created = {"herb": 0, "effect": 0, "alias": 0, "plant": 0, "origin": 0, "rel": 0}
        with self._session() as sess:
            for h in herbs:
                res = sess.run(
                    """
                    MERGE (hb:Herb {milvus_id: $mid})
                    SET hb.name = $name
                    RETURN hb
                    """,
                    mid=h.milvus_id, name=h.name,
                )
                res.consume()
                created["herb"] += 1

                for eff in parse_effects(h.function_text):
                    sess.run(
                        "MERGE (e:Effect {name: $n}) "
                        "WITH e MATCH (hb:Herb {milvus_id: $mid}) "
                        "MERGE (hb)-[:HAS_EFFECT]->(e)",
                        n=eff, mid=h.milvus_id,
                    ).consume()
                    created["effect"] += 1
                    created["rel"] += 1

                for al in parse_aliases(h.alias):
                    sess.run(
                        "MERGE (a:Alias {name: $n}) "
                        "WITH a MATCH (hb:Herb {milvus_id: $mid}) "
                        "MERGE (hb)-[:HAS_ALIAS]->(a)",
                        n=al, mid=h.milvus_id,
                    ).consume()
                    created["alias"] += 1

                if h.plant_name:
                    sess.run(
                        "MERGE (p:Plant {name: $n}) "
                        "WITH p MATCH (hb:Herb {milvus_id: $mid}) "
                        "MERGE (hb)-[:HAS_PLANT_NAME]->(p)",
                        n=h.plant_name, mid=h.milvus_id,
                    ).consume()
                    created["plant"] += 1

                if h.origin:
                    sess.run(
                        "MERGE (o:Origin {name: $n}) "
                        "WITH o MATCH (hb:Herb {milvus_id: $mid}) "
                        "MERGE (hb)-[:ORIGINATES_FROM]->(o)",
                        n=h.origin, mid=h.milvus_id,
                    ).consume()
                    created["origin"] += 1
        return {"herbs_processed": len(herbs), **created}

    # ---------- 多跳查询 ----------
    def query_common_effects(self, herb_a: str, herb_b: str) -> dict:
        """
        入地老鼠和薄荷都能做什么？
        路径: (:Herb{name:a})-[:HAS_EFFECT]->(:Effect)<-[:HAS_EFFECT]-(:Herb{name:b})
        """
        with self._session() as sess:
            result = sess.run(
                """
                MATCH (a:Herb {name: $a})-[:HAS_EFFECT]->(e:Effect)<-[:HAS_EFFECT]-(b:Herb {name: $b})
                RETURN e.name AS effect
                ORDER BY e.name
                """,
                a=herb_a, b=herb_b,
            )
            records = [r["effect"] for r in result]
            # 补充两味药各自功效以便展示路径信息
            effects_a = [
                r["effect"]
                for r in sess.run(
                    "MATCH (a:Herb {name: $a})-[:HAS_EFFECT]->(e:Effect) RETURN e.name AS effect",
                    a=herb_a,
                )
            ]
            effects_b = [
                r["effect"]
                for r in sess.run(
                    "MATCH (b:Herb {name: $b})-[:HAS_EFFECT]->(e:Effect) RETURN e.name AS effect",
                    b=herb_b,
                )
            ]
        return {
            "herb_a": herb_a,
            "herb_b": herb_b,
            "common_effects": records,
            "effects_a": sorted(effects_a),
            "effects_b": sorted(effects_b),
            "path": "Herb->Effect<-Herb (2 跳)",
        }
