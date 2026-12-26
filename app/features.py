"""Which parts of CArtei are live on this instance (CARTEI_FEATURES).

Prod lists the launched parts, staging and development say "all". A part that is
off is 404 for everyone and linked nowhere. This is about what is launched, not
about rights: a part that is on still follows app/tenant_access.py.

Imported by the settings, so no models here.
"""
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

# name -> parts it can't work without
FEATURES = {
    "ag_selfservice": frozenset(),
    "ag_overview": frozenset(),
    "profile_setup": frozenset(),
    "tenants": frozenset({"rooms"}),  # profiles contain the room assignments
    "rooms": frozenset(),
    "documents": frozenset({"tenants"}),
    "enrollment_proofs": frozenset({"tenants"}),
    "abfragen": frozenset(),
    "handover": frozenset({"tenants", "rooms", "damages"}),
    "damages": frozenset({"rooms"}),
    "deposit": frozenset({"tenants", "damages"}),
    "notes": frozenset({"tenants"}),
    "statistics": frozenset(),
    "gmbh": frozenset(),
}


def parse_features(raw: str) -> frozenset[str]:
    """The setting's value ("all" or a comma-separated list) as a set. A typo or a
    part without one it needs stops the app instead of hiding something silently."""
    if raw.strip() == "all":
        return frozenset(FEATURES)
    on = frozenset(name for part in raw.split(",") if (name := part.strip()))
    if unknown := sorted(on - set(FEATURES)):
        raise ImproperlyConfigured(f"CARTEI_FEATURES: unknown {unknown}. Known: {sorted(FEATURES)}.")
    for name in sorted(on):
        if missing := sorted(FEATURES[name] - on):
            raise ImproperlyConfigured(f"CARTEI_FEATURES: {name!r} also needs {missing}.")
    return on


def feature_on(name: str) -> bool:
    if name not in FEATURES:
        raise KeyError(name)
    return name in settings.CARTEI_FEATURES
