import logging
from datetime import date, datetime, timezone

import ldap
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext, gettext_lazy
from django.views.decorators.http import require_POST

from app import ldap_utils
from app.auth import GROUP_PREFIXES, ag_group_names, sync_user_groups
from app.features import feature_on
from app.models import AGAbfrage, AGAbfrageHealth, AGAbfrageResult, AGHealth, AGStatus, Tenant
from app.residency import has_active_assignment
from app import tenant_access as access
from app.views._shared import display, shows_realname
from app.views.ag_membership import (
    MembershipError, actor_username, change_membership, is_self_service,
)

logger = logging.getLogger(__name__)

# Ordered worst-last so the slider index maps green→black / active→inactive.
_STATUS_CHOICES = [
    ("ZU_AKTIV", gettext_lazy("zu aktiv")),
    ("AKTIV", gettext_lazy("aktiv")),
    ("NICHT_AUSREICHEND", gettext_lazy("nicht ausreichend")),
    ("IM_GESPRAECH", gettext_lazy("im Gespräch")),
    ("INAKTIV", gettext_lazy("inaktiv")),
]

_HEALTH_CHOICES = [
    ("GESUND", gettext_lazy("gesund")),
    ("KERNAUFGABEN", gettext_lazy("nur Kernaufgaben")),
    ("KRITISCH", gettext_lazy("kritisch")),
    ("TOT", gettext_lazy("tot")),
]


@login_required
def abfragen_list(request: HttpRequest):
    abfragen = AGAbfrage.objects.all()
    is_privileged = access.can_edit(access.global_roles(request.user), "abfragen_manage")
    user_groups = ag_group_names(request.user)
    return render(request, "app/abfragen/list.html", {
        "abfragen": abfragen,
        "is_privileged": is_privileged,
        "user_groups": user_groups,
    })


@login_required
def abfrage_new(request: HttpRequest):
    if not access.can_edit(access.global_roles(request.user), "abfragen_manage"):
        raise PermissionDenied
    if request.method == "POST":
        values = {k: request.POST.get(k, "") for k in ("date", "label", "ends_at", "grace_ends_at")}
        try:
            start, ends, grace = (date.fromisoformat(values[k]) for k in ("date", "ends_at", "grace_ends_at"))
        except ValueError:
            messages.error(request, gettext("Bitte gültige Daten angeben."))
            return render(request, "app/abfragen/new.html", {"values": values})
        # Mirrors cartei_db's ag_abfrage_date_order CHECK. Re-render with 200: base.html's
        # AJAX form swap treats any non-2xx as a failure and reloads, losing the message.
        if not start <= ends <= grace:
            messages.error(request, gettext("Datum, Deadline und Nachfrist müssen nacheinander liegen."))
            return render(request, "app/abfragen/new.html", {"values": values})
        abfrage = AGAbfrage.objects.create(
            date=start, label=values["label"] or None, ends_at=ends, grace_ends_at=grace,
        )
        return redirect("abfrage_detail", pk=abfrage.pk)
    return render(request, "app/abfragen/new.html")


@login_required
def abfrage_detail(request: HttpRequest, pk: int):
    if not access.can_see(access.global_roles(request.user), "ag_ratings_all"):
        raise PermissionDenied
    abfrage = get_object_or_404(AGAbfrage, pk=pk)
    results = AGAbfrageResult.objects.filter(abfrage=abfrage).select_related("tenant")
    by_ag: dict[str, list] = {}
    for r in results:
        by_ag.setdefault(r.ag_name, []).append(r)
    health_by_ag = {
        h.ag_name: h for h in AGAbfrageHealth.objects.filter(abfrage=abfrage)
    }
    ags = [
        {"name": name, "results": rs, "health": health_by_ag.get(name)}
        for name, rs in by_ag.items()
    ]
    is_privileged = access.can_edit(access.global_roles(request.user), "abfragen_manage")
    return render(request, "app/abfragen/detail.html", {
        "abfrage": abfrage,
        "ags": ags,
        "is_privileged": is_privileged,
    })


