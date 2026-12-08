# -*- coding: utf-8 -*-
"""
LangGraph 入库管道：
  加载 -> 判断(条件路由) -> 解析(html/pdf/docx) -> 转Markdown -> 切分
  -> 向量化(稠密+稀疏) -> 写MySQL/Milvus(事务与一致性) -> 校验/补偿 -> END

一致性约定(见 03-数据与数据库设计)：
  1. MySQL 先落 PENDING + 图片 + ingestion_item，commit 成功；
  2. Milvus 写入全部文本块(逐条药材，一个药材可能多块)；
  3. 校验两库文本块数量一致后置 COMMITTED；
  4. 任一步失败 => 删除/标记 Milvus 记录、MySQL 置 FAILED，保留错误可重试。
"""
from __future__ import annotations

import logging
import os
import random
import shutil
import re
import time
import uuid
from typing import Optional, TypedDict

from langgraph.graph import END, START, StateGraph

from app.config import get_settings
from app.db.milvus import MilvusRepo
from app.db.mysql import SessionLocal
from app.ingestion.chunker import split_markdown
from app.ingestion.loader import load_source, route_decision
from app.services import mysql_repo as repo
from app.services.embedding import EmbeddingService
from app.services.herb_names import clean_herb_name

logger = logging.getLogger(__name__)


class IngestionState(TypedDict, total=False):
    source_type: str
    source_ref: str
    content_bytes: Optional[bytes]
    html: Optional[str]
    local_path: Optional[str]
    branch: str
    parsed: dict
    markdown: str
    md_path: Optional[str]
    chunks: list[dict]                 # [{index, text, heading, dense, sparse}]
    herb_id: int
    status: str
    error: Optional[str]
    logs: list[dict]
    action: str                        # created | updated
    replaced: list[str]                # 被替换的旧版本 milvus_id


# ---------------------------------------------------------------- 工具
def _append_log(state: IngestionState, stage: str, detail) -> list[dict]:
    """返回“追加后的日志副本”。LangGraph 状态按节点返回值覆盖合并，
    因此不能只修改传入 state，必须随节点返回值一起回传。"""
    logs = list(state.get("logs") or [])
    logs.append({"stage": stage, "detail": detail})
    return logs


def _failed(status: str, error: str, logs: list[dict]) -> dict:
    return {"status": "FAILED", "error": error, "logs": logs}


# ---------------------------------------------------------------- 节点
def node_load(state: IngestionState) -> dict:
    logs = _append_log(state, "加载", f"{state['source_type']} <- {state['source_ref']}")
    raw = load_source(state["source_type"], state["source_ref"], state.get("content_bytes"))
    if raw["type"] == "html":
        return {"html": raw["html"], "logs": logs}
    return {"local_path": raw["local_path"], "logs": logs}


def node_judge(state: IngestionState) -> dict:
    branch = route_decision(state["source_type"])
    logs = _append_log(state, "判断/条件路由", f"识别来源类型 -> {branch} 分支")
    return {"branch": branch, "logs": logs}


def _parse_html(state: IngestionState) -> dict:
    from app.ingestion.html_parser import parse_html

    html = state.get("html") or ""
    parsed = parse_html(html, state.get("source_ref") or None)
    logs = _append_log(state, "解析", f"HTML -> 结构化字段/图片 {len(parsed.get('image_urls') or [])} 张")
    return {"parsed": parsed, "markdown": parsed["markdown"], "logs": logs}


def _parse_pdf(state: IngestionState) -> dict:
    from app.ingestion.pdf_parser import parse_pdf

    path = state.get("local_path") or ""
    parsed = parse_pdf(path, name_hint=os.path.basename(state.get("source_ref") or ""))
    logs = _append_log(state, "解析", "PDF -> 文本与字段")
    return {"parsed": parsed, "markdown": parsed["markdown"], "logs": logs}


def _parse_docx(state: IngestionState) -> dict:
    from app.ingestion.docx_parser import parse_docx

    path = state.get("local_path") or ""
    parsed = parse_docx(path, name_hint=os.path.basename(state.get("source_ref") or ""))
    logs = _append_log(state, "解析", "DOCX -> 文本与字段")
    return {"parsed": parsed, "markdown": parsed["markdown"], "logs": logs}


