import logging

import pytest

from apps.core.logging import MASK, RedactPhoneFilter

pytestmark = pytest.mark.django_db


def test_healthz_reports_ok_and_is_not_cached(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.content == b"ok"
    assert "no-cache" in response["Cache-Control"]


def test_home_is_french_left_to_right_by_default(client):
    response = client.get("/")
    html = response.content.decode()
    assert response.status_code == 200
    assert 'lang="fr" dir="ltr"' in html
    assert "Payez à la réception" in html


def test_home_in_arabic_is_right_to_left(client):
    response = client.get("/ar/")
    html = response.content.decode()
    assert response.status_code == 200
    assert 'lang="ar" dir="rtl"' in html
    assert "الدفع عند الاستلام" in html


def test_unknown_page_uses_custom_404(client):
    response = client.get("/nexiste-pas/")
    assert response.status_code == 404


@pytest.mark.parametrize(
    "message",
    [
        "Client 0661234512 injoignable",
        "Client 06 61 23 45 12 injoignable",
        "Client +213 661 23 45 12 injoignable",
        "Client 00213661234512 injoignable",
        "Fixe 021 23 45 67",
    ],
)
def test_log_filter_masks_algerian_phone_numbers(message):
    record = logging.LogRecord("x", logging.INFO, __file__, 1, message, None, None)
    RedactPhoneFilter().filter(record)
    assert MASK in record.getMessage()
    assert "45" not in record.getMessage()


def test_log_filter_masks_phone_numbers_passed_as_arguments():
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "Appel %s", ("0770112233",), None)
    RedactPhoneFilter().filter(record)
    assert record.getMessage() == f"Appel {MASK}"


def test_log_filter_leaves_other_numbers_alone():
    message = "Commande K7M-4Q9P total 12500 DA le 2026-10-29"
    record = logging.LogRecord("x", logging.INFO, __file__, 1, message, None, None)
    RedactPhoneFilter().filter(record)
    assert record.getMessage() == message
