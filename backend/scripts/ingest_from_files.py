# -*- coding: utf-8 -*-
"""
离线批量入库脚本：读取 data/crawled_herbs.jsonl，用本地已保存的 HTML 入库，
不重新访问网络（图片 URL/源 URL 均保留）。

用法(在 backend/ 下)：
  .venv/bin/python scripts/ingest_from_files.py --limit 5
  .venv/bin/python scripts/ingest_from_files.py            # 全部 510 条
环境需 TCM_MODEL_DIR 指向本地 bge-m3 目录(可选，默认在线下载)。
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None, help="最多入库条数(用于小批验证)")
    parser.add_argument("--start", type=int, default=0, help="跳过前 N 条(断点续跑)")
    parser.add_argument("--report", default=None, help="报告文件路径")
    args = parser.parse_args()

    from app.config import get_settings
    from app.ingestion.graph import run_ingestion

    s = get_settings()
    manifest = os.path.join(s.data_dir, "crawled_herbs.jsonl")
    rows = [json.loads(l) for l in open(manifest, encoding="utf-8") if l.strip()]
    total = len(rows)
    report_path = args.report or os.path.join(s.data_dir, "ingest_report.json")

    stats = {"total": total, "ok": 0, "failed": [], "start": args.start}
    seq = rows[args.start: args.limit + args.start] if args.limit else rows[args.start:]

    t0 = time.time()
    for i, row in enumerate(seq, start=args.start + 1):
        raw_path = row.get("raw_html") or ""
        if not os.path.exists(raw_path):
            stats["failed"].append({"post_id": row["post_id"], "error": f"raw 缺失 {raw_path}"})
            continue
        html = open(raw_path, encoding="utf-8").read()
        try:
            result = run_ingestion("html", row["url"], content_bytes=html.encode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            stats["failed"].append({"post_id": row["post_id"], "url": row["url"], "error": str(exc)})
            continue
        if result.get("status") == "COMMITTED":
            stats["ok"] += 1
            logger.info("[%s/%s] COMMITTED %s (chunks=%s)", i, total, result.get("name"),
                        result.get("chunk_count"))
        else:
            stats["failed"].append({"post_id": row["post_id"], "url": row["url"],
                                    "error": result.get("error")})
        if i % 20 == 0:
            json.dump(stats, open(report_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    stats["elapsed_s"] = round(time.time() - t0, 1)
    stats["failed"] = stats["failed"][:50]  # 报告只留前 50 条
    json.dump(stats, open(report_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    logger.info("完成: ok=%s failed=%s total=%s -> %s", stats["ok"], len(stats["failed"]),
                len(seq), report_path)


if __name__ == "__main__":
    main()