def _apply_member_changes(request, ag_name: str, members: list[dict]) -> None:
    """Apply the engagement form's remove_<uid> / add_<tenant_id> marks in FreeIPA,
    one at a time, each verified and logged by change_membership. Only current
    LDAP members can be removed and only non-members added, so a stale tab or a
    crafted field never logs a change that didn't happen."""
    names = {m["username"]: f"{m['first_name']} {m['last_name']}" for m in members}
    actor = actor_username(request)
    removed, added, own = [], [], None
    for uid in sorted(k.removeprefix("remove_") for k in request.POST if k.startswith("remove_")):
        if uid not in names:
            logger.error("ag_edit: remove of non-member ignored: actor=%s cn=%s uid=%s", actor, ag_name, uid)
            continue
        try:
            all_cns, _ = change_membership(ag_name, uid, "leave", actor=actor)
        except MembershipError as exc:
            messages.error(request, str(exc))
            continue
        removed.append(names[uid])
        if uid == request.user.username:
            own = all_cns
    add_ids = [k.removeprefix("add_") for k in request.POST if k.startswith("add_")]
    for tenant in Tenant.objects.filter(pk__in=[i for i in add_ids if i.isdigit()]):
        name = f"{tenant.first_name} {tenant.last_name}"
        uid = tenant.intranet_username
        if not uid:
            messages.warning(request, gettext("%(name)s hat kein Intranet-Account und wurde nicht zu %(ag)s hinzugefügt.")
                             % {"name": name, "ag": ag_name})
            continue
        if uid in names:
            continue
        try:
            all_cns, _ = change_membership(ag_name, uid, "join", actor=actor)
        except MembershipError as exc:
            messages.error(request, str(exc))
            continue
        added.append(name)
        if uid == request.user.username:
            own = all_cns
    if own is not None:
        sync_user_groups(request.user, own)
    parts = ([gettext("Aus %(ag)s entfernt: %(names)s") % {"ag": ag_name, "names": ", ".join(removed)}]
             if removed else []) + \
            ([gettext("Zu %(ag)s hinzugefügt: %(names)s") % {"ag": ag_name, "names": ", ".join(added)}]
             if added else [])
    if parts:
        messages.success(request, ". ".join(parts) + ".")


