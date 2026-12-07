FROM python:3.12.16-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Git is needed to read commit history. The repository folder is mounted read-only and is
# owned by the host user, so Git must be told it is safe to read (we never write to it).
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && git config --system --add safe.directory '*'

WORKDIR /app
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app ./backend/app
COPY backend/alembic ./backend/alembic
COPY backend/alembic.ini ./backend/alembic.ini
COPY frontend ./frontend

RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/data/models /app/data/repos \
    && chown -R appuser:appuser /app
USER appuser
WORKDIR /app/backend
ENV PYTHONPATH=/app/backend

EXPOSE 8000
# --proxy-headers: trust Caddy's X-Forwarded-* so rate limits and the audit log see real client
# addresses. Safe because port 8000 is not published to the host (see compose.yml).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*"]
