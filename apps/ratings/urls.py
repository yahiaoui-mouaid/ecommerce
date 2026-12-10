from django.urls import path

from . import views

app_name = "ratings"

urlpatterns = [
    path("commande/<str:token>/evaluer/", views.rate_order, name="rate_order"),
    path("classement/", views.leaderboard, name="leaderboard"),
]
