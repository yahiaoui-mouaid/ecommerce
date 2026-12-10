"""End-to-end tests for Escrow Intermediary, WhatsApp OTP, Commission & Payout Ledger."""

import re
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.utils import timezone, translation

from apps.accounts.roles import ORDER_AGENT, OWNER
from apps.audit.models import AuditLog
from apps.escrow import otp as escrow_otp
from apps.escrow import services as escrow_services
from apps.escrow.models import (
    EscrowLedgerEntry,
    EscrowTransaction,
    PhoneOTPVerification,
    WhatsAppNotification,
)
from apps.locations.models import Commune
from apps.orders import services as order_services
from apps.orders.forms import new_started_token
from apps.orders.models import Order
from apps.ratings.models import SellerRating

from .conftest import login_verified, make_manager

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def fast_checkout(settings):
    settings.CHECKOUT_MIN_SECONDS = 0
    settings.WHATSAPP_PROVIDER = "console"


def _escrow_checkout_data(wilaya, phone="0661000512", **overrides):
    data = {
        "customer_name": "Yacine Client",
        "phone": phone,
        "wilaya": wilaya.pk,
        "commune": Commune.objects.get(wilaya=wilaya, name_fr="Kouba").pk,
        "delivery_type": "home",
        "payment_method": Order.PaymentMethod.ESCROW,
        "address": "Rue Didouche Mourad, Alger",
        "customer_note": "",
        "website": "",
        "started": new_started_token(),
    }
    data.update(overrides)
    return data


def _extract_dev_otp(html: str) -> str:
    match = re.search(r"(\d{6})", html)
    assert match, f"Expected 6-digit dev OTP in fragment: {html}"
    return match.group(1)


# --- Phase 1 & 2: WhatsApp OTP security & checkout enforcement -------------------


def test_whatsapp_otp_lifecycle_cooldown_attempts_expiry_and_no_raw_storage(client, settings):
    settings.DEBUG = True
    phone = "0661223344"

    # Send OTP via HTMX endpoint.
    resp = client.post("/paiement-securise/otp/envoyer/", {"phone": phone})
    assert resp.status_code == 200
    html = resp.content.decode()
    code = _extract_dev_otp(html)

    # Raw OTP must NEVER be persisted in DB (PhoneOTPVerification, WhatsAppNotification, AuditLog).
    otp_rec = PhoneOTPVerification.objects.get()
    assert otp_rec.phone == phone
    assert otp_rec.code_hash != code
    assert code not in otp_rec.code_hash
    wa_log = WhatsAppNotification.objects.get(message_type=WhatsAppNotification.MessageType.OTP)
    assert code not in wa_log.preview_body
    assert "••••••" in wa_log.preview_body
    assert phone not in wa_log.phone_masked

    # Resend cooldown blocks immediate second request.
    cooldown_resp = client.post("/paiement-securise/otp/envoyer/", {"phone": phone})
    assert "patienter" in cooldown_resp.content.decode().lower()

    # Wrong code increments attempts and blocks after OTP_MAX_ATTEMPTS.
    wrong_code = "000000" if code != "000000" else "999999"
    for _ in range(settings.OTP_MAX_ATTEMPTS):
        bad = client.post(
            "/paiement-securise/otp/verifier/", {"phone": phone, "otp_code": wrong_code}
        )
        assert bad.status_code == 200
        assert "Numéro WhatsApp vérifié" not in bad.content.decode()
    otp_rec.refresh_from_db()
    assert otp_rec.attempts == settings.OTP_MAX_ATTEMPTS

    # Even the right code is rejected once attempts are exhausted.
    blocked = client.post("/paiement-securise/otp/verifier/", {"phone": phone, "otp_code": code})
    assert "Trop de tentatives" in blocked.content.decode()

    # After cooldown, requesting a fresh OTP works; expired OTP fails cleanly.
    PhoneOTPVerification.objects.update(created_at=timezone.now() - timedelta(minutes=5))
    settings.DEBUG = False
    # When DEBUG=False, dev OTP code is NEVER exposed in HTML.
    prod_resp = client.post("/paiement-securise/otp/envoyer/", {"phone": phone})
    assert "Mode développement" not in prod_resp.content.decode()

    # Expire it and confirm verify fails.
    PhoneOTPVerification.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    with pytest.raises(escrow_otp.OTPExpired):
        escrow_otp.verify_otp(phone, "123456")


