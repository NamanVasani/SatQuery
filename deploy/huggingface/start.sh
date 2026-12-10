#!/bin/sh
# Starts the three processes of the Space. Only nginx listens on the
# Space port (7860); the API and the frontend stay on the container's loopback.
set -e
mkdir -p /tmp/nginx

# Demo mode unless a database is configured (Space secret DATABASE_URL).
# An explicit SATQUERY_DEMO variable always wins.
if [ -z "${SATQUERY_DEMO:-}" ]; then
  if [ -n "${DATABASE_URL:-}" ]; then SATQUERY_DEMO=0; else SATQUERY_DEMO=1; fi
fi
export SATQUERY_DEMO
echo "SatQuery mode: $([ "$SATQUERY_DEMO" = 1 ] && echo 'demo (no database)' || echo 'full app (Postgres)')"

cd /app/backend
/opt/venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8004 --timeout-graceful-shutdown 15 &

cd /app
/opt/wrangler/node_modules/.bin/wrangler dev --config dist/server/wrangler.json \
  --ip 127.0.0.1 --port 3000 --log-level warn --show-interactive-dev-session=false &

exec nginx -c /app/nginx.conf -g 'daemon off;'
