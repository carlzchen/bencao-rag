# 后端镜像：与本地同一套依赖，用于服务器部署
FROM python:3.11-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

COPY requirements.txt .
# 先装 CPU 版 torch，避免默认 pip 源拉取体积巨大的 CUDA/GPU 依赖（本项目按 TCM_MODEL_DEVICE=cpu 运行）
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
