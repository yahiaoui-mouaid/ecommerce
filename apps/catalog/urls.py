from django.urls import path

from . import views

app_name = "catalog"

urlpatterns = [
    path("produits/", views.product_list, name="list"),
    path("categorie/<slug:category_slug>/", views.product_list, name="category"),
    path("marque/<slug:brand_slug>/", views.product_list, name="brand"),
    path("produit/<slug:slug>/", views.product_detail, name="product"),
]
