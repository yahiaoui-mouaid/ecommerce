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

### Catalog

Until the manager dashboard arrives (Phase 3), products are managed in the admin:
categories (one level of sub-categories), brands, and products with their variants
(SKU, price, sale price and dates, cost, stock), photos and specifications. A product
can only be published once it has an active variant.

Photos are checked (JPEG/PNG/WebP, 8 MB, 200 px – 40 MP), turned upright, stripped of
all metadata and stored as WebP at 320/640/1024/1600 px under random names in
`media/products/`. The original upload is never kept.

For a quick local catalog with placeholder photos (refuses to run when `DEBUG` is off):

```bash
uv run python manage.py seed_demo_catalog
```

Storefront URLs: `/produits/` (filters: `categorie`, `marque`, `prix_min`, `prix_max`,
`en_stock`, `promo`, `tri`, `q`), `/categorie/<slug>/`, `/marque/<slug>/`,
`/produit/<slug>/`. Search ignores accents and case, tolerates small typos and matches
SKUs exactly. Drafts and archived products return 404 to customers; staff see a preview.

### Cart, checkout and orders

Customers add products to a session cart (`/panier/`) and check out at `/commander/` without
an account. Prices, discounts and delivery fees are always recomputed on the server; the
order keeps a copy of names, prices and costs so later catalog edits never change it.

- **Stock**: placing an order reserves stock (available = on hand − reserved) inside one
  transaction with row locks, so the last unit can never be sold twice. Cancelling releases
  the reservation, shipping deducts the stock, a returned parcel can be restocked or written
  off. Every change is a row in the stock ledger (`apps/inventory/services.py` is the only
  code that changes quantities). Managers add stock in the admin under
  *Inventaire › Mouvements de stock › Ajouter* (receipt, correction or loss, reason required).
- **Statuses**: new → confirmed → shipped → delivered, or cancelled (before shipping) /
  returned (after). The admin offers these as actions; orders are never edited directly.
- **Anti-spam**: hidden honeypot field, signed form timestamp (too fast or older than 2 h is
  refused), at most `ORDER_MAX_PER_IP_PER_HOUR` orders per connection (keyed IP hash, no raw IP
  stored), at most `ORDER_MAX_OPEN_PER_PHONE` open orders per phone, and a second open order
  from the same phone is flagged for review.
- **Confirmation page**: `/commande/<token>/`, valid 7 days. Only a hash of the token is
  stored. The phone is masked and the address is not shown.
- **Manager email**: set `ORDER_NOTIFICATION_EMAILS` to get an email per order with the
  reference, total and wilaya only (no customer details).
- **Expiry**: unconfirmed orders are cancelled after `ORDER_UNCONFIRMED_EXPIRY_HOURS` (72 h)
  so fake orders do not hold stock. Run hourly:

```bash
uv run python manage.py expire_unconfirmed_orders
```

To test checkout locally, enable at least one wilaya (fees + "livrable") in the admin.

## Project layout

| Path | Contents |
|---|---|
| `config/settings/` | `base.py` (shared), `dev.py`, `test.py`, `prod.py` |
| `apps/core` | Health check (`/healthz`), log filter that masks phone numbers |
| `apps/accounts` | Manager user model (no customer accounts) |
| `apps/locations` | Wilayas, communes, delivery fees |
| `apps/catalog` | Categories, brands, products, variants, photo pipeline, storefront pages and search |
| `apps/inventory` | Stock ledger and the stock service (reserve, release, ship, returns, adjustments) |
| `apps/cart` | Session cart |
| `apps/orders` | Checkout, orders, status workflow, confirmation page, expiry command |
| `apps/finance`, `analytics`, `dashboard`, `audit` | Filled in by later phases |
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

Add the order expiry job to the server's crontab (hourly):

```text
0 * * * * cd /srv/boutique && docker compose -f deploy/compose.prod.yaml --env-file deploy/.env.prod exec -T web python manage.py expire_unconfirmed_orders
```

Backups, monitoring and two-factor login are later roadmap phases and are required before launch.
