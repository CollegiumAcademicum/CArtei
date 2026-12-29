import uuid as uuid_module
from datetime import date, timedelta
from itertools import groupby

from django.conf import settings
from django.contrib import messages
from django.contrib.sessions.models import Session
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import F, OuterRef, Subquery, JSONField
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext
from django.views.decorators.http import require_POST

from app import ldap_utils
from app.auth import ldap_cns_for_django_group, ldap_cns_for_role
from app.decorators import require_group
from app.features import feature_on
from app.forms import GmbhGeschaeftsfuehrungMemberForm, GmbhZeichnungsberechtigungForm
from app.history import live_snapshot
from app.middleware import IMPERSONATION_GROUP
from app.models import (
    EnrollmentProof, EnrollmentType, EntityHistory, GmbhGeschaeftsfuehrungMember, Tenant, UserSession,
    GmbhZeichnungsberechtigung, SessionEndReason,
)
from app.residency import has_active_assignment
from app.tenant_access import RESOURCE_SECTIONS, SECTIONS, matrix_cell

_ROLE_LABELS = {
    "public": "Vertraulichkeitserklärung",
    "owner": "Person selbst",
    "mietverwaltung": "Mietverwaltung",
    "cluster": "Cluster",
    "belegium": "Belegium",
    "finanzierung": "Finanzierung",
    "mietverwaltung_helfer": "Helfende Mietverwaltung",
    "werkstatt": "Werkstatt",
    "granter": "Clearance-Vergabe",
    "oeffentlichkeit": "AG Öff",
    "admin": "Admin",
}


# The GmbH may maintain its own Geschäftsführung ("cartei_gmbh" = CARTEI_GMBH_GROUP).
GF_EDITOR_GROUPS = ("admins", "cartei_gmbh")


@require_group(*GF_EDITOR_GROUPS)
def admin_portal(request):
    # GmbH members only get the Geschäftsführung editor out of the portal.
    if not request.user.groups.filter(name="admins").exists():
        if not feature_on("gmbh"):
            raise PermissionDenied
        return redirect("geschaeftsfuehrung")
    total = Tenant.objects.count()
    living = Tenant.objects.filter(has_active_assignment(date.today()))
    current = living.count()
    flinta = living.filter(is_flinta=True).count()
    azubi = living.filter(enrollment_proofs__enrollment_type=EnrollmentType.APPRENTICESHIP).distinct().count()
    return render(request, "app/admin/portal.html", {
        "current_tenants": current,
        "total_tenants": total,
        "flinta_quote": round(flinta / current * 100, 1) if current else 0,
        "azubi_quote": round(azubi / current * 100, 1) if current else 0,
    })


def _resolve_ldap_groups(django_groups) -> list[str]:
    seen: list[str] = []
    for group_name in django_groups:
        for cn in ldap_cns_for_django_group(group_name):
            if cn not in seen:
                seen.append(cn)
    return seen


@require_group("admins")
def permission_matrix(request):
    tagged_sections = [(s, False) for s in SECTIONS] + [(s, True) for s in RESOURCE_SECTIONS]
    roles = sorted({r for s, _ in tagged_sections for f in s.fields for r in f.visible_to | f.editable_by})
    sections_data = []
    for section, is_resource in tagged_sections:
        rows = [
            {
                "label": f.label,
                "name": f.name,
                "cells": [matrix_cell(f, role, is_resource=is_resource) for role in roles],
            }
            for f in section.fields
        ]
        sections_data.append({"title": section.title, "rows": rows})
    return render(request, "app/admin/permission_matrix.html", {
        "sections": sections_data,
        "roles": [
            {"key": r, "label": _ROLE_LABELS.get(r, r), "groups": ldap_cns_for_role(r)}
            for r in roles
        ],
        "extra_areas": [
            {"label": "Admin-Portal", "groups": _resolve_ldap_groups(("admins",))},
            {"label": "Geschäftsführung", "groups": _resolve_ldap_groups(GF_EDITOR_GROUPS)},
            {"label": "Benutzerübernahme", "groups": _resolve_ldap_groups((IMPERSONATION_GROUP,))},
        ],
    })


