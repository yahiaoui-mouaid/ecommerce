from django.urls import path

from . import views

app_name = "orders"

urlpatterns = [
    path("commander/", views.checkout, name="checkout"),
    path("commander/livraison/", views.delivery_options, name="delivery"),
    path("commande/<str:token>/", views.confirmation, name="confirmation"),
]
