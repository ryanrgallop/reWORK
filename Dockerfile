FROM node:22-alpine AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    REWORK_HOST=0.0.0.0 \
    REWORK_PORT=8788 \
    REWORK_DATABASE_URL=sqlite:////data/rework.db

WORKDIR /app
RUN addgroup --system rework && adduser --system --ingroup rework rework \
    && mkdir -p /data && chown rework:rework /data

COPY pyproject.toml LICENSE README.md alembic.ini ./
COPY rework ./rework
COPY --from=frontend /build/rework/static ./rework/static

RUN pip install --no-cache-dir ".[postgres]" \
    && chown -R rework:rework /app

USER rework
VOLUME ["/data"]
EXPOSE 8788 8789

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8788/api/health', timeout=3)"

ENTRYPOINT ["rework"]
CMD ["serve"]
