from datetime import date
from decimal import Decimal

from django import forms
from django.core.validators import MinValueValidator, validate_email
from django.db.models import Q
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from app.features import feature_on
from app.models import (
    GmbhGeschaeftsfuehrungMember, LOCALE_CHOICES, Room, Tenant, TenantRoomAssignment, GmbhZeichnungsberechtigung,
)
from app.tenant_access import EDITABLE_COLUMNS


def validate_unique_email(email: str, current_tenant: Tenant | None = None) -> str:
    email = email.strip()
    qs = Tenant.objects.filter(email__iexact=email)
    if current_tenant and current_tenant.pk:
        qs = qs.exclude(pk=current_tenant.pk)
    if qs.exists():
        raise forms.ValidationError(_("Diese E-Mail-Adresse wird bereits verwendet."))

    exclude_username = current_tenant.intranet_username if current_tenant else None
    try:
        from app.ldap_utils import is_ldap_mail_taken
        if is_ldap_mail_taken(email, exclude_username=exclude_username):
            raise forms.ValidationError(_("Diese E-Mail-Adresse wird bereits im Intranet verwendet."))
    except forms.ValidationError:
        raise
    except Exception:
        pass
    return email


class TenantForm(forms.ModelForm):
    # Model column is a plain CharField; declare EmailField so format is validated.
    email = forms.EmailField(required=True)

    class Meta:
        model = Tenant
        fields = EDITABLE_COLUMNS

    def __init__(self, *args, allowed_fields=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Native browser date picker (like the engagement surveys): <input type="date">.
        # Force ISO so existing values prefill and submissions parse under the de-de locale.
        for field in self.fields.values():
            if isinstance(field, forms.DateField):
                field.widget = forms.DateInput(
                    attrs={"type": "date", "class": "ca-input"}, format="%Y-%m-%d"
                )
                field.input_formats = ["%Y-%m-%d"]
        allowed = set(allowed_fields or [])
        for name in list(self.fields):
            if name not in allowed:
                del self.fields[name]
        if "soli_miete_wunsch" in self.fields:
            self.fields["soli_miete_wunsch"].validators.append(MinValueValidator(Decimal("0.00")))
        if "locale" in self.fields:
            # Select over LOCALE_CHOICES ("—" instead of Django's English blank label).
            # An unknown Keycloak code stays selectable so an unrelated edit doesn't wipe it.
            choices = [("", "—"), *LOCALE_CHOICES]
            if (current := self.instance.locale) and current not in dict(choices):
                choices.append((current, current))
            model_field = self.fields["locale"]
            self.fields["locale"] = forms.TypedChoiceField(
                choices=choices, required=False, empty_value=None,
                label=model_field.label, help_text=model_field.help_text,
            )

    def clean_email(self):
        return validate_unique_email(self.cleaned_data["email"], current_tenant=self.instance)


class ProfileSetupForm(forms.Form):
    # No email field (#230): the tenant changes it on the Keycloak account page;
    # the view shows it read-only and checks it's usable.
    phone = forms.CharField(
        label=gettext_lazy("Telefonnummer (optional)"), required=False, max_length=50,
        widget=forms.TextInput(attrs={"class": "ca-input", "type": "tel", "autocomplete": "tel"}),
    )
    mailbox_list_opt_in = forms.ChoiceField(
        label=gettext_lazy("Soll dein Name auf der Briefkastenliste stehen?"),
        choices=(("yes", gettext_lazy("Ja")), ("no", gettext_lazy("Nein"))),
        widget=forms.RadioSelect,
    )
    is_flinta = forms.ChoiceField(
        label=gettext_lazy("Bist du FLINTA*? (Frauen, Lesben, inter, nicht-binär, trans, agender)"),
        choices=(("yes", gettext_lazy("Ja")), ("no", gettext_lazy("Nein"))),
        widget=forms.RadioSelect,
    )

    def __init__(self, *args, tenant=None, **kwargs):
        self.tenant = tenant
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        try:
            validate_email((self.tenant.email or "").strip())
        except forms.ValidationError:
            self.add_error(None, _("Für deinen Intranet-Account ist keine gültige E-Mail-Adresse hinterlegt. "
                                   "Bitte trage sie dort ein und speichere dann hier erneut."))
        return cleaned


class TenantCreateForm(forms.ModelForm):
    """Mietverwaltung adds a tenant manually, before an LDAP account exists —
    intranet_username / intranet_uuid stay NULL. Name + email required; the rest
    of the profile is filled in later on the detail page (model/DB defaults apply)."""

    email = forms.EmailField(required=True)
    create_ldap_account = forms.BooleanField(
        required=False, initial=False,
        label=gettext_lazy("Intranet-Account direkt anlegen"),
    )

    class Meta:
        model = Tenant
        fields = ["first_name", "last_name", "email", "phone"]
        labels = {
            "first_name": gettext_lazy("Vorname"), "last_name": gettext_lazy("Nachname"),
            "email": gettext_lazy("E-Mail"), "phone": gettext_lazy("Telefon"),
        }

    def clean_email(self):
        return validate_unique_email(self.cleaned_data["email"], current_tenant=None)


class RoomFurnitureForm(forms.ModelForm):
    """Room editor for size + Ausstattung (Mietverwaltung + AG Werkstatt)."""

    class Meta:
        model = Room
        fields = ["size_sqm", "has_mattress", "has_bed", "has_table", "has_closet"]
        labels = {
            "size_sqm": gettext_lazy("Größe (m²)"), "has_mattress": gettext_lazy("Matratze"),
            "has_bed": gettext_lazy("Bett"), "has_table": gettext_lazy("Tisch"), "has_closet": gettext_lazy("Schrank"),
        }
        widgets = {"size_sqm": forms.NumberInput(attrs={"step": "0.01", "min": "0", "class": "ca-input"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["size_sqm"].validators.append(MinValueValidator(Decimal("0.00")))


def _check_assignment_invariants(form, cleaned, tenant_id):
    """Field errors for the cartei_db CHECK constraints on tenant_room_assignment,
    so a bad entry re-renders the form instead of failing the INSERT."""
    for earlier, later, msg in (
        ("moved_in", "moved_out", _("Auszug darf nicht vor dem Einzug liegen.")),
        ("key_received", "key_returned", _("Rückgabe darf nicht vor der Ausgabe liegen.")),
        ("mailbox_key_received", "mailbox_key_returned", _("Rückgabe darf nicht vor der Ausgabe liegen.")),
    ):
        if cleaned.get(earlier) and cleaned.get(later) and cleaned[later] < cleaned[earlier]:
            form.add_error(later, msg)
    source = cleaned.get("sublet_of_tenant")
    if source and not cleaned.get("is_sublet"):
        form.add_error("sublet_of_tenant", _("„Untervermietet von“ setzt Untermiete voraus."))
    elif source and tenant_id is not None and source.pk == tenant_id:
        form.add_error("sublet_of_tenant", _("Niemand kann von sich selbst untermieten."))


def _prepare_deposit_fields(form, can_edit_deposit_iban: bool):
    """Only MV/admin with the deposit feature on may see or edit deposit_iban on
    room cards. deposit_amount is intentionally edited solely in deposit_detail
    so saving a room card never wipes an existing deposit amount to NULL."""
    if not feature_on("deposit") or not can_edit_deposit_iban:
        del form.fields["deposit_iban"]


def _tenant_label(t: Tenant, show_realname: bool) -> str:
    if show_realname:
        return str(t)
    return t.preferred_name or f"{t.first_name} {t.last_name}".strip()


class TenantRoomAssignmentForm(forms.ModelForm):
    class Meta:
        model = TenantRoomAssignment
        fields = [
            "room", "moved_in", "moved_out", "mailbox_key_received",
            "mailbox_key_returned", "is_sublet", "sublet_of_tenant",
            "key_received", "key_returned", "deposit_iban",
        ]

    def __init__(self, *args, tenant=None, can_edit_deposit_iban=False, show_realname=True, **kwargs):
        super().__init__(*args, **kwargs)
        # The new-room form on the tenant page has no tenant field; the view sets it on save.
        self.tenant_id = tenant.pk if tenant else self.instance.tenant_id
        self.fields["room"].queryset = Room.objects.select_related("wg__building").order_by(
            "wg__building__name", "wg__name", "name"
        )
        self.fields["room"].label_from_instance = lambda r: f"{r.wg.building.name} · {r.wg.name} · {r.name}"
        self.fields["sublet_of_tenant"].queryset = Tenant.objects.order_by("last_name", "first_name")
        self.fields["sublet_of_tenant"].label_from_instance = lambda t: _tenant_label(t, show_realname)
        self.fields["sublet_of_tenant"].required = False
        _prepare_deposit_fields(self, can_edit_deposit_iban)
        for field in self.fields.values():
            if isinstance(field, forms.DateField):
                field.widget = forms.DateInput(
                    attrs={"type": "date", "class": "ca-input"}, format="%Y-%m-%d"
                )
                field.input_formats = ["%Y-%m-%d"]
            elif hasattr(field, "widget") and not isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs.setdefault("class", "ca-input")
        # Each existing assignment has its own hidden <form id="form-room-{pk}">
        # (per-assignment save/revert). The card's document upload/revoke <form>s
        # sit physically inside the card, so the assignment fields can't be nested
        # in the same form — associate them via the HTML5 form attribute instead.
        # The new-room form (no pk) is a normal wrapping <form>, so it needs no attr.
        if self.instance.pk:
            for field in self.fields.values():
                field.widget.attrs["form"] = f"form-room-{self.instance.pk}"

    def clean(self):
        cleaned = super().clean()
        room, source = cleaned.get("room"), cleaned.get("sublet_of_tenant")
        # "Untervermietet von" must actually rent the selected room (active assignment).
        if room and source:
            today = date.today()
            rents = (
                TenantRoomAssignment.objects.filter(room=room, tenant=source)
                .filter(Q(moved_out__isnull=True) | Q(moved_out__gt=today))
                .exists()
            )
            if not rents:
                self.add_error(
                    "sublet_of_tenant",
                    _("Diese Person mietet das ausgewählte Zimmer nicht."),
                )
        _check_assignment_invariants(self, cleaned, self.tenant_id)
        return cleaned


class RoomAssignmentCreateForm(forms.ModelForm):
    """Create an assignment for a fixed room (WG detail): pick the tenant, the
    room comes from the page. Mirror of TenantRoomAssignmentForm with room↔tenant
    swapped; the room is passed in and set by the view before save."""

    class Meta:
        model = TenantRoomAssignment
        fields = [
            "tenant", "moved_in", "moved_out", "mailbox_key_received",
            "mailbox_key_returned", "is_sublet", "sublet_of_tenant",
            "key_received", "key_returned", "deposit_iban",
        ]

    def __init__(self, *args, room=None, can_edit_deposit_iban=False, show_realname=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.room = room
        self.fields["tenant"].queryset = Tenant.objects.order_by("last_name", "first_name")
        self.fields["tenant"].label_from_instance = lambda t: _tenant_label(t, show_realname)
        self.fields["sublet_of_tenant"].queryset = Tenant.objects.order_by("last_name", "first_name")
        self.fields["sublet_of_tenant"].label_from_instance = lambda t: _tenant_label(t, show_realname)
        self.fields["sublet_of_tenant"].required = False
        _prepare_deposit_fields(self, can_edit_deposit_iban)
        for field in self.fields.values():
            if isinstance(field, forms.DateField):
                field.widget = forms.DateInput(
                    attrs={"type": "date", "class": "ca-input"}, format="%Y-%m-%d"
                )
                field.input_formats = ["%Y-%m-%d"]
            elif not isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs.setdefault("class", "ca-input")

    def clean(self):
        cleaned = super().clean()
        source = cleaned.get("sublet_of_tenant")
        # Same rule as above, against the fixed room this card belongs to.
        if self.room and source:
            today = date.today()
            rents = (
                TenantRoomAssignment.objects.filter(room=self.room, tenant=source)
                .filter(Q(moved_out__isnull=True) | Q(moved_out__gt=today))
                .exists()
            )
            if not rents:
                self.add_error(
                    "sublet_of_tenant",
                    _("Diese Person mietet das ausgewählte Zimmer nicht."),
                )
        tenant = cleaned.get("tenant")
        _check_assignment_invariants(self, cleaned, tenant.pk if tenant else None)
        return cleaned


class StartHandoverForm(forms.Form):
    """Start a room handover: link the outgoing and incoming tenancy of one room.
    Both are assignments OF THAT ROOM (queryset scoped in __init__, so "belongs
    to the room" is automatic), both optional, at least one required. Record-only
    — the handover references existing assignments, never writes them."""
    outgoing_assignment = forms.ModelChoiceField(
        queryset=TenantRoomAssignment.objects.none(), required=False, label="Zieht aus")
    incoming_assignment = forms.ModelChoiceField(
        queryset=TenantRoomAssignment.objects.none(), required=False, label="Zieht ein")

    def __init__(self, *args, room, **kwargs):
        super().__init__(*args, **kwargs)
        qs = (TenantRoomAssignment.objects.filter(room=room)
              .select_related("tenant").order_by("-moved_in"))
        for name in ("outgoing_assignment", "incoming_assignment"):
            self.fields[name].queryset = qs
            self.fields[name].widget.attrs["class"] = "ca-input"
            self.fields[name].label_from_instance = lambda a: (
                f"{a.tenant.first_name} {a.tenant.last_name} "
                f"({a.moved_in}–{a.moved_out or '…'})")

    def clean(self):
        cleaned = super().clean()
        out_, in_ = cleaned.get("outgoing_assignment"), cleaned.get("incoming_assignment")
        if not out_ and not in_:
            raise forms.ValidationError(
                "Mindestens eine Seite (Auszug oder Einzug) muss gewählt sein.")
        if out_ and in_ and out_ == in_:
            raise forms.ValidationError(
                "Aus- und einziehendes Mietverhältnis dürfen nicht identisch sein.")
        return cleaned


class _TermForm(forms.ModelForm):
    """A person's term (Beginn/Ende, empty Ende = ongoing), one table row per form
    on the Geschäftsführung page. A <form> can't wrap a table row, so the inputs
    attach to the row's form via the HTML form attribute (form_id); ID_PREFIX
    keeps the input ids unique."""
    ID_PREFIX = ""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        row = self.instance.pk or "new"
        self.auto_id = f"id_{self.ID_PREFIX}{row}_%s"
        self.form_id = f"term-{self.ID_PREFIX}-{row}"
        for name, field in self.fields.items():
            if name in ("starts_on", "ends_on"):
                field.widget = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
                field.input_formats = ["%Y-%m-%d"]
            field.widget.attrs.update({"class": "ca-input ca-input-sm", "form": self.form_id,
                                       "aria-label": field.label})
        if "tenant" in self.fields:
            self.fields["tenant"].queryset = Tenant.objects.order_by("last_name", "first_name")
            self.fields["tenant"].label_from_instance = lambda t: f"{t.last_name}, {t.first_name}"
            self.fields["tenant"].empty_label = "—"

    def clean(self):
        cleaned = super().clean()
        starts_on, ends_on = cleaned.get("starts_on"), cleaned.get("ends_on")
        if starts_on and ends_on and ends_on < starts_on:
            self.add_error("ends_on", _("Das Ende darf nicht vor dem Beginn liegen."))
        return cleaned


class GmbhGeschaeftsfuehrungMemberForm(_TermForm):
    """One Geschäftsführung term; empty "Ende" = still in office."""
    ID_PREFIX = "gf"

    class Meta:
        model = GmbhGeschaeftsfuehrungMember
        fields = ["tenant", "starts_on", "ends_on"]
        labels = {
            "tenant": gettext_lazy("Person"), "starts_on": gettext_lazy("Beginn"),
            "ends_on": gettext_lazy("Ende"),
        }


class GmbhZeichnungsberechtigungForm(_TermForm):
    """Someone allowed to sign for the GmbH without being on the Geschäftsführung."""
    ID_PREFIX = "zb"

    class Meta:
        model = GmbhZeichnungsberechtigung
        fields = ["tenant", "starts_on", "ends_on"]
        labels = {
            "tenant": gettext_lazy("Person"), "starts_on": gettext_lazy("Beginn"),
            "ends_on": gettext_lazy("Ende"),
        }
