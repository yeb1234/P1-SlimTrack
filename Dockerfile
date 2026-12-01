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

# The image is python:3.11-slim: no curl/wget, so the probe uses the stdlib.
# Hits the dependency-free /health endpoint; unhealthy state surfaces in
# `docker ps` and `docker inspect` Health.Status.
HEALTHCHECK --interval=15s --timeout=3s --start-period=15s --retries=5 \
  CMD python -c "import urllib.request,sys; r=urllib.request.urlopen('http://127.0.0.1:8001/health',timeout=2); sys.exit(0 if r.status==200 else 1)"

# WEB_CONCURRENCY defaults to 1: a single process handles ~600 req/s here, which
# is far past what this app needs, and extra workers each carry their own
# connection pool and L1 cache. Raise it when serving real traffic — measured
# near-linear scaling, see docs/qa/PERFORMANCE.md.
# --workers spawns a child even for 1, and that child's stdout is wrapped by
# uvicorn: application log lines written through the wrapper never reached
# `docker logs`. Single-worker deployments therefore run in-process; only a real
# concurrency setting goes through the multiprocess path.
CMD ["sh", "-c", "if [ \"${WEB_CONCURRENCY:-1}\" = \"1\" ]; then exec uvicorn backend.main:app --host 0.0.0.0 --port 8001; else exec uvicorn backend.main:app --host 0.0.0.0 --port 8001 --workers ${WEB_CONCURRENCY}; fi"]
