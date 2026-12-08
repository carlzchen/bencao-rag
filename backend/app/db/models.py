# -*- coding: utf-8 -*-
"""SQLAlchemy ORM：herb / herb_image / ingestion_item"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    func,
)

from app.db.mysql import Base


class Herb(Base):
    """药材主表：结构化字段 + 规范化全文。milvus_id 与 Milvus 内 herb_id 一致，用于跨库关联。"""

    __tablename__ = "herb"

    id = Column(Integer, primary_key=True, autoincrement=True)
    milvus_id = Column(BigInteger, unique=True, nullable=False, index=True)  # herb 级稳定ID
    name = Column(String(255), nullable=False, index=True)
    alias = Column(String(1024), nullable=True)
    source = Column(String(255), nullable=True)
    origin = Column(String(512), nullable=True)
    plant_name = Column(String(512), nullable=True)
    growth_environment = Column(String(1024), nullable=True)
    distribution = Column(String(1024), nullable=True)
    medicinal_part = Column(String(255), nullable=True)
    collection_period = Column(String(255), nullable=True)
    collection_location = Column(String(255), nullable=True)
    taste = Column(String(255), nullable=True)
    function_text = Column(String(1024), nullable=True)
    indication = Column(Text, nullable=True)
    text = Column(Text, nullable=False)          # 规范化全文
    source_url = Column(String(1024), nullable=True)
    status = Column(String(32), nullable=False, default="PENDING", index=True)
    error_message = Column(String(2000), nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())


class HerbImage(Base):
    """图片表：以 milvus_id(=herb级ID) 关联一味药材的 0..N 张图片。"""

    __tablename__ = "herb_image"

    id = Column(Integer, primary_key=True, autoincrement=True)
    milvus_id = Column(BigInteger, nullable=False, index=True)
    name = Column(String(255), nullable=True)   # 便于直接展示的药材名称
    url = Column(String(1024), nullable=False)          # 原始网址(出处)
    local_url = Column(String(1024), nullable=True)     # 本地副本 /api/media/herbs/...，前端优先使用
    sort_order = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, nullable=False, server_default=func.now())

    __table_args__ = (Index("ix_image_herb", "milvus_id", "sort_order"),)


class EmailNotification(Base):
    """入库成功后的邮件通知任务：由 Kafka 消费者(email_worker)异步发送。"""

    __tablename__ = "email_notification"

    id = Column(Integer, primary_key=True, autoincrement=True)
    herb_id = Column(BigInteger, nullable=False, index=True)   # milvus_id
    herb_name = Column(String(255), nullable=False)
    to_addr = Column(String(255), nullable=False)
    cc_addr = Column(String(255), nullable=True)
    bcc_addr = Column(String(255), nullable=True)
    subject = Column(String(500), nullable=False)
    template = Column(String(16), nullable=False, default="v1")  # v1=原样文本 v2=美化HTML
    status = Column(String(32), nullable=False, default="QUEUED", index=True)  # QUEUED/SENT/FAILED
    error_message = Column(String(2000), nullable=True)
    kafka_offset = Column(BigInteger, nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    sent_at = Column(DateTime, nullable=True)


class AlertEvent(Base):
    """鹰眼告警事件：应用异常与 Prometheus 指标告警统一落这张表，供前端展示与邮件溯源。"""

    __tablename__ = "alert_event"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project = Column(String(128), nullable=False)
    level = Column(String(16), nullable=False, index=True)      # severe 严重 / fatal 致命
    title = Column(String(500), nullable=False)
    source = Column(String(32), nullable=False, default="app")  # app / prometheus
    exception_type = Column(String(128), nullable=True)
    message = Column(Text, nullable=True)
    # 异常根源：哪个文件、哪个方法、哪一行
    file_path = Column(String(512), nullable=True)
    method = Column(String(255), nullable=True)
    line_no = Column(Integer, nullable=True)
    code_line = Column(String(512), nullable=True)
    stack = Column(Text, nullable=True)
    request_path = Column(String(255), nullable=True)
    root_hint = Column(String(512), nullable=True)
    fingerprint = Column(String(64), nullable=False, index=True)  # 同类告警去重
    occurrences = Column(Integer, nullable=False, default=1)
    status = Column(String(16), nullable=False, default="ACTIVE", index=True)  # ACTIVE / RESOLVED
    last_notified_at = Column(DateTime, nullable=True)
    resolved_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())


class IngestionItem(Base):
    """入库任务/状态表：双库一致性对账与重试的依据。"""

    __tablename__ = "ingestion_item"

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String(64), nullable=False, index=True)
    source_type = Column(String(16), nullable=False)     # html | pdf | docx
    source_ref = Column(String(1024), nullable=True)
    herb_id = Column(BigInteger, nullable=True)
    milvus_id = Column(BigInteger, nullable=True)
    chunk_count = Column(Integer, nullable=True)
    mysql_status = Column(String(32), nullable=True)     # PENDING/COMMITTED/FAILED
    milvus_status = Column(String(32), nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())
