from django.urls import path

from .views import admin, analytics, auth, catalog, finance, home, orders, stock

app_name = "dashboard"

urlpatterns = [
    # Sign-in (reachable before 2FA; each view checks access itself)
    path("connexion/", auth.login, name="login"),
    path("connexion/verification/", auth.verify, name="verify"),
    path("connexion/activer-2fa/", auth.enroll, name="enroll"),
    path("connexion/codes-de-secours/", auth.backup_codes, name="backup_codes"),
    path("deconnexion/", auth.logout, name="logout"),
    path("langue/", auth.set_language, name="set_language"),
    # Everything below requires a verified manager (DashboardGuardMiddleware + decorators)
    path("", home.home, name="home"),
    path("commandes/", orders.order_list, name="orders"),
    path("commandes/export.csv", orders.order_export, name="order_export"),
    path("commandes/<str:ref>/", orders.order_detail, name="order_detail"),
    path("commandes/<str:ref>/action/", orders.order_action, name="order_action"),
    path("commandes/<str:ref>/bon/", orders.order_slip, name="order_slip"),
    path("produits/", catalog.product_list, name="products"),
    path("produits/nouveau/", catalog.product_edit, name="product_new"),
    path("produits/<int:pk>/", catalog.product_edit, name="product_edit"),
    path("produits/<int:pk>/photos/", catalog.product_photos_upload, name="product_photos"),
    path(
        "produits/<int:pk>/photos/<int:photo_pk>/",
        catalog.product_photo_action,
        name="product_photo",
    ),
    path("categories/", catalog.category_list, name="categories"),
    path("categories/nouvelle/", catalog.category_edit, name="category_new"),
    path("categories/<int:pk>/", catalog.category_edit, name="category_edit"),
    path("marques/nouvelle/", catalog.brand_edit, name="brand_new"),
    path("marques/<int:pk>/", catalog.brand_edit, name="brand_edit"),
    path("stock/", stock.stock, name="stock"),
    path("stock/ajuster/", stock.stock_adjust, name="stock_adjust"),
    path("stock/mouvements/", stock.stock_movements, name="stock_movements"),
    path("analyse/", analytics.analytics, name="analytics"),
    path("finances/", finance.finance_summary, name="finance"),
    path("finances/livreurs/", finance.couriers, name="couriers"),
    path("finances/livreurs/nouveau/", finance.courier_edit, name="courier_new"),
    path("finances/livreurs/<int:pk>/", finance.courier_edit, name="courier_edit"),
    path("finances/versements/", finance.settlements, name="settlements"),
    path("finances/versements/nouveau/", finance.settlement_new, name="settlement_new"),
    path("finances/versements/<int:pk>/", finance.settlement_detail, name="settlement_detail"),
    path("finances/depenses/", finance.expenses, name="expenses"),
    path("finances/depenses/nouvelle/", finance.expense_edit, name="expense_new"),
    path("finances/depenses/<int:pk>/", finance.expense_edit, name="expense_edit"),
    path("finances/depenses/<int:pk>/supprimer/", finance.expense_delete, name="expense_delete"),
    path("livraison/", admin.delivery_fees, name="delivery_fees"),
    path("equipe/", admin.team, name="team"),
    path("equipe/nouveau/", admin.team_edit, name="team_new"),
    path("equipe/<int:pk>/", admin.team_edit, name="team_edit"),
    path("equipe/<int:pk>/reinitialiser-2fa/", admin.team_reset_2fa, name="team_reset_2fa"),
    path("compte/", admin.account, name="account"),
    path("compte/codes-de-secours/", admin.account_backup_codes, name="account_backup_codes"),
    path("journal/", admin.audit_log, name="audit"),
]
