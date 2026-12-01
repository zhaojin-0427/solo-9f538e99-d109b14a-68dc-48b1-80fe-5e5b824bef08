FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

EXPOSE 8000

# 两个 worker 足够本应用；求解为纯 CPU 任务。常驻提速数据每个 worker
# 约 0.25 MiB。单请求已降到亚毫秒级，gthread 仅为兼容并发请求。
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "4", "app:create_app()"]
