# -*- coding: utf-8 -*-
"""
评估集加载与整理。

标注答案必须来自实际入库的药材(milvus_id 存在)，不允许把模型推测当 ground truth。
为便于人工维护，评估集里的相关项写作药材名称，运行前映射为 milvus_id。
"""
from __future__ import annotations

import json
import os
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Herb
from app.services import mysql_repo as repo

DEFAULT_DATASET = "sample_eval.json"


def load_dataset(path: Optional[str] = None) -> list[dict]:
    s = get_settings()
    p = path or os.path.join(s.evaluation_dir, DEFAULT_DATASET)
    if not os.path.exists(p):
        # 允许只传文件名：自动定位到 data/evaluation/
        p2 = os.path.join(s.evaluation_dir, os.path.basename(path)) if path else p
        if os.path.exists(p2):
            p = p2
    if not os.path.exists(p):
        raise FileNotFoundError(f"评估集不存在: {p}")
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    return data


def resolve_ground_truth(session: Session, dataset: list[dict]) -> list[dict]:
    """
    标注解析(可复现、可追溯)：
      1) relevant 手工名称：精确名优先，其次包含匹配；
      2) keyword 症状词自动标注：功能/主治/全文包含该词且已 COMMITTED 的药材，
         keyword 可为字符串或字符串列表(任一命中)。
      两者取并集；无任何标注的查询在 notes 说明并从相关集剔除。
    """
    resolved = []
    for q in dataset:
        rel_ids: list[int] = []
        missing: list[str] = []

        def _add(herb) -> None:
            if herb and herb.milvus_id not in rel_ids:
                rel_ids.append(herb.milvus_id)

        for name in q.get("relevant", []):
            herb = repo.find_herb_by_name(session, name)
            if herb is None:
                herb = session.execute(
                    select(Herb).where(
                        Herb.name.like(f"%{name}%"), Herb.status == "COMMITTED"
                    ).order_by(Herb.id)
                ).scalars().first()
            if herb:
                _add(herb)
            else:
                missing.append(name)

        kws = q.get("keyword")
        if kws:
            kws = kws if isinstance(kws, list) else [kws]
            for kw in kws:
                kw = str(kw)
                rows = session.execute(
                    select(Herb).where(
                        Herb.status == "COMMITTED",
                        (Herb.function_text.like(f"%{kw}%"))
                        | (Herb.indication.like(f"%{kw}%"))
                        | (Herb.text.like(f"%{kw}%")),
                    )
                ).scalars().all()
                for h in rows:
                    _add(h)
                if not rows:
                    missing.append(f"keyword:{kw}")

        resolved.append(
            {
                "id": q.get("id"),
                "query": q.get("query", ""),
                "relevant_ids": rel_ids,
                "notes": q.get("notes", ""),
                "missing_relevant": missing,
            }
        )
    return resolved
