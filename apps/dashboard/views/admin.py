"""Owner settings (delivery fees, team), personal account and the audit log."""

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model, password_validation, update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.models import Group
from django.core.paginator import Paginator
from django.db.models import Q
from django.forms import modelformset_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from django_otp.plugins.otp_static.models import StaticDevice
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.accounts.roles import MANAGER, ORDER_AGENT, ROLE_DESCRIPTIONS, ROLES
from apps.audit.models import AuditLog
from apps.audit.services import record
from apps.locations.models import Wilaya

from ..access import dashboard_view
from ..forms import StyledMixin
from ..scoping import scope_audit, scope_team
from .auth import BACKUP_CODES_SESSION, new_backup_codes

User = get_user_model()

# --- Delivery fees -----------------------------------------------------------------


class WilayaFeeForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Wilaya
        fields = ["is_deliverable", "home_fee", "stopdesk_fee", "estimated_days"]
        # Hooks for the "select all / apply to checked" tools (wilayaBulk in app.js).
        widgets = {
            "is_deliverable": forms.CheckboxInput(attrs={"data-bulk": "check"}),
            "home_fee": forms.NumberInput(attrs={"data-bulk": "home"}),
            "stopdesk_fee": forms.NumberInput(attrs={"data-bulk": "stopdesk"}),
            "estimated_days": forms.NumberInput(attrs={"data-bulk": "days"}),
        }

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("is_deliverable") and (
            cleaned.get("home_fee") is None and cleaned.get("stopdesk_fee") is None
        ):
            self.add_error("is_deliverable", _("Indiquez au moins un tarif."))
        for f in ("home_fee", "stopdesk_fee"):
            if cleaned.get(f) is not None and cleaned[f] < 0:
                self.add_error(f, _("Montant négatif."))
        return cleaned


WilayaFeeFormSet = modelformset_factory(Wilaya, form=WilayaFeeForm, extra=0)


@dashboard_view("locations.change_wilaya")
@require_http_methods(["GET", "POST"])
def delivery_fees(request):
    formset = WilayaFeeFormSet(request.POST or None, queryset=Wilaya.objects.order_by("code"))
    if request.method == "POST" and formset.is_valid():
        changed = {
            str(f.instance): {k: str(f.cleaned_data[k]) for k in f.changed_data}
            for f in formset.forms
            if f.has_changed()
        }
        formset.save()
        if changed:
            record(request, "tarifs de livraison modifiés", changes=changed)
        messages.success(request, _("%(n)s wilaya(s) mise(s) à jour.") % {"n": len(changed)})
        return redirect("dashboard:delivery_fees")
    return render(request, "dashboard/settings/delivery_fees.html", {"formset": formset})


# --- Team -------------------------------------------------------------------------


class ManagerForm(StyledMixin, forms.ModelForm):
    role = forms.ChoiceField(label=_l("Rôle"), choices=[(r, _l(r)) for r in ROLES])
    password1 = forms.CharField(
        label=_l("Mot de passe"),
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        required=False,
    )
    password2 = forms.CharField(
        label=_l("Confirmer le mot de passe"),
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        required=False,
    )

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email", "is_active"]
        labels = {"is_active": _l("Compte actif")}

    def __init__(self, *args, acting_user, **kwargs):
        super().__init__(*args, **kwargs)
        self.acting_user = acting_user
        if not acting_user.is_superuser and self.instance.pk != acting_user.pk:
            self.fields["role"].choices = [(r, _l(r)) for r in (MANAGER, ORDER_AGENT)]
        if self.instance.pk:
            self.initial["role"] = self.instance.role
            self.fields["password1"].help_text = _("Laisser vide pour ne pas changer.")
        else:
            self.fields["password1"].required = self.fields["password2"].required = True
        self.fields["email"].help_text = _("Pour les alertes (stock bas, nouvelles commandes).")

    def clean(self):
        cleaned = super().clean()
        p1, p2 = cleaned.get("password1"), cleaned.get("password2")
        if p1 or p2:
            if p1 != p2:
                self.add_error("password2", _("Les mots de passe ne correspondent pas."))
            else:
                try:
                    password_validation.validate_password(p1, self.instance)
                except forms.ValidationError as exc:
                    self.add_error("password1", exc)
        if self.instance.pk == self.acting_user.pk:
            if not cleaned.get("is_active"):
                self.add_error("is_active", _("Vous ne pouvez pas désactiver votre propre compte."))
            if cleaned.get("role") and cleaned["role"] != self.instance.role:
                self.add_error("role", _("Demandez à un autre propriétaire de changer votre rôle."))
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        if not self.acting_user.is_superuser and not user.pk:
            user.parent_owner = self.acting_user.tenant_owner
        if self.cleaned_data.get("password1"):
            user.set_password(self.cleaned_data["password1"])
        user.save()
        role_groups = Group.objects.filter(name__in=ROLES)
        user.groups.remove(*role_groups)
        user.groups.add(Group.objects.get(name=self.cleaned_data["role"]))
        return user


