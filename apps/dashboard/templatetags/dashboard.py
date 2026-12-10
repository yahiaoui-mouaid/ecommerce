from django import template
from django.db.models import F
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop

from apps.catalog.models import Product, ProductVariant
from apps.dashboard.scoping import scope_orders, scope_variants
from apps.orders.models import Order

register = template.Library()


def low_stock_variants(user=None):
    """Active variants of non-archived products at or below their low-stock threshold."""
    qs = ProductVariant.objects.filter(is_active=True).exclude(
        product__status=Product.Status.ARCHIVED
    )
    if user is not None:
        qs = scope_variants(qs, user)
    return qs.annotate(avail=F("qty_on_hand") - F("qty_reserved")).filter(
        avail__lte=F("low_stock_threshold")
    )


@register.simple_tag(takes_context=True)
def nav_counts(context):
    request = context.get("request")
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        new_orders = scope_orders(Order.objects.filter(status=Order.Status.NEW), user).count()
        low_stock = low_stock_variants(user).count()
    else:
        new_orders = 0
        low_stock = 0
    return {
        "new_orders": new_orders,
        "low_stock": low_stock,
    }


STATUS_BADGES = {
    "new": "bg-info-soft text-info",
    "confirmed": "bg-warn-soft text-warn",
    "shipped": "bg-[#efe9f8] text-[#5b3a99]",
    "delivered": "bg-brand-soft text-brand",
    "returned": "bg-sale-soft text-sale",
    "cancelled": "bg-placeholder text-muted",
}


@register.filter
def status_badge(status):
    return STATUS_BADGES.get(status, "bg-placeholder text-muted")


ESCROW_BADGES = {
    "awaiting_deposit": "bg-warn-soft text-warn",
    "funds_held": "bg-info-soft text-info",
    "released": "bg-brand-soft text-brand",
    "paid_out": "bg-brand text-white",
    "disputed": "bg-sale-soft text-sale",
    "refunded": "bg-placeholder text-muted",
    "cancelled": "bg-placeholder text-muted",
}


@register.filter
def escrow_badge(status):
    return ESCROW_BADGES.get(status, "bg-placeholder text-muted")


# Stored values (group names, system notes, audit actions) shown in the manager's language.
DISPLAY_LABELS = {
    "Propriétaire": gettext_noop("Propriétaire"),
    "Gérant": gettext_noop("Gérant"),
    "Agent commandes": gettext_noop("Agent commandes"),
    # System notes stored in order history and flags
    "Commande reçue": gettext_noop("Commande reçue"),
    "Confirmée par téléphone": gettext_noop("Confirmée par téléphone"),
    "Appel sans réponse": gettext_noop("Appel sans réponse"),
    "Retour remis en stock": gettext_noop("Retour remis en stock"),
    "Retour endommagé": gettext_noop("Retour endommagé"),
    "Expirée : non confirmée à temps": gettext_noop("Expirée : non confirmée à temps"),
    "Annulée par le gérant": gettext_noop("Annulée par le gérant"),
    "Même téléphone qu'une commande en cours": gettext_noop(
        "Même téléphone qu'une commande en cours"
    ),
    "Client anonymisé": gettext_noop("Client anonymisé"),
    "Stock initial": gettext_noop("Stock initial"),
    "Stock initial (avant le registre)": gettext_noop("Stock initial (avant le registre)"),
    # Audit log actions
    "inscription propriétaire": gettext_noop("inscription propriétaire"),
    "connexion": gettext_noop("connexion"),
    "déconnexion": gettext_noop("déconnexion"),
    "échec de connexion": gettext_noop("échec de connexion"),
    "2FA vérifiée": gettext_noop("2FA vérifiée"),
    "échec 2FA": gettext_noop("échec 2FA"),
    "2FA activée": gettext_noop("2FA activée"),
    "2FA réinitialisée": gettext_noop("2FA réinitialisée"),
    "codes de secours régénérés": gettext_noop("codes de secours régénérés"),
    "mot de passe changé": gettext_noop("mot de passe changé"),
    "commande : confirm": gettext_noop("commande : confirm"),
    "commande : failed_call": gettext_noop("commande : failed_call"),
    "commande : cancel": gettext_noop("commande : cancel"),
    "commande : ship": gettext_noop("commande : ship"),
    "commande : deliver": gettext_noop("commande : deliver"),
    "commande : return": gettext_noop("commande : return"),
    "commande : note": gettext_noop("commande : note"),
    "bon de livraison imprimé": gettext_noop("bon de livraison imprimé"),
    "export des commandes": gettext_noop("export des commandes"),
    "produit modifié": gettext_noop("produit modifié"),
    "produit créé": gettext_noop("produit créé"),
    "photos ajoutées": gettext_noop("photos ajoutées"),
    "photo supprimée": gettext_noop("photo supprimée"),
    "catégorie créée": gettext_noop("catégorie créée"),
    "catégorie modifiée": gettext_noop("catégorie modifiée"),
    "marque créée": gettext_noop("marque créée"),
    "marque modifiée": gettext_noop("marque modifiée"),
    "stock ajusté": gettext_noop("stock ajusté"),
    "tarifs de livraison modifiés": gettext_noop("tarifs de livraison modifiés"),
    "gérant modifié": gettext_noop("gérant modifié"),
    "gérant créé": gettext_noop("gérant créé"),
    "livreur modifié": gettext_noop("livreur modifié"),
    "livreur créé": gettext_noop("livreur créé"),
    "versement enregistré": gettext_noop("versement enregistré"),
    "dépense ajoutée": gettext_noop("dépense ajoutée"),
    "dépense modifiée": gettext_noop("dépense modifiée"),
    "dépense supprimée": gettext_noop("dépense supprimée"),
    "purge des données": gettext_noop("purge des données"),
    "données client effacées sur demande": gettext_noop("données client effacées sur demande"),
    "Réception confirmée par le client": gettext_noop("Réception confirmée par le client"),
    "séquestre : dépôt confirmé": gettext_noop("séquestre : dépôt confirmé"),
    "séquestre : litige résolu": gettext_noop("séquestre : litige résolu"),
    "séquestre : versement vendeur": gettext_noop("séquestre : versement vendeur"),
}


@register.filter
def role_label(value):
    """Translate a stored label if it is one of the known ones; leave anything else as is."""
    return _(DISPLAY_LABELS[value]) if value in DISPLAY_LABELS else value


@register.filter
def spaced_int(value):
    """Format an integer with non-breaking spaces (e.g. 12 400)."""
    if value is None or value == "":
        return "0"
    try:
        return f"{int(round(float(value))):,}".replace(",", "\u00a0")
    except (TypeError, ValueError):
        return str(value)
