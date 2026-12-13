# SatQuery AI demo for a Hugging Face Docker Space (free CPU tier).
# Two modes (chosen in start.sh from the Space secrets):
# * no DATABASE_URL secret -> demo mode: replays one recorded real Sentinel run.
# * DATABASE_URL set (Supabase Postgres) -> full app with sign-in; users,
#   sessions and saved reports live in Postgres, because the Space disk is
#   wiped on every restart. Needs the CDSE_* and SATQUERY_ADMIN_* secrets too.
# The 9 trained models ship in the image (ONNX Runtime, LightGBM, scikit-learn on
# CPU). Ollama is not included: AI Query and Ask the Earth fall back to their
# built-in rule-based planner.
# Build context = the folder made by scripts/build_hf_space.sh (Git-tracked
# files plus the model weights, so local key files can never end up in the image).

# ---- Stage 1: build the frontend ------------------------------------------
FROM node:22-bookworm-slim AS web
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# Empty API URL = the browser calls /api on the same origin; nginx forwards it.
ENV NEXT_PUBLIC_API_URL=""
RUN npm run build

# ---- Stage 2: runtime (nginx + Workers runtime + FastAPI) -----------------
FROM node:22-bookworm-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates libgomp1 nginx python3 python3-venv tini \
 && rm -rf /var/lib/apt/lists/*

# HF runs the container as user 1000; the node image already has that user.
ENV HOME=/home/node \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    SATQUERY_RELOAD=0 \
    WRANGLER_SEND_METRICS=false \
    NODE_ENV=production
WORKDIR /app

# Online limits (change them in the Space settings as Variables if needed):
# analyses per person per day (admins unlimited) and total disk for download caches.
ENV USER_DAILY_ANALYSES=30 \
    SATQUERY_CACHE_GB=4

# Backend: everything except torch (only the unused training checkpoint loader
# needs it; the satellite model runs as ONNX) and pytest.
COPY backend/requirements.txt backend/constraints.txt backend/
RUN python3 -m venv /opt/venv \
 && grep -vE '^(torch|pytest)==' backend/requirements.txt > backend/req-space.txt \
 && /opt/venv/bin/pip install -r backend/req-space.txt \
 && rm backend/req-space.txt
COPY backend/app backend/app
COPY backend/demo backend/demo
COPY backend/models backend/models

# Frontend: the built Worker bundle plus only the wrangler CLI to serve it.
COPY --from=web /src/dist /app/dist
RUN npm install --no-audit --no-fund --omit=dev --prefix /opt/wrangler wrangler@4.158.0 \
 && npm cache clean --force

COPY deploy/huggingface/nginx.conf /app/nginx.conf
COPY deploy/huggingface/start.sh /app/start.sh
RUN chmod +x /app/start.sh && chown -R 1000:1000 /app
USER 1000
EXPOSE 7860
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["/app/start.sh"]
