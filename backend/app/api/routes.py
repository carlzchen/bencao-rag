# -*- coding: utf-8 -*-
"""API 路由"""
from __future__ import annotations

import logging
import os

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from app.evaluation.runner import run_evaluation
from app.retrieval.search import SearchService
from app.schemas import (
    AnswerRequest,
    CrawlRequest,
    EvaluationRequest,
    GraphQueryRequest,
    IngestionRequest,
    SearchRequest,
)

logger = logging.getLogger(__name__)

router = APIRouter()


def _wrap(func, *args, **kwargs):
    try:
        return func(*args, **kwargs)
    except HTTPException:
        raise
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("请求处理失败")
        # 鹰眼：在这里捕获原始异常(含堆栈)，定位文件/方法/行号并按等级通知接口人
        try:
            from app.services.alerting import capture_exception

            capture_exception(exc, request_path=getattr(func, "__name__", "-"))
        except Exception:  # noqa: BLE001
            logger.exception("告警派发失败")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


# ------------------------------------------------- 检索
@router.post("/search")
def search(req: SearchRequest):
    return _wrap(SearchService().search, req.query, req.enable_rerank, req.top_k)


# ------------------------------------------------- 入库
@router.post("/ingestions")
def ingest(req: IngestionRequest):
    from app.ingestion.graph import run_ingestion

    return _wrap(run_ingestion, req.source_type, req.source_ref)


@router.post("/ingestions/crawl")
def crawl(req: CrawlRequest):
    """爬取 daquan.com：传 url 单页演示；否则按 limit 批量。"""
    from app.ingestion.crawler import crawl_and_ingest

    only_urls = [req.url] if req.url else None
    return _wrap(crawl_and_ingest, only_urls=only_urls, limit=req.limit)


@router.post("/ingestions/upload")
async def ingest_upload(file: UploadFile = File(...)):
    """上传 PDF / Word(.docx) 入库；源文件名作为药名兜底与来源标注。"""
    filename = os.path.basename(file.filename or "upload")
    ext = os.path.splitext(filename)[1].lower()
    source_type = {".pdf": "pdf", ".docx": "docx"}.get(ext)
    if source_type is None:
        hint = "旧版 .doc 请先用 Word 另存为 .docx" if ext == ".doc" else "仅支持 .pdf 与 .docx"
        raise HTTPException(status_code=400, detail=hint)
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="文件为空")
    if len(data) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="文件超过 50MB")
    from app.ingestion.graph import run_ingestion

    return await run_in_threadpool(_wrap, run_ingestion, source_type, filename, data)


@router.get("/ingestions/stats")
def ingestion_stats():
    from app.db.mysql import SessionLocal
    from app.services import mysql_repo as repo

    with SessionLocal() as session:
        return {"stats": repo.latest_ingestion_stats(session)}


# ------------------------------------------------- 评估
@router.post("/evaluations/run")
def evaluate(req: EvaluationRequest):
    return _wrap(run_evaluation, req.dataset, req.top_k)


# ------------------------------------------------- 邮件通知（Kafka 异步）
@router.get("/notifications")
def list_notifications(limit: int = 50):
    from app.db.mysql import SessionLocal
    from app.services import mysql_repo as repo

    def _run():
        with SessionLocal() as session:
            rows = repo.list_email_notifications(session, limit=limit)
            return [
                {
                    "id": r.id, "herb_id": r.herb_id, "herb_name": r.herb_name,
                    "to_addr": r.to_addr, "cc_addr": r.cc_addr, "bcc_addr": r.bcc_addr,
                    "subject": r.subject, "template": r.template, "status": r.status,
                    "error_message": r.error_message,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                    "sent_at": r.sent_at.isoformat() if r.sent_at else None,
                }
                for r in rows
            ]

    return _wrap(_run)


