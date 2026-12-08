# -*- coding: utf-8 -*-
"""
MySQL 仓储：药材 / 图片 / 入库任务 的读写。
所有写操作由调用方传入 session 管理，保证逐条入库与事务边界。
"""
from __future__ import annotations

import logging
from typing import Iterable, Optional

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db.models import AlertEvent, EmailNotification, Herb, HerbImage, IngestionItem

logger = logging.getLogger(__name__)


# ---------------- herb ----------------
def add_herb(session: Session, data: dict) -> Herb:
    """新增一条药材记录(PENDING)。data 中需含 milvus_id/name/text。"""
    herb = Herb(**data)
    session.add(herb)
    session.flush()
    return herb


def update_herb_status(
    session: Session, herb_id: int, status: str, error_message: Optional[str] = None
) -> None:
    herb = session.get(Herb, herb_id)
    if herb:
        herb.status = status
        if error_message is not None:
            herb.error_message = error_message


def get_herb_by_milvus_id(session: Session, milvus_id: int) -> Optional[Herb]:
    return session.execute(
        select(Herb).where(Herb.milvus_id == milvus_id)
    ).scalar_one_or_none()


def get_herbs_by_ids(session: Session, milvus_ids: Iterable[int]) -> dict[int, Herb]:
    ids = list(milvus_ids)
    rows = session.execute(
        select(Herb).where(Herb.milvus_id.in_(ids))
    ).scalars().all()
    return {h.milvus_id: h for h in rows}


def find_herb_by_name(session: Session, name: str) -> Optional[Herb]:
    return session.execute(
        select(Herb).where(Herb.name == name, Herb.status == "COMMITTED")
    ).scalar_one_or_none()


def list_committed_herbs(session: Session) -> list[Herb]:
    return session.execute(
        select(Herb).where(Herb.status == "COMMITTED").order_by(Herb.id)
    ).scalars().all()


# ---------------- image ----------------
def add_images(session: Session, milvus_id: int, name: str, urls: Iterable[str]) -> None:
    """一味药材的 0..N 张图片逐条写库。"""
    for order, url in enumerate(urls):
        session.add(
            HerbImage(milvus_id=milvus_id, name=name, url=url, sort_order=order)
        )


def get_images_by_herb_ids(session: Session, milvus_ids: Iterable[int]) -> dict[int, list[dict]]:
    ids = list(milvus_ids)
    if not ids:
        return {}
    rows = session.execute(
        select(HerbImage)
        .where(HerbImage.milvus_id.in_(ids))
        .order_by(HerbImage.milvus_id, HerbImage.sort_order, HerbImage.id)
    ).scalars().all()
    out: dict[int, list[dict]] = {mid: [] for mid in ids}
    for img in rows:
        # url: 前端展示地址(本地副本 > 本站取图接口 > 上传文件原路径)；source_url: 原始出处
        shown = img.local_url or (f"/api/images/{img.id}" if img.url.startswith("http") else img.url)
        out.setdefault(img.milvus_id, []).append(
            {"id": img.id, "url": shown, "source_url": img.url, "name": img.name}
        )
    return out


# ---------------- ingestion_item ----------------
def add_ingestion_item(session: Session, item: dict) -> IngestionItem:
    row = IngestionItem(**item)
    session.add(row)
    session.flush()
    return row


def update_ingestion_item(
    session: Session,
    item_id: int,
    *,
    mysql_status: Optional[str] = None,
    milvus_status: Optional[str] = None,
    herb_id: Optional[int] = None,
    chunk_count: Optional[int] = None,
    error_message: Optional[str] = None,
) -> None:
    row = session.get(IngestionItem, item_id)
    if not row:
        return
    if mysql_status is not None:
        row.mysql_status = mysql_status
    if milvus_status is not None:
        row.milvus_status = milvus_status
    if herb_id is not None:
        row.herb_id = herb_id
    if chunk_count is not None:
        row.chunk_count = chunk_count
    if error_message is not None:
        row.error_message = error_message


def get_ingestion_item(session: Session, item_id: int) -> Optional[IngestionItem]:
    return session.get(IngestionItem, item_id)


