# -*- coding: utf-8 -*-
"""
Kafka 运行状态采集，供前端「驿站·消息队列」页面可视化：
  broker 列表 / topic 分区与消息总量 / 消费组提交位点与积压(lag) / 最近 N 条消息预览。
只读采集，不修改任何位点。
"""
from __future__ import annotations

import json
import logging

from app.config import get_settings

logger = logging.getLogger(__name__)


def _decode(v: bytes | None):
    if v is None:
        return None
    try:
        return json.loads(v.decode("utf-8"))
    except Exception:  # noqa: BLE001
        return v.decode("utf-8", errors="replace")


def snapshot(peek: int = 10) -> dict:
    from kafka import KafkaAdminClient, KafkaConsumer, TopicPartition

    s = get_settings()
    topic = s.kafka_topic_email
    group = "tcm-email-worker"
    out: dict = {"bootstrap": s.kafka_bootstrap, "topic": topic, "group": group,
                 "connected": False, "brokers": [], "partitions": [], "messages": []}

    admin = consumer = None
    try:
        admin = KafkaAdminClient(bootstrap_servers=s.kafka_bootstrap, request_timeout_ms=5000)
        try:
            # kafka-python 3.x 返回 broker_id，旧版本为 node_id
            out["brokers"] = [{"node_id": b.get("broker_id", b.get("node_id")), "host": b["host"], "port": b["port"]}
                              for b in admin.describe_cluster().get("brokers", [])]
        except Exception as exc:  # noqa: BLE001
            logger.info("[kafka_monitor] broker 描述不可用: %s", exc)
        out["topics"] = sorted(t for t in admin.list_topics() if not t.startswith("__"))
        out["connected"] = True

        consumer = KafkaConsumer(bootstrap_servers=s.kafka_bootstrap,
                                 enable_auto_commit=False, consumer_timeout_ms=1500)
        parts = consumer.partitions_for_topic(topic) or set()
        tps = [TopicPartition(topic, p) for p in sorted(parts)]

        # 以消费组身份只读查询已提交位点：committed() 走 OffsetFetch，不 subscribe 就不会触发 rebalance 干扰 worker
        committed = {}
        if tps:
            grp = None
            try:
                grp = KafkaConsumer(bootstrap_servers=s.kafka_bootstrap, group_id=group, enable_auto_commit=False)
                for tp in tps:
                    off = grp.committed(tp)
                    if off is not None:
                        committed[tp.partition] = off
            except Exception as exc:  # noqa: BLE001
                logger.info("[kafka_monitor] 消费组位点暂不可用: %s", exc)
            finally:
                if grp is not None:
                    grp.close(autocommit=False)
        out["committed_known"] = bool(committed)

        if tps:
            begins = consumer.beginning_offsets(tps)
            ends = consumer.end_offsets(tps)
            total_lag = 0
            for tp in tps:
                c = committed.get(tp.partition, begins[tp])
                lag = max(ends[tp] - c, 0)
                total_lag += lag
                out["partitions"].append({
                    "partition": tp.partition, "begin": begins[tp], "end": ends[tp],
                    "committed": c, "lag": lag, "total": ends[tp] - begins[tp],
                })
            out["total_messages"] = sum(p["total"] for p in out["partitions"])
            out["total_lag"] = total_lag

            # 最近 N 条预览：每个分区从 end-peek 处开始读
            consumer.assign(tps)
            for tp in tps:
                consumer.seek(tp, max(ends[tp] - peek, begins[tp]))
            msgs = []
            for msg in consumer:
                msgs.append({"partition": msg.partition, "offset": msg.offset,
                             "timestamp": msg.timestamp, "value": _decode(msg.value)})
                if len(msgs) >= peek * max(len(tps), 1):
                    break
            out["messages"] = sorted(msgs, key=lambda m: m["timestamp"], reverse=True)[:peek]
    except Exception as exc:  # noqa: BLE001
        out["error"] = str(exc)
    finally:
        for c in (consumer, admin):
            try:
                if c is not None:
                    c.close()
            except Exception:  # noqa: BLE001
                pass
    return out
