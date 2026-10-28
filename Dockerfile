# ── Stage 1: Build Frontend SPA (React 18 + TypeScript + Vite) ──────────────
FROM node:22-slim AS frontend-builder

WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
ARG VITE_API_BASE_URL=""
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
RUN npm run build

# ── Stage 2: Production Backend + Unified Static SPA Server ─────────────────
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TMU_CAT_APP_ROOT=/app

WORKDIR /app

# Copy backend package & migrations
COPY backend/pyproject.toml backend/alembic.ini ./backend/
COPY backend/app ./backend/app
COPY backend/migrations ./backend/migrations

RUN pip install --upgrade pip setuptools wheel && \
    pip install ./backend

# Copy compiled frontend SPA so FastAPI serves both /api/v1/* and /* on one port
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

# Copy startup entrypoint
COPY scripts/render_start.sh ./scripts/render_start.sh
RUN chmod +x ./scripts/render_start.sh && \
    mkdir -p /app/data/runtime

EXPOSE 8000

CMD ["/app/scripts/render_start.sh"]
