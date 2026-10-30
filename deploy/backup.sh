#!/usr/bin/env bash
# Nightly encrypted, off-site backup of the database and the uploaded photos, with restic.
#
# Run from the repository root on the server (cron, 03:00):
#   deploy/backup.sh
# First time only, create the repository:
#   docker run --rm --env-file deploy/.env.backup restic/restic:0.18.0 init
#
# Settings come from deploy/.env.backup (see deploy/.env.backup.example). Everything is
# encrypted on the server before upload; without RESTIC_PASSWORD the backups are unreadable.
set -euo pipefail
cd "$(dirname "$0")/.."

BACKUP_ENV_FILE=${BACKUP_ENV_FILE:-deploy/.env.backup}
COMPOSE=${COMPOSE:-"docker compose -f deploy/compose.prod.yaml --env-file deploy/.env.prod"}
MEDIA_SOURCE=${MEDIA_SOURCE:-boutique_media}       # Docker volume (or host path) with the photos
RESTIC_IMAGE=${RESTIC_IMAGE:-restic/restic:0.18.0}
RESTIC_DOCKER_ARGS=${RESTIC_DOCKER_ARGS:-}          # e.g. "-v /srv/restic-repo:/repo" for a local repository

# Optional dead man's switch (healthchecks.io or similar): HEALTHCHECK_URL in the env file.
HEALTHCHECK_URL=$(grep -E '^HEALTHCHECK_URL=' "$BACKUP_ENV_FILE" | cut -d= -f2- || true)
ping() { [ -n "$HEALTHCHECK_URL" ] && curl -fsS -m 10 --retry 3 "$HEALTHCHECK_URL$1" >/dev/null || true; }
trap 'ping /fail' ERR

restic() {
  # shellcheck disable=SC2086
  docker run --rm -i --env-file "$BACKUP_ENV_FILE" -v "$MEDIA_SOURCE":/data/media:ro \
    -v restic-cache:/root/.cache/restic $RESTIC_DOCKER_ARGS "$RESTIC_IMAGE" "$@"
}

ping /start

echo "== Database"
$COMPOSE exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom' \
  | restic backup --stdin --stdin-filename boutique.dump --tag db --host boutique

echo "== Photos"
restic backup /data/media --tag media --host boutique

echo "== Retention: 30 daily, 12 monthly"
restic forget --host boutique --keep-daily 30 --keep-monthly 12 --prune

ping ""
echo "Backup OK"
