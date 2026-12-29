from collections import namedtuple

from django.conf import settings
from django.utils.translation import gettext_lazy as _

from app.features import feature_on, item_feature
from app.models import DocumentType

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
        # Editing depends on FreeIPA account state (app/email_rights.py): admin always,
        # MV only without an active account, owner never (changes it on Keycloak).
        _f("email", _("E-Mail"), _OWN_MV, _MV),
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

# Non-field access rules shown in the permission matrix (not form fields). Every
# capability a view checks lives here (CArtei#250): views ask can_see / can_edit,
# never a role set of their own, so /admin/permissions/ shows all of it.
# For an action (button, POST) only editable_by matters.
_NONE = frozenset()
_MV_FIN_ADMIN = frozenset({"mietverwaltung", "finanzierung", "admin"})
_DAMAGE_STAFF = frozenset({"werkstatt", "mietverwaltung", "admin"})
_DOC_EXTRA_READERS = {
    DocumentType.SEPA_LASTSCHRIFTMANDAT.value: frozenset({"finanzierung"}),
    # Granters check the VE before granting confidentiality_clearance (#65).
    DocumentType.VERTRAULICHKEITSERKLAERUNG.value: frozenset({"granter"}),
    # AG Öffentlichkeit checks Photoerlaubnis status and PDF before publishing photos.
    DocumentType.PHOTOERLAUBNIS.value: frozenset({"oeffentlichkeit"}),
}
RESOURCE_SECTIONS = [
    Section("tenants", _("Bewohnende verwalten"), [
        _f("tenant_manage", _("Bewohnende anlegen, Intranet-Account anlegen, Profil-Einrichtung zurücksetzen"), _NONE, _MV_ADMIN),
        _f("tenant_link", _("Intranet-Account verknüpfen"), _NONE, _ADMIN),
        _f("tenant_list_room", _("Liste: Spalte Zimmer"), _MV_ADMIN, _NONE),
        _f("tenant_list_cluster", _("Liste: Spalte Cluster"), _MV_ADMIN | {"cluster"}, _NONE),
        _f("notes_mietverwaltung", _("Interne Notizen (Mietverwaltung)"), _MV_ADMIN, _MV_ADMIN),
    ]),
    Section("rooms", _("Zimmer & Mietverträge"), [
        _f("room_assignments_view", _("Zimmer-Zuweisungen (aktuell + vergangen)"), _OWN_MV_ADMIN | {"belegium", _HELPER}, _ROOM_STAFF),
        _f("room_assignments_new", _("Neues Zimmer zuweisen"), _NONE, _ROOM_STAFF),
        _f("room_assignments_any_time", _("Zimmer-Zuweisungen auch außerhalb des Einzugsfensters ändern"), _NONE, _MV_ADMIN),
        _f("room_assignment_notes", _("Zimmerbelegung-Notizen (Belegung)"), _ROOM_STAFF, _ROOM_STAFF),
        _f("room_sublet", _("Untermiete (Anzeige und Filter)"), _ROOM_STAFF, _NONE),
        _f("room_furniture", _("Zimmer-Ausstattung"), _NONE, _MV_ADMIN | {"werkstatt"}),
        _f("damages", _("Schäden sehen und als behoben markieren (Bewohnende: eigenes Zimmer/WG)"), _DAMAGE_STAFF, _DAMAGE_STAFF),
        _f("handover_conduct", _("Übergabe durchführen"), _NONE, _MV_ADMIN | {_HELPER}),
        _f("wohnungsgeberbescheinigung", _("Wohnungsgeberbescheinigung erzeugen"), _NONE, _OWN_MV_ADMIN),
    ]),
    Section("deposit", _("Kaution"), [
        _f("deposit", _("Kautionsabrechnung (ansehen, PDF / bearbeiten, abrechnen)"), _MV_FIN_ADMIN, _MV_ADMIN),
        _f("deposit_tariffs", _("Kautions-Tarife"), _NONE, _MV_ADMIN),
        _f("deposit_iban_pdf", _("IBAN auf der Kautionsabrechnung"), _MV_FIN_ADMIN, _NONE),
        _f("deposit_iban", _("Kautions-IBAN und -Betrag auf der Zimmerkarte und im Verlauf"), _MV_ADMIN, _MV_ADMIN),
    ]),
    Section("documents", _("Dokumente"), [
        _f("documents_manage", _("Dokumente hochladen und widerrufen"), _NONE, _MV_ADMIN),
        _f("vertraulichkeitserklaerung_revoke", _("Vertraulichkeitserklärung widerrufen"), _NONE, _MV_ADMIN | {"granter"}),
        _f("briefkastenliste", _("Briefkastenliste und Vordrucke erzeugen"), _NONE, _MV_ADMIN),
    ]),
    # Read per document type. Default owner/MV/admin; a few types widen to one more
    # role that sees that type and nothing else.
    Section("document_read", _("Dokumente lesen (je Typ)"), [
        _f(f"document_{t.value}", t.label, _OWN_MV_ADMIN | _DOC_EXTRA_READERS.get(t.value, _NONE), _NONE)
        for t in DocumentType
    ]),
    Section("proofs", _("Ausbildungsnachweise"), [
        _f("enrollment_proofs", _("Ausbildungsnachweise (Status + Dateien)"), _OWN_MV_ADMIN, _OWN_MV_ADMIN),
        _f("enrollment_proofs_verify", _("Ausbildungsnachweise prüfen, bearbeiten, ablehnen"), _NONE, _MV_ADMIN),
    ]),
    Section("clearance", _("Vertraulichkeitserklärung"), [
        _f("clearance_grant", _("Vertraulichkeitserklärung prüfen & confidentiality_clearance gewähren (inkl. Klarname)"), {"mietverwaltung", "admin", "granter"}, {"granter"}),
    ]),
    Section("engagement", _("AG-Engagement & Cluster-Notizen"), [
        _f("engagement_results", _("AG-Abfrage-Ergebnisse"), _OWN_CLUSTER_ADMIN, _NONE),
        _f("abfragen_manage", _("AG-Abfragen anlegen und löschen"), _NONE, _CLUSTER_ADMIN),
        _f("ag_ratings_all", _("Engagement-Eintragungen aller AGs (AG-Mitglieder: die eigene AG)"), _CLUSTER_ADMIN, _ADMIN),
        _f("ag_engagement_sheet", _("Leerer Engagement-Bogen aller AGs (AG-Mitglieder: die eigene AG)"), _CLUSTER_ADMIN, _NONE),
        _f("ag_without_group", _("AG-Übersicht: Bewohnende ohne AG, Initiative oder Gremium"), _CLUSTER_ADMIN, _NONE),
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


_ITEMS = {f.name: f for f in _ALL_VISIBLE_FIELDS}
_ITEM_FEATURE = {f.name: item_feature(s.key, f.name) for s in RESOURCE_SECTIONS for f in s.fields}


def _live(item: str) -> bool:
    """False if the item belongs to a part of CArtei that is off (app/features.py):
    then nobody sees or uses it, admins included."""
    part = _ITEM_FEATURE.get(item)
    return part is None or feature_on(part)


def visible_fields(roles: set[str]) -> set[str]:
    r = frozenset(roles)
    return {f.name for f in _ALL_VISIBLE_FIELDS if ("admin" in r or r & f.visible_to) and _live(f.name)}


def document_readers(document_type: str) -> frozenset:
    """Roles that may read this document type (no admin shortcut: admin is listed)."""
    if not feature_on("documents"):
        return _NONE
    f = _ITEMS.get(f"document_{document_type}")
    return f.visible_to if f else _OWN_MV_ADMIN


def can_see(roles: set[str], item: str) -> bool:
    """May see this field/resource. Admins see everything (like visible_fields)."""
    allowed = _ITEMS[item].visible_to
    return _live(item) and ("admin" in roles or bool(frozenset(roles) & allowed))


def can_edit(roles: set[str], item: str) -> bool:
    """May change it / use the action. Exactly the roles in editable_by: no admin
    shortcut, so the matrix shows the truth (granting clearance is granter-only)."""
    return bool(frozenset(roles) & _ITEMS[item].editable_by) and _live(item)


def editable_fields(roles: set[str]) -> set[str]:
    if "admin" in roles:
        return {f.name for f in _ALL_FIELDS if f.editable_by} - SYSTEM_ID_FIELDS
    r = frozenset(roles)
    return {f.name for f in _ALL_FIELDS if r & f.editable_by}


def matrix_cell(field: Field, role: str, *, is_resource: bool) -> str:
    """Effective permission of `role` for /admin/permissions/ (includes the
    implicit `public` role and admin overrides; ignores feature switches)."""
    role_set = {"public", role}
    if is_resource:
        see = bool(field.visible_to) and (role == "admin" or bool(role_set & field.visible_to))
        edit = role in field.editable_by
    else:
        see = role == "admin" or bool(role_set & field.visible_to)
        edit = (
            (role == "admin" and bool(field.editable_by) and field.name not in SYSTEM_ID_FIELDS)
            or role in field.editable_by
        )
    if see and edit:
        return "both"
    if see:
        return "view"
    if edit:
        return "edit"
    return "none"
