# -*- coding: utf-8 -*-
"""
MySQL 访问：SQLAlchemy engine / session / Base。
建表语句由 app.db.models 定义，启动时 create_all。
"""
from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from app.config import get_settings

settings = get_settings()

engine = create_engine(
    settings.mysql_url,
    pool_pre_ping=True,
    pool_recycle=3600,
    pool_size=10,
    max_overflow=20,
    echo=False,
)

SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)

Base = declarative_base()


def init_db() -> None:
    """启动时创建缺失的表（幂等）。"""
    # 延迟 import，避免循环依赖
    from app.db import models  # noqa: F401

    Base.metadata.create_all(bind=engine)


def get_session():
    """FastAPI 依赖：每请求一个 session。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
