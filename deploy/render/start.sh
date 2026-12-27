#!/bin/bash
# Starts SatQuery on Render's free plan (512 MB, a tenth of a processor): API, page server, nginx.
# Secrets come from Render's Environment page as normal variables; nothing is printed.
set -e
PORT="${PORT:-10000}"
mkdir -p /tmp/nginx /tmp/satquery-data
export SATQUERY_DEMO="${SATQUERY_DEMO:-0}" MALLOC_ARENA_MAX="${MALLOC_ARENA_MAX:-2}"
if [ -z "${DATABASE_URL:-}" ]; then echo "DATABASE_URL is missing: add it on Render's Environment page." >&2; exit 1; fi

(cd /app/backend && exec /opt/venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8004 --no-proxy-headers --log-level warning --timeout-graceful-shutdown 15) &
(cd /app && exec node --max-old-space-size=96 --import ./cloudflare_stub.mjs web.mjs /app 3000) &

# Open the public port only when both answer (this small processor needs a while after a sleep).
/opt/venv/bin/python -S - <<'PY' || echo "Still starting after 240 s; opening the port anyway."
import socket, time
end = time.time() + 240
for port in (3000, 8004):
    while True:
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            break
        except OSError:
            if time.time() > end:
                raise SystemExit(1)
            time.sleep(0.5)
# Draw one page now, so the first visitor does not wait for it.
import urllib.request
urllib.request.urlopen("http://127.0.0.1:3000/login", timeout=60).read()
PY
sed "s/listen 7860;/listen ${PORT};/" /app/nginx.conf > /tmp/nginx/nginx.conf
echo "SatQuery is open on port $PORT"
nginx -c /tmp/nginx/nginx.conf -g 'daemon off;' &

# If any part stops, stop the container so Render starts a fresh one.
set +e
wait -n
echo "A SatQuery process stopped (exit $?); restarting." >&2
exit 1
