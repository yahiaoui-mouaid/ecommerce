import logging
import uuid
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.catalog.models import Product, ProductVariant
from apps.inventory import services as stock

from .models import Order, OrderItem, OrderStatusHistory, hash_token

log = logging.getLogger(__name__)
Status = Order.Status

ALLOWED_TRANSITIONS = {
    Status.NEW: {Status.CONFIRMED, Status.CANCELLED},
    Status.CONFIRMED: {Status.SHIPPED, Status.CANCELLED},
    Status.SHIPPED: {Status.DELIVERED, Status.RETURNED},
}
TIMESTAMP_FIELD = {
    Status.CONFIRMED: "confirmed_at",
    Status.SHIPPED: "shipped_at",
    Status.DELIVERED: "delivered_at",
    Status.RETURNED: "returned_at",
    Status.CANCELLED: "cancelled_at",
}


class OrderRejected(Exception):
    """The order cannot be accepted; the message is safe to show to the customer."""


class UnavailableItems(Exception):
    def __init__(self, variant_ids):
        self.variant_ids = set(variant_ids)
        super().__init__(f"Articles indisponibles : {sorted(self.variant_ids)}")


class InvalidTransition(Exception):
    pass


def is_order_link_valid(order: Order, *, now=None) -> bool:
    """True while an order's confirmation/rating token link is within its allowed window."""
    now = now or timezone.now()
    if order.delivered_at is not None:
        return order.delivered_at >= now - timedelta(days=settings.ORDER_RATING_WINDOW_DAYS)
    return order.created_at >= now - timedelta(days=settings.ORDER_CONFIRMATION_LINK_DAYS)


def get_order_by_token(token: str, *, now=None) -> Order | None:
    """Resolve an Order from its secret confirmation token if still within its active window.

    Valid when:
    - delivered_at is set and within ORDER_RATING_WINDOW_DAYS, OR
    - delivered_at is None and created_at is within ORDER_CONFIRMATION_LINK_DAYS.
    """
    now = now or timezone.now()
    confirm_cutoff = now - timedelta(days=settings.ORDER_CONFIRMATION_LINK_DAYS)
    rating_cutoff = now - timedelta(days=settings.ORDER_RATING_WINDOW_DAYS)
    return (
        Order.objects.select_related("wilaya", "owner", "escrow")
        .prefetch_related("items")
        .filter(token_hash=hash_token(token))
        .filter(
            Q(delivered_at__isnull=False, delivered_at__gte=rating_cutoff)
            | Q(delivered_at__isnull=True, created_at__gte=confirm_cutoff)
        )
        .first()
    )


def check_limits(*, phone: str, ip_hash: str):
    """Spam limits checked before an order is created. Returns a flag reason or ""."""
    since = timezone.now() - timedelta(hours=1)
    if ip_hash and (
        Order.objects.filter(ip_hash=ip_hash, created_at__gte=since).count()
        >= settings.ORDER_MAX_PER_IP_PER_HOUR
    ):
        raise OrderRejected(
            _(
                "Trop de commandes envoyées depuis cette connexion. "
                "Réessayez plus tard ou appelez-nous."
            )
        )
    open_orders = Order.objects.filter(phone=phone, status__in=Order.OPEN_STATUSES).count()
    if open_orders >= settings.ORDER_MAX_OPEN_PER_PHONE:
        raise OrderRejected(
            _("Vous avez déjà des commandes en cours. Nous vous appellerons pour les confirmer.")
        )
    return "Même téléphone qu'une commande en cours" if open_orders else ""


