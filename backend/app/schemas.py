# -*- coding: utf-8 -*-
"""API 请求/响应模型"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, description="自然语言问题，例如：哪些中药可以除痰火？")
    enable_rerank: bool = False
    top_k: Optional[int] = Field(default=None, ge=1, le=20)


class IngestionRequest(BaseModel):
    source_type: str = Field(..., description="html | pdf | docx")
    source_ref: str = Field(..., description="URL 或本地服务器文件路径")


class CrawlRequest(BaseModel):
    url: Optional[str] = Field(default=None, description="只爬取并入库该详情页")
    limit: Optional[int] = Field(default=None, ge=1, le=2000)


class EvaluationRequest(BaseModel):
    dataset: Optional[str] = Field(default=None, description="评估集文件名，默认 sample_eval.json")
    top_k: int = Field(default=5, ge=1, le=20)


class GraphQueryRequest(BaseModel):
    herb_a: str
    herb_b: str


class AnswerRequest(BaseModel):
    query: str = Field(..., min_length=1)
    herb_ids: list[str] = Field(default_factory=list, max_length=10, description="检索结果中的药材 id(字符串)")
    fresh: bool = Field(default=False, description="跳过缓存重新生成")
