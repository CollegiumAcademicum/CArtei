"""The rights engine (CArtei#250): every capability is a tenant_access item, views
ask can_see/can_edit, and the permission matrix shows all of it."""
import re
from pathlib import Path

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from app.models import DocumentType
from app.tenant_access import RESOURCE_SECTIONS, SECTIONS, _ITEMS, can_edit, can_see, document_readers, matrix_cell
from app.views.admin_views import _ROLE_LABELS

APP = Path(__file__).resolve().parent.parent / "app"


def _sources():
    return [p for p in APP.rglob("*.py") if "migrations" not in p.parts]


def test_every_item_named_in_code_exists():
    used = set()
    for p in _sources():
        used |= set(re.findall(r'can_(?:see|edit)\([^,()]+(?:\([^()]*\))?, "([a-z_]+)"\)', p.read_text()))
    assert used, "found no can_see/can_edit calls"
    assert used - set(_ITEMS) == set()


def test_no_role_sets_in_views():
    """A view asks the engine; it never spells out which roles may do something."""
    pattern = re.compile(r'\{"[a-z_]+"(?:, "[a-z_]+")*\} & |& \{"|"(?:mietverwaltung|belegium|cluster|'
                         r'granter|werkstatt|finanzierung|oeffentlichkeit|mietverwaltung_helfer)" in roles')
    offenders = [f"{p.relative_to(APP)}:{n}" for p in (APP / "views").glob("*.py")
                 for n, line in enumerate(p.read_text().splitlines(), 1) if pattern.search(line)]
    assert offenders == []


def test_admin_sees_everything_but_edits_only_what_is_listed():
    assert all(can_see({"admin"}, item) for item in _ITEMS)
    assert can_edit({"admin"}, "tenant_manage")
    assert not can_edit({"admin"}, "clearance_grant")  # granter-only, with step-up
    assert can_edit({"granter"}, "clearance_grant")


@pytest.mark.parametrize("roles,item,expected", [
    ({"mietverwaltung_helfer"}, "handover_conduct", True),
    ({"belegium"}, "handover_conduct", False),
    ({"werkstatt"}, "damages", True),
    ({"werkstatt"}, "room_furniture", True),
    ({"belegium"}, "room_furniture", False),
    ({"belegium"}, "room_assignments_new", True),
    ({"belegium"}, "room_assignments_any_time", False),
    ({"finanzierung"}, "deposit", False),  # edit: no
    ({"cluster"}, "abfragen_manage", True),
    ({"owner"}, "enrollment_proofs", True),
    ({"owner"}, "enrollment_proofs_verify", False),
    ({"owner"}, "documents_manage", False),
])
def test_edit_rules(roles, item, expected):
    assert can_edit(roles, item) is expected


def test_see_rules():
    assert can_see({"finanzierung"}, "deposit")
    assert can_see({"finanzierung"}, "deposit_iban_pdf")
    assert not can_see({"finanzierung"}, "deposit_iban")
    assert can_see({"cluster"}, "tenant_list_cluster")
    assert not can_see({"cluster"}, "tenant_list_room")


def test_document_readers_per_type():
    assert "finanzierung" in document_readers(DocumentType.SEPA_LASTSCHRIFTMANDAT)
    assert "finanzierung" not in document_readers(DocumentType.MIETVERTRAG)
    assert "oeffentlichkeit" in document_readers(DocumentType.PHOTOERLAUBNIS)
    for t in DocumentType:
        assert {"owner", "mietverwaltung", "admin"} <= document_readers(t.value)


@pytest.mark.django_db
def test_matrix_page_lists_every_item(settings):
    settings.CARTEI_ADMIN_GROUP = "cn=cartei_admin,dc=test"
    settings.CARTEI_GMBH_GROUP = "cn=gr.gmbh,dc=test"
    settings.LDAP_REQUIRE_GROUP = "cn=confidentiality_clearance,dc=test"
    user = User.objects.create_user("root")
    user.groups.add(Group.objects.create(name="admins"))
    client = Client()
    client.force_login(user)
    html = client.get("/admin/permissions/").content.decode()
    for item in ("handover_conduct", "deposit_iban_pdf", "document_sepa_lastschriftmandat", "tenant_link"):
        assert str(_ITEMS[item].label) in html
    for label in ("Werkstatt", "Helfende Mietverwaltung", "Clearance-Vergabe", "AG Öff", "Vertraulichkeitserklärung"):
        assert label in html
    # Real LDAP group CNs are resolved in column headers and extra-area notes.
    for cn in (
        "cartei_admin", "gr.belegium", "cartei_grant_confidentiality_clearance",
        "confidentiality_clearance", "gr.gmbh", "cartei_impersonation",
    ):
        assert cn in html
    assert "<code>cartei_gmbh</code>" not in html
    assert "<code>admins</code>" not in html


def test_every_matrix_role_has_a_label():
    all_roles = {
        r for s in [*SECTIONS, *RESOURCE_SECTIONS]
        for f in s.fields for r in f.visible_to | f.editable_by
    }
    assert all_roles <= set(_ROLE_LABELS)


def test_matrix_cells_match_runtime_rules():
    fields = {f.name: (f, False) for s in SECTIONS for f in s.fields}
    fields.update({f.name: (f, True) for s in RESOURCE_SECTIONS for f in s.fields})

    def cell(name, role):
        f, is_resource = fields[name]
        return matrix_cell(f, role, is_resource=is_resource)

    # Admin sees and edits every editable profile field, only views computed ones,
    # and does not gain edit on granter-only clearance_grant.
    for name in ("preferred_name", "first_name", "email", "soli_miete_wunsch", "comments"):
        assert cell(name, "admin") == "both"
    for name in ("ersteinzug", "auszug"):
        assert cell(name, "admin") == "view"
    assert cell("clearance_grant", "admin") == "view"
    assert cell("clearance_grant", "granter") == "both"
    assert cell("tenant_manage", "admin") == "edit"

    # Owner cannot edit email in CArtei, and inherits public visibility on preferred_name.
    assert cell("email", "owner") == "view"
    assert cell("email", "mietverwaltung") == "both"
    assert cell("preferred_name", "owner") == "both"
    assert cell("locale", "mietverwaltung") == "both"
    assert cell("preferred_name", "belegium") == "view"
