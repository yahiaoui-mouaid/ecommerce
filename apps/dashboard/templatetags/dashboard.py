from django import template
from django.db.models import F
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop

from apps.catalog.models import Product, ProductVariant
from apps.orders.models import Order

register = template.Library()


def low_stock_variants():
    """Active variants of non-archived products at or below their low-stock threshold."""
    return (
        ProductVariant.objects.filter(is_active=True)
        .exclude(product__status=Product.Status.ARCHIVED)
        .annotate(avail=F("qty_on_hand") - F("qty_reserved"))
        .filter(avail__lte=F("low_stock_threshold"))
    )


@register.simple_tag
def nav_counts():
    return {
        "new_orders": Order.objects.filter(status=Order.Status.NEW).count(),
        "low_stock": low_stock_variants().count(),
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


# Stored values (group names, device categories) shown in the manager's language.
DISPLAY_LABELS = {
    "Propriétaire": gettext_noop("Propriétaire"),
    "Gérant": gettext_noop("Gérant"),
    "Agent commandes": gettext_noop("Agent commandes"),
    "mobile": gettext_noop("mobile"),
    "ordinateur": gettext_noop("ordinateur"),
    "tablette": gettext_noop("tablette"),
    "direct": gettext_noop("direct"),
    "Autre": gettext_noop("Autre"),
    "Autres": gettext_noop("Autres"),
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
}


@register.filter
def role_label(value):
    """Translate a stored label if it is one of the known ones; leave anything else as is."""
    return _(DISPLAY_LABELS[value]) if value in DISPLAY_LABELS else value
