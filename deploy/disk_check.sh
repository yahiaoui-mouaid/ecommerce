#!/usr/bin/env bash
# Alert when the server disk is filling up (a full disk stops the database and uploads).
# Run hourly from cron. Pings HEALTHCHECK_DISK_URL/fail above the threshold.
set -euo pipefail
cd "$(dirname "$0")/.."

THRESHOLD=${THRESHOLD:-85}
BACKUP_ENV_FILE=${BACKUP_ENV_FILE:-deploy/.env.backup}
URL=$(grep -E '^HEALTHCHECK_DISK_URL=' "$BACKUP_ENV_FILE" 2>/dev/null | cut -d= -f2- || true)

used=$(df --output=pcent / | tail -1 | tr -dc '0-9')
docker_dir=$(docker info --format '{{.DockerRootDir}}' 2>/dev/null || echo /)
docker_used=$(df --output=pcent "$docker_dir" | tail -1 | tr -dc '0-9')
worst=$(( used > docker_used ? used : docker_used ))

if [ "$worst" -ge "$THRESHOLD" ]; then
  echo "Disque utilisé à ${worst}% (seuil ${THRESHOLD}%)" >&2
  [ -n "$URL" ] && curl -fsS -m 10 --data-raw "disk ${worst}%" "$URL/fail" >/dev/null || true
  exit 1
fi
[ -n "$URL" ] && curl -fsS -m 10 "$URL" >/dev/null || true
echo "Disque OK (${worst}%)"