def test_escrow_checkout_requires_matching_otp_verified_phone(client, stocked, wilaya, settings):
    settings.DEBUG = True
    variant = stocked(qty=5, price=10000)
    client.post("/panier/ajouter/", {"variant": variant.pk, "quantity": 1})

    # Unverified phone is rejected for escrow checkout (default payment method).
    unverified = client.post("/commander/", _escrow_checkout_data(wilaya, phone="0661000999"))
    assert unverified.status_code == 200
    assert "phone" in unverified.context["form"].errors
    assert not Order.objects.exists()

    # Verify phone A via WhatsApp OTP.
    send_html = client.post("/paiement-securise/otp/envoyer/", {"phone": "0661000999"}).content
    code = _extract_dev_otp(send_html.decode())
    ver_html = client.post(
        "/paiement-securise/otp/verifier/", {"phone": "0661000999", "otp_code": code}
    ).content.decode()
    assert "Numéro WhatsApp vérifié" in ver_html

    # Changing the phone number after verifying phone A must STILL be rejected!
    swapped = client.post("/commander/", _escrow_checkout_data(wilaya, phone="0551999888"))
    assert swapped.status_code == 200
    assert "phone" in swapped.context["form"].errors
    assert not Order.objects.exists()

    # Submitting with the verified phone succeeds and creates an AWAITING_DEPOSIT escrow (5% fee).
    ok = client.post("/commander/", _escrow_checkout_data(wilaya, phone="0661000999"))
    assert ok.status_code == 302
    order = Order.objects.get()
    assert order.payment_method == Order.PaymentMethod.ESCROW
    assert order.phone_verified_at is not None
    escrow = order.escrow
    assert escrow.status == EscrowTransaction.Status.AWAITING_DEPOSIT
    assert escrow.gross_amount == Decimal("10400.00")  # 10000 + 400 delivery
    assert escrow.commission_rate == Decimal("0.05")
    assert escrow.platform_fee == Decimal("520.00")
    assert escrow.seller_net_amount == Decimal("9880.00")
    assert escrow.gross_amount == escrow.platform_fee + escrow.seller_net_amount


# --- Phase 3 & 4: Deposit, WhatsApp receipt & STRICT buyer-only release ----------