@login_required
def ag_edit(request: HttpRequest, pk: int, ag_name: str):
    if not ag_name.startswith(GROUP_PREFIXES):
        raise PermissionDenied
    abfrage = get_object_or_404(AGAbfrage, pk=pk)
    user_groups = set(request.user.groups.values_list("name", flat=True))
    roles = access.global_roles(request.user)
    is_privileged = access.can_see(roles, "ag_ratings_all")
    is_admin = access.can_edit(roles, "ag_ratings_all")
    is_member = ag_name in user_groups
    show_realname = shows_realname(roles)

    if not is_privileged and not is_member:
        raise PermissionDenied
    # Only while the check runs, and only admins or the AG's members; a closed
    # check is closed for everyone. Cluster only views other AGs' submissions
    # (editing them was a bug, #36); admins view closed checks read-only.
    can_edit = abfrage.can_ag_edit() and (is_admin or is_member)
    readonly = not can_edit and is_privileged
    can_manage = (
        can_edit
        and feature_on("ag_selfservice")
        and is_self_service(ag_name)
        and not getattr(request, "impersonator", None)
    )
    if request.method == "POST" and not can_edit:
        raise PermissionDenied

    if not can_edit and not readonly:
        return render(request, "app/abfragen/ag_edit.html", {
            "abfrage": abfrage,
            "ag_name": ag_name,
            "closed": True,
            "rows": [],
            "is_privileged": False,
        })

    # LDAP down: show what is saved and keep statuses editable; member
    # add/remove needs LDAP, so it is off until it answers again (#187).
    try:
        members, ldap_down = ldap_utils.get_ag_members(ag_name), False
    except ldap.LDAPError:
        logger.exception("ag_edit: reading members of %s from LDAP failed", ag_name)
        members, ldap_down, can_manage = [], True, False
    usernames = [m["username"] for m in members]
    tenants_by_username = {
        t.intranet_username: t
        for t in Tenant.objects.filter(intranet_username__in=usernames)
    }

    if request.method == "POST":
        # Save every status_<tenant_id> present in the POST — this covers both LDAP
        # members and arbitrary tenants added via the picker.
        for key in request.POST:
            if not key.startswith("status_"):
                continue
            raw_tid = key.removeprefix("status_")
            if not raw_tid.isdigit():
                continue
            status_val = request.POST[key]
            if status_val not in AGStatus.values:
                continue
            tenant = Tenant.objects.filter(pk=int(raw_tid)).first()
            if tenant is None:
                continue
            AGAbfrageResult.objects.update_or_create(
                abfrage=abfrage,
                ag_name=ag_name,
                tenant=tenant,
                defaults={
                    "status": status_val,
                    "note": request.POST.get(f"note_{tenant.pk}", "").strip() or None,
                },
            )
        health_val = request.POST.get("health")
        if health_val and health_val in AGHealth.values:
            AGAbfrageHealth.objects.update_or_create(
                abfrage=abfrage,
                ag_name=ag_name,
                defaults={
                    "health": health_val,
                    "note": request.POST.get("health_note", "").strip() or None,
                },
            )
        if any(k.startswith(("remove_", "add_")) for k in request.POST):
            if can_manage:
                _apply_member_changes(request, ag_name, members)
            else:
                logger.error("ag_edit: member fields ignored (not manageable): user=%s cn=%s",
                             request.user.username, ag_name)
        # Removed yourself from the AG: this page is no longer yours.
        if not is_admin and not request.user.groups.filter(name=ag_name).exists():
            return redirect("dashboard")
        return redirect("ag_edit", pk=pk, ag_name=ag_name)

    existing = {
        r.tenant_id: r
        for r in AGAbfrageResult.objects.filter(abfrage=abfrage, ag_name=ag_name)
    }
    health = AGAbfrageHealth.objects.filter(abfrage=abfrage, ag_name=ag_name).first()
    status_labels = dict(_STATUS_CHOICES)
    rows = []
    for m in members:
        t = tenants_by_username.get(m["username"])
        rows.append({
            "name": display(t) if t else f"{m['first_name']} {m['last_name']}",
            "member": m,
            "tenant": t,
            "result": existing.get(t.pk) if t else None,
        })
    # Arbitrary tenants added outside LDAP membership — keep them visible on reload.
    member_ids = {t.pk for t in tenants_by_username.values()}
    extra = Tenant.objects.filter(pk__in=[tid for tid in existing if tid not in member_ids])
    rows += [
        {"name": display(t), "member": None, "tenant": t, "result": existing[t.pk]}
        for t in extra
    ]
    for row in rows:
        row["status_label"] = status_labels.get(row["result"].status) if row["result"] else None
    all_tenants = list(Tenant.objects.all())
    all_tenants.sort(
        key=(lambda t: (t.last_name.casefold(), t.first_name.casefold()))
        if show_realname else (lambda t: display(t).casefold())
    )
    return render(request, "app/abfragen/ag_edit.html", {
        "abfrage": abfrage,
        "ag_name": ag_name,
        "rows": rows,
        "all_tenants": all_tenants,
        "show_realname": show_realname,
        "status_choices": _STATUS_CHOICES,
        "health_choices": _HEALTH_CHOICES,
        "health": health,
        "health_label": dict(_HEALTH_CHOICES).get(health.health) if health else None,
        "readonly": readonly,
        "can_manage": can_manage,
        "ldap_down": ldap_down,
        "closed": False,
        "is_privileged": is_privileged,
    })


@login_required
def abfrage_tenants(request: HttpRequest, pk: int):
    roles = access.global_roles(request.user)
    if not access.can_see(roles, "engagement_results"):
        raise PermissionDenied
    abfrage = get_object_or_404(AGAbfrage, pk=pk)
    tenants = Tenant.objects.filter(has_active_assignment(date.today()))

    results_by_tenant: dict[int, list] = {}
    for r in AGAbfrageResult.objects.filter(abfrage=abfrage):
        results_by_tenant.setdefault(r.tenant_id, []).append(r)

    rows = [
        {
            "tenant": t,
            "results": results_by_tenant.get(t.pk, []),
            "sufficient": any(r.status in ("AKTIV", "ZU_AKTIV") for r in results_by_tenant.get(t.pk, [])),
        }
        for t in tenants
    ]
    return render(request, "app/abfragen/tenants.html", {
        "abfrage": abfrage,
        "rows": rows,
        "show_realname": shows_realname(roles),
    })


@login_required
@require_POST
def abfrage_delete(request: HttpRequest, pk: int):
    if not access.can_edit(access.global_roles(request.user), "abfragen_manage"):
        raise PermissionDenied
    abfrage = get_object_or_404(AGAbfrage, pk=pk)
    label = str(abfrage)
    AGAbfrageResult.objects.filter(abfrage=abfrage).delete()
    AGAbfrageHealth.objects.filter(abfrage=abfrage).delete()
    abfrage.delete()
    messages.success(request, gettext('Abfrage "%(label)s" wurde gelöscht.') % {"label": label})
    return redirect("abfragen_list")
