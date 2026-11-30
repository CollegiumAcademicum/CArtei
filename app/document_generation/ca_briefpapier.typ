// CA Briefpapier: the letterhead every official CA document is "printed" on,
// measured off the Word originals (Mietvertrag / Datenschutzeinwilligung,
// Stand 19.06.25), set in Linux Biolinum (as the Briefkastenliste) instead of
// their Calibri. Header: document title left, logo centred, "Stand" right.
// Footer: address | register + bank | Geschäftsführung, then "page / total".
//
//   #import "ca_briefpapier.typ": ca-briefpapier
//   #show: ca-briefpapier.with(
//     titel: "Wohnungsgeberbescheinigung",
//     stand: "29.11.26",
//     geschaeftsfuehrung: ("Erika Mustermann", "Max Muster"),
//   )
//
// geschaeftsfuehrung is the list of names in office on the document date
// (gmbh_geschaeftsfuehrung_member, filled in by the caller).

#let ca-briefpapier(
  titel: none,
  stand: none,
  geschaeftsfuehrung: (),
  body,
) = {
  // Before header/footer are built: they take the styles in effect here.
  set text(font: "Linux Biolinum O", size: 11pt, lang: "de", number-type: "lining")
  set par(justify: true, leading: 0.65em)

  // Footer lines are 11pt apart at 9pt, as in the Word originals.
  let small(content) = text(size: 9pt, top-edge: "ascender", bottom-edge: "descender",
    par(leading: 0.73pt, justify: false, content))

  let header = {
    place(top + left, dx: 2.5cm, dy: 37.2pt, small(titel))
    place(top + right, dx: -2.5cm, dy: 37.2pt, small(if stand != none [Stand: #stand]))
    place(top + center, dy: 28.3pt, image("ca_logo.jpg", width: 110.9pt))
  }

  // The Geschäftsführung column wraps like the original and grows upwards
  // (bottom-anchored) when more names are listed; the bottom margin follows.
  let footer-grid = grid(
    columns: (153.4pt, 154.1pt, 136pt, 31.2pt),
    align: (left + top, left + top, left + top, right + bottom),
    small[
      Collegium Academicum GmbH \
      Mendelejewplatz 1 \
      69126 Heidelberg \
      www.collegiumacademicum.de \
      kontakt\@collegiumacademicum.de
    ],
    small[
      Geschäftsnummer: HRB 724511 \
      Amtsgericht Mannheim \
      IBAN: DE78 7603 5000 0202 3633 61 \
      BIC: UMWEDE7NXXX \
      UmweltBank AG
    ],
    // A name never breaks across lines, only between names.
    small[Geschäftsführung: #geschaeftsfuehrung.map(box).join(", ")],
    small(context strong[#counter(page).display() / #counter(page).final().first()]),
  )
  let footer-bottom = 14.9pt

  set document(title: titel)
  // Body ends 3cm above the paper edge, or higher above a taller footer.
  context {
    let footer-top = footer-bottom + measure(footer-grid).height + 0.4cm
    set page(
      paper: "a4",
      margin: (left: 2.5cm, right: 2.5cm, top: 4cm, bottom: calc.max(3cm, footer-top)),
      background: header + place(bottom + left, dx: 75.5pt, dy: -footer-bottom, footer-grid),
    )
    body
  }
}
