// The bare CA Briefpapier (header + footer only), for checking the letterhead.
// sys.inputs.data: JSON {"titel", "stand", "geschaeftsfuehrung": [names]}.
#import "ca_briefpapier.typ": ca-briefpapier

#let data = json(bytes(sys.inputs.at("data", default: "{}")))

#show: ca-briefpapier.with(
  titel: data.at("titel", default: none),
  stand: data.at("stand", default: none),
  geschaeftsfuehrung: data.at("geschaeftsfuehrung", default: ()),
)
