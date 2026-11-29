// Wohnungsgeberbescheinigung nach § 19 BMG, for one Einzug or Auszug, on the
// CA Briefpapier. Covers every item § 19 Abs. 3 BMG requires: Wohnungsgeberin
// (name + address, and that she is the owner), Art und Datum des Vorgangs,
// Anschrift der Wohnung, Namen der meldepflichtigen Personen.
//
// sys.inputs.data: JSON {
//   "vorgang": "einzug" | "auszug", "datum": "01.07.2026",
//   "anschrift": ["Marie-Clauss-Straße 3", "69126 Heidelberg"],
//   "wohnung": "2.09" (the WG),
//   "personen": ["Erika Mustermann"],
//   "ort_datum": "Heidelberg, 03.07.2026",
//   "geschaeftsfuehrung": [names in office on that date],
// }
// Strings arrive as data, never parsed as markup.
#import "ca_briefpapier.typ": ca-briefpapier

#let data = json(bytes(sys.inputs.data))
#let einzug = data.vorgang == "einzug"

#show: ca-briefpapier.with(
  titel: "Wohnungsgeberbescheinigung",
  stand: "29.11.26",
  geschaeftsfuehrung: data.geschaeftsfuehrung,
)

#align(center)[
  #text(size: 16pt, weight: "bold")[Wohnungsgeberbescheinigung] \
  nach § 19 des Bundesmeldegesetzes (BMG)
]

#v(0.8cm)
Hiermit bestätigt die Wohnungsgeberin den folgenden meldepflichtigen Vorgang:

#v(0.3cm)
#grid(
  columns: (5.2cm, 1fr),
  row-gutter: 0.75em,
  [Art des Vorgangs:], strong(if einzug [Einzug] else [Auszug]),
  [#if einzug [Einzugsdatum:] else [Auszugsdatum:]], strong(data.datum),
  [Anschrift der Wohnung:], strong(data.anschrift.join(linebreak())),
  [Wohnungsnummer:], strong(data.wohnung),
  [#if data.personen.len() == 1 [Meldepflichtige Person:] else [Meldepflichtige Personen:]],
    strong(data.personen.join(linebreak())),
)

#v(0.6cm)
Name und Anschrift der Wohnungsgeberin:

#pad(left: 5.2cm)[
  Collegium Academicum GmbH \
  Mendelejewplatz 1 \
  69126 Heidelberg
]

Die Wohnungsgeberin ist zugleich Eigentümerin der Wohnung.

#v(0.6cm)
*Ich bestätige mit meiner Unterschrift, dass die oben gemachten Angaben den
Tatsachen entsprechen.* Mir ist bekannt, dass es verboten ist, eine Wohnanschrift
für eine Anmeldung einem Dritten anzubieten oder zur Verfügung zu stellen, obwohl
ein tatsächlicher Bezug der Wohnung durch diesen weder stattfindet noch
beabsichtigt ist. Ein Verstoß gegen dieses Verbot ist ebenso eine
Ordnungswidrigkeit wie das Unterlassen einer Bestätigung des Ein- oder Auszugs
sowie die falsche oder nicht rechtzeitige Bestätigung des Ein- oder Auszugs
(§ 54 in Verbindung mit § 19 BMG).

#v(2.5cm)
#grid(
  columns: (1fr, 1cm, 1fr),
  pad(bottom: 4pt, data.ort_datum), [], [],
  grid.cell(stroke: (top: 0.5pt), inset: (top: 4pt), text(size: 9pt)[Ort, Datum]), [],
  grid.cell(stroke: (top: 0.5pt), inset: (top: 4pt),
    text(size: 9pt)[Unterschrift für die Wohnungsgeberin \ Collegium Academicum GmbH]),
)
