# -*- coding: utf-8 -*-
"""
鹰眼监控 · 应用指标采集（Prometheus 抓取 /api/metrics 时读取）。

指标分四类：
  1) 流量与错误：HTTP 请求数、耗时、5xx 比例  -> 判断「接口是否异常」
  2) 应用异常：按异常类型与等级计数           -> 判断「代码是否异常」
  3) 依赖健康：MySQL/Milvus/Redis/Kafka 存活  -> 判断「依赖是否异常」
  4) 业务量：药材数、图片数、入库/邮件/缓存   -> 判断「业务是否正常」
用独立 CollectorRegistry，避免与第三方库默认注册表互相污染。
"""
from __future__ import annotations

import logging
import re
import socket
import time

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest
from prometheus_client.exposition import CONTENT_TYPE_LATEST  # noqa: F401  (供路由设置响应头)

logger = logging.getLogger(__name__)

REGISTRY = CollectorRegistry()

# ---- 1) 流量与错误 ----
http_requests_total = Counter(
    "tcm_http_requests_total", "HTTP 请求总数", ["method", "path", "status"], registry=REGISTRY
)
http_request_duration_seconds = Histogram(
    "tcm_http_request_duration_seconds", "HTTP 请求耗时(秒)", ["method", "path"],
    buckets=(0.05, 0.1, 0.3, 1, 3, 10, 30, 60, 120, 300), registry=REGISTRY,
)

# ---- 2) 应用异常 ----
exceptions_total = Counter(
    "tcm_exceptions_total", "应用异常总数", ["exception", "level", "path"], registry=REGISTRY
)
alerts_total = Counter(
    "tcm_alerts_total", "鹰眼告警总数", ["level", "source"], registry=REGISTRY
)
alert_active = Gauge(
    "tcm_alert_active", "当前未处理告警数", ["level"], registry=REGISTRY
)

# ---- 3) 依赖健康 ----
dependency_up = Gauge(
    "tcm_dependency_up", "依赖组件存活(1=正常 0=异常)", ["component"], registry=REGISTRY
)

# ---- 4) 业务量 ----
search_duration_seconds = Histogram(
    "tcm_search_duration_seconds", "检索耗时(秒)", ["rerank"],
    buckets=(0.001, 0.01, 0.1, 1, 5, 15, 30, 60, 120, 300), registry=REGISTRY,
)
search_cache_total = Counter(
    "tcm_search_cache_total", "检索缓存命中", ["level"], registry=REGISTRY
)
ingestion_total = Counter(
    "tcm_ingestion_total", "入库结果计数", ["source_type", "status"], registry=REGISTRY
)
email_total = Counter(
    "tcm_email_total", "邮件发送结果计数", ["status", "kind"], registry=REGISTRY
)
herb_total = Gauge("tcm_herb_total", "已入库药材数(COMMITTED)", registry=REGISTRY)
herb_image_total = Gauge("tcm_herb_image_total", "药材图片数", registry=REGISTRY)
herb_chunk_total = Gauge("tcm_herb_chunk_total", "Milvus 文本块数", registry=REGISTRY)
email_notifications = Gauge(
    "tcm_email_notifications", "邮件通知记录数(来自 MySQL，按状态)", ["status"], registry=REGISTRY
)

_ID_SEG = re.compile(r"^\d+$")


def normalize_path(path: str) -> str:
    """把 /api/herbs/123 归一成 /api/herbs/{id}，避免标签基数爆炸。"""
    parts = [("{id}" if _ID_SEG.match(p) else p) for p in path.split("/")]
    return "/".join(parts) or "/"


def observe_request(method: str, path: str, status: int, elapsed: float) -> None:
    p = normalize_path(path)
    http_requests_total.labels(method=method, path=p, status=str(status)).inc()
    http_request_duration_seconds.labels(method=method, path=p).observe(elapsed)


def _check_tcp(host: str, port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def refresh_gauges() -> None:
    """每次被抓取时刷新一次「慢指标」：依赖健康与业务存量。单项失败不影响其他指标。"""
    from app.config import get_settings

    s = get_settings()

    # MySQL + 业务存量 + 活跃告警
    try:
        from sqlalchemy import func, select, text

        from app.db.models import AlertEvent, Herb, HerbImage
        from app.db.mysql import SessionLocal

        with SessionLocal() as session:
            session.execute(text("SELECT 1"))
            dependency_up.labels(component="mysql").set(1)
            herb_total.set(session.execute(
                select(func.count()).select_from(Herb).where(Herb.status == "COMMITTED")).scalar() or 0)
            herb_image_total.set(session.execute(select(func.count()).select_from(HerbImage)).scalar() or 0)
            rows = session.execute(
                select(AlertEvent.level, func.count()).where(AlertEvent.status == "ACTIVE")
                .group_by(AlertEvent.level)).all()
            counts = {lv: c for lv, c in rows}
            for level in ("severe", "fatal"):
                alert_active.labels(level=level).set(counts.get(level, 0))
            from app.db.models import EmailNotification

            mail_rows = session.execute(
                select(EmailNotification.status, func.count()).group_by(EmailNotification.status)).all()
            mail_counts = {st: n for st, n in mail_rows}
            for st in ("QUEUED", "SENT", "FAILED"):
                email_notifications.labels(status=st).set(mail_counts.get(st, 0))
    except Exception as exc:  # noqa: BLE001
        dependency_up.labels(component="mysql").set(0)
        logger.warning("[metrics] MySQL 指标刷新失败: %s", exc)

    # Milvus
    try:
        from app.db.milvus import get_milvus_client

        client = get_milvus_client()
        client.list_collections()
        dependency_up.labels(component="milvus").set(1)
        try:
            stats = client.get_collection_stats(s.milvus_collection)
            herb_chunk_total.set(int(stats.get("row_count", 0)))
        except Exception:  # noqa: BLE001
            pass
    except Exception as exc:  # noqa: BLE001
        dependency_up.labels(component="milvus").set(0)
        logger.warning("[metrics] Milvus 不可用: %s", exc)

    # Redis
    try:
        import redis

        redis.Redis.from_url(s.redis_url, socket_connect_timeout=2, socket_timeout=2).ping()
        dependency_up.labels(component="redis").set(1)
    except Exception:  # noqa: BLE001
        dependency_up.labels(component="redis").set(0)

    # Kafka：只做端口连通性探测，成本低且足够判断 Broker 是否在
    host, _, port = s.kafka_bootstrap.partition(":")
    dependency_up.labels(component="kafka").set(1 if _check_tcp(host, int(port or 9092)) else 0)


def render() -> bytes:
    t0 = time.time()
    refresh_gauges()
    logger.debug("[metrics] gauges refreshed in %.3fs", time.time() - t0)
    return generate_latest(REGISTRY)
