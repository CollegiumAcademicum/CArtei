"""Generate an itemized Kautionsabrechnung PDF using Typst."""
from datetime import date
from decimal import Decimal

import typst

from app.deposit import DepositBreakdown


def _t(text: str) -> str:
    """Embed a Python string safely as a Typst string expression `#("...")`."""
    escaped = (
        str(text or "")
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r\n", " ")
        .replace("\n", " ")
    )
    return f'#("{escaped}")'


def _eur(amount: Decimal) -> str:
    return f"{amount:.2f} €".replace(".", ",")


def render_deposit_pdf(breakdown: DepositBreakdown, generated_on: date | None = None) -> bytes:
    """Compile a Kautionsabrechnung PDF for `breakdown` and return PDF bytes."""
    a = breakdown.assignment
    t = a.tenant
    room = a.room
    wg = room.wg
    building = wg.building
    today_str = (generated_on or date.today()).strftime("%d.%m.%Y")
    moved_in_str = a.moved_in.strftime("%d.%m.%Y")
    moved_out_str = a.moved_out.strftime("%d.%m.%Y") if a.moved_out else "laufend"
    iban_str = a.deposit_iban or "nicht hinterlegt"
    tenancy_kind = "Untermiete" if a.is_sublet else "Hauptmiete"

    rows_typ = []
    for item in breakdown.items:
        desc = item.label
        if item.detail:
            desc += f" ({item.detail})"
        note_text = item.override_note or item.note
        if note_text:
            desc += f" — {note_text}"
        base_str = _eur(item.base_cost)
        eff_str = _eur(item.effective_amount)
        if item.override_amount is not None:
            eff_str += " *"
        rows_typ.append(
            f"  [{_t(desc)}], [{_t(base_str)}], [{_t(eff_str)}],"
        )

    if not rows_typ:
        rows_typ.append('  [Keine offenen Schäden oder fehlenden Schlüssel], [0,00 €], [0,00 €],')

    settlement_note = ""
    if breakdown.settlement and breakdown.settlement.note:
        settlement_note = (
            f"\n#block(inset: 8pt, stroke: 0.5pt + luma(180), radius: 3pt, width: 100%)[\n"
            f"  *Hinweis / Begründung:* {_t(breakdown.settlement.note)}\n"
            f"]\n"
        )

    override_row = ""
    if breakdown.override_deduction is not None:
        override_row = (
            f"  [*Manueller Gesamtabzug (überschrieben)*], [], [*{_t(_eur(breakdown.final_deduction))}*],\n"
        )

    status_text = (
        f"Abgerechnet am {breakdown.settlement.settled_at.strftime('%d.%m.%Y')}"
        if breakdown.is_settled
        else "Vorläufige Berechnung (Entwurf)"
    )

    deposit_str = _eur(breakdown.deposit_amount) if breakdown.deposit_amount is not None else "nicht hinterlegt"
    refund_str = _eur(breakdown.refund_amount) if breakdown.refund_amount is not None else "—"

    source = f"""#set page(paper: "a4", margin: (x: 2cm, y: 2cm))
#set text(font: ("Liberation Sans", "DejaVu Sans", "Arial"), size: 10pt, lang: "de")

#grid(
  columns: (1fr, auto),
  [
    #text(size: 16pt, weight: "bold")[Collegium Academicum — Kautionsabrechnung]
    #linebreak()
    #text(size: 9pt, fill: luma(100))[{_t(status_text)}]
  ],
  align(right)[
    #text(size: 9pt, fill: luma(100))[Datum: {_t(today_str)}]
  ]
)

#v(12pt)
#line(length: 100%, stroke: 0.5pt + luma(180))
#v(10pt)

#grid(
  columns: (1fr, 1fr),
  gutter: 12pt,
  [
    *Bewohnende Person:* {_t(f"{t.first_name} {t.last_name}")} \\
    *Mietverhältnis:* {_t(tenancy_kind)} \\
    *Zimmer:* {_t(f"{building.name} · {wg.name} · {room.name}")}
  ],
  [
    *Zeitraum:* {_t(f"{moved_in_str} – {moved_out_str}")} \\
    *Auszahlungs-IBAN:* {_t(iban_str)} \\
    *Hinterlegte Kaution:* {_t(deposit_str)}
  ]
)

#v(14pt)
#text(size: 11pt, weight: "bold")[Aufstellung der Abzüge]
#v(6pt)

#table(
  columns: (1fr, auto, auto),
  align: (left, right, right),
  stroke: 0.5pt + luma(200),
  inset: 7pt,
  fill: (_, row) => if row == 0 {{ luma(240) }} else {{ none }},
  [*Position*], [*Basisbetrag*], [*Angerechnet*],
{chr(10).join(rows_typ)}
  table.hline(stroke: 1pt + black),
  [*Summe Schäden / Schlüssel (berechnet)*], [], [*{_t(_eur(breakdown.calculated_deduction))}*],
{override_row}  [*Hinterlegte Kaution*], [], [{_t(deposit_str)}],
  [*Abzug gesamt*], [], [*{_t("- " + _eur(breakdown.final_deduction))}*],
  table.hline(stroke: 1.5pt + black),
  [#text(size: 11pt, weight: "bold")[Auszahlungsbetrag]], [], [#text(size: 11pt, weight: "bold")[{_t(refund_str)}]],
)

#v(6pt)
#text(size: 8pt, fill: luma(100))[\\* Manuell angepasster Einzelbetrag]
{settlement_note}
"""
    return typst.compile(source.encode("utf-8"))
