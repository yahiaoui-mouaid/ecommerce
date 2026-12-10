from django.urls import path

from . import views

app_name = "escrow"

urlpatterns = [
    path("paiement-securise/otp/envoyer/", views.otp_send, name="otp_send"),
    path("paiement-securise/otp/verifier/", views.otp_verify, name="otp_verify"),
    path(
        "commande/<str:token>/recu-paiement/",
        views.upload_payment_receipt,
        name="upload_payment_receipt",
    ),
    path(
        "commande/<str:token>/recu-paiement/voir/",
        views.view_payment_receipt,
        name="view_payment_receipt",
    ),
    path(
        "commande/<str:token>/reference-paiement/",
        views.submit_payment_reference,
        name="submit_payment_ref",
    ),
    path(
        "commande/<str:token>/simuler-depot/",
        views.dev_simulate_deposit,
        name="dev_simulate_deposit",
    ),
    path(
        "commande/<str:token>/confirmer-reception/",
        views.buyer_confirm_reception,
        name="buyer_confirm",
    ),
    path(
        "commande/<str:token>/litige/",
        views.buyer_open_dispute,
        name="buyer_dispute",
    ),
]
