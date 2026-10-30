# Runbook — operating and recovering the shop

Keep a printed copy of this page with the offline secrets (see "Secrets").

## Where things are

| What | Where |
|---|---|
| Server | One VPS, repository checked out in `/srv/boutique` |
| Running services | `docker compose -f deploy/compose.prod.yaml --env-file deploy/.env.prod ps` (db, web, caddy) |
| App settings and secrets | `deploy/.env.prod` (mode 600) |
| Backup settings | `deploy/.env.backup` (mode 600) |
| Backups | Off-site S3 bucket, encrypted with restic |
| Uptime and job alerts | Uptime monitor on `https://<domain>/healthz`, healthchecks for backup, restore test, disk |
| Errors | Sentry/GlitchTip project (if `SENTRY_DSN` is set) |

In the commands below, `dc` means:

```bash
alias dc='docker compose -f deploy/compose.prod.yaml --env-file deploy/.env.prod'
```

## Secrets (keep an offline copy)

- `deploy/.env.prod` and `deploy/.env.backup` (whole files)
- `RESTIC_PASSWORD`: **without it the backups cannot be read by anyone**
- Domain registrar, VPS provider, backup bucket and monitoring logins
- Owner's dashboard backup codes

## Scheduled jobs (server crontab)

```text
DC=docker compose -f deploy/compose.prod.yaml --env-file deploy/.env.prod
0 * * * *  cd /srv/boutique && $DC exec -T web python manage.py expire_unconfirmed_orders
15 2 * * * cd /srv/boutique && $DC exec -T web python manage.py rollup_analytics
30 3 * * * cd /srv/boutique && $DC exec -T web python manage.py purge_personal_data
0 8 * * *  cd /srv/boutique && $DC exec -T web python manage.py send_low_stock_digest
0 3 * * *  cd /srv/boutique && deploy/backup.sh >> /var/log/boutique-backup.log 2>&1
0 5 1 * *  cd /srv/boutique && deploy/restore_test.sh >> /var/log/boutique-restore.log 2>&1
15 * * * * cd /srv/boutique && deploy/disk_check.sh >/dev/null
```

## Deploying an update

```bash
cd /srv/boutique
git pull
dc build web
dc up -d          # migrations and collectstatic run when the web container starts
curl -fsS https://<domain>/healthz
```

Before a big update, run `deploy/backup.sh` by hand. To roll back code: `git checkout <previous
commit>` and repeat. A migration that already ran is not undone by this: restore the database
from the backup taken just before (see below) if the old code cannot work with the new schema.

## Monthly maintenance

- Update dependencies on a development machine: `uv lock --upgrade`, `npm update`, run the tests,
  `uvx pip-audit`, deploy. Apply Django security releases as soon as they are announced.
- Rebuild the images to pick up OS fixes: `dc build --pull web && dc pull && dc up -d`.
- Check the restore test result and the backup alerts.
- Look at the audit log (*Gestion › Journal*) for unexpected sign-ins or exports.

## Full recovery on a new server

1. Create a VPS, install Docker, clone the repository into `/srv/boutique`.
2. Put back `deploy/.env.prod` and `deploy/.env.backup` from the offline copy (`chmod 600`).
3. Start only the database and restore it:

   ```bash
   dc up -d db
   docker run --rm --env-file deploy/.env.backup restic/restic:0.18.0 \
     dump --host boutique --tag db latest boutique.dump \
     | dc exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner'
   ```

4. Restore the photos into the media volume:

   ```bash
   docker run --rm --env-file deploy/.env.backup -v boutique_media:/data/media \
     restic/restic:0.18.0 restore --host boutique --tag media latest --target /
   ```

5. Start everything: `dc up -d --build`. Point the domain's DNS to the new server; Caddy gets a new
   certificate automatically.
6. Check: `/healthz`, the shop, a dashboard sign-in, the last orders, a product photo.
7. Re-create the crontab.

Expected data loss: orders since the last nightly backup. Call those customers from the order
notification emails if needed.

## Incidents

**Site down.** `dc ps` then `dc logs --tail 100 web`. Restart with `dc up -d`. If the disk is full:
`df -h`, `docker system prune` (never `docker volume prune`).

**A manager lost their phone.** The owner opens *Équipe › the person › Réinitialiser*. If the only
owner lost theirs, sign in with a backup code; if none is left:

```bash
dc exec web python manage.py shell -c "from django_otp.plugins.otp_totp.models import TOTPDevice as T; T.objects.filter(user__username='OWNER').delete()"
```

**Suspected intrusion or leaked password.**
1. Change the passwords of all managers; reset everyone's 2FA from *Équipe*.
2. Generate a new `DJANGO_SECRET_KEY` in `deploy/.env.prod` and `dc up -d` (signs everyone out).
3. Review *Gestion › Journal*: sign-ins, exports, team changes.
4. If customer data may have leaked, take legal advice on notifying the ANPDP and customers.

**A customer asks about their data.** See what we hold, then erase if asked (open orders are kept
until delivered or cancelled):

```bash
dc exec web python manage.py anonymize_customer 0661234567
dc exec web python manage.py anonymize_customer 0661234567 --erase
```
