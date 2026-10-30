#!/usr/bin/env bash
# Prove the latest backup can be restored, without touching the live database.
#
# Restores the latest database dump into a throw-away PostgreSQL container, checks that the
# main tables are there, lists the photos snapshot, then deletes everything it created.
# Run monthly (cron) and before launch:  deploy/restore_test.sh
set -euo pipefail
cd "$(dirname "$0")/.."

BACKUP_ENV_FILE=${BACKUP_ENV_FILE:-deploy/.env.backup}
RESTIC_IMAGE=${RESTIC_IMAGE:-restic/restic:0.18.0}
RESTIC_DOCKER_ARGS=${RESTIC_DOCKER_ARGS:-}
POSTGRES_IMAGE=${POSTGRES_IMAGE:-postgres:17-alpine}
NAME=restore-test-$$

HEALTHCHECK_URL=$(grep -E '^HEALTHCHECK_RESTORE_URL=' "$BACKUP_ENV_FILE" | cut -d= -f2- || true)
ping() { [ -n "$HEALTHCHECK_URL" ] && curl -fsS -m 10 --retry 3 "$HEALTHCHECK_URL$1" >/dev/null || true; }
cleanup() { docker rm -f "$NAME" >/dev/null 2>&1 || true; }
trap 'ping /fail; cleanup' ERR
trap cleanup EXIT

restic() {
  # shellcheck disable=SC2086
  docker run --rm -i --env-file "$BACKUP_ENV_FILE" -v restic-cache:/root/.cache/restic \
    $RESTIC_DOCKER_ARGS "$RESTIC_IMAGE" "$@"
}

echo "== Snapshots"
restic snapshots --host boutique --latest 2

echo "== Restoring the latest database dump into a temporary container"
docker run -d --name "$NAME" -e POSTGRES_PASSWORD=restore -e POSTGRES_DB=restore "$POSTGRES_IMAGE" >/dev/null
for _ in $(seq 1 30); do
  docker exec "$NAME" pg_isready -U postgres -d restore >/dev/null 2>&1 && break
  sleep 1
done
restic dump --host boutique --tag db latest boutique.dump \
  | docker exec -i "$NAME" pg_restore -U postgres -d restore --no-owner --no-privileges

echo "== Checking the restored data"
docker exec "$NAME" psql -U postgres -d restore -v ON_ERROR_STOP=1 -At -c "
  SELECT 'commandes: ' || count(*) FROM orders_order
  UNION ALL SELECT 'produits: ' || count(*) FROM catalog_product
  UNION ALL SELECT 'mouvements de stock: ' || count(*) FROM inventory_stockmovement
  UNION ALL SELECT 'dernière commande: ' || coalesce(max(created_at)::text, 'aucune') FROM orders_order;"

echo "== Photos in the latest media snapshot"
restic ls --host boutique --tag media latest | grep -c '\.webp$' | sed 's/^/fichiers photo: /'

ping ""
echo "Restore test OK"
