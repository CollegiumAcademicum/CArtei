"""Automated deposit (Kaution) deduction calculator and tariff helpers."""
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation

from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop

from app.models import (
    DamageCost,
    DepositSettlement,
    RoomDamage,
    RoomDamageLine,
    TenantRoomAssignment,
    Uebergabe,
)

KEY_ROOM = "KEY_ROOM"
KEY_MAILBOX = "KEY_MAILBOX"

# German msgids, marked for makemessages; translated with _() where shown in the
# UI, used as-is in the German-only PDF.
SPECIAL_LINE_LABELS = {
    KEY_ROOM: gettext_noop("Zimmerschlüssel nicht zurückgegeben"),
    KEY_MAILBOX: gettext_noop("Briefkastenschlüssel nicht zurückgegeben"),
}

DEPOSIT_VIEW_ROLES = {"mietverwaltung", "finanzierung", "admin"}
DEPOSIT_EDIT_ROLES = {"mietverwaltung", "admin"}
TARIFF_EDIT_ROLES = {"mietverwaltung", "admin"}
# Who sees the payout IBAN on the Kautionsabrechnung (page + PDF). Deliberately
# wider than history.IBAN_READERS (room card + Verlauf): Finanzierung pays out
# the refund, so it needs the IBAN here, and only here.
DEPOSIT_IBAN_READERS = {"mietverwaltung", "finanzierung", "admin"}


def can_view_deposit(roles: set[str]) -> bool:
    return bool(DEPOSIT_VIEW_ROLES & roles)


def can_edit_deposit(roles: set[str]) -> bool:
    return bool(DEPOSIT_EDIT_ROLES & roles)


def can_edit_tariffs(roles: set[str]) -> bool:
    return bool(TARIFF_EDIT_ROLES & roles)


def can_see_deposit_iban(roles: set[str]) -> bool:
    return bool(DEPOSIT_IBAN_READERS & roles)


@dataclass
class DepositLineItem:
    key: str
    kind: str  # "damage" | "key"
    label: str
    detail: str
    note: str
    created_at: date | None
    base_cost: Decimal
    override_amount: Decimal | None
    override_note: str
    needs_manual_quote: bool
    damage_id: int | None = None
    has_photo: bool = False
    is_fixed: bool = False

    @property
    def effective_amount(self) -> Decimal:
        if self.override_amount is not None:
            return self.override_amount
        return self.base_cost


@dataclass
class DepositBreakdown:
    assignment: TenantRoomAssignment
    deposit_amount: Decimal | None
    items: list[DepositLineItem]
    raw_total: Decimal
    calculated_deduction: Decimal
    override_deduction: Decimal | None
    final_deduction: Decimal
    refund_amount: Decimal | None
    excess_cost: Decimal
    settlement: DepositSettlement | None
    has_unpriced_items: bool

    @property
    def is_settled(self) -> bool:
        return bool(self.settlement and self.settlement.settled_at is not None)


def load_cost_map() -> dict[tuple[str, str | None], Decimal]:
    return {(c.line, c.size): c.base_cost for c in DamageCost.objects.all()}


def _parse_decimal(raw) -> Decimal | None:
    if raw is None or raw == "":
        return None
    try:
        val = Decimal(str(raw).replace(",", ".").strip())
        return max(Decimal("0.00"), val.quantize(Decimal("0.01")))
    except (InvalidOperation, ValueError):
        return None


def _assignment_window(
    assignment: TenantRoomAssignment,
    as_of_date: date | None = None,
) -> tuple[datetime, datetime, bool]:
    """Return (start_dt, end_dt, strict_start) for attributing damages.

    Uses Übergabe timestamps when present so damages documented at a handover
    are attributed to the outgoing tenancy (`<= u_out`) and excluded from the
    incoming tenancy (`> u_in`).
    """
    tz = timezone.get_current_timezone()
    u_in = (
        Uebergabe.objects.filter(incoming_assignment=assignment)
        .order_by("-conducted_at")
        .first()
    )
    if u_in is not None:
        start_dt = u_in.completed_at or u_in.conducted_at
        strict_start = True
    else:
        prior_u = (
            Uebergabe.objects.filter(
                room_id=assignment.room_id,
                conducted_at__date=assignment.moved_in,
            )
            .exclude(outgoing_assignment=assignment)
            .order_by("-conducted_at")
            .first()
        )
        if prior_u is not None:
            start_dt = prior_u.completed_at or prior_u.conducted_at
            strict_start = True
        else:
            start_dt = timezone.make_aware(datetime.combine(assignment.moved_in, time.min), tz)
            strict_start = False

    u_out = (
        Uebergabe.objects.filter(outgoing_assignment=assignment)
        .order_by("-conducted_at")
        .first()
    )
    if u_out is not None:
        end_dt = u_out.completed_at or timezone.now()
    else:
        end_date = assignment.moved_out or as_of_date or timezone.localdate()
        end_dt = timezone.make_aware(datetime.combine(end_date, time.max), tz)

    return start_dt, end_dt, strict_start