def has_2fa(user):
    return TOTPDevice.objects.filter(user=user, confirmed=True).exists()


@dashboard_view("accounts.manage_team")
@require_GET
def team(request):
    users = scope_team(User.objects.prefetch_related("groups"), request.user).order_by(
        "-is_active", "username"
    )
    with_2fa = set(
        TOTPDevice.objects.filter(confirmed=True, user__in=users).values_list("user_id", flat=True)
    )
    return render(
        request,
        "dashboard/settings/team.html",
        {"users": users, "with_2fa": with_2fa, "roles": ROLE_DESCRIPTIONS},
    )


@dashboard_view("accounts.manage_team")
@require_http_methods(["GET", "POST"])
def team_edit(request, pk=None):
    if pk:
        member = get_object_or_404(scope_team(User.objects.all(), request.user), pk=pk)
    else:
        member = User(parent_owner=None if request.user.is_superuser else request.user.tenant_owner)
    if member.is_superuser and not request.user.is_superuser:
        messages.error(
            request, _("Ce compte ne peut être modifié que par un super-administrateur.")
        )
        return redirect("dashboard:team")
    form = ManagerForm(request.POST or None, instance=member, acting_user=request.user)
    if request.method == "POST" and form.is_valid():
        member = form.save()
        changes = {
            k: ("•••" if k.startswith("password") else form.cleaned_data[k])
            for k in form.changed_data
        }
        record(request, "gérant modifié" if pk else "gérant créé", member, changes=changes)
        messages.success(
            request,
            _("Compte enregistré.")
            + (
                ""
                if pk
                else " " + _("La double authentification sera demandée à sa première connexion.")
            ),
        )
        return redirect("dashboard:team")
    return render(
        request,
        "dashboard/settings/team_form.html",
        {"form": form, "member": member, "has_2fa": bool(pk) and has_2fa(member)},
    )


@dashboard_view("accounts.manage_team")
@require_POST
def team_reset_2fa(request, pk):
    member = get_object_or_404(scope_team(User.objects.all(), request.user), pk=pk)
    if member.is_superuser and not request.user.is_superuser:
        messages.error(request, _("Non autorisé."))
        return redirect("dashboard:team")
    TOTPDevice.objects.filter(user=member).delete()
    StaticDevice.objects.filter(user=member).delete()
    record(request, "2FA réinitialisée", member)
    messages.success(
        request,
        _("%(user)s devra configurer une nouvelle application à sa prochaine connexion.")
        % {"user": member.get_username()},
    )
    if member.pk == request.user.pk:
        return redirect("dashboard:login")
    return redirect("dashboard:team_edit", pk)


# --- Personal account -------------------------------------------------------------


@dashboard_view()
@require_http_methods(["GET", "POST"])
def account(request):
    form = PasswordChangeForm(request.user, request.POST or None)
    for field in form.fields.values():
        field.widget.attrs["class"] = "field h-10"
    if request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        record(request, "mot de passe changé", user)
        messages.success(request, _("Mot de passe changé."))
        return redirect("dashboard:account")
    static = StaticDevice.objects.filter(user=request.user).first()
    return render(
        request,
        "dashboard/settings/account.html",
        {"form": form, "backup_left": static.token_set.count() if static else 0},
    )


@dashboard_view()
@require_POST
def account_backup_codes(request):
    request.session[BACKUP_CODES_SESSION] = new_backup_codes(request.user)
    record(request, "codes de secours régénérés", request.user)
    return redirect("dashboard:backup_codes")


# --- Audit log -----------------------------------------------------------------------


@dashboard_view("audit.view_auditlog")
@require_GET
def audit_log(request):
    qs = scope_audit(AuditLog.objects.all(), request.user)
    q = request.GET.get("q", "").strip()[:100]
    if q:
        qs = qs.filter(
            Q(action__icontains=q) | Q(actor_name__icontains=q) | Q(object_repr__icontains=q)
        )
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "dashboard/settings/audit.html", {"page_obj": page, "q": q})
