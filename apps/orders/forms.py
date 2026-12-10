import re
import time

from django import forms
from django.conf import settings
from django.core import signing
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _

from apps.locations.models import Commune, Wilaya

from .models import Order

PHONE_RE = re.compile(r"^(?:\+213|00213|0)([567]\d{8})$")
STARTED_SALT = "checkout-started"


def normalize_phone(raw: str) -> str | None:
    """Algerian mobile number in any common form → "0XXXXXXXXX", or None if invalid."""
    match = PHONE_RE.match(re.sub(r"[\s.\-()]", "", raw or ""))
    return "0" + match.group(1) if match else None


def orderable_wilayas():
    return Wilaya.objects.filter(is_deliverable=True).filter(
        Q(home_fee__isnull=False) | Q(stopdesk_fee__isnull=False)
    )


def new_started_token() -> str:
    return signing.dumps(int(time.time()), salt=STARTED_SALT)


class CheckoutForm(forms.Form):
    customer_name = forms.CharField(label=_("Nom et prénom"), min_length=3, max_length=120)
    phone = forms.CharField(label=_("Numéro de téléphone"), max_length=20)
    wilaya = forms.ModelChoiceField(label=_("Wilaya"), queryset=orderable_wilayas())
    commune = forms.ModelChoiceField(
        label=_("Commune"), queryset=Commune.objects.none(), required=False
    )
    commune_name = forms.CharField(label=_("Commune"), max_length=100, required=False)
    delivery_type = forms.ChoiceField(
        label=_("Mode de livraison"), choices=Order.DeliveryType.choices
    )
    payment_method = forms.ChoiceField(
        label=_("Mode de paiement"),
        choices=Order.PaymentMethod.choices,
        required=False,
    )
    address = forms.CharField(label=_("Adresse de livraison"), min_length=5, max_length=300)
    customer_note = forms.CharField(label=_("Remarque"), max_length=300, required=False)
    # Anti-spam: a field humans never see, and the signed time the form was displayed.
    website = forms.CharField(required=False)
    started = forms.CharField()

    def __init__(self, *args, verified_phone: str | None = None, **kwargs):
        self.verified_phone = verified_phone
        super().__init__(*args, **kwargs)
        self.selected_wilaya = None
        try:
            self.selected_wilaya = orderable_wilayas().get(pk=int(self.data.get("wilaya", "")))
        except (ValueError, Wilaya.DoesNotExist):
            pass
        communes = (
            Commune.objects.filter(wilaya=self.selected_wilaya, is_active=True).order_by(
                "name_ar" if get_language() == "ar" else "name_fr"
            )
            if self.selected_wilaya
            else Commune.objects.none()
        )
        self.fields["commune"].queryset = communes
        self.has_communes = communes.exists()

    def clean_phone(self):
        phone = normalize_phone(self.cleaned_data["phone"])
        if not phone:
            raise forms.ValidationError(
                _("Entrez un numéro de mobile algérien valide (05, 06 ou 07 suivi de 8 chiffres).")
            )
        return phone

    def clean_website(self):
        if self.cleaned_data["website"]:
            raise forms.ValidationError("spam")
        return ""

    def clean_started(self):
        try:
            started = signing.loads(
                self.cleaned_data["started"],
                salt=STARTED_SALT,
                max_age=settings.CHECKOUT_MAX_AGE_SECONDS,
            )
        except signing.BadSignature:
            raise forms.ValidationError("expired") from None
        if time.time() - started < settings.CHECKOUT_MIN_SECONDS:
            raise forms.ValidationError("too fast")
        return started

    def clean(self):
        cleaned = super().clean()
        if "website" in self.errors or "started" in self.errors:
            # Same vague message for bots and for a page left open too long.
            raise forms.ValidationError(
                _("Le formulaire a expiré. Vérifiez vos informations et validez à nouveau.")
            )
        wilaya = cleaned.get("wilaya")
        if not wilaya:
            return cleaned

        if self.has_communes:
            if not cleaned.get("commune"):
                self.add_error("commune", _("Choisissez votre commune."))
            else:
                cleaned["commune_name"] = cleaned["commune"].name_fr
        elif not cleaned.get("commune_name", "").strip():
            self.add_error("commune_name", _("Indiquez votre commune."))

        delivery = cleaned.get("delivery_type")
        fee = wilaya.home_fee if delivery == Order.DeliveryType.HOME else wilaya.stopdesk_fee
        if delivery and fee is None:
            self.add_error(
                "delivery_type", _("Ce mode de livraison n'est pas disponible pour votre wilaya.")
            )

        payment_method = cleaned.get("payment_method") or Order.PaymentMethod.ESCROW
        cleaned["payment_method"] = payment_method
        phone = cleaned.get("phone")
        if payment_method == Order.PaymentMethod.ESCROW and phone:
            if self.verified_phone != phone:
                self.add_error(
                    "phone",
                    _(
                        "Veuillez vérifier votre numéro sur WhatsApp avec le code à 6 chiffres "
                        "avant de confirmer la commande."
                    ),
                )
            else:
                cleaned["phone_verified_at"] = timezone.now()
        else:
            cleaned["phone_verified_at"] = None
        return cleaned
