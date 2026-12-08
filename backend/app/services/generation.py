# -*- coding: utf-8 -*-
"""
RAG 答案生成：检索出 TopK 药材后，交给 LLM(DeepSeek) 把零散资料润色整理成条理清楚的答复。
严格基于检索资料，不补充资料外的信息；答复内用〔壹〕〔贰〕标注出处，与前端药笺序号一一对应。
"""
from __future__ import annotations

from app.services.llm_client import chat, chat_stream

NUMS = "壹贰叁肆伍陆柒捌玖拾"

SYSTEM_PROMPT = """你是「本草智库」的药师助手。请只依据【检索资料】回答用户的问题，把零散资料整理成通顺、有条理的中文答复。
要求：
1. 开头用一两句话直接回答问题，结论先行。
2. 再逐味说明与问题相关的药材：药名、相关功效或主治、资料里写明的用法用量。每条末尾用〔壹〕〔贰〕这样的编号标注出处，编号对应资料序号。
3. 资料里没有的信息一律不写，尤其不要自行补充剂量；资料不足以回答时直接说明。
4. 与问题无关的资料略过，不必强行提及。
5. 最后单独一行写：以上内容整理自药材资料，仅供学习参考，用药请遵医嘱。
6. 使用简洁 Markdown：可以用 **加粗**、"- " 开头的列表、"### " 开头的小标题；不要使用表格和代码块。"""


def build_context(herbs: list[dict]) -> str:
    """herbs: [{name, taste, function_text, indication, text}]，按检索排名排序。"""
    blocks = []
    for i, h in enumerate(herbs):
        lines = [f"〔{NUMS[i]}〕药名：{h['name']}"]
        for label, key in (("性味", "taste"), ("功能", "function_text"), ("主治", "indication")):
            if h.get(key):
                lines.append(f"{label}：{h[key]}")
        body = (h.get("text") or "").strip()
        if body:
            lines.append(f"原文摘录：{body[:900]}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _messages(query: str, herbs: list[dict]) -> list[dict]:
    context = build_context(herbs) if herbs else "（无检索结果）"
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"【检索资料】\n{context}\n\n【问题】{query}"},
    ]


def generate_answer(query: str, herbs: list[dict]) -> str:
    return chat(_messages(query, herbs), temperature=0.3, max_tokens=1200).strip()


def stream_answer(query: str, herbs: list[dict]):
    yield from chat_stream(_messages(query, herbs), temperature=0.3, max_tokens=1200)
