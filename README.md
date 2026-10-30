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
- Manager dashboard: http://127.0.0.1:8000/gestion/ (password, then mandatory 2FA)
- Emergency admin: http://127.0.0.1:8000/gestion-admin/ (path set by `DJANGO_ADMIN_URL`; needs a
  2FA-verified session, so sign in through `/gestion/` first)

### Checks

```bash
uv run pytest
uv run ruff format . && uv run ruff check .
```

### Translations

Strings live in `locale/ar/LC_MESSAGES/django.po`. `manage.py makemessages -l ar` also picks up
`_l("…")` (the project's alias for `gettext_lazy`). Compile them after editing:

```bash
uvx --from babel pybabel compile -d locale -D django
```

`manage.py makemessages` / `compilemessages` need GNU gettext, which CI and the Docker image
install. On Windows, use the command above or install gettext separately.

### Wilayas and communes

The 58 wilayas and their 1,541 communes (French and Arabic, `apps/locations/data/communes.csv`,
from github.com/othmanus/algeria-cities) are created by migrations, with delivery switched off.
In *Gestion › Livraison*, tick the wilayas you deliver to (or all of them at once), set the fees
(or apply the same fees to every ticked wilaya), and save. Customers then pick their commune
from a list. To add or rename communes later, import a UTF-8 CSV with the columns
`wilaya_code,name_fr,name_ar` (existing communes are updated, none deleted):

```bash
uv run python manage.py import_communes path/to/communes.csv
```

### Catalog

Products are managed in the dashboard (`/gestion/produits/`):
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
  code that changes quantities). Managers add stock in the dashboard under
  *Stock › Réception / ajustement* (receipt, correction or loss, reason required).
- **Statuses**: new → confirmed → shipped → delivered, or cancelled (before shipping) /
  returned (after), handled from the order page in the dashboard; orders are never edited
  directly.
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

To test checkout locally, enable at least one wilaya in *Gestion › Livraison*.

### Manager dashboard

`/gestion/` is the shop's back office, in French or Arabic (button in the menu and on the sign-in page; each manager's choice is remembered in their browser and does not change the shop's language).

- **Sign-in**: username and password (5 failures lock the account + IP for 1 h), then a
  6-digit code from an authenticator app. 2FA is mandatory: at first sign-in the manager
  scans a QR code and receives 10 single-use backup codes. Every page re-checks the session;
  it ends after 45 min of inactivity and after 12 h at most.
- **Roles** (groups, kept in sync after every `migrate`):
  - *Propriétaire*: everything, including cost prices, stock value, CSV exports, delivery
    fees, team and the audit log.
  - *Gérant*: orders, products, categories, brands and stock. No costs, no exports.
  - *Agent commandes*: orders only.
- **Sections**: home (what to do today), orders (filters, call log, confirm, ship with tracking
  number, deliver, return, cancel with reason, printable delivery slip, CSV export with
  contact details only on request), products (variants, prices and sales, initial stock,
  specifications, photos), categories and brands, stock (levels, low stock, value,
  adjustments, ledger), delivery fees per wilaya, team (create managers, roles, reset 2FA),
  my account (password, backup codes) and the audit log.
- **Access control**: every dashboard view declares its permission; a test fails if one does
  not, and a middleware refuses every `/gestion/` page to anyone not signed in with 2FA.
- **Audit log**: sign-ins (and failures, without the password), 2FA events, order actions,
  product and price changes, stock adjustments, photo changes, exports, delivery fees and team
  changes, with the manager's IP.

First run: `createsuperuser`, then open `/gestion/` and set up 2FA. Create the other managers
from *Équipe*.

Daily low-stock email to managers who handle stock (needs an email address on their account):

```bash
uv run python manage.py send_low_stock_digest
```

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
| `apps/dashboard` | Manager back office: 2FA sign-in, access guard, all dashboard screens |
| `apps/audit` | Audit log |
| `apps/accounts` roles | `roles.py`: the three roles and their permissions |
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

Then follow [docs/launch-checklist.md](docs/launch-checklist.md). Day-to-day operations,
scheduled jobs (order expiry, data retention, low-stock email, backups, restore test, disk
check), updates and disaster recovery are in [docs/runbook.md](docs/runbook.md).

### Backups

`deploy/backup.sh` dumps the database and the photos into an encrypted restic repository on
off-site S3 storage every night (30 daily + 12 monthly kept). `deploy/restore_test.sh` restores the
latest dump into a throw-away database and checks it, without touching production. Settings:
`deploy/.env.backup.example`.

### Data protection

- `purge_personal_data` (daily) erases customer details of cancelled orders after 90 days and of
  delivered/returned orders after 24 months, IP hashes after 30 days, old sign-in records and
  audit entries; amounts and items stay for accounting. Periods: `RETENTION_*` settings.
- `anonymize_customer <phone> [--erase]` answers a customer's access or erasure request.
- Errors sent to Sentry/GlitchTip never include request bodies, cookies, local variables, user
  identity or phone numbers.
- Legal pages (FR/AR): `/pages/confidentialite/`, `/pages/conditions-de-vente/`,
  `/pages/livraison-et-retours/`, `/pages/mentions-legales/`.


## Free demo (Render + Neon + Cloudinary)

`render.yaml` and `.github/workflows/scheduled-jobs.yml` deploy a demo on free tiers, with photos
on Cloudinary (`apps/core/storage.py`). Step by step: [docs/deploy-render.md](docs/deploy-render.md).
