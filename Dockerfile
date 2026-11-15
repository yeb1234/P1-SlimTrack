FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY backend/requirements.txt /app/backend/requirements.txt
# Use a domestic PyPI mirror for faster, more reliable builds in CN regions.
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple \
    -r /app/backend/requirements.txt

COPY . /app

EXPOSE 8001

# WEB_CONCURRENCY defaults to 1: a single process handles ~600 req/s here, which
# is far past what this app needs, and extra workers each carry their own
# connection pool and L1 cache. Raise it when serving real traffic — measured
# near-linear scaling, see docs/PERFORMANCE.md.
CMD ["sh", "-c", "exec uvicorn backend.main:app --host 0.0.0.0 --port 8001 --workers ${WEB_CONCURRENCY:-1}"]
