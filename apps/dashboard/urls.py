from django.urls import path

from .views import admin, auth, catalog, escrow, home, orders, stock, trends

app_name = "dashboard"

urlpatterns = [
    # Sign-in and owner signup (reachable before 2FA; each view checks access itself)
    path("inscription/", auth.signup, name="signup"),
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
    path("tendances/", trends.winning_products, name="trends"),
    path("tendances/<slug:slug>/", trends.winning_product_detail, name="trend_detail"),
    path(
        "tendances/<slug:slug>/commentaires/",
        trends.winning_product_comments,
        name="trend_product_comments",
    ),
    path(
        "tendances/<slug:slug>/publications/<int:post_pk>/commentaires/",
        trends.winning_post_comments,
        name="trend_post_comments",
    ),
    path("fournisseurs/", trends.wholesale_prices, name="wholesale_prices"),
    path("paiements/", escrow.escrow_wallet, name="escrow_wallet"),
    path("escrow/", escrow.escrow_admin, name="escrow_admin"),
    path("escrow/<int:pk>/action/", escrow.escrow_admin_action, name="escrow_admin_action"),
    path("escrow/<int:pk>/recu/", escrow.escrow_receipt_download, name="escrow_receipt_download"),
    path("produits/<int:pk>/photos/", catalog.product_photos_upload, name="product_photos"),
    path(
        "produits/<int:pk>/photos/<int:photo_pk>/",
        catalog.product_photo_action,
        name="product_photo",
    ),
    path("categories/", catalog.category_list, name="categories"),
    path("categories/nouvelle/", catalog.category_new, name="category_new"),
    path("categories/<int:pk>/", catalog.category_edit, name="category_edit"),
    path("marques/nouvelle/", catalog.brand_new, name="brand_new"),
    path("marques/<int:pk>/", catalog.brand_edit, name="brand_edit"),
    path("stock/", stock.stock, name="stock"),
    path("stock/ajuster/", stock.stock_adjust, name="stock_adjust"),
    path("stock/mouvements/", stock.stock_movements, name="stock_movements"),
    path("livraison/", admin.delivery_fees, name="delivery_fees"),
    path("equipe/", admin.team, name="team"),
    path("equipe/nouveau/", admin.team_edit, name="team_new"),
    path("equipe/<int:pk>/", admin.team_edit, name="team_edit"),
    path("equipe/<int:pk>/reinitialiser-2fa/", admin.team_reset_2fa, name="team_reset_2fa"),
    path("compte/", admin.account, name="account"),
    path("compte/codes-de-secours/", admin.account_backup_codes, name="account_backup_codes"),
    path("journal/", admin.audit_log, name="audit"),
]