@require_POST
@require_group("admins")
def sync_from_ldap(request):
    """Import new LDAP members as Tenants; never overwrites existing records."""
    members = ldap_utils.get_clearance_members()
    created = 0
    for m in members:
        try:
            intranet_uuid = uuid_module.UUID(m["uuid"]) if m["uuid"] else uuid_module.uuid4()
        except ValueError:
            intranet_uuid = uuid_module.uuid4()
        _, was_created = Tenant.objects.get_or_create(
            intranet_username=m["username"],
            defaults={
                "intranet_uuid": intranet_uuid,
                "first_name": m["first_name"],
                "last_name": m["last_name"],
                "email": m["email"],
            },
        )
        if was_created:
            created += 1
    messages.success(request, gettext("Sync abgeschlossen: %(n)s neue Mietende angelegt.") % {"n": created})
    return redirect("admin_portal")


def _end_revoked(qs):
    """Mark still-open sessions as ended by an admin; they stay as history."""
    qs.filter(ended_at__isnull=True).update(ended_at=timezone.now(), end_reason=SessionEndReason.REVOKED)


@require_POST
@require_group("admins")
def invalidate_all_sessions(request):
    """Log out every user by deleting all session records (including your own)."""
    count = Session.objects.count()
    Session.objects.all().delete()
    _end_revoked(UserSession.objects.all())
    messages.success(request, gettext("%(n)s Sitzungen ungültig gemacht. Alle Nutzenden wurden abgemeldet.") % {"n": count})
    return redirect("admin_portal")


@require_group("admins")
def session_management(request):
    """List active web sessions grouped by user, so admins can revoke a single
    device or log a user out everywhere. Only sessions with a live (non-expired)
    Django Session row are shown; orphaned metadata is ignored. Below: sessions
    that ended within SESSION_HISTORY_DAYS (CArtei#45)."""
    live_keys = set(
        Session.objects.filter(expire_date__gte=timezone.now())
        .values_list("session_key", flat=True)
    )
    rows = (
        UserSession.objects.filter(session_key__in=live_keys, ended_at__isnull=True)
        .order_by("username", "-created_at")
    )
    history = UserSession.objects.filter(
        ended_at__gte=timezone.now() - timedelta(days=settings.SESSION_HISTORY_DAYS)
    ).order_by("-ended_at")
    current_key = request.session.session_key
    users = []
    for username, group in groupby(rows, key=lambda r: r.username):
        users.append({
            "username": username,
            "sessions": [{
                "id": r.pk,
                "ip_address": r.ip_address,
                "user_agent": r.user_agent,
                "created_at": r.created_at,
                "is_current": r.session_key == current_key,
            } for r in group],
        })
    return render(request, "app/admin/sessions.html", {
        "users": users, "history": history, "history_days": settings.SESSION_HISTORY_DAYS,
    })


@require_POST
@require_group("admins")
def revoke_session(request, pk):
    """Kill one device's session without exposing raw session keys in HTML/URLs."""
    row = get_object_or_404(UserSession, pk=pk)
    Session.objects.filter(session_key=row.session_key).delete()
    _end_revoked(UserSession.objects.filter(pk=row.pk))
    messages.success(request, gettext("Sitzung beendet."))
    return redirect("session_management")


@require_POST
@require_group("admins")
def invalidate_user_sessions(request, username):
    """Log one user out of all their devices."""
    keys = list(
        UserSession.objects.filter(username=username).values_list("session_key", flat=True)
    )
    Session.objects.filter(session_key__in=keys).delete()
    _end_revoked(UserSession.objects.filter(username=username))
    messages.success(request, gettext("Alle Sitzungen von %(user)s beendet.") % {"user": username})
    return redirect("session_management")


