"""Cross-view helpers shared by the tenant and WG views. Extracted from
tenant.py so rooms.py can reuse them without a circular import."""
import logging
import mimetypes
from datetime import timedelta

from django.http import HttpResponse
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.http import content_disposition_header, url_has_allowed_host_and_scheme
from django.utils.translation import gettext

from app.forms import TenantRoomAssignmentForm
from app.ldap_utils import FreeIPADisabled, set_ldap_mail
from app.models import Tenant, TenantRoomAssignment
from app.tenant_access import can_edit, visible_fields

logger = logging.getLogger(__name__)


def redirect_next(request, default="/"):
    """Redirect to POST ?next= when it's a same-host URL, else to default."""
    nxt = request.POST.get("next", "")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(nxt)
    return redirect(default)


def write_through_email(form, tenant, request=None) -> bool:
    """FreeIPA `mail` is the email SSOT for linked tenants (CArtei#70): push a
    changed address there BEFORE the DB save. On failure flag the field and
    return False — the caller must then not save, or the next cache refresh
    would silently revert the edit. Sets tenant.email_refreshed_at on success."""
    email = form.cleaned_data["email"]
    if not tenant.intranet_username or Tenant.objects.filter(pk=tenant.pk, email__iexact=email).exists():
        return True
    if request is not None and getattr(request, "impersonator", None):
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied
    try:
        set_ldap_mail(tenant.intranet_username, email)
    except FreeIPADisabled as exc:
        form.add_error("email", str(exc))
        return False
    except Exception as exc:
        logger.error("Email write-through failed for tenant %s: %s", tenant.pk, exc)
        err_msg = str(exc).lower()
        if "mail" in err_msg and ("unique" in err_msg or "already exists" in err_msg or "duplicate" in err_msg):
            form.add_error("email", gettext("Diese E-Mail-Adresse wird bereits im Intranet verwendet."))
        else:
            form.add_error("email", gettext("Konnte nicht ins Intranet (FreeIPA) übernommen werden — nicht gespeichert."))
        return False
    tenant.email_refreshed_at = timezone.now()
    return True


def inline_file_response(doc):
    """Serve stored document/proof bytes inline (opens in the browser tab).
    CSP sandbox neutralises scripts in a crafted PDF so inline viewing can't run
    same-origin JS; content_disposition_header escapes the user-supplied filename.
    Used by the document, assignment-document and enrollment-proof downloads."""
    content_type, _ = mimetypes.guess_type(doc.file_name)
    response = HttpResponse(bytes(doc.file_data), content_type=content_type or "application/octet-stream")
    response["Content-Disposition"] = content_disposition_header(as_attachment=False, filename=doc.file_name)
    response["Content-Security-Policy"] = "sandbox"
    response["Cache-Control"] = "private, no-store"
    return response

# Statuses that clear the engagement flag: being reported active in an AG.
ACTIVE_STATES = {"AKTIV", "ZU_AKTIV"}

# Belegium may edit an assignment's room data only for future move-ins and the
# first two weeks after move-in (moved_in >= today - 14d); read-only afterwards.
BELEGIUM_EDIT_WINDOW = timedelta(days=14)


def display(tenant):
    return tenant.preferred_name or f"{tenant.first_name} {tenant.last_name}".strip()


def shows_realname(roles):
    """May these roles see the real name behind a preferred name? In every list:
    tenant list, AG overview."""
    visible = visible_fields(roles)
    return "first_name" in visible or "clearance_grant" in visible  # granters check the Klarname


def engagement_verdict(results):
    """True = flagged for the Clustersprechende (not meeting engagement). One
    'aktiv'/'zu aktiv' AG clears it; insufficient/inactive/no report flags it."""
    return not any(r.status in ACTIVE_STATES for r in results)


def assignment_editable_by(a, roles, today):
    """Who may edit an assignment's room data. MV/admin: always. Belegium: only
    inside the move-in window. Everyone else (owner): never."""
    if can_edit(roles, "room_assignments_any_time"):
        return True
    if can_edit(roles, "room_assignments_view"):  # Belegium: inside the window only
        return a.moved_in >= today - BELEGIUM_EDIT_WINDOW
    return False


def submitted_assignment_forms(request, roles, today, scope_qs):
    """Bind + authorize a TenantRoomAssignmentForm for each submitted
    assignment_id that lives in scope_qs and is editable by roles."""
    can_edit_iban = can_edit(roles, "deposit_iban")
    realname = shows_realname(roles)
    forms = []
    for pk_str in request.POST.getlist("assignment_ids"):
        if not pk_str.isdigit():
            continue
        a = scope_qs.filter(pk=int(pk_str)).first()
        if a and assignment_editable_by(a, roles, today):
            forms.append((a, TenantRoomAssignmentForm(
                request.POST, instance=a, prefix=f"room_{a.pk}",
                can_edit_deposit_iban=can_edit_iban, show_realname=realname,
            )))
    return forms


def validate_assignment_window(forms, roles, today) -> bool:
    """Enforce Belegium's move-in window on the *submitted* moved_in date too
    (not just the stored one), preventing backdating outside the 14-day window."""
    ok = True
    if can_edit(roles, "room_assignments_any_time"):
        return True
    for _, rf in forms:
        if rf.is_valid() and rf.cleaned_data["moved_in"] < today - BELEGIUM_EDIT_WINDOW:
            rf.add_error("moved_in", gettext("Belegium darf Zimmer nur ab zwei Wochen vor Einzug zuordnen."))
            ok = False
    return ok
