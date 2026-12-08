# -*- coding: utf-8 -*-
"""
通用 LLM 客户端：封装 OpenAI 兼容的 Chat Completions 接口(默认 DeepSeek)。
用于两处：
  1) RAG 答案生成(services/generation.py)
  2) RAGAS 四项指标的 LLM 评判(evaluation/ragas_metrics.py)
"""
from __future__ import annotations

import json
import logging
import time

import requests

from app.config import get_settings

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


def chat(
    messages: list[dict],
    *,
    temperature: float = 0.2,
    max_tokens: int = 800,
    json_mode: bool = False,
    retries: int = 3,
) -> str:
    """调用 Chat Completions，返回 assistant 文本。json_mode=True 时要求模型输出合法 JSON。"""
    s = get_settings()
    if not s.llm_api_key:
        raise LLMError("未配置 TCM_LLM_API_KEY，无法调用 LLM")

    url = f"{s.llm_base_url.rstrip('/')}/chat/completions"
    payload = {
        "model": s.llm_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    last_exc: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.post(
                url,
                headers={
                    "Authorization": f"Bearer {s.llm_api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=s.llm_timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"]
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            wait = 1.5 * attempt
            logger.warning("LLM 调用失败(第%s次): %s, %ss 后重试", attempt, exc, wait)
            time.sleep(wait)
    raise LLMError(f"LLM 调用连续失败: {last_exc}")


def chat_json(messages: list[dict], **kwargs) -> dict:
    """调用并解析 JSON 响应；解析失败时尝试截取首尾大括号后再解析一次。"""
    text = chat(messages, json_mode=True, **kwargs)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise


def chat_stream(messages: list[dict], *, temperature: float = 0.3, max_tokens: int = 1200):
    """流式调用：逐段 yield assistant 文本增量(OpenAI 兼容 SSE: data: {...} / data: [DONE])。"""
    s = get_settings()
    if not s.llm_api_key:
        raise LLMError("未配置 TCM_LLM_API_KEY，无法调用 LLM")
    url = f"{s.llm_base_url.rstrip('/')}/chat/completions"
    payload = {
        "model": s.llm_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": True,
    }
    with requests.post(
        url,
        headers={"Authorization": f"Bearer {s.llm_api_key}", "Content-Type": "application/json"},
        json=payload,
        timeout=s.llm_timeout,
        stream=True,
    ) as resp:
        resp.raise_for_status()
        resp.encoding = "utf-8"
        for line in resp.iter_lines(decode_unicode=True):
            if not line or not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                delta = json.loads(data)["choices"][0]["delta"].get("content")
            except (ValueError, KeyError, IndexError):
                continue
            if delta:
                yield delta
