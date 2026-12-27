"""Render the itemized Kautionsabrechnung for one room assignment, in-process
with Typst on the CA Briefpapier (kautionsabrechnung.typ)."""
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import typst
from django.utils import timezone

from app.deposit import DepositBreakdown
from app.document_generation.wohnungsgeberbescheinigung import (
    FONTS,
    NoGeschaeftsfuehrung,
    geschaeftsfuehrung_on,
)

TEMPLATE = Path(__file__).resolve().parent / "kautionsabrechnung.typ"

__all__ = ["NoGeschaeftsfuehrung", "build_data", "render_deposit_pdf"]


def _eur(amount: Decimal) -> str:
    return f"{amount:.2f} €".replace(".", ",")


def build_data(breakdown: DepositBreakdown, today: date, show_iban: bool) -> dict:
    """Template input; the document stays German, dates are ISO 8601."""
    names = geschaeftsfuehrung_on(today)
    if not names:
        raise NoGeschaeftsfuehrung
    a = breakdown.assignment
    room = a.room
    not_set = "nicht hinterlegt"

    positionen = []
    for item in breakdown.items:
        text = item.label
        if item.detail:
            text += f" ({item.detail})"
        note = item.override_note or item.note
        if note:
            text += f" — {note}"
        positionen.append({
            "text": text,
            "basis": _eur(item.base_cost),
            "angerechnet": _eur(item.effective_amount),
            "manuell": item.override_amount is not None,
        })

    if breakdown.is_settled:
        status = f"Abgerechnet am {timezone.localdate(breakdown.settlement.settled_at).isoformat()}"
    else:
        status = "Vorläufige Berechnung (Entwurf)"
    moved_out = a.moved_out.isoformat() if a.moved_out else "laufend"
    note = breakdown.settlement.note if breakdown.settlement else None

    return {
        "status": status,
        "datum": today.isoformat(),
        "person": f"{a.tenant.first_name} {a.tenant.last_name}".strip(),
        "mietverhaeltnis": "Untermiete" if a.is_sublet else "Hauptmiete",
        "zimmer": f"{room.wg.building.name} · {room.wg.name} · {room.name}",
        "zeitraum": f"{a.moved_in.isoformat()} – {moved_out}",
        "iban": (a.deposit_iban or not_set) if show_iban else None,
        "kaution": _eur(breakdown.deposit_amount) if breakdown.deposit_amount is not None else not_set,
        "positionen": positionen,
        "summe": _eur(breakdown.calculated_deduction),
        "manueller_abzug": _eur(breakdown.final_deduction) if breakdown.override_deduction is not None else None,
        "abzug": _eur(breakdown.final_deduction),
        "auszahlung": _eur(breakdown.refund_amount) if breakdown.refund_amount is not None else "—",
        "hinweis": note or None,
        "geschaeftsfuehrung": names,
    }


def render_deposit_pdf(data: dict) -> bytes:
    """PDF bytes; raises typst.TypstError if the template fails to compile."""
    return typst.compile(
        str(TEMPLATE), root=str(TEMPLATE.parent), format="pdf", font_paths=[str(FONTS)], ignore_system_fonts=True,
        sys_inputs={"data": json.dumps(data)},
    )
