"""Render the Wohnungsgeberbescheinigung (§ 19 BMG) for one room assignment,
in-process with Typst on the CA Briefpapier (wohnungsgeberbescheinigung.typ)."""

import json
from pathlib import Path

import typst
from django.db.models import Q

from app.models import GmbhGeschaeftsfuehrungMember

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "wohnungsgeberbescheinigung.typ"
FONTS = HERE / "fonts"

VORGAENGE = ("einzug", "auszug")


class NoGeschaeftsfuehrung(Exception):
    """Nobody is in office on the date: the footer must name the Geschäftsführung
    (§ 35a GmbHG), so the document is not rendered."""


def geschaeftsfuehrung_on(day):
    """Names (first + last) of the Geschäftsführung in office on `day`,
    longest-serving first."""
    members = (
        GmbhGeschaeftsfuehrungMember.objects
        .filter(starts_on__lte=day)
        .filter(Q(ends_on__isnull=True) | Q(ends_on__gte=day))
        .order_by("starts_on", "tenant__last_name", "tenant__first_name")
        .values_list("tenant__first_name", "tenant__last_name")
    )
    return [f"{first} {last}".strip() for first, last in members]


def build_data(assignment, vorgang, today):
    """Template input. Einzug/Auszug are the contract's begin/end (moved_in /
    moved_out); the signing date is the generation date."""
    names = geschaeftsfuehrung_on(today)
    if not names:
        raise NoGeschaeftsfuehrung
    building = assignment.room.wg.building
    tenant = assignment.tenant
    datum = assignment.moved_in if vorgang == "einzug" else assignment.moved_out
    return {
        "vorgang": vorgang,
        "datum": datum.strftime("%d.%m.%Y"),
        "anschrift": [building.street, f"{building.postal_code} {building.city}"],
        "wohnung": assignment.room.wg.name,
        "personen": [f"{tenant.first_name} {tenant.last_name}".strip()],
        "ort_datum": f"Heidelberg, {today.strftime('%d.%m.%Y')}",
        "geschaeftsfuehrung": names,
    }


def render_pdf(data):
    """PDF bytes; raises typst.TypstError if the template fails to compile."""
    return typst.compile(
        str(TEMPLATE), root=str(HERE), format="pdf", font_paths=[str(FONTS)], ignore_system_fonts=True,
        sys_inputs={"data": json.dumps(data)},
    )
