# The Daily Archive - backend (FastAPI + SQLite). Build context: ./backend
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

# Unprivileged user; /data (database) and /logs are the only writable locations.
RUN useradd --system --uid 10001 --create-home app && mkdir -p /data /logs && chown app:app /data /logs

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY scripts ./scripts

USER app
ENV DATABASE_URL=sqlite:////data/newspaper.db \
    LOG_DIR=/logs
VOLUME ["/data", "/logs"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=6s --start-period=60s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=5).status == 200 else 1)"

# ONE worker on purpose: the scheduler runs in-process and SQLite is a single-writer database.
# (A DB lease still prevents duplicate sync jobs if you ever run more.)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", \
     "--proxy-headers", "--forwarded-allow-ips", "*", "--timeout-graceful-shutdown", "20"]
