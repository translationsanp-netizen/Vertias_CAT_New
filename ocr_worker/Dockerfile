# ==============================================================================
# TMU CAT Studio — Isolated Non-Root Tesseract OCR Worker (Post-v1 Phase 4)
# ==============================================================================
# Security & resource boundary (Report §10.2–10.3, §24.1):
# - Strictly isolated from the 512 MiB FastAPI web/API container
# - Installs Tesseract 5 CLI + verified language packs:
#     * `eng` (English)
#     * `fas` (Persian / Dari script coverage)
#     * `pus` (Pashto)
#     * `ara` (Arabic)
# - Runs as unprivileged `10002:10002` with read-only `/app` and `/tmp` scratch
# - Deployed on an `internal: true` container network with zero outbound internet
# ==============================================================================

FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DEBIAN_FRONTEND=noninteractive \
    OMP_THREAD_LIMIT=1 \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    TMU_OCR_WORK_ROOT=/tmp/tmu_ocr_jobs

RUN apt-get update && apt-get install -y --no-install-recommends \
      tesseract-ocr \
      tesseract-ocr-eng \
      tesseract-ocr-fas \
      tesseract-ocr-pus \
      tesseract-ocr-ara \
      tesseract-ocr-osd \
    && rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/*

RUN groupadd --gid 10002 ocrworker && \
    useradd --uid 10002 --gid 10002 --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin ocrworker

WORKDIR /app

COPY ocr_worker/pyproject.toml ./ocr_worker/pyproject.toml
COPY ocr_worker/tmu_ocr_worker ./ocr_worker/tmu_ocr_worker

RUN pip install --upgrade pip setuptools wheel && \
    pip install ./ocr_worker && \
    chmod -R a-w /app && \
    mkdir -p /tmp/tmu_ocr_jobs && \
    chown 10002:10002 /tmp/tmu_ocr_jobs && \
    chmod 0700 /tmp/tmu_ocr_jobs

USER 10002:10002

EXPOSE 8095

HEALTHCHECK --interval=5s --timeout=5s --start-period=8s --retries=10 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8095/health', timeout=4).read()"

CMD ["uvicorn", "tmu_ocr_worker.app:create_ocr_worker_app", "--factory", "--host", "0.0.0.0", "--port", "8095", "--workers", "1"]
