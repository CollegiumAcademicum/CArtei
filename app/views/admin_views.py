import uuid as uuid_module
from datetime import date
from itertools import groupby

from django.contrib import messages
from django.contrib.sessions.models import Session
from django.core.paginator import Paginator
from django.db.models import F, OuterRef, Subquery, JSONField
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext
from django.views.decorators.http import require_POST

from app import ldap_utils
from app.decorators import require_group
from app.forms import GeschaeftsfuehrungMemberForm
from app.history import live_snapshot
from app.models import (
    EnrollmentProof, EnrollmentType, EntityHistory, GeschaeftsfuehrungMember, Tenant, UserSession,
)
from app.residency import has_active_assignment
from app.tenant_access import RESOURCE_SECTIONS, SECTIONS

_ROLE_LABELS = {
    "public": "Öffentlich",
    "owner": "Bewohner*in selbst",
    "mietverwaltung": "Mietverwaltung",
    "cluster": "Cluster",
    "belegium": "Belegium",
    "finanzierung": "Finanzierung",
    "admin": "Admin",
}


# The GmbH may maintain its own Geschäftsführung; gr.* is not self-service (ag_membership).
GF_EDITOR_GROUPS = ("admins", "gr.gmbh")


@require_group(*GF_EDITOR_GROUPS)
def admin_portal(request):
    # gr.gmbh members only get the Geschäftsführung editor out of the portal.
    if not request.user.groups.filter(name="admins").exists():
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


@require_group("admins")
def permission_matrix(request):
    all_sections = list(SECTIONS) + list(RESOURCE_SECTIONS)
    roles = sorted({r for s in all_sections for f in s.fields for r in f.visible_to | f.editable_by})
    sections_data = []
    for section in all_sections:
        rows = []
        for f in section.fields:
            cells = []
            for role in roles:
                can_see = role in f.visible_to
                can_edit = role in f.editable_by
                cells.append(
                    "both" if (can_see and can_edit) else
                    "view" if can_see else
                    "edit" if can_edit else
                    "none"
                )
            rows.append({"label": f.label, "name": f.name, "cells": cells})
        sections_data.append({"title": section.title, "rows": rows})
    return render(request, "app/admin/permission_matrix.html", {
        "sections": sections_data,
        "roles": [{"key": r, "label": _ROLE_LABELS.get(r, r)} for r in roles],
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
    messages.success(request, gettext("Sync abgeschlossen: %(n)s neue Mieter*innen angelegt.") % {"n": created})
    return redirect("admin_portal")


@require_POST
@require_group("admins")
def invalidate_all_sessions(request):
    """Log out every user by deleting all session records (including your own)."""
    count = Session.objects.count()
    Session.objects.all().delete()
    UserSession.objects.all().delete()
    messages.success(request, gettext("%(n)s Sitzungen ungültig gemacht. Alle Nutzer*innen wurden abgemeldet.") % {"n": count})
    return redirect("admin_portal")


@require_group("admins")
def session_management(request):
    """List active web sessions grouped by user, so admins can revoke a single
    device or log a user out everywhere. Only sessions with a live (non-expired)
    Django Session row are shown; orphaned metadata is ignored."""
    live_keys = set(
        Session.objects.filter(expire_date__gte=timezone.now())
        .values_list("session_key", flat=True)
    )
    rows = (
        UserSession.objects.filter(session_key__in=live_keys)
        .order_by("username", "-created_at")
    )
    current_key = request.session.session_key
    users = []
    for username, group in groupby(rows, key=lambda r: r.username):
        users.append({
            "username": username,
            "sessions": [{
                "session_key": r.session_key,
                "ip_address": r.ip_address,
                "user_agent": r.user_agent,
                "created_at": r.created_at,
                "is_current": r.session_key == current_key,
            } for r in group],
        })
    return render(request, "app/admin/sessions.html", {"users": users})


@require_POST
@require_group("admins")
def revoke_session(request, session_key):
    """Kill one device's session."""
    Session.objects.filter(session_key=session_key).delete()
    UserSession.objects.filter(session_key=session_key).delete()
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
    UserSession.objects.filter(username=username).delete()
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


@require_group(*GF_EDITOR_GROUPS)
def geschaeftsfuehrung(request):
    """List + edit the GmbH Geschäftsführung terms (source for the names on
    official documents). POST with pk edits that row, without pk adds one."""
    bound = None  # the submitted form, re-rendered with its errors
    if request.method == "POST":
        pk = request.POST.get("pk")
        instance = get_object_or_404(GeschaeftsfuehrungMember, pk=pk) if pk else None
        bound = GeschaeftsfuehrungMemberForm(request.POST, instance=instance)
        if bound.is_valid():
            bound.save()
            messages.success(request, gettext("Gespeichert."))
            return redirect("geschaeftsfuehrung")
    members = GeschaeftsfuehrungMember.objects.order_by(
        F("ends_on").desc(nulls_first=True), "-starts_on", "name",
    )
    rows = [
        (m, bound if bound is not None and bound.instance.pk == m.pk
         else GeschaeftsfuehrungMemberForm(instance=m))
        for m in members
    ]
    new_form = bound if bound is not None and bound.instance.pk is None else GeschaeftsfuehrungMemberForm()
    return render(request, "app/admin/geschaeftsfuehrung.html", {
        "rows": rows, "new_form": new_form,
        "is_admin": request.user.groups.filter(name="admins").exists(),
    })


@require_POST
@require_group(*GF_EDITOR_GROUPS)
def geschaeftsfuehrung_delete(request, pk):
    get_object_or_404(GeschaeftsfuehrungMember, pk=pk).delete()
    messages.success(request, gettext("Eintrag gelöscht."))
    return redirect("geschaeftsfuehrung")
