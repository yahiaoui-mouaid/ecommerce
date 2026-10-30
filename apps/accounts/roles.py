"""Manager roles. Each role is a Django group kept in sync with this list after every migrate."""

from django.utils.translation import gettext_lazy as _

OWNER = "Propriétaire"
MANAGER = "Gérant"
ORDER_AGENT = "Agent commandes"

_ORDERS = ["orders.view_order", "orders.change_order"]
_CATALOG = [
    "catalog.view_product",
    "catalog.add_product",
    "catalog.change_product",
    "catalog.add_category",
    "catalog.change_category",
    "catalog.add_brand",
    "catalog.change_brand",
]
_STOCK = ["inventory.view_stockmovement", "inventory.add_stockmovement"]

ROLES = {
    OWNER: [
        "accounts.access_dashboard",
        "accounts.manage_team",
        *_ORDERS,
        "orders.export_order",
        *_CATALOG,
        "catalog.view_cost_price",
        *_STOCK,
        "locations.change_wilaya",
        "audit.view_auditlog",
    ],
    MANAGER: [
        "accounts.access_dashboard",
        *_ORDERS,
        *_CATALOG,
        *_STOCK,
    ],
    ORDER_AGENT: ["accounts.access_dashboard", *_ORDERS],
}

ROLE_DESCRIPTIONS = {
    OWNER: _("Tout, y compris coûts, exports, équipe et journal."),
    MANAGER: _("Commandes, produits et stock. Pas de coûts ni d'exports."),
    ORDER_AGENT: _("Commandes uniquement : confirmer, expédier, livrer."),
}


def sync_role_groups(**kwargs):
    """post_migrate handler: create the role groups with exactly the permissions above."""
    from django.apps import apps
    from django.contrib.auth.management import create_permissions
    from django.contrib.auth.models import Group, Permission

    # Permissions of apps migrated after this one may not exist yet: create them all now.
    for app_config in apps.get_app_configs():
        create_permissions(app_config, verbosity=0)

    for name, codes in ROLES.items():
        group, _created = Group.objects.get_or_create(name=name)
        perms = []
        for code in codes:
            app_label, codename = code.split(".")
            perms.append(
                Permission.objects.get(content_type__app_label=app_label, codename=codename)
            )
        group.permissions.set(perms)
