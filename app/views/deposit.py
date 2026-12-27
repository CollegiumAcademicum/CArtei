"""Views for deposit (Kaution) base cost tariffs, per-assignment settlement,
manual overrides, and Typst PDF generation."""
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.utils.timezone import localdate
from django.utils import translation
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_http_methods

from app.access_log import log_file_access
from app.damages import author_for
from app.deposit import (
    SPECIAL_LINE_LABELS,
    calculate_deposit,
    can_edit_deposit,
    can_edit_tariffs,
    can_see_deposit_iban,
    can_view_deposit,
    serialize_items,
)
from app.document_generation.deposit_pdf import NoGeschaeftsfuehrung, build_data, render_deposit_pdf
from app.models import (
    DamageCost,
    DamageSize,
    DepositSettlement,
    RoomDamageLine,
    TenantRoomAssignment,
)
from app.tenant_access import global_roles


def _parse_money(raw: str | None) -> Decimal | None:
    if raw is None or not raw.strip():
        return None
    val = Decimal(raw.strip().replace(",", "."))
    if val < Decimal("0.00"):
        raise InvalidOperation("negative")
    return val.quantize(Decimal("0.01"))


@login_required
@require_http_methods(["GET", "POST"])
def deposit_tariffs(request: HttpRequest):
    """Mietverwaltung / Admin: view and edit base costs per damage line & size."""
    roles = global_roles(request.user)
    if not can_edit_tariffs(roles):
        raise PermissionDenied

    costs = list(DamageCost.objects.all())
    by_key = {(c.line, c.size): c for c in costs}

    if request.method == "POST":
        try:
            with transaction.atomic():
                for cost in costs:
                    raw = request.POST.get(f"cost_{cost.pk}")
                    if raw is None:
                        continue
                    parsed = _parse_money(raw)
                    if parsed is None:
                        raise InvalidOperation("empty")
                    if cost.base_cost != parsed:
                        cost.base_cost = parsed
                        cost.save(update_fields=["base_cost"])
            messages.success(request, _("Basiskosten für Schäden und Schlüssel gespeichert."))
            return redirect("deposit_tariffs")
        except (InvalidOperation, ValueError):
            messages.error(request, _("Ungültiger Betrag — bitte nur positive Zahlen eingeben (z. B. 25,00)."))

    matrix_rows = []
    for line_val, line_label in RoomDamageLine.choices:
        if line_val == RoomDamageLine.SONSTIGES:
            continue
        cells = [by_key.get((line_val, size_val)) for size_val in DamageSize.values]
        matrix_rows.append({"label": line_label, "cells": cells})

    sonstiges_cost = by_key.get((RoomDamageLine.SONSTIGES, None))
    special_rows = [
        {"label": _(label), "cost": by_key.get((line_val, None))}
        for line_val, label in SPECIAL_LINE_LABELS.items()
    ]

    return render(request, "app/deposit_tariffs.html", {
        "sizes": DamageSize.choices,
        "matrix_rows": matrix_rows,
        "sonstiges_cost": sonstiges_cost,
        "special_rows": special_rows,
    })


