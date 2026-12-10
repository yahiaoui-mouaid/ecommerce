from decimal import Decimal

from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class WinningProduct(models.Model):
    """A trending product detected from cleaned Algerian social media engagement data.

    Populated by demo fixtures in local development and designed so a future ingestion pipeline
    can populate these tables directly without changing dashboard queries or templates.
    """

    name = models.CharField(_("nom"), max_length=200)
    slug = models.SlugField(max_length=220, unique=True)
    category_name = models.CharField(_("catégorie"), max_length=120, db_index=True)
    summary = models.CharField(_("résumé tendance"), max_length=300, blank=True)
    estimated_price_min = models.DecimalField(
        _("prix minimum estimé (DA)"),
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
    )
    estimated_price_max = models.DecimalField(
        _("prix maximum estimé (DA)"),
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
    )
    image_url = models.CharField(_("image"), max_length=300, blank=True)
    raw_posts_scraped = models.PositiveIntegerField(_("publications brutes analysées"), default=0)
    spam_or_duplicate_removed = models.PositiveIntegerField(
        _("bruit et doublons supprimés"), default=0
    )
    last_analyzed_at = models.DateTimeField(_("dernière analyse"), default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-last_analyzed_at", "name"]
        verbose_name = _("produit gagnant")
        verbose_name_plural = _("produits gagnants")

    def __str__(self):
        return self.name


class SocialMediaPost(models.Model):
    """An individual social media post linked to a winning product."""

    class Platform(models.TextChoices):
        FACEBOOK = "facebook", "Facebook"
        INSTAGRAM = "instagram", "Instagram"
        TIKTOK = "tiktok", "TikTok"

    product = models.ForeignKey(
        WinningProduct,
        on_delete=models.CASCADE,
        related_name="posts",
        verbose_name=_("produit gagnant"),
    )
    platform = models.CharField(
        _("plateforme"),
        max_length=20,
        choices=Platform.choices,
        db_index=True,
    )
    page_name = models.CharField(_("nom de la page"), max_length=140)
    page_handle = models.CharField(_("identifiant de la page"), max_length=100, blank=True)
    page_subscribers = models.PositiveIntegerField(_("abonnés de la page"))
    caption_excerpt = models.TextField(_("extrait de la publication"))
    likes_count = models.PositiveIntegerField(_("j'aime"), default=0)
    comments_count = models.PositiveIntegerField(_("commentaires"), default=0)
    buying_intent_comments = models.PositiveIntegerField(
        _("commentaires d'intention d'achat"), default=0
    )
    is_cleaned = models.BooleanField(_("publication nettoyée"), default=True, db_index=True)
    published_at = models.DateTimeField(_("publiée le"), db_index=True)
    post_url = models.URLField(_("lien de la publication"), blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-published_at", "-pk"]
        indexes = [
            models.Index(fields=["product", "is_cleaned", "published_at"]),
            models.Index(fields=["platform", "is_cleaned", "published_at"]),
        ]
        verbose_name = _("publication sociale")
        verbose_name_plural = _("publications sociales")

    def __str__(self):
        return f"{self.get_platform_display()} · {self.page_name} ({self.product.name})"

    @property
    def total_interactions(self) -> int:
        return self.likes_count + self.comments_count

    @property
    def likes_vs_subs_pct(self) -> float:
        return round((self.likes_count / max(self.page_subscribers, 1)) * 100, 2)

    @property
    def comments_vs_subs_pct(self) -> float:
        return round((self.comments_count / max(self.page_subscribers, 1)) * 100, 2)

    @property
    def engagement_vs_subs_pct(self) -> float:
        """Transparent engagement rate: (likes + comments) / page_subscribers * 100."""
        return round((self.total_interactions / max(self.page_subscribers, 1)) * 100, 2)


class SocialMediaComment(models.Model):
    """An individual scraped comment linked to a SocialMediaPost."""

    class Intent(models.TextChoices):
        BUYING_INTENT = "buying_intent", _("Intention d'achat")
        QUESTION = "question", _("Question")
        PRAISE = "praise", _("Avis positif")
        OBJECTION = "objection", _("Objection / doute")
        OTHER = "other", _("Autre")

    post = models.ForeignKey(
        SocialMediaPost,
        on_delete=models.CASCADE,
        related_name="comments",
        verbose_name=_("publication sociale"),
    )
    author_handle = models.CharField(_("auteur"), max_length=80)
    body = models.TextField(_("commentaire"))
    intent = models.CharField(
        _("intention"),
        max_length=20,
        choices=Intent.choices,
        default=Intent.OTHER,
        db_index=True,
    )
    likes_count = models.PositiveIntegerField(_("j'aime"), default=0)
    is_cleaned = models.BooleanField(_("commentaire nettoyé"), default=True, db_index=True)
    posted_at = models.DateTimeField(_("publié le"), db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-posted_at", "-pk"]
        indexes = [
            models.Index(fields=["post", "is_cleaned", "posted_at"]),
            models.Index(fields=["intent", "is_cleaned", "posted_at"]),
        ]
        verbose_name = _("commentaire social")
        verbose_name_plural = _("commentaires sociaux")

    def __str__(self):
        return f"{self.author_handle}: {self.body[:50]}"


class WholesaleOffer(models.Model):
    """A wholesale sourcing quote for a WinningProduct from Algeria or China."""

    class Origin(models.TextChoices):
        ALGERIA = "algeria", _("Algérie")
        CHINA = "china", _("Chine")

    class Platform(models.TextChoices):
        TELEGRAM = "telegram", "Telegram"
        INSTAGRAM = "instagram", "Instagram"
        CN_1688 = "1688", "1688.com"
        ALIBABA = "alibaba", "Alibaba"
        DHGATE = "dhgate", "DHgate"
        MADE_IN_CHINA = "made_in_china", "Made-in-China"
        YIWUGO = "yiwugo", "Yiwugo"

    class Currency(models.TextChoices):
        DZD = "DZD", "DA"
        USD = "USD", "$"
        CNY = "CNY", "¥"

    product = models.ForeignKey(
        WinningProduct,
        on_delete=models.CASCADE,
        related_name="wholesale_offers",
        verbose_name=_("produit gagnant"),
    )
    origin = models.CharField(
        _("origine"),
        max_length=12,
        choices=Origin.choices,
        db_index=True,
    )
    platform = models.CharField(
        _("plateforme"),
        max_length=20,
        choices=Platform.choices,
        db_index=True,
    )
    supplier_name = models.CharField(_("fournisseur"), max_length=140)
    supplier_handle = models.CharField(_("identifiant / contact"), max_length=120, blank=True)
    location = models.CharField(_("ville / zone"), max_length=120)
    unit_price_dzd = models.DecimalField(
        _("prix unitaire (DA)"),
        max_digits=12,
        decimal_places=2,
    )
    estimated_shipping_dzd = models.DecimalField(
        _("livraison estimée / unité (DA)"),
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
    )
    original_price = models.DecimalField(
        _("prix d'origine"),
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
    )
    original_currency = models.CharField(
        _("devise d'origine"),
        max_length=5,
        choices=Currency.choices,
        default=Currency.DZD,
    )
    min_order_qty = models.PositiveIntegerField(_("quantité minimale (MOQ)"), default=1)
    lead_time_days = models.CharField(_("délai estimé"), max_length=40)
    is_verified = models.BooleanField(_("fournisseur vérifié"), default=False)
    offer_note = models.CharField(_("extrait de l'offre"), max_length=300, blank=True)
    source_url = models.URLField(_("lien source"), blank=True)
    observed_at = models.DateTimeField(_("observée le"), db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["unit_price_dzd", "estimated_shipping_dzd", "min_order_qty", "pk"]
        indexes = [
            models.Index(fields=["product", "origin", "platform"]),
            models.Index(fields=["product", "origin", "observed_at"]),
        ]
        verbose_name = _("offre de gros")
        verbose_name_plural = _("offres de gros")

    def __str__(self):
        return f"{self.supplier_name} ({self.get_platform_display()}) — {self.product.name}"

    @property
    def landed_unit_cost_dzd(self) -> Decimal:
        return (self.unit_price_dzd or Decimal("0")) + (self.estimated_shipping_dzd or Decimal("0"))

    @property
    def original_price_display(self) -> str:
        if self.original_price is None or self.original_currency == self.Currency.DZD:
            return ""
        symbol = self.get_original_currency_display()
        return f"{symbol}{self.original_price:.2f}"