@router.post("/notifications/{notification_id}/resend")
def resend_notification(notification_id: int):
    from app.db.mysql import SessionLocal
    from app.services import mysql_repo as repo
    from app.services.mq_kafka import publish_email_task

    def _run():
        with SessionLocal() as session:
            row = repo.get_email_notification(session, notification_id)
            if not row:
                raise HTTPException(status_code=404, detail="通知记录不存在")
            repo.update_email_status(session, notification_id, "QUEUED")
            session.commit()
            ok = publish_email_task(
                {
                    "notification_id": row.id, "herb_id": row.herb_id, "herb_name": row.herb_name,
                    "images": [im["url"] if im["url"].startswith("/api/media/") else im["source_url"]
                               for im in repo.get_images_by_herb_ids(session, [row.herb_id]).get(row.herb_id, [])],
                    "fields": _mail_fields(session, row.herb_id),
                    "to_addr": row.to_addr, "cc_addr": row.cc_addr or "",
                    "bcc_addr": row.bcc_addr or "", "subject": row.subject, "template": row.template,
                }
            )
            return {"id": row.id, "requeued": ok}

    return _wrap(_run)


@router.get("/kafka/stats")
def kafka_stats(peek: int = 10):
    from app.services.kafka_monitor import snapshot

    return _wrap(snapshot, peek)


# ------------------------------------------------- 多级缓存
@router.get("/cache/stats")
def cache_stats():
    from app.services import cache as cache_service

    return _wrap(cache_service.stats)


def _mail_fields(session, herb_id: int) -> dict:
    from app.services import mysql_repo as repo

    herb = repo.get_herb_by_milvus_id(session, herb_id)
    if herb is None:
        return {}
    return {k: getattr(herb, k) for k in ("alias", "taste", "function_text", "indication", "source") if getattr(herb, k)}


