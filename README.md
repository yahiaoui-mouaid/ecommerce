# Boutique — e-commerce à paiement à la livraison

Django 5.2 LTS · PostgreSQL 17 · Tailwind CSS 4 · HTMX · Alpine.js (CSP build) · Docker Compose + Caddy.

Customers order without an account and pay the courier on delivery. Managers sign in to a
protected dashboard. See the design canvas and the architecture notes for the full plan.

## Local development

Requirements: Python 3.13 with [uv](https://docs.astral.sh/uv/), Node 24, Docker Desktop.

```bash
cp .env.example .env            # then set DJANGO_SECRET_KEY to a random value
docker compose up -d --wait db  # PostgreSQL on 127.0.0.1:5433
uv sync
npm ci
npm run build                   # or `npm run dev` to rebuild CSS on change
uv run python manage.py migrate
uv run python manage.py createsuperuser
uv run python manage.py runserver
```

- Shop: http://127.0.0.1:8000/ (French) and http://127.0.0.1:8000/ar/ (Arabic, right to left)
- Emergency admin: http://127.0.0.1:8000/gestion-admin/ (path set by `DJANGO_ADMIN_URL`)

### Checks

```bash
uv run pytest
uv run ruff format . && uv run ruff check .
```

### Translations

Strings live in `locale/ar/LC_MESSAGES/django.po`. Compile them after editing:

```bash
uvx --from babel pybabel compile -d locale -D django
```

`manage.py makemessages` / `compilemessages` need GNU gettext, which CI and the Docker image
install. On Windows, use the command above or install gettext separately.

### Wilayas and communes

The 58 wilayas are created by a migration, with delivery switched off. For each wilaya you
deliver to, set the home and stop-desk fees and tick "livrable" in the admin.

Communes are imported from a UTF-8 CSV with the columns `wilaya_code,name_fr,name_ar`:

```bash
uv run python manage.py import_communes path/to/communes.csv
```

## Project layout

| Path | Contents |
|---|---|
| `config/settings/` | `base.py` (shared), `dev.py`, `test.py`, `prod.py` |
| `apps/core` | Home page, health check (`/healthz`), log filter that masks phone numbers |
| `apps/accounts` | Manager user model (no customer accounts) |
| `apps/locations` | Wilayas, communes, delivery fees |
| `apps/catalog`, `inventory`, `orders`, `finance`, `analytics`, `dashboard`, `audit` | Filled in by later phases |
| `templates/` | Base layout (FR/AR), pages, error pages |
| `frontend/app.css` | Tailwind source with the design tokens |
| `scripts/vendor.mjs` | Copies HTMX, Alpine and fonts into `static/vendor` (self-hosted, no CDN) |
| `deploy/` | Dockerfile, production Compose file, Caddyfile, Gunicorn config |

## Production (single VPS)

```bash
cp deploy/.env.prod.example deploy/.env.prod   # fill in, then: chmod 600 deploy/.env.prod
docker compose -f deploy/compose.prod.yaml --env-file deploy/.env.prod up -d --build
docker compose -f deploy/compose.prod.yaml --env-file deploy/.env.prod exec web python manage.py createsuperuser
```

Caddy obtains the HTTPS certificate automatically for `SITE_DOMAIN`. The web container runs
migrations and `collectstatic` on start. PostgreSQL is not exposed outside the Docker network.
Backups, monitoring and two-factor login are later roadmap phases and are required before launch.
