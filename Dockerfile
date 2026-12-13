# hugging-raid image: one process, one port, nothing downloaded at run time.
# The two base images are the same variables the Makefile passes as --build-arg;
# keep the defaults here equal to the defaults there.
ARG NODE_IMAGE=node:24-alpine
ARG PYTHON_IMAGE=python:3.12-slim-trixie

# --- Frontend: npm ci (the lockfile is the whole point), then the production build.
FROM ${NODE_IMAGE} AS frontend-build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# --- Backend: a virtual environment with the locked runtime dependencies, then the
# package itself, --no-deps so requirements.txt stays the only source of versions.
FROM ${PYTHON_IMAGE} AS backend-build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1
COPY backend/requirements.txt /tmp/requirements.txt
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt
COPY backend /tmp/backend
RUN /opt/venv/bin/pip install --no-cache-dir --no-deps /tmp/backend

# --- Runtime: the venv, the built frontend, empty /models and /config.
# No USER here on purpose: the container starts as root, and the entrypoint drops
# to PUID:PGID (see backend/src/hugging_raid/entrypoint.py). No gosu, no su-exec:
# the entrypoint is a plain os.exec, so the application stays PID 1.
FROM ${PYTHON_IMAGE} AS runtime
LABEL org.opencontainers.image.title="Hugging Raid" \
      org.opencontainers.image.description="Keeps an archival copy of Hugging Face models on local disk with a small web UI." \
      org.opencontainers.image.source="https://github.com/glitchrook/hugging-raid" \
      org.opencontainers.image.licenses="MIT"
# D12: HF_HOME keeps the library's Xet scratch under /config, never /models; the token comes from HF_TOKEN and is never written to disk.
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    HFRAID_STATIC_DIR=/app/frontend \
    HF_HOME=/config/hf
COPY --from=backend-build /opt/venv /opt/venv
COPY --from=frontend-build /app/dist /app/frontend
RUN mkdir -p /models /config
EXPOSE 8080
# The slim image has no curl and no wget; the healthcheck uses what is there.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=3)"]
ENTRYPOINT ["python", "-m", "hugging_raid.entrypoint"]
# No CMD on purpose: with no arguments the entrypoint starts uvicorn itself, and
# any argument after the image name replaces that command (docker compose run --
# rm hugging-raid sh gives a shell as PUID:PGID).
