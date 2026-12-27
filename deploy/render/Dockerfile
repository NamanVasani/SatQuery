# SatQuery for Render's free plan: 512 MB memory, so ready examples instead of heavy live checks
# (SATQUERY_LIGHT_SERVER=1). Build context = the repository root. Guide: deploy/render/README.md
FROM node:22-bookworm-slim AS web
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# Empty API URL = the browser calls /api on the same address; nginx forwards it.
ENV NEXT_PUBLIC_API_URL=""
RUN npm run build

FROM python:3.11-slim-bookworm AS py
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY backend/requirements.txt backend/constraints.txt /tmp/req/
RUN set -e \
 && python -m venv /opt/venv && cd /tmp/req \
 && grep -vE '^(torch|pytest)==' requirements.txt > run.txt \
 && /opt/venv/bin/pip install --only-binary=:all: -r run.txt \
 && /opt/venv/bin/pip uninstall -y pip \
 && { /opt/venv/bin/python -m compileall -q /opt/venv/lib/python3.11/site-packages || true; }

FROM python:3.11-slim-bookworm
RUN apt-get update \
 && apt-get install -y --no-install-recommends libexpat1 libgomp1 nginx-light tini \
 && rm -rf /var/lib/apt/lists/*
ENV HOME=/tmp PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 NODE_ENV=production PORT=10000 \
    SATQUERY_RELOAD=0 SATQUERY_LIGHT_SERVER=1 USER_DAILY_ANALYSES=30 \
    SATQUERY_CACHE_GB=0.3 NIGHTLIGHTS_CACHE_GB=0.3
WORKDIR /app
COPY --from=web /usr/local/bin/node /usr/local/bin/node
COPY --from=py /opt/venv /opt/venv
COPY backend/ backend/
COPY --from=web /src/dist dist
COPY scripts/cloudflare_stub.mjs deploy/render/web.mjs deploy/render/nginx.conf deploy/render/start.sh ./
# Compiled ahead: a tenth of a processor would need long to do it after every sleep.
RUN (cd backend && SATQUERY_DEMO=1 python -c "import uvicorn, app.main") && rm -rf backend/data \
 && python -m compileall -q backend/app && ln -s /tmp/satquery-data backend/data \
 && chmod +x start.sh && useradd -u 1000 -M -d /tmp app
USER 1000
EXPOSE 10000
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["/app/start.sh"]