def _to_markdown(state: IngestionState) -> dict:
    parsed = state.get("parsed") or {}
    name = parsed.get("name") or "unnamed"
    md = state.get("markdown") or ""
    s = get_settings()
    os.makedirs(s.markdown_dir, exist_ok=True)
    slug = re.sub(r"[^\w\u4e00-\u9fff-]", "_", name)[:50]
    md_path = os.path.join(s.markdown_dir, f"{slug}.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md)
    logs = _append_log(state, "转Markdown", md_path)
    return {"md_path": md_path, "logs": logs}


def _chunk(state: IngestionState) -> dict:
    s = get_settings()
    md = state.get("markdown") or ""
    chunks = split_markdown(md, s.chunk_size, s.chunk_overlap)
    logs = _append_log(
        state, "切分",
        f"{len(chunks)} 个文本块 (size={s.chunk_size}, overlap={s.chunk_overlap})",
    )
    return {
        "chunks": [{"index": c["index"], "text": c["text"], "heading": c["heading"]} for c in chunks],
        "logs": logs,
    }


def _embed(state: IngestionState) -> dict:
    emb = EmbeddingService()
    chunks = list(state.get("chunks") or [])
    texts = [c["text"] for c in chunks]
    if not texts:
        logs = _append_log(state, "向量化", "无文本块，跳过")
        return {"logs": logs}
    logger.info("[embed] 开始编码 %s 块", len(texts))
    dense_list, sparse_list = emb.encode_documents(texts)
    logger.info("[embed] 编码完成")
    for c, d, sp in zip(chunks, dense_list, sparse_list):
        c["dense"] = d
        c["sparse"] = sp
    logs = _append_log(
        state, "向量化",
        f"生成 {len(texts)} 组 choumi_vector + xishi_vector (dim={emb.dense_dim})",
    )
    return {"chunks": chunks, "logs": logs}


def _persist(state: IngestionState) -> dict:
    """MySQL 先落 PENDING -> Milvus 写块 -> 全量一致后置 COMMITTED；失败即补偿。"""
    try:
        emb = EmbeddingService()
        repo_mv = MilvusRepo()
        repo_mv.ensure_collection(emb.dense_dim)
        logger.info("[persist] collection 就绪")
    except Exception as exc:  # noqa: BLE001
        return _failed(state.get("status", ""), f"Milvus/模型初始化失败: {exc}",
                       _append_log(state, "写Milvus", f"错误: {exc}"))

    parsed: dict = state.get("parsed") or {}
    chunks: list[dict] = state.get("chunks") or []
    herb_id = random.getrandbits(63)
    job_id = uuid.uuid4().hex[:16]
    name = parsed.get("name") or "unnamed"
    full_text = (parsed.get("text") or "").strip() or (state.get("markdown") or "")
    urls = parsed.get("image_urls") or []

    with SessionLocal() as session:
        # 0) 同名药材已入库 -> 本次按「更新」处理：新记录提交成功后才删旧记录；新来源无图时沿用旧图
        clean = clean_herb_name(name)
        olds = repo.find_committed_by_clean_name(session, clean)
        if olds and not urls:
            old_imgs = repo.get_images_by_herb_ids(session, [o.milvus_id for o in olds])
            urls = next(([im["source_url"] for im in old_imgs[o.milvus_id]] for o in olds if old_imgs.get(o.milvus_id)), [])

        # 1) MySQL: herb(PENDING) + 图片 + ingestion_item
        try:
            herb = repo.add_herb(
                session,
                {
                    "milvus_id": herb_id,
                    "name": name,
                    "alias": parsed.get("alias"),
                    "source": parsed.get("source"),
                    "origin": parsed.get("origin"),
                    "plant_name": parsed.get("plant_name"),
                    "growth_environment": parsed.get("growth_environment"),
                    "distribution": parsed.get("distribution"),
                    "medicinal_part": parsed.get("medicinal_part"),
                    "collection_period": parsed.get("collection_period"),
                    "collection_location": parsed.get("collection_location"),
                    "taste": parsed.get("taste"),
                    "function_text": parsed.get("function_text"),
                    "indication": parsed.get("indication"),
                    "text": full_text,
                    "source_url": parsed.get("source_url") or state.get("source_ref"),
                    "status": "PENDING",
                },
            )
            repo.add_images(session, herb_id, name, urls)
            item = repo.add_ingestion_item(
                session,
                {
                    "job_id": job_id,
                    "source_type": state["source_type"],
                    "source_ref": state.get("source_ref"),
                    "herb_id": herb_id,
                    "milvus_id": herb_id,
                    "chunk_count": len(chunks),
                    "mysql_status": "PENDING",
                    "milvus_status": "PENDING",
                },
            )
            session.commit()
            logger.info("[persist] MySQL PENDING 已提交 herb_id=%s", herb_id)
            logs = _append_log(
                state, "写MySQL",
                f"herb(id={herb.id}) + 图片{len(urls)} 张 + task(item={item.id}) 已落库(PENDING)",
            )
        except Exception as exc:  # noqa: BLE001
            session.rollback()
            return _failed("", f"MySQL 落库失败: {exc}",
                           _append_log(state, "写MySQL", f"错误: {exc}"))

        # 2) Milvus 写入文本块(每块一个稳定 milvus_id)
        rows = []
        for c in chunks:
            cid = random.getrandbits(63)
            rows.append(
                {
                    "milvus_id": cid,
                    "herb_id": herb_id,
                    "chunk_index": c["index"],
                    "title": name,
                    "alias": parsed.get("alias") or "",
                    "source": parsed.get("source") or "",
                    "origin": parsed.get("origin") or "",
                    "text": c["text"],
                    "choumi_vector": c["dense"],
                    "xishi_vector": c["sparse"],
                }
            )
        try:
            logger.info("[persist] 写入 Milvus %s 块...", len(rows))
            repo_mv.insert_chunks(rows)
            logger.info("[persist] Milvus 插入完成")
            logs.append({"stage": "写Milvus", "detail": f"{len(rows)} 个文本块已写入 (herb_id={herb_id})"})
        except Exception as exc:  # noqa: BLE001
            repo_mv.delete_by_herb(herb_id)  # 补偿：清除可能的部分写入
            repo.update_herb_status(session, herb.id, "FAILED", f"Milvus写入失败: {exc}")
            repo.update_ingestion_item(
                session, item.id, mysql_status="FAILED", milvus_status="FAILED", error_message=str(exc)
            )
            session.commit()
            return _failed("", f"Milvus 写入失败(已补偿清除并标记 FAILED): {exc}",
                           _append_log(state, "补偿", f"删除 herb_id={herb_id} 的 Milvus 记录"))

        # 3) 双库一致性校验 + 4) 提交；任一处异常都补偿，避免残留 PENDING/孤立向量
        try:
            actual = -1
            for _ in range(10):  # v3 一致性延迟：短重试后仍不齐才判失败
                actual = repo_mv.count_chunks(herb_id)
                if actual == len(rows):
                    break
                time.sleep(0.5)
            logger.info("[persist] 一致性校验 Milvus=%s 期望=%s", actual, len(rows))
            if actual != len(rows):
                raise RuntimeError(f"一致性校验失败: Milvus={actual}, 期望={len(rows)}")
            repo.update_herb_status(session, herb.id, "COMMITTED")
            repo.update_ingestion_item(
                session, item.id, mysql_status="COMMITTED", milvus_status="COMMITTED"
            )
            session.commit()
            logs.append({"stage": "提交", "detail": f"双库一致(块数={actual}) -> COMMITTED"})
            replaced = _replace_old_versions(session, repo_mv, olds, keep_urls=urls)
            if olds:
                logs.append({"stage": "更新", "detail": f"同名药材「{clean}」已存在，替换旧记录 {len(replaced)}/{len(olds)} 条"})
                logs.append({"stage": "通知", "detail": "更新已有药材，按规则不发送新增通知"})
            else:
                notify_note = _enqueue_email_notification(session, herb_id, name, urls, parsed)
                if notify_note:
                    logs.append({"stage": "通知", "detail": notify_note})
            return {"herb_id": herb_id, "status": "COMMITTED", "logs": logs,
                    "action": "updated" if olds else "created", "replaced": [str(m) for m in replaced]}
        except Exception as exc:  # noqa: BLE001
            repo_mv.delete_by_herb(herb_id)  # 补偿：清除已写入的向量
            repo.update_herb_status(session, herb.id, "FAILED", f"一致性校验失败: {exc}")
            repo.update_ingestion_item(
                session, item.id, mysql_status="FAILED", milvus_status="FAILED",
                error_message=str(exc),
            )
            session.commit()
            return _failed("", f"{exc} (已补偿: 删除 Milvus 记录并标记 FAILED)",
                           _append_log(state, "补偿", f"herb_id={herb_id} 记录已清除"))


def _verify(state: IngestionState) -> dict:
    """终态校验：非 COMMITTED 直接短路返回。"""
    if state.get("status") == "FAILED":
        logs = _append_log(state, "校验", "任务已标记 FAILED，跳过终态校验")
        return {"logs": logs}
    herb_id = state.get("herb_id")
    repo_mv = MilvusRepo()
    with SessionLocal() as session:
        herb = repo.get_herb_by_milvus_id(session, herb_id) if herb_id else None
        mv_count = repo_mv.count_chunks(herb_id) if herb_id else 0
    ok = herb is not None and herb.status == "COMMITTED" and mv_count > 0
    logs = _append_log(
        state, "校验",
        {"mysql_status": herb.status if herb else "缺失", "milvus_chunks": mv_count,
         "consistent": ok},
    )
    if not ok:
        return _failed(state.get("status", ""), "终态校验不一致", logs)
    return {"status": "COMMITTED", "logs": logs}


# ---------------------------------------------------------------- 图
def build_ingestion_graph():
    g = StateGraph(IngestionState)
    g.add_node("load", node_load)
    g.add_node("judge", node_judge)
    g.add_node("parse_html", _parse_html)
    g.add_node("parse_pdf", _parse_pdf)
    g.add_node("parse_docx", _parse_docx)
    g.add_node("to_markdown", _to_markdown)
    g.add_node("chunk", _chunk)
    g.add_node("embed", _embed)
    g.add_node("persist", _persist)
    g.add_node("verify", _verify)

    g.add_edge(START, "load")
    g.add_edge("load", "judge")
    g.add_conditional_edges(
        "judge",
        lambda s: s["branch"],
        {"html": "parse_html", "pdf": "parse_pdf", "docx": "parse_docx"},
    )
    g.add_edge("parse_html", "to_markdown")
    g.add_edge("parse_pdf", "to_markdown")
    g.add_edge("parse_docx", "to_markdown")
    g.add_edge("to_markdown", "chunk")
    g.add_edge("chunk", "embed")
    g.add_edge("embed", "persist")
    g.add_edge("persist", "verify")
    g.add_edge("verify", END)
    return g.compile()


_GRAPH = None


def get_graph():
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_ingestion_graph()
    return _GRAPH


# ---------------------------------------------------------------- 入口
def run_ingestion(
    source_type: str,
    source_ref: str,
    content_bytes: Optional[bytes] = None,
) -> dict:
    """对单个来源执行完整入库流程，返回状态、结果与分阶段日志。"""
    initial: IngestionState = {
        "source_type": source_type,
        "source_ref": source_ref,
        "content_bytes": content_bytes,
        "html": None,
        "local_path": None,
        "branch": "",
        "parsed": {},
        "markdown": "",
        "chunks": [],
        "status": "PENDING",
        "error": None,
        "logs": [],
    }
    try:
        final = get_graph().invoke(initial)
        result = _public_result(final)
        _observe_ingestion(source_type, result.get("status", "UNKNOWN"))
        return result
    except Exception as exc:  # noqa: BLE001
        logger.exception("入库失败 source_ref=%s", source_ref)
        initial["status"] = "FAILED"
        initial["error"] = f"{type(exc).__name__}: {exc}"
        initial["logs"] = _append_log(initial, "异常", str(exc))
        _observe_ingestion(source_type, "FAILED")
        # 鹰眼：入库链路异常直接上报(含堆栈)，便于接口人定位
        try:
            from app.services.alerting import capture_exception

            capture_exception(exc, request_path=f"ingestion:{source_type}")
        except Exception:  # noqa: BLE001
            logger.exception("告警派发失败")
        return _public_result(initial)


def _public_result(state: IngestionState) -> dict:
    parsed = state.get("parsed") or {}
    return {
        "status": state.get("status", "PENDING"),
        "source_type": state.get("source_type"),
        "source_ref": state.get("source_ref"),
        "herb_id": str(state["herb_id"]) if state.get("herb_id") else None,  # 19 位整数超出 JS 安全整数
        "name": parsed.get("name"),
        "action": state.get("action"),
        "replaced": state.get("replaced") or [],
        "chunk_count": len(state.get("chunks") or []),
        "image_urls": parsed.get("image_urls") or [],
        "markdown_path": state.get("md_path"),
        "logs": state.get("logs") or [],
        "error": state.get("error"),
        "fields": {
            k: parsed.get(k)
            for k in ("alias", "source", "origin", "plant_name", "taste",
                      "function_text", "indication")
            if parsed.get(k)
        },
    }


def _enqueue_email_notification(
    session, herb_id: int, name: str, image_urls: list[str], parsed: Optional[dict] = None
) -> Optional[str]:
    """入库成功(COMMITTED)后：MySQL 落 QUEUED 记录 -> 投递 Kafka -> 由 email_worker 异步发信。
    邮件发送失败/队列不可用都不影响入库主流程，这里只做尽力通知。"""
    s = get_settings()
    if not s.mail_to:
        return None
    try:
        row = repo.add_email_notification(
            session,
            {
                "herb_id": herb_id,
                "herb_name": name,
                "to_addr": s.mail_to,
                "cc_addr": s.mail_cc,
                "bcc_addr": s.mail_bcc,
                "subject": f"【本草智库】新增药材入库通知：{clean_herb_name(name)}入向量数据库成功",
                "template": "v2",
                "status": "QUEUED",
            },
        )
        session.commit()
        from app.services.mq_kafka import publish_email_task

        ok = publish_email_task(
            {
                "notification_id": row.id,
                "herb_id": herb_id,
                "herb_name": name,
                "images": image_urls,
                "to_addr": s.mail_to,
                "cc_addr": s.mail_cc,
                "bcc_addr": s.mail_bcc,
                "subject": row.subject,
                "template": row.template,
                "fields": {k: parsed.get(k) for k in ("alias", "taste", "function_text", "indication", "source")
                           if parsed and parsed.get(k)},
                "source_url": (parsed or {}).get("source_url"),
            }
        )
        return f"邮件任务已入队(id={row.id}) -> Kafka topic={s.kafka_topic_email}" if ok else \
               f"邮件任务已记录(id={row.id})，但 Kafka 投递失败(worker 未启动时属预期)"
    except Exception as exc:  # noqa: BLE001
        logger.warning("[notify] 邮件通知入队失败(不影响入库结果): %s", exc)
        return None


def _replace_old_versions(session, repo_mv, olds, keep_urls=()) -> list[int]:
    """逐条删除同名旧版本(Milvus 向量 + MySQL 记录)；单条失败只告警，不影响已提交的新记录。
    旧版本上传时抽取的图片目录，若新记录不再引用，一并删除，避免反复更新后残留孤儿文件。"""
    old_imgs = repo.get_images_by_herb_ids(session, [o.milvus_id for o in olds]) if olds else {}
    done = []
    for o in olds:
        try:
            repo_mv.delete_by_herb(o.milvus_id)
            repo.delete_herb_records(session, o.milvus_id)
            session.commit()
            done.append(o.milvus_id)
        except Exception as exc:  # noqa: BLE001
            session.rollback()
            logger.warning("[persist] 旧版本删除失败 milvus_id=%s: %s", o.milvus_id, exc)

    # 同一次上传的图片共用一个批次目录：只要新记录还引用其中任一张，就保留整个目录
    def batch(url: str):
        parts = url.split("/")
        return parts[4] if url.startswith("/api/media/uploads/") and len(parts) > 5 else None

    kept = {batch(u) for u in keep_urls} - {None}
    stale = {batch(im["source_url"]) for mid in done for im in old_imgs.get(mid, [])} - {None} - kept
    root = os.path.realpath(os.path.join(get_settings().media_dir, "uploads"))
    for b in stale:
        path = os.path.realpath(os.path.join(root, b))
        if path.startswith(root + os.sep) and os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
    return done


def _observe_ingestion(source_type: str, status: str) -> None:
    """入库结果计入 Prometheus 指标；FAILED 会触发「双库一致性失败」告警规则。"""
    try:
        from app.services import metrics

        metrics.ingestion_total.labels(source_type=source_type or "unknown", status=status).inc()
    except Exception:  # noqa: BLE001
        logger.debug("入库指标记录失败", exc_info=True)
