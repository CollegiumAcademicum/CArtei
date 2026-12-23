// Kautionsabrechnung for one room assignment, on the CA Briefpapier.
//
// sys.inputs.data: JSON {
//   "status": "Abgerechnet am 2026-12-23" | "Vorläufige Berechnung (Entwurf)",
//   "datum": "2026-12-23",
//   "person": "Erika Mustermann",
//   "mietverhaeltnis": "Hauptmiete" | "Untermiete",
//   "zimmer": "Neubau · 1.01 · 1.01.1",
//   "zeitraum": "2025-01-01 – 2026-06-30",
//   "iban": "DE.." | null (omitted for readers without IBAN rights),
//   "kaution": "400,00 €" | "nicht hinterlegt",
//   "positionen": [{"text": "...", "basis": "25,00 €", "angerechnet": "20,00 €", "manuell": true}],
//   "summe": "45,00 €",
//   "manueller_abzug": "30,00 €" | null,
//   "abzug": "45,00 €",
//   "auszahlung": "355,00 €" | "—",
//   "hinweis": "..." | null,
//   "geschaeftsfuehrung": [names in office on that date],
// }
// Strings arrive as data, never parsed as markup.
#import "ca_briefpapier.typ": ca-briefpapier

#let data = json(bytes(sys.inputs.data))

#show: ca-briefpapier.with(
  titel: "Kautionsabrechnung",
  stand: "2026-12-23",
  geschaeftsfuehrung: data.geschaeftsfuehrung,
)

#align(center)[
  #text(size: 16pt, weight: "bold")[Kautionsabrechnung] \
  #text(size: 10pt, fill: luma(90), data.status)
]

#v(0.6cm)
#grid(
  columns: (5.2cm, 1fr),
  row-gutter: 0.75em,
  [Bewohnende Person:], strong(data.person),
  [Mietverhältnis:], data.mietverhaeltnis,
  [Zimmer:], data.zimmer,
  [Zeitraum:], data.zeitraum,
  ..if data.iban != none { ([Auszahlungs-IBAN:], data.iban) },
  [Hinterlegte Kaution:], data.kaution,
  [Datum:], data.datum,
)

#v(0.6cm)
#text(weight: "bold")[Aufstellung der Abzüge]
#v(0.2cm)

#let positionen = if data.positionen.len() == 0 {
  ([Keine Schäden oder fehlenden Schlüssel im Mietzeitraum], [0,00 €], [0,00 €])
} else {
  data.positionen.map(p => (
    p.text, p.basis, if p.manuell [#p.angerechnet \*] else { p.angerechnet },
  )).flatten()
}

#table(
  columns: (1fr, auto, auto),
  align: (left, right, right),
  stroke: (x, y) => (bottom: 0.5pt + luma(200)),
  inset: (x: 4pt, y: 6pt),
  table.header([*Position*], [*Basisbetrag*], [*Angerechnet*]),
  ..positionen,
  table.hline(stroke: 1pt),
  [*Summe Schäden / Schlüssel (berechnet)*], [], strong(data.summe),
  ..if data.manueller_abzug != none {
    ([*Manueller Gesamtabzug*], [], strong(data.manueller_abzug))
  },
  [Hinterlegte Kaution], [], data.kaution,
  [*Abzug gesamt*], [], strong("− " + data.abzug),
  table.hline(stroke: 1.5pt),
  text(size: 12pt, weight: "bold")[Auszahlungsbetrag], [], text(size: 12pt, weight: "bold", data.auszahlung),
)

#if data.positionen.any(p => p.manuell) [
  #text(size: 9pt, fill: luma(90))[\* Manuell angepasster Einzelbetrag]
]

#if data.hinweis != none [
  #v(0.4cm)
  #block(inset: 8pt, stroke: 0.5pt + luma(180), radius: 3pt, width: 100%)[
    *Hinweis / Begründung:* #data.hinweis
  ]
]
