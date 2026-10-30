from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.analytics.reports import rollup_day


class Command(BaseCommand):
    help = (
        "Store daily visit totals (kept after raw events are deleted). Run nightly; by default "
        "recomputes yesterday and today. Safe to re-run."
    )

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=2, help="Number of days back to recompute.")

    def handle(self, *args, days=2, **options):
        today = timezone.localdate()
        for offset in range(max(days, 1) - 1, -1, -1):
            day = today - timedelta(days=offset)
            rollup_day(day)
            self.stdout.write(f"{day:%d/%m/%Y} : OK")
