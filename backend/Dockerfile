# Dashboard UI: built here, served by the API. Node stays out of the final image.
# Base images are pinned by digest (tag kept for reading); Dependabot proposes updates. Multi-arch indexes.
FROM node:26-slim@sha256:0266f6c9d930c7e62881a56f737231ea23fc02b0e96703da0784a09032f71389 AS web
WORKDIR /web
COPY --from=frontend package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY --from=frontend . .
RUN npm run build

FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e

# The release workflow adds source, version and revision labels.
LABEL org.opencontainers.image.title="ArthaScope" \
      org.opencontainers.image.description="Personal finance and investments dashboard (self-hosted)" \
      org.opencontainers.image.licenses="MIT"

# Debian security fixes newer than the pinned base image, and no pip / setuptools: the app runs from its own venv
# and never installs packages at run time, while pip's bundled copies of urllib3 and msgpack are scanner findings.
RUN apt-get update \
    && apt-get -y --no-install-recommends upgrade \
    && rm -rf /var/lib/apt/lists/*
RUN python -m pip uninstall -y pip setuptools wheel

COPY --from=ghcr.io/astral-sh/uv:0.11@sha256:77280f2f771df71f90786c314fe1bbc1e023feac652969bbf139c280babf2eb7 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
WORKDIR /app

# Dependencies first, so code changes don't reinstall them. The app itself is not a package (no build system),
# so there is nothing more to install once its code is copied.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app
COPY --from=web /web/dist ./web

RUN useradd --system --uid 10001 arthascope \
    && mkdir -p /backups/pending /backups/restore \
    && chown -R arthascope /backups
USER arthascope
ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000
# The API's answer includes a database check (/api/health). The worker and migrate services override this in
# docker-compose.yml. No curl in the image, hence Python.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"]
# One API process: the Google sign-in state is kept in memory (gmail/oauth.py), so don't add `--workers`.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