@transaction.atomic
def place_orders(*, lines, customer, attribution=None, ip_hash=""):
    """Create one order per seller from cart lines [(variant_id, qty)], reserving stock atomically.

    Prices always come from the database at this moment, never from the client.
    Raises OrderRejected, UnavailableItems or inventory.InsufficientStock; nothing is saved then.
    Returns [(order, token), ...] where each token is the secret for that order's confirmation link.
    """
    flag_reason = check_limits(phone=customer["phone"], ip_hash=ip_hash)

    quantities = {}
    for variant_id, qty in lines:
        quantities[variant_id] = quantities.get(variant_id, 0) + qty
    if not quantities:
        raise OrderRejected(_("Votre panier est vide."))

    # Lock all involved variants in PK order first to prevent cross-owner deadlocks;
    # stock quantities are still mutated exclusively through apps.inventory.services.
    locked_variants = list(
        ProductVariant.objects.select_for_update()
        .select_related("product", "product__owner")
        .filter(
            pk__in=quantities,
            is_active=True,
            product__status=Product.Status.PUBLISHED,
            product__category__is_active=True,
            product__owner__is_active=True,
        )
        .order_by("pk")
    )
    variants = {v.pk: v for v in locked_variants}
    if missing := set(quantities) - set(variants):
        raise UnavailableItems(missing)

    wilaya, delivery_type = customer["wilaya"], customer["delivery_type"]
    fee = wilaya.home_fee if delivery_type == Order.DeliveryType.HOME else wilaya.stopdesk_fee
    if not wilaya.is_deliverable or fee is None:
        raise OrderRejected(_("Ce mode de livraison n'est pas disponible pour cette wilaya."))

    grouped_vids = defaultdict(list)
    for vid in sorted(quantities):
        grouped_vids[variants[vid].product.owner_id].append(vid)

    group_id = uuid.uuid4() if len(grouped_vids) > 1 else None
    now = timezone.now()
    attribution = attribution or {}
    payment_method = customer.get("payment_method") or Order.PaymentMethod.ESCROW
    phone_verified_at = customer.get("phone_verified_at")
    created = []

    for owner_id, owner_vids in grouped_vids.items():
        items, subtotal, discount = [], Decimal(0), Decimal(0)
        owner_quantities = {}
        for vid in owner_vids:
            v, qty = variants[vid], quantities[vid]
            owner_quantities[vid] = qty
            unit = v.current_price(now)
            items.append(
                OrderItem(
                    variant=v,
                    product_name=v.product.name,
                    variant_label=v.label,
                    sku=v.sku,
                    unit_price=unit,
                    unit_regular_price=v.price,
                    unit_cost=v.cost_price,
                    quantity=qty,
                    line_total=unit * qty,
                )
            )
            subtotal += unit * qty
            discount += (v.price - unit) * qty

        order = Order(
            owner_id=owner_id,
            checkout_group=group_id,
            customer_name=customer["customer_name"],
            phone=customer["phone"],
            wilaya=wilaya,
            commune=customer.get("commune"),
            commune_name=customer["commune_name"],
            address=customer["address"],
            delivery_type=delivery_type,
            payment_method=payment_method,
            phone_verified_at=phone_verified_at,
            customer_note=customer.get("customer_note", ""),
            subtotal=subtotal,
            discount_total=discount,
            delivery_fee=fee,
            total=subtotal + fee,
            is_flagged=bool(flag_reason),
            flag_reason=flag_reason,
            ip_hash=ip_hash,
            **{
                k: attribution.get(k, "")[:100]
                for k in ("utm_source", "utm_medium", "utm_campaign")
            },
            referrer_domain=attribution.get("referrer_domain", "")[:200],
        )
        token = order.set_token()
        order.save()
        for item in items:
            item.order = order
        OrderItem.objects.bulk_create(items)
        stock.reserve(owner_quantities, order=order)
        if payment_method == Order.PaymentMethod.ESCROW:
            from apps.escrow.services import create_escrow_for_order

            create_escrow_for_order(order)
        OrderStatusHistory.objects.create(order=order, to_status=Status.NEW, note="Commande reçue")

        transaction.on_commit(lambda oid=order.pk: notify_new_order(oid))
        created.append((order, token))

    return created


