# Free demo deployment: Render + Neon + Cloudinary

| Piece | Service (free tier) | Notes |
|---|---|---|
| Web app (Docker) | Render | Sleeps after 15 min without visits; the first visit then takes ~1 min |
| PostgreSQL | Neon | Suspends when idle, wakes on the first query |
| Product photos | Cloudinary | Stored unchanged (already WebP, metadata stripped), served by its CDN |
| Scheduled jobs | GitHub Actions | `.github/workflows/scheduled-jobs.yml` |

This is for a demo. For real customers, use the VPS setup (`docs/runbook.md`) or a paid plan.

## 0. Before you start

- Keep the GitHub repository **private** (Settings › General › Danger zone › Change visibility).
- Commit and push everything: `render.yaml`, `deploy/`, `.github/workflows/`.
- Generate two random values and keep them in your password manager (not in the repo):
  ```bash
  uv run python -c "import secrets; print(secrets.token_urlsafe(50))"   # DJANGO_SECRET_KEY
  uv run python -c "import secrets; print(secrets.token_hex(6) + '-admin/')"   # DJANGO_ADMIN_URL
  ```

## 1. Neon (database)

1. console.neon.tech › New project. Postgres 17, region **AWS Europe Central (Frankfurt)**.
2. Dashboard › Connect: turn **Connection pooling off** and copy the connection string. It looks
   like `postgresql://USER:PASSWORD@ep-xxx.eu-central-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require`.
   This is your `DATABASE_URL`. Keep `sslmode=require`.
3. Nothing else: the first deploy runs the migrations, including the `pg_trgm` and `unaccent`
   extensions (Neon allows both).

## 2. Cloudinary (photos)

1. cloudinary.com › sign up (free).
2. Dashboard › **API environment variable**: copy `cloudinary://API_KEY:API_SECRET@CLOUD_NAME`.
   This is your `CLOUDINARY_URL`.
3. Settings › Security: tick **Strict transformations** (nobody can make Cloudinary resize your
   images on demand at your quota's expense). The site never asks for transformations.

## 3. Render (web app)

1. dashboard.render.com › sign in with GitHub › **New › Blueprint** › pick the repository.
   Render reads `render.yaml` and creates the `boutique` web service (Docker, free, Frankfurt).
2. It asks for the values marked `sync: false`:

   | Variable | Value |
   |---|---|
   | `DJANGO_SECRET_KEY` | the random value from step 0 |
   | `DATABASE_URL` | Neon connection string |
   | `CLOUDINARY_URL` | Cloudinary variable |
   | `DJANGO_ALLOWED_HOSTS` | `boutique-xxxx.onrender.com` (your service URL, without https://) |
   | `DJANGO_ADMIN_URL` | the random admin path from step 0, ending with `/` |
   | `SHOP_*` | demo shop details (any non-bracketed text; they appear on legal pages) |

   The URL is `https://<service name>.onrender.com` (shown at the top of the service page). If
   it differs from your guess, correct `DJANGO_ALLOWED_HOSTS` under Environment; it redeploys.
   Never use `*`.
3. Apply. The first build takes 5–10 min. Logs should end with Gunicorn listening.
4. Open `https://<your-service>.onrender.com/healthz`: `ok`. Then the shop home page.

## 4. First manager account

Render's free plan has no shell, so create the owner account from your computer, against Neon:

```powershell
$env:DATABASE_URL = "<Neon connection string>"
uv run python manage.py createsuperuser
Remove-Item Env:DATABASE_URL
```

Then open `https://<your-service>.onrender.com/gestion/`, sign in and scan the 2FA QR code.
Save the 10 backup codes. Create other demo managers from *Équipe*.

Set up the demo data from the dashboard: *Livraison* (enable some wilayas with fees),
categories, products with photos (they go to Cloudinary), stock.

## 5. Check the client IP

Sign in to the dashboard, then open *Journal* (audit log): the sign-in line shows an IP.
Compare it with your real IP (search "what is my ip"). If it shows a different address
(Render's or Cloudflare's), set `TRUSTED_PROXY_COUNT` to `2` in Render › Environment, redeploy,
and check again. This matters: the login lockout and the order limits use this IP.

## 6. Scheduled jobs (GitHub Actions)

GitHub › repository › Settings › Secrets and variables › Actions:

- **Secrets**: `DJANGO_SECRET_KEY` (same value as on Render), `DATABASE_URL` (Neon).
- **Variables**: `SCHEDULED_JOBS_ENABLED` = `true`.

Actions tab › *Scheduled jobs* › Run workflow › pick `rollup_analytics` to test it once.
After that it runs by itself: order expiry hourly, analytics totals and data retention nightly.
GitHub pauses scheduled workflows after 60 days without commits; push something or re-enable it.

## 7. Security checklist for the demo

- [ ] Repository private, no `.env` committed (`git ls-files | grep env` shows only `.env.example`).
- [ ] `DEBUG` off (it is, in `config.settings.prod`): a wrong URL shows the plain 404 page.
- [ ] HTTPS only: `http://` redirects to `https://`.
- [ ] Headers: securityheaders.com on your URL gives A or better.
- [ ] `/gestion/` asks for a 2FA code; 5 wrong passwords lock the account for 1 h.
- [ ] `/admin/` is a 404; the admin only exists at your random path.
- [ ] Neon, Cloudinary, Render, GitHub accounts all have 2FA on.
- [ ] Only demo data: no real customer names or phone numbers.
- [ ] Later, when stable: raise `DJANGO_HSTS_SECONDS` to `31536000`.

## Backups

Neon's free plan keeps a short history (restore to a point in the last hours, Branches ›
Restore). For a demo this is enough. Photos on Cloudinary are not backed up.

## Updating

Push to the main branch: Render rebuilds and redeploys automatically; migrations run on start.