def test_deposit_whatsapp_receipt_and_strict_buyer_only_release(
    client, stocked, wilaya, superadmin, settings, django_capture_on_commit_callbacks
):
    settings.DEBUG = True
    seller = make_manager(
        "secret_escrow_seller",
        OWNER,
        email="escrow-seller-private@example.com",
        first_name="PrivateFirstEscrow",
        last_name="PrivateLastEscrow",
    )
    variant = stocked(qty=5, price=20000, owner=seller)

    # Buyer completes OTP + escrow checkout.
    buyer_client = client.__class__()
    buyer_client.post("/panier/ajouter/", {"variant": variant.pk, "quantity": 1})
    send_html = buyer_client.post(
        "/paiement-securise/otp/envoyer/", {"phone": "0771888999"}
    ).content.decode()
    code = _extract_dev_otp(send_html)
    buyer_client.post("/paiement-securise/otp/verifier/", {"phone": "0771888999", "otp_code": code})
    confirm_url = buyer_client.post(
        "/commander/", _escrow_checkout_data(wilaya, phone="0771888999")
    ).url
    token = confirm_url.strip("/").split("/")[-1]
    order = Order.objects.get()
    escrow = order.escrow

    # Confirmation page shows PDF receipt upload (never the old text reference button).
    awaiting_html = buyer_client.get(confirm_url).content.decode()
    assert 'name="payment_receipt"' in awaiting_html
    assert 'accept="application/pdf,.pdf"' in awaiting_html
    assert "Envoyer le reçu de paiement (PDF)" in awaiting_html
    assert "Envoyer la référence" not in awaiting_html

    try:
        ar_awaiting = buyer_client.get(f"/ar{confirm_url}").content.decode()
        assert "إرسال وصل الدفع (PDF)" in ar_awaiting
        assert "إرسال المرجع" not in ar_awaiting
    finally:
        translation.activate("fr")

    # Spoofed/non-PDF/oversized uploads are rejected and never attach a receipt.
    fake_pdf = SimpleUploadedFile(
        "fake.pdf", b"<html>not a pdf</html>", content_type="application/pdf"
    )
    buyer_client.post(f"/commande/{token}/recu-paiement/", {"payment_receipt": fake_pdf})
    escrow.refresh_from_db()
    assert not escrow.payment_receipt

    wrong_ext = SimpleUploadedFile("photo.jpg", b"%PDF-1.4\n%%EOF\n", content_type="image/jpeg")
    buyer_client.post(f"/commande/{token}/recu-paiement/", {"payment_receipt": wrong_ext})
    escrow.refresh_from_db()
    assert not escrow.payment_receipt

    # Valid PDF receipt uploads cleanly while status STAYS AWAITING_DEPOSIT (cannot self-fund).
    valid_pdf = SimpleUploadedFile(
        "recu-baridimob.pdf",
        b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n",
        content_type="application/pdf",
    )
    up_resp = buyer_client.post(f"/commande/{token}/recu-paiement/", {"payment_receipt": valid_pdf})
    assert up_resp.status_code == 302
    escrow.refresh_from_db()
    assert escrow.status == EscrowTransaction.Status.AWAITING_DEPOSIT
    assert bool(escrow.payment_receipt)
    assert escrow.payment_receipt_uploaded_at is not None

    # Buyer can view their own uploaded PDF via token.
    buyer_pdf = buyer_client.get(f"/commande/{token}/recu-paiement/voir/")
    assert buyer_pdf.status_code == 200
    assert buyer_pdf["Content-Type"] == "application/pdf"
    assert b"".join(buyer_pdf.streaming_content).startswith(b"%PDF-")

    # Dev simulation endpoint is strictly 404 when DEBUG=False.
    settings.DEBUG = False
    assert buyer_client.post(f"/commande/{token}/simuler-depot/").status_code == 404
    settings.DEBUG = True

    # Non-superuser (seller) CANNOT view buyer receipt PDF, confirm deposit, or access admin escrow.
    seller_client = client.__class__()
    login_verified(seller_client, seller)
    assert seller_client.get("/gestion/escrow/").status_code == 403
    assert seller_client.get(f"/gestion/escrow/{escrow.pk}/recu/").status_code == 403
    assert (
        seller_client.post(
            f"/gestion/escrow/{escrow.pk}/action/", {"action": "confirm_deposit"}
        ).status_code
        == 403
    )
    with pytest.raises(escrow_services.EscrowPermissionDenied):
        escrow_services.confirm_deposit_received(escrow, admin_user=seller)

    # Superuser inspects buyer's PDF receipt in /gestion/escrow/ and downloads it cleanly.
    admin_list_html = client.get("/gestion/escrow/").content.decode()
    assert f"/gestion/escrow/{escrow.pk}/recu/" in admin_list_html
    assert "Voir le reçu PDF" in admin_list_html
    # Organisation sidebar shows Séquestre (Admin) and hides seller Paiements link.
    assert 'href="/gestion/escrow/"' in admin_list_html
    assert 'href="/gestion/paiements/"' not in admin_list_html
    admin_pdf = client.get(f"/gestion/escrow/{escrow.pk}/recu/")
    assert admin_pdf.status_code == 200
    assert admin_pdf["Content-Type"] == "application/pdf"
    assert b"".join(admin_pdf.streaming_content).startswith(b"%PDF-")

    # Platform superuser confirms deposit -> FUNDS_HELD + auto-CONFIRMED order + ledger + WhatsApp.
    with django_capture_on_commit_callbacks(execute=True):
        resp = client.post(
            f"/gestion/escrow/{escrow.pk}/action/",
            {"action": "confirm_deposit", "reference": "BMOB-998877"},
        )
    assert resp.status_code == 302
    escrow.refresh_from_db()
    order.refresh_from_db()
    assert escrow.status == EscrowTransaction.Status.FUNDS_HELD
    assert escrow.funded_at is not None
    assert order.status == Order.Status.CONFIRMED
    assert EscrowLedgerEntry.objects.filter(
        escrow=escrow,
        event_type=EscrowLedgerEntry.EventType.DEPOSIT_RECEIVED,
        amount=escrow.gross_amount,
    ).exists()
    wa_paid = WhatsAppNotification.objects.get(
        order=order, message_type=WhatsAppNotification.MessageType.PAYMENT_RECEIVED
    )
    assert order.public_ref in wa_paid.preview_body
    assert seller.seller_code in wa_paid.preview_body
    # Strict seller anonymity in WhatsApp notification!
    for secret in (seller.username, seller.first_name, seller.last_name, seller.email):
        assert secret not in wa_paid.preview_body

    # Seller ships immediately (no manual confirm needed) and marks DELIVERED:
    # escrow MUST STILL stay FUNDS_HELD (never auto-released!).
    order_services.change_status(order, Order.Status.SHIPPED, user=seller)
    order_services.change_status(order, Order.Status.DELIVERED, user=seller)
    escrow.refresh_from_db()
    assert escrow.status == EscrowTransaction.Status.FUNDS_HELD
    assert escrow.released_at is None

    # Seller order detail page has ZERO release/admin buttons and links only to seller wallet.
    seller_order_html = seller_client.get(
        f"/gestion/commandes/{order.public_ref}/"
    ).content.decode()
    assert "confirmer-reception" not in seller_order_html
    assert "Fonds sécurisés" in seller_order_html
    assert 'href="/gestion/paiements/"' in seller_order_html
    assert 'href="/gestion/escrow/"' not in seller_order_html

    # Organisation order detail links directly to Séquestre (Admin).
    admin_order_html = client.get(f"/gestion/commandes/{order.public_ref}/").content.decode()
    assert f"/gestion/escrow/?q={order.public_ref}" in admin_order_html

    # Rating is STILL blocked until buyer confirms satisfaction and releases escrow!
    assert (
        buyer_client.post(
            f"/commande/{token}/evaluer/", {"score": "5", "comment": "Hi"}
        ).status_code
        == 403
    )
    assert not SellerRating.objects.exists()

    # Confirmation & rating pages show the buyer release CTA ("L'opération est terminée...").
    confirm_html = buyer_client.get(confirm_url).content.decode()
    assert "L&#x27;opération est terminée, je suis satisfait" in confirm_html or (
        "L'opération est terminée, je suis satisfait" in confirm_html
    )
    for secret in (seller.username, seller.first_name, seller.last_name, seller.email):
        assert secret not in confirm_html

    # Buyer clicks "L'opération est terminée, je suis satisfait" -> RELEASED + commission ledger!
    with django_capture_on_commit_callbacks(execute=True):
        rel = buyer_client.post(f"/commande/{token}/confirmer-reception/")
    assert rel.status_code == 302
    assert rel.url == f"/commande/{token}/evaluer/"
    escrow.refresh_from_db()
    assert escrow.status == EscrowTransaction.Status.RELEASED
    assert escrow.buyer_confirmed_at is not None
    assert escrow.released_at is not None
    assert EscrowLedgerEntry.objects.filter(
        escrow=escrow,
        event_type=EscrowLedgerEntry.EventType.BUYER_CONFIRMED_RELEASE,
        amount=escrow.seller_net_amount,
    ).exists()
    assert EscrowLedgerEntry.objects.filter(
        escrow=escrow,
        event_type=EscrowLedgerEntry.EventType.COMMISSION_DEDUCTED,
        amount=escrow.platform_fee,
    ).exists()
    assert WhatsAppNotification.objects.filter(
        order=order, message_type=WhatsAppNotification.MessageType.ESCROW_RELEASED
    ).exists()

    # Second release attempt is strictly rejected (403, no double release!).
    dup = buyer_client.post(f"/commande/{token}/confirmer-reception/")
    assert dup.status_code == 403
    assert (
        EscrowLedgerEntry.objects.filter(
            escrow=escrow, event_type=EscrowLedgerEntry.EventType.BUYER_CONFIRMED_RELEASE
        ).count()
        == 1
    )

    # Rating is now unlocked and succeeds cleanly!
    rate_post = buyer_client.post(
        f"/commande/{token}/evaluer/", {"score": "5", "comment": "Parfait"}
    )
    assert rate_post.status_code == 302
    assert SellerRating.objects.filter(order=order, score=5).exists()

    # Superuser marks seller payout sent -> PAID_OUT.
    pay_resp = client.post(
        f"/gestion/escrow/{escrow.pk}/action/",
        {"action": "mark_paid_out", "reference": "VIR-SELLER-001"},
    )
    assert pay_resp.status_code == 302
    escrow.refresh_from_db()
    assert escrow.status == EscrowTransaction.Status.PAID_OUT
    assert escrow.payout_reference == "VIR-SELLER-001"
    assert EscrowLedgerEntry.objects.filter(
        escrow=escrow,
        event_type=EscrowLedgerEntry.EventType.SELLER_PAYOUT_SENT,
        amount=escrow.seller_net_amount,
    ).exists()


