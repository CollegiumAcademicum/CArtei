import json
from pathlib import Path

import typst

GEN = Path(__file__).resolve().parent.parent / "app" / "document_generation"


def _compile(**data):
    return typst.compile(
        str(GEN / "briefpapier_leer.typ"), format="pdf", font_paths=[str(GEN / "fonts")],
        ignore_system_fonts=True, sys_inputs={"data": json.dumps(data)},
    )


def test_bare_briefpapier_compiles_to_one_page():
    pdf = _compile(titel="Wohnungsgeberbescheinigung", stand="29.11.26",
                   geschaeftsfuehrung=["Erika Mustermann", "#Max [Muster]"])  # markup chars stay text
    assert pdf.startswith(b"%PDF") and b"/Count 1" in pdf


def test_briefpapier_compiles_without_inputs():
    assert _compile().startswith(b"%PDF")


def _wgb(**over):
    data = {
        "vorgang": "einzug", "datum": "01.07.2026",
        "anschrift": ["Musterstraße 1", "69126 Heidelberg"], "wohnung": "2.09",
        "personen": ["#Erika [Mustermann]"],  # markup chars stay text
        "ort_datum": "Heidelberg, 03.07.2026", "geschaeftsfuehrung": ["Max Muster"],
    } | over
    return typst.compile(
        str(GEN / "wohnungsgeberbescheinigung.typ"), format="pdf", font_paths=[str(GEN / "fonts")],
        ignore_system_fonts=True, sys_inputs={"data": json.dumps(data)},
    )


def test_wohnungsgeberbescheinigung_einzug_and_auszug_fit_one_page():
    assert b"/Count 1" in _wgb()
    assert b"/Count 1" in _wgb(vorgang="auszug", personen=["A", "B"])
