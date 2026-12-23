from collections import namedtuple

from django.conf import settings
from django.utils.translation import gettext_lazy as _

Field = namedtuple("Field", "name label visible_to editable_by")
Section = namedtuple("Section", "key title fields")

SYSTEM_ID_FIELDS = frozenset({"intranet_username", "intranet_uuid"})

# Role shorthands
_PUBLIC = frozenset({"public"})
_OWNER = frozenset({"owner"})
_OWN_MV = frozenset({"owner", "mietverwaltung"})
_MV = frozenset({"mietverwaltung"})
_ADMIN = frozenset({"admin"})
_OWN_MV_BELEGIUM = frozenset({"owner", "mietverwaltung", "belegium"})
_HELPER = "mietverwaltung_helfer"

def _f(name, label, visible_to, editable_by):
    return Field(name, label, frozenset(visible_to), frozenset(editable_by))


SECTIONS = [
    Section("personal", _("Persönliche Informationen"), [
        _f("preferred_name", _("Rufname"), _PUBLIC, _OWNER),
        _f("pronouns", _("Pronomen"), _PUBLIC, _OWNER),
        # Keycloak `locale` cache; MV may seed it, the next login sync overwrites it.
        _f("locale", _("Sprache"), _PUBLIC, _MV),
        _f("first_name", _("Vorname"), _OWN_MV | {_HELPER}, _ADMIN),
        _f("last_name", _("Nachname"), _OWN_MV | {_HELPER}, _ADMIN),
        _f("email", _("E-Mail"), _OWN_MV, _OWN_MV),
        _f("phone", _("Telefon"), _OWN_MV, _OWN_MV),
        _f("is_flinta", _("FLINTA"), _OWN_MV, _OWN_MV),
        _f("mailbox_list_opt_in", _("Ich möchte, dass mein Name bei den Briefkästen steht"), _OWN_MV, _OWN_MV),
        _f("date_of_birth", _("Geburtsdatum"), _OWN_MV, _MV),
        _f("barrier_free_needed", _("Barrierefreiheit benötigt"), _OWN_MV, _MV),
        _f("soli_miete_wunsch", _("Soli-Miete-Wunsch"), _OWNER, _OWNER),
    ]),
    Section("housing", _("Wohnen"), [
        # Computed from room assignments — view-only, no editors. Belegium sees these
        # (and the assignment cards live in this section) for room allocation.
        _f("ersteinzug", _("Ersteinzug"), _OWN_MV_BELEGIUM | {_HELPER}, frozenset()),
        _f("auszug", _("Auszug"), _OWN_MV_BELEGIUM | {_HELPER}, frozenset()),
    ]),
    Section("legal", _("Rechtliches"), [
        _f("comments", _("Admin-Kommentare"), _ADMIN, _ADMIN),
    ]),
]

_OWN_MV_ADMIN = frozenset({"owner", "mietverwaltung", "admin"})
_MV_ADMIN = frozenset({"mietverwaltung", "admin"})
_OWN_CLUSTER_ADMIN = frozenset({"owner", "cluster", "admin"})
_CLUSTER_ADMIN = frozenset({"cluster", "admin"})
# Room-allocation staff. Belegium edits room data only inside the move-in window
# (future move-ins + first two weeks) — the matrix can't show that nuance.
_ROOM_STAFF = frozenset({"mietverwaltung", "admin", "belegium"})

# Non-field access rules shown in the permission matrix (not form fields).
RESOURCE_SECTIONS = [
    Section("rooms", _("Zimmer & Mietverträge"), [
        _f("room_assignments_view", _("Zimmer-Zuweisungen (aktuell + vergangen)"), _OWN_MV_ADMIN | {"belegium", _HELPER}, _ROOM_STAFF),
        _f("room_assignments_new", _("Neues Zimmer zuweisen"), frozenset(), _ROOM_STAFF),
        _f("room_assignment_notes", _("Zimmerbelegung-Notizen (Belegung)"), _ROOM_STAFF, _ROOM_STAFF),
    ]),
    Section("proofs", _("Ausbildungsnachweise"), [
        _f("enrollment_proofs", _("Ausbildungsnachweise (Status + Dateien)"), _OWN_MV_ADMIN, _OWN_MV_ADMIN),
    ]),
    Section("clearance", _("Vertraulichkeitserklärung"), [
        _f("clearance_grant", _("Vertraulichkeitserklärung prüfen & confidentiality_clearance gewähren (inkl. Klarname)"), {"mietverwaltung", "admin", "granter"}, {"granter"}),
    ]),
    Section("engagement", _("AG-Engagement & Cluster-Notizen"), [
        _f("engagement_results", _("AG-Abfrage-Ergebnisse"), _OWN_CLUSTER_ADMIN, frozenset()),
        _f("cluster_notes", _("Cluster-Notizen"), _CLUSTER_ADMIN, _CLUSTER_ADMIN),
    ]),
]

# All Tenant columns that any role may edit (admin override edits these too).
EDITABLE_COLUMNS = sorted({
    f.name for s in SECTIONS for f in s.fields if f.editable_by
})

_ALL_FIELDS = [f for s in SECTIONS for f in s.fields]
_ALL_VISIBLE_FIELDS = _ALL_FIELDS + [f for s in RESOURCE_SECTIONS for f in s.fields]


def global_roles(user) -> set[str]:
    """Roles a user holds regardless of which tenant they look at — everything
    except 'owner', which is per-self. Used to gate columns in the tenant list."""
    roles = {"public"}
    group_names = set(user.groups.values_list("name", flat=True))
    for role, cns in settings.TENANT_ROLE_GROUPS.items():
        if group_names.intersection(cns):
            roles.add(role)
    return roles


def viewer_roles(user, tenant, current_tenant) -> set[str]:
    roles = global_roles(user)
    if current_tenant is not None and current_tenant.pk == tenant.pk:
        roles.add("owner")
    return roles


def visible_fields(roles: set[str]) -> set[str]:
    if "admin" in roles:
        return {f.name for f in _ALL_VISIBLE_FIELDS}
    r = frozenset(roles)
    return {f.name for f in _ALL_VISIBLE_FIELDS if r & f.visible_to}


def editable_fields(roles: set[str]) -> set[str]:
    if "admin" in roles:
        return {f.name for f in _ALL_FIELDS} - SYSTEM_ID_FIELDS
    r = frozenset(roles)
    return {f.name for f in _ALL_FIELDS if r & f.editable_by}
