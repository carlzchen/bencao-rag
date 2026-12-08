# -*- coding: utf-8 -*-
"""
应用配置：全部通过环境变量 TCM_* 注入，支持 .env 文件。
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# 仓库根目录 = backend/ 的上一级，保证无论从哪启动数据路径都一致
REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="TCM_",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- MySQL ----
    mysql_host: str = "127.0.0.1"
    mysql_port: int = 3306
    mysql_user: str = "root"
    mysql_password: str = "tcm123456"
    mysql_db: str = "tcm_rag"

    # ---- Milvus ----
    milvus_host: str = "127.0.0.1"
    milvus_port: int = 19540   # 本机若有其他项目占用 19530，改用 19540
    milvus_collection: str = "herb_chunk"

    # ---- Neo4j ----
    neo4j_uri: str = "bolt://127.0.0.1:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "neo4j123456"

    # ---- 模型 ----
    embedding_model: str = "BAAI/bge-m3"          # 稠密 + 稀疏(BGE-M3 lexical)
    rerank_model: str = "BAAI/bge-reranker-v2-m3" # 精排(选做升级为必做演示)
    model_dir: str = ""                           # 非空则从本地目录加载模型
    model_device: str = "cpu"                     # cpu / cuda

    # ---- 切分 ----
    chunk_size: int = 600
    chunk_overlap: int = 80

    # ---- 检索 ----
    dense_top_k: int = 30      # 稠密路候选数
    sparse_top_k: int = 30     # 稀疏路候选数
    rrf_k: int = 60            # RRF 平滑常数 k
    rerank_candidates: int = 20  # 送入精排的候选块数
    top_k: int = 5             # 最终 Top 5

    # ---- 爬虫 ----
    crawl_delay: float = 0.6
    crawl_timeout: int = 20
    crawl_max_pages: int = 2000

    # ---- LLM(生成答案 + RAGAS 评估打分，OpenAI 兼容接口) ----
    llm_api_key: str = ""
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-chat"
    llm_timeout: int = 60

    # ---- Redis(多级缓存 L2) ----
    redis_url: str = "redis://127.0.0.1:6379/0"
    cache_ttl_seconds: int = 3600
    local_cache_maxsize: int = 256

    # ---- Kafka(邮件通知异步化) ----
    kafka_bootstrap: str = "127.0.0.1:9094"
    kafka_topic_email: str = "tcm_email_notify"

    # ---- SMTP(邮件发送；未配置时 mailer 走 dry-run，只记录不真发) ----
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    mail_to: str = ""      # 主送，逗号分隔
    mail_cc: str = ""      # 抄送
    mail_bcc: str = ""     # 密送

    # ---- 邮件落款(示例信息，正式使用请在 .env 中替换) ----
    company_name: str = "本草智库数字中药科技有限公司"
    company_name_en: str = "BenCao ZhiKu Digital TCM Technology Co., Ltd."
    company_dept: str = "数据运营中心"
    company_address: str = "浙江省杭州市西湖区百草路18号本草智库大厦12层"
    company_postcode: str = "310000"
    company_phone: str = "400-000-0000"
    app_base_url: str = "http://localhost:5173"   # 邮件内「查看药材详情」链接的站点地址

    # ---- 鹰眼监控告警(Prometheus + Grafana) ----
    project_name: str = "本草智库 RAG 知识库"
    owner_name: str = "值班负责人"                       # 接口人(责任人)
    owner_email: str = ""                          # 严重/致命告警主送
    manager_name: str = "运维主管"                   # 接口人领导
    manager_email: str = ""                        # 致命告警抄送，升级处理
    grafana_url: str = "http://localhost:3000"
    prometheus_url: str = "http://localhost:9090"
    alertmanager_url: str = "http://localhost:9093"

    # ---- 其他 ----
    cors_origins: str = "*"
    data_dir: str = str(REPO_ROOT / "data")  # raw/markdown/evaluation 根目录(绝对路径)

    @property
    def mysql_url(self) -> str:
        return (
            f"mysql+pymysql://{self.mysql_user}:{self.mysql_password}"
            f"@{self.mysql_host}:{self.mysql_port}/{self.mysql_db}?charset=utf8mb4"
        )

    @property
    def milvus_uri(self) -> str:
        return f"http://{self.milvus_host}:{self.milvus_port}"

    @property
    def model_prefix(self) -> str:
        """本地模型目录存在时优先本地加载。"""
        return self.model_dir if self.model_dir else ""

    @property
    def cors_list(self) -> list[str]:
        if self.cors_origins.strip() == "*":
            return ["*"]
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def raw_dir(self) -> str:
        return os.path.join(self.data_dir, "raw")

    @property
    def markdown_dir(self) -> str:
        return os.path.join(self.data_dir, "markdown")

    @property
    def evaluation_dir(self) -> str:
        return os.path.join(self.data_dir, "evaluation")

    @property
    def media_dir(self) -> str:
        """上传文档中抽取的图片等静态资源，经 /api/media 对外提供。"""
        return os.path.join(self.data_dir, "media")


@lru_cache
def get_settings() -> Settings:
    return Settings()
