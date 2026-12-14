# SatQuery AI for Google Cloud Run (also runs anywhere Docker runs).
# Same app as deploy/huggingface (website + API + 9 trained CPU models in one
# container, nginx in front), built smaller:
# * runtime base = python:3.11-slim (no npm, no compilers, no apt caches);
# * only the `node` binary and the wrangler CLI are copied in for the website;
# * the Python packages are installed in a separate stage (prebuilt wheels only,
#   no compilers), test folders removed. Build for linux/amd64 (Cloud Run's CPU).
# Cloud Run gives the port in $PORT (8080); start.sh makes nginx listen there.
# Its disk is RAM, so all caches live in /tmp with a small cap (SATQUERY_CACHE_GB).
# Build context = the folder made by scripts/deploy_cloudrun.sh (Git-tracked files
# plus model weights only, so local key files can never end up in the image).

# ---- Stage 1: build the website ------------------------------------------
FROM node:22-bookworm-slim AS web
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# Empty API URL = the browser calls /api on the same origin; nginx forwards it.
ENV NEXT_PUBLIC_API_URL=""
RUN npm run build

# ---- Stage 2: wrangler CLI only (serves the built website) ---------------
FROM node:22-bookworm-slim AS wrangler
RUN npm install --no-audit --no-fund --omit=dev --prefix /opt/wrangler wrangler@4.158.0 \
 && npm cache clean --force \
 && rm -rf /opt/wrangler/node_modules/@img

# ---- Stage 3: Python packages ---------------------------------------------
FROM python:3.11-slim-bookworm AS py
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY backend/requirements.txt backend/constraints.txt /tmp/req/
# Everything except torch (only the unused training checkpoint loader needs it;
# the satellite model runs as ONNX) and pytest.
RUN set -e \
 && python -m venv /opt/venv \
 && grep -vE '^(torch|pytest)==' /tmp/req/requirements.txt > /tmp/req/req-run.txt \
 && cd /tmp/req && /opt/venv/bin/pip install --only-binary=:all: -r req-run.txt \
 && /opt/venv/bin/pip uninstall -y pip \
 && SP=/opt/venv/lib/python3.11/site-packages \
 && rm -rf $SP/sympy $SP/sympy-* $SP/mpmath $SP/mpmath-* $SP/onnxruntime/tools \
 && SP=/opt/venv/lib/python3.11/site-packages \
 && for d in scipy sklearn numpy h5py pandas; do \
      [ -d "$SP/$d" ] && find "$SP/$d" -type d -name tests -prune -exec rm -rf {} +; true; \
    done \
 && find /opt/venv -name '*.pyi' -delete

# ---- Stage 4: runtime ------------------------------------------------------
FROM python:3.11-slim-bookworm
RUN apt-get update \
 && apt-get install -y --no-install-recommends libexpat1 libgomp1 nginx-light tini \
 && rm -rf /var/lib/apt/lists/* /var/log/* /usr/share/doc /usr/share/man

ENV HOME=/tmp \
    PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SATQUERY_RELOAD=0 \
    WRANGLER_SEND_METRICS=false \
    NODE_ENV=production \
    PORT=8080
# Online limits (change with: gcloud run services update satquery --update-env-vars ...).
# Cloud Run's disk is memory: keep the download caches small.
ENV USER_DAILY_ANALYSES=30 \
    SATQUERY_CACHE_GB=0.5 \
    NIGHTLIGHTS_CACHE_GB=0.5
WORKDIR /app

COPY --from=wrangler /usr/local/bin/node /usr/local/bin/node
COPY --from=wrangler /opt/wrangler /opt/wrangler
COPY --from=py /opt/venv /opt/venv
COPY backend/app backend/app
COPY backend/demo backend/demo
COPY backend/models backend/models
COPY --chown=1000:1000 --from=web /src/dist /app/dist
COPY deploy/huggingface/nginx.conf /app/nginx.conf
COPY deploy/huggingface/start.sh /app/start.sh
# backend/data (database file, caches) -> /tmp, the only writable place that is
# wiped on restart anyway. Real data lives in Postgres (DATABASE_URL).
RUN ln -s /tmp/satquery-data /app/backend/data \
 && chmod +x /app/start.sh && chown 1000:1000 /app \
 && useradd -u 1000 -M -d /tmp app
USER 1000
EXPOSE 8080
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["/app/start.sh"]
