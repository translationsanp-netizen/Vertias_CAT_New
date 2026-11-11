# ==============================================================================
# TMU CAT Studio — Isolated Headless LibreOffice Visual Rendering Sidecar
# ==============================================================================
# Security & resource boundary (Report §5.6, §18.2, §24.1, §27.2):
# - Separate container from the FastAPI CAT API (never run soffice in API process)
# - Headless `-nogui` LibreOffice packages (no X11 desktop session)
# - Controlled Latin + Arabic/Dari/Pashto + Indic/CJK open-source font inventory
# - Non-root execution (`uid=10001`, `gid=10001`, `/usr/sbin/nologin`)
# - Read-only `/app` code tree; per-job temp dirs isolated under `/tmp`
# - Deploy on an `internal: true` container network with zero outbound internet
# ==============================================================================

FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DEBIAN_FRONTEND=noninteractive \
    SAL_USE_VCLPLUGIN=svp \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    TMU_RENDER_WORK_ROOT=/tmp/tmu_render_jobs

RUN apt-get update && apt-get install -y --no-install-recommends \
      libreoffice-core-nogui \
      libreoffice-writer-nogui \
      libreoffice-calc-nogui \
      libreoffice-impress-nogui \
      fontconfig \
      fonts-dejavu-core \
      fonts-dejavu-extra \
      fonts-liberation2 \
      fonts-crosextra-carlito \
      fonts-crosextra-caladea \
      fonts-freefont-ttf \
      fonts-noto-core \
      fonts-noto-ui-core \
      fonts-hosny-amiri \
      fonts-farsiweb \
      procps \
    && (apt-get install -y --no-install-recommends fonts-vazirmatn || true) \
    && fc-cache -f -v \
    && rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/*

# Create unprivileged non-root worker account with no login shell
RUN groupadd --gid 10001 renderer && \
    useradd --uid 10001 --gid 10001 --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin renderer

WORKDIR /app

COPY sidecar/pyproject.toml ./sidecar/pyproject.toml
COPY sidecar/tmu_render_sidecar ./sidecar/tmu_render_sidecar

# Optional controlled custom font drop-in directory (see docs/phase3-visual-rendering-sidecar.md)
RUN mkdir -p /usr/local/share/fonts/tmu-custom && \
    fc-cache -f && \
    pip install --upgrade pip setuptools wheel && \
    pip install ./sidecar && \
    chmod -R a-w /app && \
    mkdir -p /tmp/tmu_render_jobs && \
    chown 10001:10001 /tmp/tmu_render_jobs && \
    chmod 0700 /tmp/tmu_render_jobs

USER 10001:10001

EXPOSE 8090

HEALTHCHECK --interval=5s --timeout=5s --start-period=10s --retries=12 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8090/health', timeout=4).read()"

CMD ["uvicorn", "tmu_render_sidecar.app:create_sidecar_app", "--factory", "--host", "0.0.0.0", "--port", "8090", "--workers", "1"]
