#!/bin/sh
set -eu

: "${NEXUS_SSO_SECRET:?NEXUS_SSO_SECRET must be configured for production}"

export NEXUS_CBC_SECRET="${NEXUS_SSO_SECRET}"
export PORT_CBC="${NEXUS_CBC_PORT:-5050}"

gunicorn \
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

exec node dist/index.js