@login_required
@require_http_methods(["GET", "POST"])
def deposit_detail(request: HttpRequest, assignment_pk: int):
    """View & (for MV/Admin) edit deposit settlement for an assignment."""
    roles = global_roles(request.user)
    if not can_view_deposit(roles):
        raise PermissionDenied

    can_edit = can_edit_deposit(roles)
    assignment = get_object_or_404(
        TenantRoomAssignment.objects.select_related("tenant", "room__wg__building"),
        pk=assignment_pk,
    )
    settlement = DepositSettlement.objects.filter(assignment=assignment).first()
    breakdown = calculate_deposit(assignment, settlement=settlement)

    if request.method == "POST":
        if not can_edit:
            raise PermissionDenied

        action = request.POST.get("settlement_action", "save")
        if action not in ("save", "settle", "reopen"):
            return HttpResponseBadRequest()

        actor = author_for(request.user)
        now = timezone.now()

        if action == "reopen":
            with transaction.atomic():
                assignment = TenantRoomAssignment.objects.select_for_update().get(pk=assignment.pk)
                settlement = DepositSettlement.objects.filter(assignment=assignment).first()
                if settlement is not None:
                    settlement.settled_at = None
                    settlement.settled_by = None
                    settlement.deposit_amount = None
                    settlement.calculated_deduction = None
                    settlement.settled_items = None
                    settlement.save(update_fields=[
                        "settled_at", "settled_by", "deposit_amount",
                        "calculated_deduction", "settled_items",
                    ])
            messages.success(request, _("Kautionsabrechnung wieder geöffnet."))
            return redirect("deposit_detail", assignment_pk=assignment.pk)

        try:
            deposit_val = _parse_money(request.POST.get("deposit_amount"))
            override_total = _parse_money(request.POST.get("override_deduction"))
            note = (request.POST.get("note") or "").strip()[:2000] or None

            if action == "settle" and deposit_val is None:
                messages.error(request, _("Ohne hinterlegte Kaution kann die Abrechnung nicht abgeschlossen werden."))
                return render(request, "app/deposit_detail.html", {
                    "assignment": assignment,
                    "breakdown": breakdown,
                    "can_edit": can_edit,
                    "can_see_iban": can_see_deposit_iban(roles),
                }, status=400)

            if override_total is not None and deposit_val is not None and override_total > deposit_val:
                messages.error(request, _("Der manuelle Gesamtabzug darf die hinterlegte Kaution nicht übersteigen."))
                return render(request, "app/deposit_detail.html", {
                    "assignment": assignment,
                    "breakdown": breakdown,
                    "can_edit": can_edit,
                    "can_see_iban": can_see_deposit_iban(roles),
                })

            item_overrides = {}
            for item in breakdown.items:
                ov_amt = _parse_money(request.POST.get(f"item_override_{item.key}"))
                ov_note = (request.POST.get(f"item_note_{item.key}") or "").strip()[:500]
                if ov_amt is not None or ov_note:
                    entry = {}
                    if ov_amt is not None:
                        entry["amount"] = str(ov_amt)
                    if ov_note:
                        entry["note"] = ov_note
                    item_overrides[item.key] = entry
        except (InvalidOperation, ValueError):
            messages.error(request, _("Ungültiger Betrag — bitte nur positive Zahlen eingeben."))
            return render(request, "app/deposit_detail.html", {
                "assignment": assignment,
                "breakdown": breakdown,
                "can_edit": can_edit,
                "can_see_iban": can_see_deposit_iban(roles),
            })

        with transaction.atomic():
            # Re-read under a row lock so concurrent save/settle requests cannot
            # double-settle or overwrite a freshly settled snapshot back to draft.
            assignment = TenantRoomAssignment.objects.select_for_update().select_related(
                "tenant", "room__wg__building"
            ).get(pk=assignment.pk)
            settlement = DepositSettlement.objects.filter(assignment=assignment).first()
            if settlement is not None and settlement.settled_at is not None:
                return HttpResponseBadRequest(_("Diese Kautionsabrechnung ist bereits abgeschlossen."))

            if assignment.deposit_amount != deposit_val:
                assignment.deposit_amount = deposit_val
                assignment.save(update_fields=["deposit_amount"])

            draft = DepositSettlement(
                assignment=assignment,
                override_deduction=override_total,
                item_overrides=item_overrides,
                note=note,
            )
            # German labels: the settled snapshot is frozen once, independent of
            # the settling user's UI language, and feeds the German PDF.
            with translation.override("de"):
                recalculated = calculate_deposit(assignment, settlement=draft)

            if action == "settle":
                settled_at = now
                settled_by = actor
                snap_deposit = deposit_val
                snap_calc = recalculated.calculated_deduction
                settled_items = serialize_items(recalculated.items)
            else:
                settled_at = None
                settled_by = None
                snap_deposit = None
                snap_calc = None
                settled_items = None

            DepositSettlement.objects.update_or_create(
                assignment=assignment,
                defaults={
                    "deposit_amount": snap_deposit,
                    "calculated_deduction": snap_calc,
                    "override_deduction": override_total,
                    "item_overrides": item_overrides,
                    "note": note,
                    "settled_at": settled_at,
                    "settled_by": settled_by,
                    "settled_items": settled_items,
                },
            )

        if action == "settle":
            messages.success(request, _("Kautionsabrechnung als abgerechnet markiert."))
        else:
            messages.success(request, _("Kautionsberechnung gespeichert."))
        return redirect("deposit_detail", assignment_pk=assignment.pk)

    return render(request, "app/deposit_detail.html", {
        "assignment": assignment,
        "breakdown": breakdown,
        "can_edit": can_edit,
        "can_see_iban": can_see_deposit_iban(roles),
    })


@login_required
@require_GET
def deposit_pdf(request: HttpRequest, assignment_pk: int):
    """Download/view the itemized Kautionsabrechnung PDF generated via Typst."""
    roles = global_roles(request.user)
    if not can_view_deposit(roles):
        raise PermissionDenied

    assignment = get_object_or_404(
        TenantRoomAssignment.objects.select_related("tenant", "room__wg__building"),
        pk=assignment_pk,
    )
    today = localdate()
    try:
        with translation.override("de"):  # documents stay German
            breakdown = calculate_deposit(assignment)
            data = build_data(breakdown, today, show_iban=can_see_deposit_iban(roles))
    except NoGeschaeftsfuehrung:
        messages.error(request, _(
            "Für heute ist keine Geschäftsführung hinterlegt (Admin → Geschäftsführung)."
        ))
        return redirect("deposit_detail", assignment_pk=assignment.pk)
    response = HttpResponse(render_deposit_pdf(data), content_type="application/pdf")
    filename = f"kautionsabrechnung_{assignment.tenant.last_name}_{today.isoformat()}.pdf"
    response["Content-Disposition"] = content_disposition_header(as_attachment=False, filename=filename)
    response["Content-Security-Policy"] = "sandbox"
    response["Cache-Control"] = "private, no-store"
    log_file_access(request, "kautionsabrechnung", assignment=assignment.pk, tenant=assignment.tenant_id)
    return response