def scoped_room_damages(
    assignment: TenantRoomAssignment,
    as_of_date: date | None = None,
) -> list[RoomDamage]:
    """Return RoomDamage rows attributable to `assignment`.

    - Includes both open and subsequently fixed damages caused during the
      assignment's window (so a Werkstatt repair after move-out does not erase
      the tenant's liability).
    - Uses Übergabe timestamps so handover-day damages belong to the outgoing
      tenant, not the incoming tenant.
    - For main tenancies (`is_sublet=False`), excludes damages falling within
      overlapping sublet windows on the same room.
    """
    start_dt, end_dt, strict_start = _assignment_window(assignment, as_of_date=as_of_date)
    qs = RoomDamage.objects.filter(room_id=assignment.room_id, created_at__lte=end_dt)
    if strict_start:
        qs = qs.filter(created_at__gt=start_dt)
    else:
        qs = qs.filter(created_at__gte=start_dt)

    damages = list(qs.order_by("created_at", "id"))
    if assignment.is_sublet:
        return damages

    end_date = timezone.localdate(end_dt)
    sublets = list(
        TenantRoomAssignment.objects.filter(
            room_id=assignment.room_id,
            is_sublet=True,
            moved_in__lte=end_date,
        ).exclude(pk=assignment.pk)
    )
    if not sublets:
        return damages

    sub_windows = [_assignment_window(sub, as_of_date=end_date) for sub in sublets]
    filtered = []
    for dmg in damages:
        in_sublet = any(
            (s_start < dmg.created_at <= s_end) if s_strict else (s_start <= dmg.created_at <= s_end)
            for s_start, s_end, s_strict in sub_windows
        )
        if not in_sublet:
            filtered.append(dmg)
    return filtered


def serialize_items(items: list[DepositLineItem]) -> list[dict]:
    """Serialize line items into a JSON-safe snapshot for settled settlements."""
    return [
        {
            "key": item.key,
            "kind": item.kind,
            "label": item.label,
            "detail": item.detail,
            "note": item.note,
            "created_at": item.created_at.isoformat() if item.created_at else None,
            "base_cost": str(item.base_cost),
            "override_amount": str(item.override_amount) if item.override_amount is not None else None,
            "override_note": item.override_note,
            "needs_manual_quote": item.needs_manual_quote,
            "damage_id": item.damage_id,
            "has_photo": item.has_photo,
            "is_fixed": item.is_fixed,
        }
        for item in items
    ]


def deserialize_items(raw: list[dict]) -> list[DepositLineItem]:
    """Reconstruct DepositLineItem list from a settled_items JSON snapshot."""
    items = []
    for entry in raw:
        created_raw = entry.get("created_at")
        items.append(
            DepositLineItem(
                key=entry["key"],
                kind=entry["kind"],
                label=entry["label"],
                detail=entry.get("detail") or "",
                note=entry.get("note") or "",
                created_at=date.fromisoformat(created_raw) if created_raw else None,
                base_cost=Decimal(entry["base_cost"]),
                override_amount=(
                    Decimal(entry["override_amount"])
                    if entry.get("override_amount") is not None
                    else None
                ),
                override_note=entry.get("override_note") or "",
                needs_manual_quote=bool(entry.get("needs_manual_quote", False)),
                damage_id=entry.get("damage_id"),
                has_photo=bool(entry.get("has_photo", False)),
                is_fixed=bool(entry.get("is_fixed", False)),
            )
        )
    return items


