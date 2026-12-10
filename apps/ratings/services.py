"""Seller rating submission and fair Bayesian leaderboard ranking."""

import logging
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Avg, Count, DecimalField, ExpressionWrapper, F, Q, Value
from django.db.models.functions import Cast
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.catalog.models import Product
from apps.escrow.models import EscrowTransaction
from apps.orders.models import Order

from .models import SellerRating

log = logging.getLogger(__name__)

BAYESIAN_MIN_REVIEWS = Decimal("5.0000")
BAYESIAN_PRIOR_CAP = Decimal("4.0000")
BAYESIAN_DEFAULT_PRIOR = Decimal("3.0000")


class RatingError(Exception):
    """Base error for rating submission failures."""


class AlreadyRated(RatingError):
    """Raised when an order already has a submitted rating."""


class RatingNotAllowed(RatingError):
    """Raised when an order cannot be rated (not delivered, expired, or anti-abuse guard)."""


# Backwards-compatible alias.
OrderNotRateable = RatingNotAllowed


@transaction.atomic
def submit_rating(
    *,
    order: Order,
    score: int,
    comment: str = "",
    acting_user=None,
    rater_ip_hash: str = "",
) -> SellerRating:
    """Record a 1–5 rating for order.owner and update denormalized seller stats atomically.

    Enforces:
    - Order must be DELIVERED and within ORDER_RATING_WINDOW_DAYS of delivered_at.
    - One rating per order (duplicate submissions rejected).
    - Authenticated seller/team members cannot rate their own tenant's orders.
    - Same customer phone cannot rate the same seller twice within RATING_PHONE_COOLDOWN_DAYS.
    - Seller account is ALWAYS resolved from `order.owner` on the backend, never from client data.
    """
    if isinstance(score, bool) or not isinstance(score, int) or not 1 <= score <= 5:
        raise RatingError(_("La note doit être comprise entre 1 et 5."))

    locked_order = Order.objects.select_for_update().select_related("owner").get(pk=order.pk)
    escrow = EscrowTransaction.objects.filter(order=locked_order).first()
    if (
        locked_order.payment_method == Order.PaymentMethod.ESCROW
        and escrow is not None
        and escrow.status
        not in (EscrowTransaction.Status.RELEASED, EscrowTransaction.Status.PAID_OUT)
    ):
        raise RatingNotAllowed(
            _(
                "Confirmez d'abord la réception et votre satisfaction pour libérer le paiement "
                "et évaluer ce vendeur."
            )
        )
    if locked_order.status != Order.Status.DELIVERED:
        if locked_order.status in (Order.Status.CANCELLED, Order.Status.RETURNED):
            raise RatingNotAllowed(_("Une commande annulée ou retournée ne peut pas être évaluée."))
        raise RatingNotAllowed(
            _("Vous pourrez évaluer ce vendeur dès que votre commande sera livrée.")
        )

    now = timezone.now()
    rating_cutoff = now - timedelta(days=settings.ORDER_RATING_WINDOW_DAYS)
    if locked_order.delivered_at is None or locked_order.delivered_at < rating_cutoff:
        raise RatingNotAllowed(_("Le délai d'évaluation pour cette commande est expiré."))

    if SellerRating.objects.filter(order=locked_order).exists():
        raise AlreadyRated(_("Cette commande a déjà été évaluée."))

    if (
        acting_user is not None
        and getattr(acting_user, "is_authenticated", False)
        and getattr(acting_user, "tenant_owner_id", None) == locked_order.owner_id
    ):
        log.warning(
            "Auto-évaluation bloquée pour la commande %s (vendeur ID: %s).",
            locked_order.public_ref,
            locked_order.owner.seller_code,
        )
        raise RatingNotAllowed(
            _("Un vendeur ou son équipe ne peut pas évaluer ses propres commandes.")
        )

    if locked_order.phone:
        cooldown_cutoff = now - timedelta(days=settings.RATING_PHONE_COOLDOWN_DAYS)
        recent_same_phone = SellerRating.objects.filter(
            owner_id=locked_order.owner_id,
            order__phone=locked_order.phone,
            created_at__gte=cooldown_cutoff,
        ).exists()
        if recent_same_phone:
            log.warning(
                "Évaluation répétée bloquée pour la commande %s (vendeur ID: %s, ip=%s).",
                locked_order.public_ref,
                locked_order.owner.seller_code,
                bool(rater_ip_hash),
            )
            raise RatingNotAllowed(
                _(
                    "Vous avez déjà évalué ce vendeur récemment. "
                    "Réessayez lors d'une prochaine commande."
                )
            )

    User = get_user_model()
    owner = User.objects.select_for_update().get(pk=locked_order.owner_id)
    rating = SellerRating.objects.create(
        order=locked_order,
        owner=owner,
        score=score,
        comment=(comment or "").strip()[:400],
    )

    agg = SellerRating.objects.filter(owner=owner).aggregate(avg=Avg("score"), count=Count("pk"))
    avg = (
        Decimal(str(agg["avg"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if agg["avg"] is not None
        else Decimal("0.00")
    )
    count = agg["count"] or 0
    User.objects.filter(pk=owner.pk).update(rating_avg=avg, rating_count=count)
    owner.rating_avg = avg
    owner.rating_count = count
    return rating


def _bayesian_prior() -> Decimal:
    global_mean = SellerRating.objects.aggregate(avg=Avg("score"))["avg"]
    if global_mean is None:
        return BAYESIAN_DEFAULT_PRIOR
    mean = Decimal(str(global_mean)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return min(mean, BAYESIAN_PRIOR_CAP)


def ranked_sellers_queryset():
    """Active top-level sellers with at least one rating, ranked by Bayesian weighted score.

    Projects strictly anonymous fields so personal owner data never enters leaderboard contexts.
    """
    User = get_user_model()
    prior = _bayesian_prior()
    dec_field = DecimalField(max_digits=12, decimal_places=4)
    v = Cast(F("rating_count"), dec_field)
    r = Cast(F("rating_avg"), dec_field)
    m = Value(BAYESIAN_MIN_REVIEWS, output_field=dec_field)
    c = Value(prior, output_field=dec_field)
    bayesian_score = ExpressionWrapper((v * r + m * c) / (v + m), output_field=dec_field)

    published_filter = Q(
        products__status=Product.Status.PUBLISHED,
        products__category__is_active=True,
        products__variants__is_active=True,
    ) & (Q(products__brand__isnull=True) | Q(products__brand__is_active=True))

    return (
        User.objects.filter(is_active=True, parent_owner__isnull=True, rating_count__gt=0)
        .annotate(
            bayesian_score=bayesian_score,
            published_products=Count("products", filter=published_filter, distinct=True),
        )
        .order_by("-bayesian_score", "-rating_count", "-rating_avg", "seller_code")
        .values("seller_code", "rating_avg", "rating_count", "published_products", "bayesian_score")
    )


def seller_rank(owner) -> int | None:
    """1-based leaderboard rank for an owner, or None if unrated."""
    if not owner or owner.rating_count <= 0 or not owner.is_active:
        return None
    codes = list(ranked_sellers_queryset().values_list("seller_code", flat=True))
    try:
        return codes.index(owner.seller_code) + 1
    except ValueError:
        return None
