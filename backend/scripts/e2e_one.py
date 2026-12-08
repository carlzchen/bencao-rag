# -*- coding: utf-8 -*-
"""端到端单条验证：离线 HTML -> LangGraph 入库 -> MySQL/Milvus 一致性 -> 混合检索"""
import faulthandler
import os
import signal
import sys

faulthandler.register(signal.SIGUSR1)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))


def main() -> None:
    import logging

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    from app.config import get_settings
    from app.db.mysql import SessionLocal
    from app.ingestion.graph import run_ingestion
    from app.retrieval.search import SearchService
    from app.services import mysql_repo as repo

    s = get_settings()
    print("milvus_uri:", s.milvus_uri, "| model_dir:", s.model_dir or "(default)")
    html = open(os.path.join(DATA, "raw", "post_532.html"), encoding="utf-8").read()
    url = "https://www.daquan.com/post/532.html"
    r = run_ingestion("html", url, content_bytes=html.encode("utf-8"))
    print("ingest status:", r["status"], "| name:", r["name"], "| chunks:", r["chunk_count"])
    for log in r.get("logs", []):
        print("  -", log["stage"], "=>", str(log["detail"])[:90])
    if r["status"] != "COMMITTED":
        print("FAIL:", r.get("error"))
        return

    with SessionLocal() as session:
        herb = repo.get_herb_by_milvus_id(session, r["herb_id"])
        images = repo.get_images_by_herb_ids(session, [r["herb_id"]])
        print("mysql herb:", herb.name, "| status:", herb.status, "| images:", len(images.get(r["herb_id"], [])))
    # 混合检索
    res = SearchService().search("哪些中药可以除痰火", enable_rerank=True, top_k=5)
    print("search method:", res["method"], "| rerank_note:", res.get("rerank_note"))
    for it in res["results"]:
        print("  #%s %s score=%.4f imgs=%s" % (it["rank"], it["name"], it["score"], len(it["images"])))


if __name__ == "__main__":
    main()