def place_order(*, lines, customer, attribution=None, ip_hash=""):
    """Convenience wrapper returning the primary (order, token) from place_orders."""
    return place_orders(lines=lines, customer=customer, attribution=attribution, ip_hash=ip_hash)[0]


@transaction.atomic
def change_status(order, to_status, *, user=None, note="", restock=True, tracking_number=""):
    """Move an order along its lifecycle and apply the matching stock change."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    if to_status not in ALLOWED_TRANSITIONS.get(order.status, ()):
        raise InvalidTransition(f"{order.status} → {to_status} n'est pas autorisé.")

    if to_status == Status.CANCELLED:
        from apps.escrow.services import cancel_unfunded_escrow

        stock.release(order, user=user, note=note)
        cancel_unfunded_escrow(order, user=user, note=note)
        order.cancel_reason = note
    elif to_status == Status.SHIPPED:
        stock.ship(order, user=user)
        order.tracking_number = tracking_number or order.tracking_number
    elif to_status == Status.RETURNED:
        stock.receive_return(order, restock=restock, user=user, note=note)

    from_status = order.status
    order.status = to_status
    setattr(order, TIMESTAMP_FIELD[to_status], timezone.now())
    order.save()
    OrderStatusHistory.objects.create(
        order=order, from_status=from_status, to_status=to_status, note=note, changed_by=user
    )
    if to_status == Status.DELIVERED:
        transaction.on_commit(lambda oid=order.pk: on_order_delivered(oid))
    return order


@transaction.atomic
def record_failed_call(order, *, user=None, note=""):
    order = Order.objects.select_for_update().get(pk=order.pk)
    order.call_attempts += 1
    order.save(update_fields=["call_attempts"])
    OrderStatusHistory.objects.create(
        order=order, note=note or "Appel sans réponse", changed_by=user
    )
    return order


def expire_unconfirmed(*, older_than: timedelta):
    """Cancel new orders nobody confirmed in time, so fake orders do not hold stock."""
    cutoff = timezone.now() - older_than
    expired = 0
    for order in Order.objects.filter(status=Status.NEW, created_at__lt=cutoff):
        try:
            change_status(order, Status.CANCELLED, note="Expirée : non confirmée à temps")
            expired += 1
        except InvalidTransition:
            continue  # confirmed meanwhile
    return expired


def on_order_delivered(order_id):
    """Post-commit hook triggered whenever an order transitions to DELIVERED.

    Currently a logged no-op. Plug in an SMS or WhatsApp delivery notification here
    once a messaging provider is configured so customers are prompted to revisit their
    order link and rate the seller. Only token_hash is stored in PostgreSQL, so raw
    confirmation tokens are never read or exposed here.
    """
    order = Order.objects.select_related("owner").filter(pk=order_id).first()
    if order is None:
        return
    log.info(
        "Commande %s livrée (vendeur ID: %s) ; l'évaluation est désormais ouverte.",
        order.public_ref,
        order.owner.seller_code,
    )


def notify_new_order(order_id):
    """Tell the seller (and optional platform recipients) a new order arrived. No PII."""
    order = Order.objects.select_related("wilaya", "owner").get(pk=order_id)
    recipients = []
    if order.owner and order.owner.email:
        recipients.append(order.owner.email)
    for email in settings.ORDER_NOTIFICATION_EMAILS:
        if email and email not in recipients:
            recipients.append(email)
    if not recipients:
        return
    try:
        send_mail(
            subject=f"Nouvelle commande {order.public_ref}",
            message=(
                f"Commande {order.public_ref}\n"
                f"Total à encaisser : {order.total:.0f} DA\n"
                f"Wilaya : {order.wilaya}\n"
                f"Articles : {sum(i.quantity for i in order.items.all())}\n"
                + ("À vérifier : " + order.flag_reason + "\n" if order.is_flagged else "")
            ),
            from_email=None,
            recipient_list=recipients,
        )
    except Exception:
        log.exception("Échec de l'envoi de la notification pour %s", order.public_ref)
