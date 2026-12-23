"""Central permission + catalog rules for room/WG damages, so views and
templates never re-derive them. Staff (werkstatt/mietverwaltung/admin) manage
all damages; residents may add + view damages on their own room/WG only and may
not mark them fixed; belegium has no access."""
from app.models import Tenant, TenantRoomAssignment
from app.residency import assignment_active_on
from app.tenant_access import can_edit, can_see


def can_view_damages(roles: set[str]) -> bool:
    return can_see(roles, "damages")


def can_fix_damage(roles: set[str]) -> bool:
    return can_edit(roles, "damages")


def author_for(user):
    return Tenant.objects.filter(intranet_username=user.username).first()


def is_room_resident(tenant, room_id, today) -> bool:
    if tenant is None:
        return False
    return (
        TenantRoomAssignment.objects.filter(tenant=tenant, room_id=room_id)
        .filter(assignment_active_on(today)).exists()
    )


def is_wg_resident(tenant, wg_id, today) -> bool:
    if tenant is None:
        return False
    return (
        TenantRoomAssignment.objects.filter(tenant=tenant, room__wg_id=wg_id)
        .filter(assignment_active_on(today)).exists()
    )


def can_add_room_damage(user, roles, room_id, today) -> bool:
    if can_edit(roles, "damages"):
        return True
    return is_room_resident(author_for(user), room_id, today)


def can_add_wg_damage(user, roles, wg_id, today) -> bool:
    if can_edit(roles, "damages"):
        return True
    return is_wg_resident(author_for(user), wg_id, today)


def open_and_fixed(qs):
    """Split a damage queryset into (open, fixed) lists, newest-first, with the
    reporter/fixer prefetched. One query."""
    rows = list(qs.select_related("created_by", "fixed_by").order_by("-created_at"))
    return [d for d in rows if d.is_open], [d for d in rows if not d.is_open]


def damage_counts(model, group_field):
    """{group_id: (open, fixed)} over all rows of a damage model, one query — for
    list overviews that need tallies, not full rows. Open == fixed_at NULL,
    matching DamageBase.is_open."""
    from django.db.models import Count, Q

    rows = model.objects.values(group_field).annotate(
        n_open=Count("pk", filter=Q(fixed_at__isnull=True)),
        n_fixed=Count("pk", filter=Q(fixed_at__isnull=False)),
    )
    return {r[group_field]: (r["n_open"], r["n_fixed"]) for r in rows}