def latest_ingestion_stats(session: Session) -> list[dict]:
    """按状态统计，便于对账页面展示。"""
    rows = session.execute(
        select(
            IngestionItem.mysql_status,
            func.count(IngestionItem.id),
        ).group_by(IngestionItem.mysql_status)
    ).all()
    return [{"mysql_status": k, "count": v} for k, v in rows]


# ---------------- email_notification ----------------
def add_email_notification(session: Session, data: dict) -> EmailNotification:
    row = EmailNotification(**data)
    session.add(row)
    session.flush()
    return row


def update_email_status(
    session: Session, row_id: int, status: str, error_message: Optional[str] = None
) -> None:
    from datetime import datetime

    row = session.get(EmailNotification, row_id)
    if not row:
        return
    row.status = status
    if error_message is not None:
        row.error_message = error_message
    if status == "SENT":
        row.sent_at = datetime.utcnow()


def list_email_notifications(session: Session, limit: int = 100) -> list[EmailNotification]:
    return session.execute(
        select(EmailNotification).order_by(EmailNotification.id.desc()).limit(limit)
    ).scalars().all()


def get_email_notification(session: Session, row_id: int) -> Optional[EmailNotification]:
    return session.get(EmailNotification, row_id)


# ---------------- 同名药材(更新入库) ----------------
def find_committed_by_clean_name(session: Session, clean_name: str) -> list:
    """按规范化药名查找已入库药材；只取轻量列，避免把 510 条全文都读出来。"""
    from app.services.herb_names import clean_herb_name

    rows = session.execute(
        select(Herb.id, Herb.milvus_id, Herb.name).where(Herb.status == "COMMITTED")
    ).all()
    return [r for r in rows if clean_herb_name(r.name) == clean_name]


def delete_herb_records(session: Session, milvus_id: int) -> None:
    """删除一味药材的 MySQL 主记录与图片；ingestion_item / email_notification 作为历史保留。"""
    session.execute(delete(HerbImage).where(HerbImage.milvus_id == milvus_id))
    session.execute(delete(Herb).where(Herb.milvus_id == milvus_id))


# ---------------- alert_event(鹰眼告警) ----------------
def add_alert(session: Session, data: dict) -> AlertEvent:
    row = AlertEvent(**data)
    session.add(row)
    session.flush()
    return row


def find_active_alert(session: Session, fingerprint: str) -> Optional[AlertEvent]:
    return session.execute(
        select(AlertEvent).where(AlertEvent.fingerprint == fingerprint, AlertEvent.status == "ACTIVE")
        .order_by(AlertEvent.id.desc())
    ).scalars().first()


def touch_alert(session: Session, alert_id: int, notified: bool = False) -> None:
    """同类告警再次发生：累加次数；本次确实发了邮件才更新通知时间。"""
    from datetime import datetime

    row = session.get(AlertEvent, alert_id)
    if not row:
        return
    row.occurrences = (row.occurrences or 0) + 1
    if notified:
        row.last_notified_at = datetime.utcnow()


def list_alerts(session: Session, limit: int = 50, status: Optional[str] = None) -> list[AlertEvent]:
    stmt = select(AlertEvent)
    if status:
        stmt = stmt.where(AlertEvent.status == status)
    return session.execute(stmt.order_by(AlertEvent.id.desc()).limit(limit)).scalars().all()


def resolve_alert(session: Session, alert_id: int) -> bool:
    from datetime import datetime

    row = session.get(AlertEvent, alert_id)
    if not row or row.status == "RESOLVED":
        return False
    row.status = "RESOLVED"
    row.resolved_at = datetime.utcnow()
    return True


def resolve_alerts_by_fingerprint(session: Session, fingerprint: str) -> int:
    from datetime import datetime

    rows = session.execute(
        select(AlertEvent).where(AlertEvent.fingerprint == fingerprint, AlertEvent.status == "ACTIVE")
    ).scalars().all()
    for row in rows:
        row.status = "RESOLVED"
        row.resolved_at = datetime.utcnow()
    return len(rows)


def alert_stats(session: Session) -> dict:
    rows = session.execute(
        select(AlertEvent.level, func.count()).where(AlertEvent.status == "ACTIVE").group_by(AlertEvent.level)
    ).all()
    counts = {lv: n for lv, n in rows}
    return {"active_total": sum(counts.values()), "severe": counts.get("severe", 0), "fatal": counts.get("fatal", 0)}
