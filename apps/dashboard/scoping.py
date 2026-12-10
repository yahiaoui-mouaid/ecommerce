"""Strict tenant isolation helpers for the manager dashboard.

Platform superusers (is_superuser=True) retain global visibility.
Business owners and any team members they create (parent_owner) are strictly scoped
to their own tenant_owner.
"""

from django.db.models import Q


def scope_products(qs, user):
    if user.is_superuser:
        return qs
    return qs.filter(owner_id=user.tenant_owner_id)


def scope_variants(qs, user):
    if user.is_superuser:
        return qs
    return qs.filter(product__owner_id=user.tenant_owner_id)


def scope_orders(qs, user):
    if user.is_superuser:
        return qs
    return qs.filter(owner_id=user.tenant_owner_id)


def scope_stock_movements(qs, user):
    if user.is_superuser:
        return qs
    return qs.filter(variant__product__owner_id=user.tenant_owner_id)


def scope_team(qs, user):
    if user.is_superuser:
        return qs
    owner_id = user.tenant_owner_id
    return qs.filter(Q(pk=owner_id) | Q(parent_owner_id=owner_id), is_superuser=False)


def scope_audit(qs, user):
    if user.is_superuser:
        return qs
    owner_id = user.tenant_owner_id
    return qs.filter(Q(actor_id=owner_id) | Q(actor__parent_owner_id=owner_id))


def scope_escrow(qs, user):
    if user.is_superuser:
        return qs
    return qs.filter(owner_id=user.tenant_owner_id)
