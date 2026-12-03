FROM node:20-alpine AS dashboard-build

WORKDIR /build/web

COPY web/package.json ./
RUN npm install

COPY web/ ./
RUN npm run build


FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY src/ ./src/

RUN python -m pip install --upgrade pip \
    && python -m pip install .

COPY --from=dashboard-build /build/web/dist ./web/dist

RUN groupadd --system stacksentry \
    && useradd --system --gid stacksentry --home-dir /nonexistent --shell /usr/sbin/nologin stacksentry \
    && mkdir -p /data \
    && chown stacksentry:stacksentry /data

ENV STACKSENTRY_DB=/data/stacksentry.db \
    STACKSENTRY_RUN_SCHEDULER=true \
    STACKSENTRY_DASHBOARD_DIR=/app/web/dist

USER stacksentry

EXPOSE 8000

CMD ["sh", "-c", "exec stacksentry serve --host 0.0.0.0 --port \"${PORT:-8000}\""]
