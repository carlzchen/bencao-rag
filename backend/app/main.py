# -*- coding: utf-8 -*-
"""
FastAPI 入口：健康检查 / 建表 / CORS / 路由注册。
模型与 Milvus collection 采用懒初始化（首次入库/检索时加载），避免空转下载。
"""
from __future__ import annotations

import logging
import os

import time

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import router as api_router
from app.config import get_settings
from app.db.mysql import init_db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)

settings = get_settings()

app = FastAPI(
    title="中药材智能 RAG 知识库",
    description="中药材 RAG 知识库：入库 / 混合检索 / 评估 + Neo4j 知识图谱",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_list,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api")

# 上传文档中抽取的图片等静态资源
os.makedirs(settings.media_dir, exist_ok=True)
app.mount("/api/media", StaticFiles(directory=settings.media_dir), name="media")


@app.middleware("http")
async def eagle_metrics_middleware(request: Request, call_next):
    """鹰眼：记录每个请求的次数与耗时；未被捕获的异常在这里兜底告警。"""
    from app.services import metrics

    started = time.time()
    try:
        response = await call_next(request)
    except Exception as exc:  # noqa: BLE001
        from app.services import alerting

        metrics.observe_request(request.method, request.url.path, 500, time.time() - started)
        alerting.capture_exception(exc, request_path=request.url.path)
        logger.exception("未捕获异常: %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": f"{type(exc).__name__}: {exc}"})
    metrics.observe_request(request.method, request.url.path, response.status_code, time.time() - started)
    return response


@app.on_event("startup")
def on_startup() -> None:
    # 数据目录
    for d in (settings.raw_dir, settings.markdown_dir, settings.evaluation_dir):
        os.makedirs(d, exist_ok=True)
    # MySQL 建表(幂等)
    init_db()
    logger.info("后端启动完成。模型/向量库将在首次入库或检索时初始化。")


@app.get("/api/health")
def health():
    status = {"app": "ok", "mysql": "unknown", "milvus": "unknown"}
    try:
        from app.db.mysql import SessionLocal
        from sqlalchemy import text

        with SessionLocal() as session:
            session.execute(text("SELECT 1"))
        status["mysql"] = "ok"
    except Exception as exc:  # noqa: BLE001
        status["mysql"] = f"error: {exc}"
    try:
        from app.db.milvus import get_milvus_client

        get_milvus_client().list_collections()
        status["milvus"] = "ok"
    except Exception as exc:  # noqa: BLE001
        status["milvus"] = f"error: {exc}"
    return status


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
