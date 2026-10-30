from datetime import timedelta

from axes.models import AccessAttempt, AccessFailureLog, AccessLog
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.analytics.models import AnalyticsEvent
from apps.audit.models import AuditLog
from apps.audit.services import record
from apps.orders import privacy


class Command(BaseCommand):
    help = (
        "Apply the data retention rules: erase old customer details, IP hashes, login records, "
        "audit entries and expired sessions. Run daily. --dry-run only counts."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, dry_run=False, **options):
        now = timezone.now()
        counts = {}

        for label, qs in privacy.due_for_anonymization(now).items():
            counts[f"commandes {label}"] = qs.count() if dry_run else privacy.anonymize(qs)

        ips = privacy.stale_ip_hashes(now)
        counts["empreintes IP"] = ips.count() if dry_run else ips.update(ip_hash="")

        login_cutoff = now - timedelta(days=settings.RETENTION_LOGIN_ATTEMPTS_DAYS)
        for model in (AccessAttempt, AccessLog, AccessFailureLog):
            qs = model.objects.filter(attempt_time__lt=login_cutoff)
            counts[model._meta.verbose_name_plural] = qs.count() if dry_run else qs.delete()[0]

        events = AnalyticsEvent.objects.filter(
            occurred_at__lt=now - timedelta(days=settings.RETENTION_ANALYTICS_DAYS)
        )
        counts["événements de visite"] = events.count() if dry_run else events.delete()[0]

        audit = AuditLog.objects.filter(
            created_at__lt=now - timedelta(days=settings.RETENTION_AUDIT_DAYS)
        )
        counts["journal d'audit"] = audit.count() if dry_run else audit.delete()[0]

        if not dry_run:
            call_command("clearsessions")
            record(None, "purge des données", changes={str(k): v for k, v in counts.items()})

        prefix = "[simulation] " if dry_run else ""
        for label, n in counts.items():
            self.stdout.write(f"{prefix}{label} : {n}")