def calculate_deposit(
    assignment: TenantRoomAssignment,
    settlement: DepositSettlement | None = None,
    as_of_date: date | None = None,
    cost_map: dict[tuple[str, str | None], Decimal] | None = None,
) -> DepositBreakdown:
    """Compute the itemized deposit deduction and refund for an assignment."""
    if settlement is None:
        settlement = DepositSettlement.objects.filter(assignment=assignment).first()

    if settlement is not None and settlement.settled_at is not None and settlement.deposit_amount is not None:
        deposit_amount = settlement.deposit_amount
    else:
        deposit_amount = assignment.deposit_amount

    if settlement is not None and settlement.settled_at is not None and settlement.settled_items is not None:
        items = deserialize_items(settlement.settled_items)
    else:
        if cost_map is None:
            cost_map = load_cost_map()

        overrides = (settlement.item_overrides if settlement else None) or {}
        items = []

        for dmg in scoped_room_damages(assignment, as_of_date=as_of_date):
            key = f"damage:{dmg.id}"
            ov = overrides.get(key) or {}
            ov_amount = _parse_decimal(ov.get("amount"))
            ov_note = str(ov.get("note") or "")
            base_cost = cost_map.get((dmg.line, dmg.size), Decimal("0.00"))
            needs_quote = (dmg.line == RoomDamageLine.SONSTIGES or not dmg.size) and ov_amount is None
            items.append(
                DepositLineItem(
                    key=key,
                    kind="damage",
                    label=dmg.get_line_display(),
                    detail=dmg.get_size_display() if dmg.size else _("ohne Größe"),
                    note=dmg.note or "",
                    created_at=timezone.localdate(dmg.created_at),
                    base_cost=base_cost,
                    override_amount=ov_amount,
                    override_note=ov_note,
                    needs_manual_quote=needs_quote,
                    damage_id=dmg.id,
                    has_photo=bool(dmg.photo_name),
                    is_fixed=dmg.fixed_at is not None,
                )
            )

        if assignment.key_received and not assignment.key_returned:
            key = "key:room"
            ov = overrides.get(key) or {}
            items.append(
                DepositLineItem(
                    key=key,
                    kind="key",
                    label=_(SPECIAL_LINE_LABELS[KEY_ROOM]),
                    detail=assignment.key_received.isoformat(),
                    note="",
                    created_at=None,
                    base_cost=cost_map.get((KEY_ROOM, None), Decimal("0.00")),
                    override_amount=_parse_decimal(ov.get("amount")),
                    override_note=str(ov.get("note") or ""),
                    needs_manual_quote=False,
                )
            )

        if assignment.mailbox_key_received and not assignment.mailbox_key_returned:
            key = "key:mailbox"
            ov = overrides.get(key) or {}
            items.append(
                DepositLineItem(
                    key=key,
                    kind="key",
                    label=_(SPECIAL_LINE_LABELS[KEY_MAILBOX]),
                    detail=assignment.mailbox_key_received.isoformat(),
                    note="",
                    created_at=None,
                    base_cost=cost_map.get((KEY_MAILBOX, None), Decimal("0.00")),
                    override_amount=_parse_decimal(ov.get("amount")),
                    override_note=str(ov.get("note") or ""),
                    needs_manual_quote=False,
                )
            )

    raw_total = sum((item.effective_amount for item in items), Decimal("0.00"))
    override_deduction = settlement.override_deduction if settlement else None

    if deposit_amount is None:
        calculated_deduction = raw_total
        final_deduction = (
            max(Decimal("0.00"), override_deduction)
            if override_deduction is not None
            else calculated_deduction
        )
        refund_amount = None
        excess_cost = Decimal("0.00")
    else:
        calculated_deduction = min(deposit_amount, raw_total)
        if override_deduction is not None:
            final_deduction = min(deposit_amount, max(Decimal("0.00"), override_deduction))
        else:
            final_deduction = calculated_deduction
        refund_amount = max(Decimal("0.00"), deposit_amount - final_deduction)
        excess_cost = max(Decimal("0.00"), raw_total - deposit_amount)

    has_unpriced = any(item.needs_manual_quote for item in items)

    return DepositBreakdown(
        assignment=assignment,
        deposit_amount=deposit_amount,
        items=items,
        raw_total=raw_total,
        calculated_deduction=calculated_deduction,
        override_deduction=override_deduction,
        final_deduction=final_deduction,
        refund_amount=refund_amount,
        excess_cost=excess_cost,
        settlement=settlement,
        has_unpriced_items=has_unpriced,
    )
