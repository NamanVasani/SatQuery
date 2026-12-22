#!/bin/bash
# Starts the three processes of the container (Hugging Face Space or Google
# Cloud Run). Only nginx listens on the public port: $PORT if the host sets it
# (Cloud Run: 8080), otherwise 7860 (Hugging Face). The API and the website stay
# on the container's loopback.
set -e
PORT="${PORT:-7860}"
mkdir -p /tmp/nginx /tmp/satquery-data
PY=/opt/venv/bin/python

# Cloud Run: all secrets arrive as ONE mounted file (KEY='value' lines, Secret
# Manager secret "satquery-env"). Turn them into environment variables here;
# nothing is printed.
if [ -n "${SATQUERY_ENV_FILE:-}" ] && [ -f "$SATQUERY_ENV_FILE" ]; then
  eval "$("$PY" -c '
import shlex, sys
from dotenv import dotenv_values
for k, v in dotenv_values(sys.argv[1]).items():
    if v is not None and k.isidentifier():
        print(f"export {k}={shlex.quote(v)}")
' "$SATQUERY_ENV_FILE")"
fi

# Demo mode unless a database is configured (secret DATABASE_URL).
# An explicit SATQUERY_DEMO variable always wins.
if [ -z "${SATQUERY_DEMO:-}" ]; then
  if [ -n "${DATABASE_URL:-}" ]; then SATQUERY_DEMO=0; else SATQUERY_DEMO=1; fi
fi
export SATQUERY_DEMO
echo "SatQuery mode: $([ "$SATQUERY_DEMO" = 1 ] && echo 'demo (no database)' || echo 'full app (Postgres)')"

# Many reader threads: without a cap glibc keeps a memory arena per thread and the API grew
# until the small live machine ran out of memory (22 Dec).
export MALLOC_ARENA_MAX="${MALLOC_ARENA_MAX:-2}"

cd /app/backend
"$PY" -m uvicorn app.main:app --host 127.0.0.1 --port 8004 --no-proxy-headers --timeout-graceful-shutdown 15 &

cd /app
/opt/wrangler/node_modules/.bin/wrangler dev --config dist/server/wrangler.json \
  --ip 127.0.0.1 --port 3000 --log-level warn --show-interactive-dev-session=false &

# Open the public port only when the API and the website answer, so the first
# visitor after a cold start waits a few seconds instead of getting an error page.
"$PY" - <<'PY' || echo "Still starting after 90 s; opening the port anyway."
import socket, time
end = time.time() + 90
for port in (8004, 3000):
    while True:
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            break
        except OSError:
            if time.time() > end:
                raise SystemExit(1)
            time.sleep(0.3)
PY

sed "s/listen 7860;/listen ${PORT};/" /app/nginx.conf > /tmp/nginx/nginx.conf
echo "Listening on port $PORT"
nginx -c /tmp/nginx/nginx.conf -g 'daemon off;' &

# If any of the three stops (for example the API killed for using too much
# memory), stop the whole container so the host starts a fresh one, instead of
# serving a website whose API is gone.
set +e
wait -n
echo "A SatQuery process stopped (exit $?); restarting the container." >&2
exit 1