def test_buyer_confirm_on_shipped_order_auto_marks_delivered(stocked, wilaya, superadmin):
    seller = make_manager("ship_seller", OWNER)
    v = stocked(qty=5, price=10000, owner=seller)
    order, _token = order_services.place_order(
        lines=[(v.pk, 1)],
        customer={
            "customer_name": "Client Ship",
            "phone": "0661123456",
            "wilaya": wilaya,
            "commune": None,
            "commune_name": "Kouba",
            "address": "Rue Test",
            "delivery_type": Order.DeliveryType.HOME,
            "payment_method": Order.PaymentMethod.ESCROW,
        },
    )
    escrow_services.confirm_deposit_received(order.escrow, admin_user=superadmin)
    order.refresh_from_db()
    assert order.status == Order.Status.CONFIRMED
    order_services.change_status(order, Order.Status.SHIPPED, user=seller)

    escrow_services.buyer_confirm_and_release(order)
    order.refresh_from_db()
    assert order.status == Order.Status.DELIVERED
    assert order.delivered_at is not None
    assert order.escrow.status == EscrowTransaction.Status.RELEASED


# --- Dispute, Refund, Ledger Immutability & DB Check Constraints -----------------


def test_dispute_freezes_funds_and_superuser_can_refund(
    client, stocked, wilaya, superadmin, django_capture_on_commit_callbacks
):
    seller = make_manager("dispute_seller", OWNER)
    v = stocked(qty=5, price=12000, owner=seller)
    order, token = order_services.place_order(
        lines=[(v.pk, 1)],
        customer={
            "customer_name": "Client Litige",
            "phone": "0551444555",
            "wilaya": wilaya,
            "commune": None,
            "commune_name": "Kouba",
            "address": "Rue Litige",
            "delivery_type": Order.DeliveryType.HOME,
            "payment_method": Order.PaymentMethod.ESCROW,
        },
    )
    escrow_services.confirm_deposit_received(order.escrow, admin_user=superadmin)
    order.refresh_from_db()
    assert order.status == Order.Status.CONFIRMED
    order_services.change_status(order, Order.Status.SHIPPED, user=seller)

    buyer_client = client.__class__()
    with django_capture_on_commit_callbacks(execute=True):
        resp = buyer_client.post(
            f"/commande/{token}/litige/",
            {"dispute_reason": "Produit arrivé endommagé dans le carton."},
        )
    assert resp.status_code == 302
    order.escrow.refresh_from_db()
    assert order.escrow.status == EscrowTransaction.Status.DISPUTED
    assert WhatsAppNotification.objects.filter(
        order=order, message_type=WhatsAppNotification.MessageType.DISPUTE_OPENED
    ).exists()

    # Normal buyer release is blocked while DISPUTED.
    assert buyer_client.post(f"/commande/{token}/confirmer-reception/").status_code == 403

    # Superuser resolves dispute with refund.
    res = client.post(
        f"/gestion/escrow/{order.escrow.pk}/action/",
        {"action": "resolve_refund", "note": "Preuve photo validée, remboursement complet."},
    )
    assert res.status_code == 302
    order.escrow.refresh_from_db()
    assert order.escrow.status == EscrowTransaction.Status.REFUNDED
    assert order.escrow.refunded_at is not None
    assert AuditLog.objects.filter(action="séquestre : litige résolu").exists()


