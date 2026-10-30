# Launch checklist

Tick every line before opening the shop to the public. Items marked *(automated)* are checked by
CI or the test suite on every change; the rest need a person.

## Legal and business

- [ ] Commercial register entry covers online selling; Law 18-05 obligations checked with a
      professional (registration, hosting and `.dz` domain requirements, information to display).
- [ ] Law 18-07 / ANPDP formalities checked (declaration or authorization for processing
      customer data).
- [ ] Data retention periods (`RETENTION_*` settings) agreed with your accountant.
- [ ] `SHOP_*` details filled in (`check --deploy` refuses placeholders) *(automated)*.
- [ ] Return, exchange and warranty policy written into *Conditions de vente* and
      *Livraison et retours* (replace the `[…]` paragraphs in `templates/pages/`).
- [ ] Delivery fees set for each wilaya you serve (*Gestion › Livraison*), couriers added.
- [ ] Real catalog entered, with purchase costs (profit figures depend on them).
- [ ] Staff trained on the confirmation call workflow and on the dashboard.

## Security

- [ ] `manage.py check --deploy` passes with production settings *(automated in CI)*.
- [ ] HTTPS works, HTTP redirects to HTTPS; test the domain on securityheaders.com and
      ssllabs.com (expect A or better).
- [ ] HSTS: start with `DJANGO_HSTS_SECONDS=3600`; raise to `31536000` after a few weeks without
      HTTPS problems.
- [ ] Every manager has 2FA (*Équipe* shows "Activée"); no test or default accounts left.
- [ ] `DJANGO_ADMIN_URL` set to an unguessable path.
- [ ] `deploy/.env.prod` and `deploy/.env.backup` are `chmod 600` and copied offline.
- [ ] Server: firewall allows only 22, 80 and 443; SSH by key only; root login off; automatic
      security updates on; fail2ban installed.
- [ ] Dependencies have no known vulnerabilities *(automated in CI: pip-audit, npm audit)*.
- [ ] Spot checks:
  - [ ] A product photo with GPS data, once uploaded, has no metadata *(automated)*.
  - [ ] Wrong passwords lock the account after 5 tries *(automated)*.
  - [ ] No phone number or address in `dc logs web` after placing a test order.
  - [ ] The page source of the confirmation page shows only the masked phone *(automated)*.

## Backups and monitoring

- [ ] Backup repository initialised; `deploy/backup.sh` run once by hand.
- [ ] `deploy/restore_test.sh` run by hand and passing; time it took noted here: ______.
- [ ] Full recovery rehearsed once on a spare VPS following `docs/runbook.md`.
- [ ] Bucket versioning or object lock enabled.
- [ ] Uptime monitor on `/healthz` with alerts to the owner's phone.
- [ ] Health checks for backup, restore test and disk configured and alerting.
- [ ] Crontab installed (see runbook).
- [ ] `SENTRY_DSN` set (optional) and a test error received without customer data.
- [ ] `ORDER_NOTIFICATION_EMAILS` set and email delivery tested.

## Functional tests on the real server

- [ ] Order end to end in French and in Arabic on a phone over 4G: add to cart, checkout,
      confirmation page.
- [ ] In the dashboard: confirm, ship (with courier), deliver; record a courier settlement; the
      finance page shows the right numbers.
- [ ] Cancel an order: stock comes back.
- [ ] Two orders on the last unit of a product: only one goes through *(automated)*.
- [ ] Low-stock email received.

## Soft launch

- [ ] Open to friends and a small audience first; watch orders, errors and the audit log for a
      week before advertising.
