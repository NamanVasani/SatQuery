#!/bin/sh
# Starts the three processes of the demo Space. Only nginx listens on the
# Space port (7860); the API and the frontend stay on the container's loopback.
set -e
mkdir -p /tmp/nginx

cd /app/backend
/opt/venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8004 --timeout-graceful-shutdown 15 &

cd /app
/opt/wrangler/node_modules/.bin/wrangler dev --config dist/server/wrangler.json \
  --ip 127.0.0.1 --port 3000 --log-level warn --show-interactive-dev-session=false &

exec nginx -c /app/nginx.conf -g 'daemon off;'