@require_group("admins")
def audit_log(request):
    """entity_history, newest first. Each entry shows what the change did:
    its snapshot (before) against the entity's next snapshot or live row (after)."""
    entity_type = request.GET.get("type", "")
    entity_id = request.GET.get("id", "")
    changed_by = request.GET.get("by", "").strip()
    qs = EntityHistory.objects.order_by("-id").annotate(after=Subquery(
        EntityHistory.objects.filter(
            entity_type=OuterRef("entity_type"), entity_id=OuterRef("entity_id"), id__gt=OuterRef("id"),
        ).order_by("id").values("snapshot")[:1],
        output_field=JSONField(),
    ))
    if entity_type:
        qs = qs.filter(entity_type=entity_type)
    if entity_id.isdigit():
        qs = qs.filter(entity_id=int(entity_id))
    if changed_by:
        qs = qs.filter(changed_by__icontains=changed_by)
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    entries = []
    for h in page:
        after = h.after
        if after is None:
            after = live_snapshot(h.entity_type, h.entity_id)
        changes = [
            {"field": k, "before": v, "after": None if after is None else after.get(k)}
            for k, v in h.snapshot.items()
            if after is None or after.get(k) != v
        ]
        entries.append({"h": h, "deleted": after is None, "changes": changes})
    filters = request.GET.copy()
    filters.pop("page", None)
    return render(request, "app/admin/audit_log.html", {
        "entries": entries,
        "page": page,
        "filter_query": filters.urlencode(),
        "entity_types": EntityHistory.objects.order_by("entity_type")
            .values_list("entity_type", flat=True).distinct(),
        "type": entity_type, "id": entity_id, "by": changed_by,
    })


# The two term tables on the Geschäftsführung page, by POST "kind".
_TERM_TABLES = {
    "gf": (GmbhGeschaeftsfuehrungMember, GmbhGeschaeftsfuehrungMemberForm),
    "zb": (GmbhZeichnungsberechtigung, GmbhZeichnungsberechtigungForm),
}


@require_group(*GF_EDITOR_GROUPS)
def geschaeftsfuehrung(request):
    """List + edit the GmbH Geschäftsführung terms (names on official documents)
    and the further Zeichnungsberechtigungen — together, who may sign for the
    GmbH (CArtei#164). POST with pk edits that row, without pk adds one."""
    bound, bound_kind = None, None  # the submitted form, re-rendered with its errors
    if request.method == "POST":
        bound_kind = request.POST.get("kind", "gf")
        if bound_kind not in _TERM_TABLES:
            return HttpResponseBadRequest()
        model, form_cls = _TERM_TABLES[bound_kind]
        pk = request.POST.get("pk")
        if pk and not pk.isdigit():
            return HttpResponseBadRequest()
        instance = get_object_or_404(model, pk=int(pk)) if pk else None
        bound = form_cls(request.POST, instance=instance)
        if bound.is_valid():
            bound.save()
            messages.success(request, gettext("Gespeichert."))
            return redirect("geschaeftsfuehrung")

    def table(kind):
        model, form_cls = _TERM_TABLES[kind]
        mine = bound if bound_kind == kind else None
        rows = [
            (o, mine if mine is not None and mine.instance.pk == o.pk else form_cls(instance=o))
            for o in model.objects.select_related("tenant").order_by(
                F("ends_on").desc(nulls_first=True), "-starts_on", "tenant__last_name", "tenant__first_name",
            )
        ]
        return rows, mine if mine is not None and mine.instance.pk is None else form_cls()

    gf_rows, gf_new = table("gf")
    zb_rows, zb_new = table("zb")
    return render(request, "app/admin/geschaeftsfuehrung.html", {
        "gf_rows": gf_rows, "gf_new": gf_new, "zb_rows": zb_rows, "zb_new": zb_new,
        "is_admin": request.user.groups.filter(name="admins").exists(),
    })


@require_POST
@require_group(*GF_EDITOR_GROUPS)
def geschaeftsfuehrung_delete(request, kind, pk):
    if kind not in _TERM_TABLES:
        return HttpResponseBadRequest()
    get_object_or_404(_TERM_TABLES[kind][0], pk=pk).delete()
    messages.success(request, gettext("Eintrag gelöscht."))
    return redirect("geschaeftsfuehrung")
