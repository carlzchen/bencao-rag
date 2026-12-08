# -*- coding: utf-8 -*-
"""
邮件异步发送 worker：常驻进程消费 Kafka topic，逐条发信并把结果写回 MySQL(email_notification)。
启动：docker compose up -d email_worker  (或本地 python -m app.workers.email_worker)
"""
from __future__ import annotations

import logging

from app.db.mysql import SessionLocal
from app.services import mysql_repo as repo
from app.services.mailer import send_alert_mail, send_mail
from app.services.mq_kafka import consume_email_tasks

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)


def _handle_alert(payload: dict, offset: int) -> None:
    """鹰眼告警邮件：严重主送接口人，致命再抄送领导。"""
    logger.info("[email_worker] 收到告警 offset=%s level=%s title=%s",
                offset, payload.get("level"), payload.get("title"))
    try:
        send_alert_mail(payload)
        logger.info("[email_worker] 告警邮件发送成功 alert_id=%s", payload.get("alert_id"))
    except Exception as exc:  # noqa: BLE001
        logger.error("[email_worker] 告警邮件发送失败 alert_id=%s: %s", payload.get("alert_id"), exc)


def _mark(row_id, status: str, error: str | None = None) -> None:
    if not row_id:
        return
    with SessionLocal() as session:
        repo.update_email_status(session, row_id, status, error)
        session.commit()


def handle(payload: dict, offset: int) -> None:
    if payload.get("type") == "alert":
        _handle_alert(payload, offset)
        return
    herb_name = payload.get("herb_name", "")
    logger.info("[email_worker] 收到任务 offset=%s herb=%s", offset, herb_name)
    try:
        send_mail(
            to_addr=payload.get("to_addr", ""),
            cc_addr=payload.get("cc_addr", ""),
            bcc_addr=payload.get("bcc_addr", ""),
            subject=payload.get("subject", ""),
            herb_name=herb_name,
            images=payload.get("images") or [],
            template=payload.get("template", "v2"),
            fields=payload.get("fields") or {},
            source_url=payload.get("source_url"),
            notification_id=payload.get("notification_id"),
            herb_id=payload.get("herb_id"),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("[email_worker] 发送失败 herb=%s: %s", herb_name, exc)
        _mark(payload.get("notification_id"), "FAILED", str(exc)[:1900])
        return
    _mark(payload.get("notification_id"), "SENT")
    logger.info("[email_worker] 发送成功 herb=%s", herb_name)


if __name__ == "__main__":
    consume_email_tasks(handle)
