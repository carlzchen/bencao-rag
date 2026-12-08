# -*- coding: utf-8 -*-
"""
鹰眼监控 · 异常捕获与告警派发。

两个告警来源：
  app        —— 应用代码抛出的异常。能拿到完整堆栈，可定位到「哪个文件、哪个方法、哪一行」。
  prometheus —— Prometheus 规则命中后经 Alertmanager 回调。属于指标层告警，没有代码堆栈，
                根因给出触发指标与规则说明。

等级与收件人：
  severe 严重 —— 主送接口人
  fatal  致命 —— 主送接口人，抄送接口人领导，即升级处理

派发方式：优先投递 Kafka，由 email_worker 异步发送（与入库通知同一条链路）；
Kafka 不可用时退化为后台线程直接发信，保证告警不因队列故障而丢失。
"""
from __future__ import annotations

import hashlib
import logging
import threading
import traceback
from datetime import datetime, timedelta
from typing import Optional

from app.config import get_settings
from app.services import metrics

logger = logging.getLogger(__name__)

LEVEL_CN = {"severe": "严重", "fatal": "致命", "info": "提示"}

# 判定「致命」：依赖不可用、数据一致性受损这类会让整条链路不可用的异常
FATAL_EXC_NAMES = {
    "MilvusException", "OperationalError", "InterfaceError", "DatabaseError",
    "ConnectionError", "ConnectionRefusedError", "NoBrokersAvailable", "ServiceUnavailable",
}
FATAL_KEYWORDS = (
    "一致性校验失败", "connection refused", "can't connect", "connection reset",
    "no brokers available", "collection not found", "双库",
)
NOTIFY_WINDOW_MINUTES = 10  # 同一指纹在窗口内只发一封，避免告警风暴


def classify(exc: BaseException) -> str:
    name = type(exc).__name__
    if name in FATAL_EXC_NAMES:
        return "fatal"
    text = f"{name}: {exc}".lower()
    if any(k in text for k in FATAL_KEYWORDS):
        return "fatal"
    return "severe"


def root_cause(exc: BaseException) -> dict:
    """取最靠近抛出点、且属于本项目代码的栈帧，作为「异常产生的根源」。"""
    frames = traceback.extract_tb(exc.__traceback__)
    if not frames:
        return {"file": "", "method": "", "line": 0, "code": ""}
    app_frames = [f for f in frames if "/app/" in (f.filename or "") and "site-packages" not in f.filename]
    frame = (app_frames or frames)[-1]
    return {
        "file": frame.filename or "",
        "method": frame.name or "",
        "line": int(frame.lineno or 0),
        "code": (frame.line or "").strip(),
    }


def _fingerprint(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:20]


def recipients(level: str) -> tuple[str, str]:
    """返回 (主送, 抄送)。致命告警抄送领导即为升级处理。"""
    s = get_settings()
    if level == "fatal":
        return s.owner_email, s.manager_email
    return s.owner_email, ""


def _build_subject(project: str, level: str, when: datetime, exc_type: str, message: str) -> str:
    """标题：项目 + 时间 + 等级 + 具体异常（四要素）。"""
    brief = (message or "").replace("\n", " ")[:80]
    return f"【{LEVEL_CN.get(level, level)}】{project} | {when:%Y-%m-%d %H:%M:%S} | {exc_type}: {brief}"


def _dispatch_email(payload: dict) -> None:
    """先走 Kafka，失败再退化为线程内直发，两者都失败只记日志不抛出。"""
    try:
        from app.services.mq_kafka import publish_email_task

        if publish_email_task(payload):
            return
    except Exception as exc:  # noqa: BLE001
        logger.warning("[alerting] Kafka 投递失败，改为直接发信: %s", exc)

    def _send():
        try:
            from app.services.mailer import send_alert_mail

            send_alert_mail(payload)
            metrics.email_total.labels(status="SENT", kind="alert").inc()
        except Exception as exc:  # noqa: BLE001
            metrics.email_total.labels(status="FAILED", kind="alert").inc()
            logger.error("[alerting] 告警邮件发送失败: %s", exc)

    threading.Thread(target=_send, daemon=True).start()