def test_ledger_is_immutable_and_db_constraints_enforce_exact_math(stocked, wilaya, superadmin):
    seller = make_manager("ledger_seller", OWNER)
    v = stocked(qty=5, price=10000, owner=seller)
    order, _ = order_services.place_order(
        lines=[(v.pk, 1)],
        customer={
            "customer_name": "Client Ledger",
            "phone": "0661777888",
            "wilaya": wilaya,
            "commune": None,
            "commune_name": "Kouba",
            "address": "Rue Ledger",
            "delivery_type": Order.DeliveryType.HOME,
            "payment_method": Order.PaymentMethod.ESCROW,
        },
    )
    escrow_services.confirm_deposit_received(order.escrow, admin_user=superadmin)
    entry = EscrowLedgerEntry.objects.get(escrow=order.escrow)

    with pytest.raises(ValueError, match="immuables"):
        entry.amount = Decimal("1.00")
        entry.save()
    with pytest.raises(ValueError, match="supprimées"):
        entry.delete()

    # DB CHECK constraint forbids gross_amount != platform_fee + seller_net_amount.
    with pytest.raises(IntegrityError), transaction.atomic():
        EscrowTransaction.objects.filter(pk=order.escrow.pk).update(platform_fee=Decimal("999.00"))


# --- Tenant Isolation, Strict CSP & Arabic RTL -----------------------------------