# ------------------------------------------------- AI 润色答案(DeepSeek，流式)
@router.post("/answer/stream")
def answer_stream(req: AnswerRequest):
    from fastapi.responses import StreamingResponse

    from app.config import get_settings
    from app.db.mysql import SessionLocal
    from app.services import cache as cache_service
    from app.services import mysql_repo as repo
    from app.services.generation import stream_answer
    from app.services.herb_names import clean_herb_name

    if not get_settings().llm_api_key:
        raise HTTPException(status_code=400, detail="未配置 TCM_LLM_API_KEY，无法生成答案")
    try:
        ids = [int(x) for x in req.herb_ids]
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="herb_ids 须为数字字符串") from exc
    query = req.query.strip()
    with SessionLocal() as session:
        found = repo.get_herbs_by_ids(session, ids)
        herbs = [
            {"name": clean_herb_name(h.name), "taste": h.taste, "function_text": h.function_text,
             "indication": h.indication, "text": h.text}
            for h in (found.get(i) for i in ids) if h is not None
        ]

    key = cache_service.make_key("answer:v1", query, ids)
    level, cached = ("MISS", None) if req.fresh else cache_service.get(key)

    def generate():
        if cached:
            yield cached["text"]
            return
        parts = []
        try:
            for delta in stream_answer(query, herbs):
                parts.append(delta)
                yield delta
        except Exception as exc:  # noqa: BLE001
            logger.exception("答案生成失败")
            yield f"\n\n（生成中断：{exc}）"
            return
        text = "".join(parts).strip()
        if text:
            cache_service.set(key, {"text": text})

    return StreamingResponse(
        generate(),
        media_type="text/plain; charset=utf-8",
        headers={"X-Cache-Hit": level, "Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ------------------------------------------------- 药材图片(本地缓存，缺失时现场下载)
@router.get("/images/{image_id}")
def herb_image(image_id: int):
    from fastapi.responses import FileResponse

    from app.services.image_cache import ensure_local

    try:
        path = ensure_local(image_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConnectionError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return FileResponse(path, headers={"Cache-Control": "public, max-age=604800"})


# ------------------------------------------------- 中药百科(A-Z)
_DETAIL_FIELDS = (
    ("alias", "别名"), ("plant_name", "植物名"), ("taste", "性味"), ("function_text", "功能"),
    ("indication", "主治"), ("medicinal_part", "入药部分"), ("origin", "产地"), ("source", "来源"),
    ("growth_environment", "生长环境"), ("distribution", "分布"),
    ("collection_period", "采集期"), ("collection_location", "采集地点"),
)


@router.get("/herbs")
def list_herbs():
    """全部已入库药材，按规范化药名去重(保留最新一条)，附拼音首字母与封面图。"""
    from collections import Counter

    from sqlalchemy import select

    from app.db.models import Herb
    from app.db.mysql import SessionLocal
    from app.services import mysql_repo as repo
    from app.services.herb_names import clean_herb_name, pinyin_of

    def _run():
        with SessionLocal() as session:
            rows = session.execute(
                select(Herb.milvus_id, Herb.name, Herb.alias, Herb.taste, Herb.function_text)
                .where(Herb.status == "COMMITTED").order_by(Herb.id.desc())
            ).all()
            images = repo.get_images_by_herb_ids(session, [r.milvus_id for r in rows])
        items = {}
        for r in rows:
            name = clean_herb_name(r.name)
            imgs = images.get(r.milvus_id) or []
            # 同名多条时保留最新一条；但最新一条无图、旧记录有图时，改用有图的那条
            if name in items and (items[name]["image_count"] or not imgs):
                continue
            full, initial = pinyin_of(name)
            items[name] = {
                "id": str(r.milvus_id), "name": name, "pinyin": full, "initial": initial,
                "alias": r.alias, "taste": r.taste, "function": r.function_text,
                "cover": imgs[0]["url"] if imgs else None, "image_count": len(imgs),
            }
        ordered = sorted(items.values(), key=lambda h: (h["initial"] == "#", h["pinyin"], h["name"]))
        return {
            "total": len(ordered), "records": len(rows),
            "letters": dict(Counter(h["initial"] for h in ordered)), "items": ordered,
        }

    return _wrap(_run)


@router.get("/herbs/{herb_id}")
def herb_detail(herb_id: str):
    from app.db.mysql import SessionLocal
    from app.services import mysql_repo as repo
    from app.services.herb_names import clean_herb_name, pinyin_of

    try:
        mid = int(herb_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="非法药材 id") from exc

    def _run():
        with SessionLocal() as session:
            herb = repo.get_herb_by_milvus_id(session, mid)
            if herb is None or herb.status != "COMMITTED":
                raise HTTPException(status_code=404, detail="药材不存在或已被更新替换")
            imgs = repo.get_images_by_herb_ids(session, [mid]).get(mid, [])
            name = clean_herb_name(herb.name)
            full, initial = pinyin_of(name)
            return {
                "id": str(mid), "name": name, "raw_name": herb.name, "pinyin": full, "initial": initial,
                "fields": [{"key": k, "label": lbl, "value": getattr(herb, k)} for k, lbl in _DETAIL_FIELDS if getattr(herb, k)],
                "text": herb.text, "images": imgs, "source_url": herb.source_url,
                "created_at": herb.created_at.isoformat() if herb.created_at else None,
            }

    return _wrap(_run)


# ------------------------------------------------- 鹰眼监控(Prometheus + Grafana)
@router.get("/metrics")
def prometheus_metrics():
    """Prometheus 抓取入口，返回文本格式指标。"""
    from fastapi.responses import Response

    from app.services import metrics

    return Response(content=metrics.render(), media_type=metrics.CONTENT_TYPE_LATEST)


@router.get("/eagle/config")
def eagle_config():
    from app.config import get_settings

    s = get_settings()
    return {
        "project": s.project_name,
        "owner": {"name": s.owner_name, "email": s.owner_email, "role": "接口人(责任人)"},
        "manager": {"name": s.manager_name, "email": s.manager_email, "role": "接口人领导(升级处理)"},
        "grafana_url": s.grafana_url, "prometheus_url": s.prometheus_url, "alertmanager_url": s.alertmanager_url,
        "rules": [
            {"level": "severe", "cn": "严重", "to": "主送接口人"},
            {"level": "fatal", "cn": "致命", "to": "主送接口人 + 抄送领导（升级处理）"},
        ],
    }


@router.get("/alerts")
def list_alerts(limit: int = 50, status: str | None = None):
    from app.db.mysql import SessionLocal
    from app.services import mysql_repo as repo

    def _run():
        with SessionLocal() as session:
            rows = repo.list_alerts(session, limit=limit, status=status)
            return [
                {
                    "id": r.id, "project": r.project, "level": r.level, "title": r.title, "source": r.source,
                    "exception_type": r.exception_type, "message": r.message,
                    "file": r.file_path, "method": r.method, "line": r.line_no, "code": r.code_line,
                    "stack": r.stack, "request_path": r.request_path, "root_hint": r.root_hint,
                    "occurrences": r.occurrences, "status": r.status,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                    "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None,
                }
                for r in rows
            ]

    return _wrap(_run)


@router.get("/alerts/stats")
def alerts_stats():
    from app.db.mysql import SessionLocal
    from app.services import mysql_repo as repo

    def _run():
        with SessionLocal() as session:
            return repo.alert_stats(session)

    return _wrap(_run)


@router.post("/alerts/{alert_id}/resolve")
def resolve_alert(alert_id: int):
    from app.db.mysql import SessionLocal
    from app.services import mysql_repo as repo

    def _run():
        with SessionLocal() as session:
            ok = repo.resolve_alert(session, alert_id)
            session.commit()
            return {"id": alert_id, "resolved": ok}

    return _wrap(_run)


@router.post("/alerts/webhook")
async def alerts_webhook(request: Request):
    """Alertmanager 回调：指标类告警落库并按等级发邮件；恢复通知自动消警。"""
    from app.db.mysql import SessionLocal
    from app.services import mysql_repo as repo
    from app.services.alerting import record_alert

    body = await request.json()
    handled = []
    for item in body.get("alerts", []):
        labels = item.get("labels", {})
        ann = item.get("annotations", {})
        name = labels.get("alertname", "PrometheusAlert")
        fp = f"am:{item.get('fingerprint') or name}"
        if item.get("status") == "resolved":
            with SessionLocal() as session:
                n = repo.resolve_alerts_by_fingerprint(session, fp)
                session.commit()
            handled.append({"alert": name, "action": "resolved", "rows": n})
            continue
        level = labels.get("severity", "severe")
        res = record_alert(
            level="fatal" if level == "fatal" else "severe",
            title=f"{name}｜{ann.get('summary', '')}".strip("｜"),
            exc_type=name, message=ann.get("description") or ann.get("summary") or name,
            source="prometheus", request_path=labels.get("instance", ""),
            root_hint=ann.get("root_cause") or "Prometheus 指标规则触发，无代码堆栈",
            stack=f"告警表达式命中\nalertname={name}\nlabels={labels}", fingerprint=fp,
        )
        handled.append({"alert": name, "action": "recorded", "notified": bool(res and res.get("notified"))})
    return {"received": len(body.get("alerts", [])), "handled": handled}


@router.post("/alerts/demo")
def alerts_demo(level: str = "severe"):
    """演示用：主动制造一次真实异常，走完整链路(定位根因 -> 落库 -> 发邮件)。"""
    from app.services.alerting import capture_exception

    class MilvusException(RuntimeError):
        """模拟依赖不可用，命名与真实异常一致以便被判为致命。"""

    def _failing_search_step():
        if level == "fatal":
            raise MilvusException("failed to connect to Milvus: connection refused (demo)")
        raise ValueError("检索链路演示异常：查询向量维度不匹配 (demo)")

    try:
        _failing_search_step()
    except Exception as exc:  # noqa: BLE001
        result = capture_exception(exc, request_path="/api/alerts/demo")
    return {"triggered": True, "level": level, "alert": result}


# ------------------------------------------------- 知识图谱
@router.post("/graph/build")
def graph_build():
    from app.services.neo4j_service import Neo4jService

    return _wrap(Neo4jService().build_graph_from_mysql)


@router.post("/graph/query")
def graph_query(req: GraphQueryRequest):
    from app.services.neo4j_service import Neo4jService

    return _wrap(Neo4jService().query_common_effects, req.herb_a, req.herb_b)
