from django.db import models


class AnalyticsEvent(models.Model):
    """One anonymous visit event. Never linked to a customer, an order or an IP address.

    visitor_id / session_id are random values from first-party cookies, empty when the browser
    asks not to be tracked (Global Privacy Control / Do Not Track).
    """

    class Type(models.TextChoices):
        PAGE_VIEW = "page_view", "Page vue"
        PRODUCT_VIEW = "product_view", "Fiche produit vue"
        SEARCH = "search", "Recherche"
        ADD_TO_CART = "add_to_cart", "Ajout au panier"
        CHECKOUT_START = "checkout_start", "Début de commande"
        ORDER_SUBMITTED = "order_submitted", "Commande envoyée"

    VIEW_TYPES = (Type.PAGE_VIEW, Type.PRODUCT_VIEW)

    event_type = models.CharField(max_length=20, choices=Type.choices)
    occurred_at = models.DateTimeField(auto_now_add=True)
    visitor_id = models.CharField(max_length=32, blank=True)
    session_id = models.CharField(max_length=32, blank=True)
    source = models.CharField(max_length=60, blank=True)
    path = models.CharField(max_length=200, blank=True)
    product = models.ForeignKey(
        "catalog.Product", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    search_query = models.CharField(max_length=100, blank=True)
    result_count = models.PositiveIntegerField(null=True, blank=True)
    quantity = models.PositiveIntegerField(null=True, blank=True)
    value = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    utm_campaign = models.CharField(max_length=100, blank=True)
    device = models.CharField(max_length=10, blank=True)
    browser = models.CharField(max_length=20, blank=True)
    os = models.CharField(max_length=20, blank=True)
    country = models.CharField(max_length=2, blank=True)

    class Meta:
        ordering = ["-occurred_at"]
        verbose_name = "événement"
        verbose_name_plural = "événements"
        permissions = [("view_analytics", "Voir l'analyse des visites")]
        indexes = [
            models.Index(fields=["occurred_at", "event_type"], name="event_time_type"),
            models.Index(fields=["product", "event_type"], name="event_product_type"),
        ]

    def __str__(self):
        return f"{self.occurred_at:%d/%m %H:%M} {self.event_type} {self.path}"


class DailySiteStats(models.Model):
    """Daily totals kept after raw events are deleted (long-term trends)."""

    date = models.DateField(unique=True)
    visitors = models.PositiveIntegerField(default=0)
    sessions = models.PositiveIntegerField(default=0)
    page_views = models.PositiveIntegerField(default=0)
    product_views = models.PositiveIntegerField(default=0)
    add_to_cart = models.PositiveIntegerField(default=0)
    checkout_starts = models.PositiveIntegerField(default=0)
    orders = models.PositiveIntegerField(default=0)
    orders_value = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    class Meta:
        ordering = ["-date"]
        verbose_name = "statistiques du jour"
        verbose_name_plural = "statistiques journalières"

    def __str__(self):
        return f"{self.date:%d/%m/%Y}"


class DailyProductStats(models.Model):
    date = models.DateField()
    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="+")
    views = models.PositiveIntegerField(default=0)
    add_to_cart = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["date", "product"], name="daily_product_unique")
        ]

    def __str__(self):
        return f"{self.date:%d/%m/%Y} · {self.product_id}"


class DailySearchStats(models.Model):
    date = models.DateField()
    query = models.CharField(max_length=100)
    searches = models.PositiveIntegerField(default=0)
    zero_results = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["date", "query"], name="daily_search_unique")
        ]

    def __str__(self):
        return f"{self.date:%d/%m/%Y} · {self.query}"
