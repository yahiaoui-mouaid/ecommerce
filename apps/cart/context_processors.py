from .cart import SESSION_KEY


def cart(request):
    """Item count for the header badge, without touching the database."""
    items = request.session.get(SESSION_KEY, {}) if hasattr(request, "session") else {}
    count = sum(v for v in items.values() if isinstance(v, int) and v > 0)
    return {"cart_count": count}