def test_seller_wallet_tenant_isolation_csp_and_arabic_rtl(client, stocked, wilaya, superadmin):
    owner_a = make_manager("wallet_owner_a", OWNER, email="wa@example.com")
    owner_b = make_manager("wallet_owner_b", OWNER, email="wb@example.com")
    v_a = stocked(qty=5, price=10000, slug="prod-wa", owner=owner_a)
    v_b = stocked(qty=5, price=25000, slug="prod-wb", owner=owner_b)

    order_a, token_a = order_services.place_order(
        lines=[(v_a.pk, 1)],
        customer={
            "customer_name": "Client A",
            "phone": "0661111222",
            "wilaya": wilaya,
            "commune": None,
            "commune_name": "Kouba",
            "address": "Rue A",
            "delivery_type": Order.DeliveryType.HOME,
            "payment_method": Order.PaymentMethod.ESCROW,
        },
    )
    order_b, _ = order_services.place_order(
        lines=[(v_b.pk, 1)],
        customer={
            "customer_name": "Client B",
            "phone": "0661333444",
            "wilaya": wilaya,
            "commune": None,
            "commune_name": "Kouba",
            "address": "Rue B",
            "delivery_type": Order.DeliveryType.HOME,
            "payment_method": Order.PaymentMethod.ESCROW,
        },
    )
    escrow_services.confirm_deposit_received(order_a.escrow, admin_user=superadmin)
    escrow_services.confirm_deposit_received(order_b.escrow, admin_user=superadmin)

    # Owner A sees ONLY their own status-category totals (no per-order rows or admin actions).
    client_a = client.__class__()
    login_verified(client_a, owner_a)
    wallet_resp = client_a.get("/gestion/paiements/")
    wallet_html = wallet_resp.content.decode()
    assert wallet_resp.context["total_count"] == 1
    assert wallet_resp.context["held_net"] == order_a.escrow.seller_net_amount
    assert wallet_resp.context["total_gross"] == order_a.escrow.gross_amount
    assert "Totaux par catégorie" in wallet_html
    assert "Lecture seule" in wallet_html
    # No per-order listing, no other seller's totals, and no admin confirmation/payout controls.
    assert order_a.public_ref not in wallet_html
    assert order_b.public_ref not in wallet_html
    assert "confirm_deposit" not in wallet_html
    assert "mark_paid_out" not in wallet_html
    assert 'href="/gestion/escrow/"' not in wallet_html
    assert 'href="/gestion/paiements/"' in wallet_html

    # Agent commandes also gets tenant-scoped totals only on /gestion/paiements/, never /gestion/escrow/.
    agent_a = make_manager("agent_wa", ORDER_AGENT, parent_owner=owner_a)
    client_agent = client.__class__()
    login_verified(client_agent, agent_a)
    agent_wallet_resp = client_agent.get("/gestion/paiements/")
    assert agent_wallet_resp.status_code == 200
    assert agent_wallet_resp.context["total_count"] == 1
    assert agent_wallet_resp.context["held_net"] == order_a.escrow.seller_net_amount
    assert order_b.public_ref not in agent_wallet_resp.content.decode()
    assert client_agent.get("/gestion/escrow/").status_code == 403

    # Strict CSP checks across public confirmation, wallet, and admin escrow console.
    admin_html = client.get("/gestion/escrow/").content.decode()
    assert 'href="/gestion/escrow/"' in admin_html
    assert 'href="/gestion/paiements/"' not in admin_html
    pub_client = client.__class__()
    confirm_html = pub_client.get(f"/commande/{token_a}/").content.decode()
    for name, html in (
        ("wallet", wallet_html),
        ("admin_escrow", admin_html),
        ("confirmation", confirm_html),
    ):
        for script_tag in re.findall(r"<script\b[^>]*>", html, flags=re.IGNORECASE):
            assert "src=" in script_tag, f"Inline script in {name}"
        assert not re.search(r"\son[a-z]+\s*=", html, flags=re.IGNORECASE), name
        assert not re.search(r"\sstyle\s*=", html, flags=re.IGNORECASE), name

    # Arabic RTL rendering on confirmation + dashboard wallet/admin.
    try:
        ar_confirm = pub_client.get(f"/ar/commande/{token_a}/").content.decode()
        assert 'dir="rtl"' in ar_confirm
        assert "تم استلام الدفع وحمايته" in ar_confirm

        client_a.post("/gestion/langue/", {"language": "ar", "next": "/gestion/paiements/"})
        ar_wallet = client_a.get("/gestion/paiements/").content.decode()
        assert 'dir="rtl"' in ar_wallet
        assert "المدفوعات والضمان" in ar_wallet
        assert "المجاميع حسب الفئة" in ar_wallet
        assert "للعرض فقط" in ar_wallet
    finally:
        translation.activate("fr")
