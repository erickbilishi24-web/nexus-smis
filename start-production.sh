#!/bin/sh
set -eu

: "${NEXUS_SSO_SECRET:?NEXUS_SSO_SECRET must be configured for production}"

export NEXUS_CBC_SECRET="${NEXUS_SSO_SECRET}"
export PORT_CBC="${NEXUS_CBC_PORT:-5050}"

/opt/venv/bin/gunicorn \
  --workers "${NEXUS_CBC_WORKERS:-2}" \
  --threads "${NEXUS_CBC_THREADS:-4}" \
  --bind "0.0.0.0:${PORT_CBC}" \
  --chdir /app/modules/nexus-cbc \
  --timeout 300 \
  --access-logfile - \
  --error-logfile - \
  wsgi:application &
cbc_pid=$!

cleanup() {
  kill "$cbc_pid" 2>/dev/null || true
  wait "$cbc_pid" 2>/dev/null || true
}
trap cleanup INT TERM EXIT

attempt=0
while :; do
  if ! kill -0 "$cbc_pid" 2>/dev/null; then
    echo "CBC service exited before readiness" >&2
    exit 1
  fi
  if /opt/venv/bin/python -c 'import os, socket; s=socket.create_connection(("127.0.0.1", int(os.environ["PORT_CBC"])), 1); s.close()'; then
    break
  fi
  attempt=$((attempt + 1))
  if [ "$attempt" -ge 120 ]; then
    echo "CBC service did not become ready within 120 seconds" >&2
    exit 1
  fi
  sleep 1
done

exec node dist/index.js
