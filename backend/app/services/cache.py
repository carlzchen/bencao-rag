# -*- coding: utf-8 -*-
"""
多级缓存：
  L1 进程内 TTLCache  —— 微秒级，重启即丢
  L2 Redis            —— 跨进程/跨重启共享，TTL 到期自动失效
  MISS                —— 未命中，调用方需真正计算并回填两级
检索接口耗时 ~100s(CPU 跑 BGE-M3 + reranker)，缓存收益非常直观，适合在前端展示命中层级对比。
"""
from __future__ import annotations

import hashlib
import json
import logging
from functools import lru_cache

from cachetools import TTLCache

from app.config import get_settings

logger = logging.getLogger(__name__)

_l1: TTLCache | None = None


def _local_cache() -> TTLCache:
    global _l1
    if _l1 is None:
        s = get_settings()
        _l1 = TTLCache(maxsize=s.local_cache_maxsize, ttl=s.cache_ttl_seconds)
    return _l1


@lru_cache
def _redis_client():
    import redis

    s = get_settings()
    try:
        client = redis.Redis.from_url(s.redis_url, socket_connect_timeout=2, socket_timeout=2)
        client.ping()
        return client
    except Exception as exc:  # noqa: BLE001
        logger.warning("[cache] Redis 不可用，仅使用 L1 本地缓存: %s", exc)
        return None


def make_key(*parts) -> str:
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True)
    return "tcm:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def get(key: str) -> tuple[str, dict | None]:
    """返回 (层级, 值)：层级 in {L1, L2, MISS}"""
    l1 = _local_cache()
    if key in l1:
        return "L1", l1[key]
    r = _redis_client()
    if r is not None:
        try:
            raw = r.get(key)
            if raw:
                val = json.loads(raw)
                l1[key] = val  # 回填 L1
                return "L2", val
        except Exception as exc:  # noqa: BLE001
            logger.warning("[cache] Redis GET 失败: %s", exc)
    return "MISS", None


def set(key: str, value: dict) -> None:
    s = get_settings()
    _local_cache()[key] = value
    r = _redis_client()
    if r is not None:
        try:
            r.setex(key, s.cache_ttl_seconds, json.dumps(value, ensure_ascii=False))
        except Exception as exc:  # noqa: BLE001
            logger.warning("[cache] Redis SET 失败: %s", exc)


def stats() -> dict:
    l1 = _local_cache()
    r = _redis_client()
    redis_info = {"connected": False}
    if r is not None:
        try:
            redis_info = {"connected": True, "keys": r.dbsize()}
        except Exception as exc:  # noqa: BLE001
            redis_info = {"connected": False, "error": str(exc)}
    return {
        "l1": {"size": len(l1), "maxsize": l1.maxsize, "ttl_seconds": l1.ttl},
        "l2_redis": redis_info,
    }