def record_alert(
    *, level: str, title: str, exc_type: str, message: str, source: str = "app",
    file: str = "", method: str = "", line: int = 0, code: str = "",
    stack: str = "", request_path: str = "", root_hint: str = "", fingerprint: str = "",
) -> Optional[dict]:
    """写入告警记录并按等级发邮件。窗口内重复的同一告警只累加次数，不重复发信。"""
    from app.db.mysql import SessionLocal
    from app.services import mysql_repo as repo

    s = get_settings()
    now = datetime.utcnow()
    fp = fingerprint or _fingerprint(source, exc_type, file, line, level, title)
    metrics.alerts_total.labels(level=level, source=source).inc()

    try:
        with SessionLocal() as session:
            existing = repo.find_active_alert(session, fp)
            if existing is not None:
                should_notify = (now - (existing.last_notified_at or existing.created_at)) > timedelta(
                    minutes=NOTIFY_WINDOW_MINUTES)
                repo.touch_alert(session, existing.id, notified=should_notify)
                session.commit()
                alert_id, occurrences = existing.id, existing.occurrences + 1
                if not should_notify:
                    logger.info("[alerting] %s 分钟内重复告警，仅累计不重复发信: %s", NOTIFY_WINDOW_MINUTES, title)
                    return {"id": alert_id, "notified": False, "occurrences": occurrences}
            else:
                row = repo.add_alert(session, {
                    "project": s.project_name, "level": level, "title": title, "source": source,
                    "exception_type": exc_type, "message": (message or "")[:2000],
                    "file_path": file[:512], "method": method[:255], "line_no": line,
                    "code_line": (code or "")[:512], "stack": (stack or "")[:8000],
                    "request_path": request_path[:255], "root_hint": (root_hint or "")[:512],
                    "fingerprint": fp, "status": "ACTIVE", "occurrences": 1,
                    "last_notified_at": now,
                })
                session.commit()
                alert_id, occurrences = row.id, 1
    except Exception as exc:  # noqa: BLE001
        logger.error("[alerting] 告警落库失败(不影响主流程): %s", exc)
        alert_id, occurrences = None, 1

    to_addr, cc_addr = recipients(level)
    if not to_addr:
        logger.warning("[alerting] 未配置接口人邮箱 TCM_OWNER_EMAIL，跳过发信")
        return {"id": alert_id, "notified": False, "occurrences": occurrences}

    _dispatch_email({
        "type": "alert",
        "alert_id": alert_id,
        "project": s.project_name,
        "level": level,
        "level_cn": LEVEL_CN.get(level, level),
        "title": title,
        "source": source,
        "exception_type": exc_type,
        "message": message,
        "file": file, "method": method, "line": line, "code": code,
        "stack": stack, "request_path": request_path, "root_hint": root_hint,
        "occurred_at": now.isoformat(),
        "to_addr": to_addr, "cc_addr": cc_addr, "bcc_addr": "",
        "subject": _build_subject(s.project_name, level, now + timedelta(hours=8), exc_type, message),
    })
    return {"id": alert_id, "notified": True, "occurrences": occurrences}


def capture_exception(exc: BaseException, *, request_path: str = "") -> Optional[dict]:
    """给 FastAPI 全局异常处理器调用：定位根因 -> 记录 -> 按等级通知。"""
    level = classify(exc)
    cause = root_cause(exc)
    exc_type = type(exc).__name__
    stack = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-8000:]
    metrics.exceptions_total.labels(
        exception=exc_type, level=level, path=metrics.normalize_path(request_path or "-")).inc()
    short_file = cause["file"].split("/app/")[-1] if cause["file"] else ""
    return record_alert(
        level=level,
        title=f"{exc_type} @ {short_file}:{cause['line']}",
        exc_type=exc_type, message=str(exc), source="app",
        file=cause["file"], method=cause["method"], line=cause["line"], code=cause["code"],
        stack=stack, request_path=request_path,
        root_hint=f"{short_file} 第 {cause['line']} 行 {cause['method']}() 抛出 {exc_type}",
    )
