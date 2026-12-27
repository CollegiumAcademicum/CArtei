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

# Every URL name belongs to one part or to CORE_URLS (tests/test_features.py checks).
_PART_URLS = {
    "ag_selfservice": (
        "ag_membership", "ag_available",
    ),
    "ag_overview": (
        "ag_overview", "ag_engagement_sheet",
    ),
    "profile_setup": (
        "profile_setup", "tenant_reset_profile_setup",
    ),
    "tenants": (
        "briefkasten", "tenant_list", "tenant_create", "tenant_detail", "tenant_provision", "tenant_link",
        "tenant_link_search", "room_renters",
    ),
    "rooms": (
        "wg_list", "wg_detail",
    ),
    "documents": (
        "document_list", "document_upload", "document_revoke", "document_download",
        "briefkastenliste_download", "clearance_grant", "wohnungsgeberbescheinigung_download",
    ),
    "enrollment_proofs": (
        "enrollment_proof_upload", "enrollment_proof_verify", "enrollment_proof_revert",
        "enrollment_proof_reject", "enrollment_proof_edit", "enrollment_proof_download",
    ),
    "abfragen": (
        "abfragen_list", "abfrage_new", "abfrage_detail", "abfrage_tenants", "abfrage_delete", "ag_edit",
    ),
    "handover": (
        "uebergabe_start", "uebergabe_recap", "uebergabe_step", "uebergabe_damage", "uebergabe_complete",
    ),
    "damages": (
        "room_damage_add", "wg_damage_add", "room_damage_fix", "wg_damage_fix", "damage_photo_set",
        "damage_photo",
    ),
    "deposit": (
        "deposit_tariffs", "deposit_detail", "deposit_pdf",
    ),
    "notes": (
        "note_add", "note_delete",
    ),
    "gmbh": (
        "geschaeftsfuehrung", "geschaeftsfuehrung_delete",
    ),
}
URL_FEATURES = {url: name for name, urls in _PART_URLS.items() for url in urls}
# Always on: login, start pages and the admin tools that run the live parts.
CORE_URLS = frozenset({
    "landing", "dashboard", "admin_portal", "impersonation_choose", "impersonation_stop",
    "impersonation_start", "sync_from_ldap", "audit_log", "permission_matrix", "invalidate_all_sessions",
    "session_management", "revoke_session", "invalidate_user_sessions",
    # cartei/urls.py
    "version", "login", "stepup_start", "stepup_callback", "oidc_authentication_callback", "logout",
    "oidc_authentication_init", "oidc_logout", "dev_login",
})

# Which part a rights item (app/tenant_access.py) belongs to: by item, else by its
# section. Profile fields belong to no part: names are needed everywhere.
_SECTION_PARTS = {
    "tenants": "tenants", "rooms": "rooms", "deposit": "deposit", "documents": "documents",
    "document_read": "documents", "clearance": "documents", "proofs": "enrollment_proofs",
    "engagement": "abfragen",
}
_ITEM_PARTS = {
    "notes_mietverwaltung": "notes", "room_assignment_notes": "notes", "cluster_notes": "notes",
    "damages": "damages", "handover_conduct": "handover", "wohnungsgeberbescheinigung": "documents",
    "ag_without_group": "ag_overview", "ag_engagement_sheet": "ag_overview",
}


def item_feature(section_key: str, item: str) -> str | None:
    return _ITEM_PARTS.get(item) or _SECTION_PARTS.get(section_key)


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
