# 本草智库 · 中药材 RAG 知识库与知识图谱

以公开中药材资料为语料的检索增强生成（RAG）系统，完整实现**入库、检索、评估**三条主链路，并扩展 **Neo4j 知识图谱多跳查询**、**Kafka 异步通知**、**多级缓存**与 **Prometheus 监控告警**。

## 架构

```
采集（网页 / PDF / Word）
  └─ LangGraph 入库图：类型判断 → 条件路由解析 → 转 Markdown → 字段抽取 → 切分
        └─ BGE-M3 稠密 + 稀疏向量 ─┬─ Milvus（文本块、向量）
                                   └─ MySQL（药材记录、图片）   PENDING → COMMITTED 两阶段写入
查询：稠密 + 稀疏混合检索 → RRF 粗排 → bge-reranker 精排 → Top5 药材与图片 → 大模型整理答复（带出处编号）
扩展：Neo4j（药材—功效—别名）多跳查询 · Kafka 异步邮件 · 本地 + Redis 两级缓存 · Prometheus 告警
```

## 设计要点

- **双库一致性**：先写 MySQL（PENDING），向量入 Milvus 成功后再置为 COMMITTED；同名药材重复入库按更新处理，替换向量、记录与图片。
- **条件路由入库**：LangGraph 按 HTML / PDF / DOCX 分支解析，抽取文内图片，按规范药名识别药材。
- **混合检索**：BGE-M3 同时产出稠密与稀疏向量，RRF 融合后交叉编码精排；精排可开关，便于做方案对比。
- **评估**：Hit Rate、Recall@K、nDCG@K，粗排与精排两组方案对比（`backend/app/evaluation/`，样例评测集见 `data/evaluation/`）。
- **知识图谱**：由已提交记录生成药材、功效、别名节点，以「药材 → 功效 ← 药材」路径回答「两味药有哪些共同功效」类问题；无路径时明确告知，不编造。
- **异步与缓存**：入库成功事件经 Kafka（KRaft）投递，独立消费者进程发送通知邮件；检索结果本地缓存 + Redis 两级缓存，命中约 0.17 ms。
- **可观测性**：后端暴露 `/api/metrics`；Prometheus + Alertmanager + Grafana + kafka-exporter；告警邮件定位异常抛出的文件、方法与行号，按严重程度主送负责人或升级抄送主管。

## 规模（本地实测）

502 味药材、1,019 张图片；12 个容器服务、17 个后端接口、7 个前端页面（检索、入库、评估、图谱、图鉴、消息队列与缓存面板、监控）。

## 运行

```bash
cp .env.example .env            # 填写大模型 API Key；SMTP 未配置时邮件走 dry-run
docker compose up -d            # MySQL / Milvus / MinIO / Redis / Kafka / 监控 / 后端 / 前端
# 入库：前端「入库」页上传 PDF / Word，或 backend/scripts/ingest_from_files.py 批量导入
```

> 仓库不包含任何第三方语料与图片，需自行准备资料后入库。

## 技术栈

LangGraph · BGE-M3 · Milvus · bge-reranker-v2-m3 · MySQL · Neo4j · Kafka · Redis · Prometheus · Alertmanager · Grafana · FastAPI · Vue 3 · Docker Compose · DeepSeek
