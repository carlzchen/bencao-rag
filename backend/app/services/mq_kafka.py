# -*- coding: utf-8 -*-
"""
Kafka 生产者/消费者封装（邮件异步化）。
生产者在入库管道 COMMITTED 后调用，把耗时的发信任务丢进队列，不阻塞入库主流程。
消费者由独立进程 app.workers.email_worker 常驻消费。
"""
from __future__ import annotations

import json
import logging
from functools import lru_cache

from app.config import get_settings

logger = logging.getLogger(__name__)


@lru_cache
def _producer():
    from kafka import KafkaProducer

    s = get_settings()
    return KafkaProducer(
        bootstrap_servers=s.kafka_bootstrap,
        value_serializer=lambda v: json.dumps(v, ensure_ascii=False).encode("utf-8"),
        retries=3,
    )


def publish_email_task(payload: dict) -> bool:
    """投递失败不影响主流程(入库已经 COMMITTED)，只记录告警。"""
    s = get_settings()
    try:
        fut = _producer().send(s.kafka_topic_email, value=payload)
        fut.get(timeout=10)
        logger.info("[kafka] 已投递邮件任务: herb_id=%s", payload.get("herb_id"))
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("[kafka] 投递失败(不影响入库结果): %s", exc)
        return False


def consume_email_tasks(handler):
    """消费者主循环：handler(payload: dict) -> None，由 email_worker 调用。"""
    from kafka import KafkaConsumer

    s = get_settings()
    consumer = KafkaConsumer(
        s.kafka_topic_email,
        bootstrap_servers=s.kafka_bootstrap,
        group_id="tcm-email-worker",
        value_deserializer=lambda v: json.loads(v.decode("utf-8")),
        auto_offset_reset="earliest",
        enable_auto_commit=True,
    )
    # 收到 docker stop 的 SIGTERM 时主动退出消费组；否则 Kafka 要等整个 rebalance 超时(约 5 分钟)
    # 才会剔除旧成员，重启后的 worker 这段时间内领不到任务。
    import signal

    def _shutdown(signum, _frame):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, _shutdown)
    logger.info("[kafka] email_worker 已启动，监听 topic=%s", s.kafka_topic_email)
    try:
        for msg in consumer:
            try:
                handler(msg.value, msg.offset)
            except Exception:  # noqa: BLE001
                logger.exception("[kafka] 处理消息失败: offset=%s", msg.offset)
    finally:
        consumer.close()
        logger.info("[kafka] email_worker 已退出消费组")
