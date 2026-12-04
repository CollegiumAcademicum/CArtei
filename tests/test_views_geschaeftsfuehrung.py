from datetime import date

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from app.models import GmbhGeschaeftsfuehrungMember, Tenant


def _person(first="Max", last="Muster", uid="max"):
    return Tenant.objects.create(first_name=first, last_name=last, email=f"{uid}@example.com",
                                 intranet_username=uid)


def _client(*groups):
    user = User.objects.create_user(username="u", password="pw")
    for name in groups:
        user.groups.add(Group.objects.get_or_create(name=name)[0])
    client = Client()
    client.force_login(user)
    return client


@pytest.mark.django_db
@pytest.mark.parametrize("groups", [(), ("gr.cluster",), ("cartei_mietverwaltung",), ("gr.gmbh",)])
def test_requires_admin_or_gmbh(groups):
    client = _client(*groups)
    assert client.get("/admin/geschaeftsfuehrung/").status_code == 403
    assert client.post("/admin/geschaeftsfuehrung/", {"tenant": _person().pk, "starts_on": "2025-01-01"}).status_code == 403
    assert not GmbhGeschaeftsfuehrungMember.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("group", ["admins", "cartei_gmbh"])
def test_editor_groups_can_add(group):
    client = _client(group)
    assert client.get("/admin/geschaeftsfuehrung/").status_code == 200
    p = _person("Erika", "Mustermann", "erika")
    resp = client.post("/admin/geschaeftsfuehrung/", {"tenant": p.pk, "starts_on": "2025-01-01", "ends_on": ""})
    assert resp.status_code == 302
    m = GmbhGeschaeftsfuehrungMember.objects.get()
    assert (m.tenant_id, m.starts_on, m.ends_on) == (p.pk, date(2025, 1, 1), None)


@pytest.mark.django_db
def test_edit_existing():
    m = GmbhGeschaeftsfuehrungMember.objects.create(tenant=_person(), starts_on=date(2024, 1, 1))
    other = _person("Erika", "Mustermann", "erika")
    client = _client("cartei_gmbh")
    client.post("/admin/geschaeftsfuehrung/", {"pk": m.pk, "tenant": other.pk, "starts_on": "2024-01-01", "ends_on": "2026-02-28"})
    m.refresh_from_db()
    assert (m.tenant_id, m.ends_on) == (other.pk, date(2026, 2, 28))
    assert GmbhGeschaeftsfuehrungMember.objects.count() == 1


@pytest.mark.django_db
def test_end_before_start_rejected():
    client = _client("admins")
    resp = client.post("/admin/geschaeftsfuehrung/", {"tenant": _person().pk, "starts_on": "2025-06-01", "ends_on": "2025-05-31"})
    assert resp.status_code == 200
    assert "Das Ende darf nicht vor dem Beginn liegen." in resp.content.decode()
    assert not GmbhGeschaeftsfuehrungMember.objects.exists()


@pytest.mark.django_db
def test_delete():
    m = GmbhGeschaeftsfuehrungMember.objects.create(tenant=_person(), starts_on=date(2024, 1, 1))
    client = _client("cartei_gmbh")
    assert client.get(f"/admin/geschaeftsfuehrung/gf/{m.pk}/delete/").status_code == 405
    assert client.post(f"/admin/geschaeftsfuehrung/gf/{m.pk}/delete/").status_code == 302
    assert not GmbhGeschaeftsfuehrungMember.objects.exists()


@pytest.mark.django_db
def test_delete_requires_editor_group():
    m = GmbhGeschaeftsfuehrungMember.objects.create(tenant=_person(), starts_on=date(2024, 1, 1))
    assert _client().post(f"/admin/geschaeftsfuehrung/gf/{m.pk}/delete/").status_code == 403
    assert GmbhGeschaeftsfuehrungMember.objects.exists()


@pytest.mark.django_db
def test_gmbh_member_admin_tab_leads_to_editor():
    resp = _client("cartei_gmbh").get("/admin/")
    assert resp.status_code == 302
    assert resp.url == "/admin/geschaeftsfuehrung/"


@pytest.mark.django_db
def test_portal_links_editor_for_admins():
    resp = _client("admins").get("/admin/")
    assert resp.status_code == 200
    assert b"/admin/geschaeftsfuehrung/" in resp.content


@pytest.mark.django_db
def test_gmbh_dn_syncs_to_editor_marker(settings):
    from app.auth import sync_user_groups
    settings.CARTEI_GMBH_GROUP = "cn=gf_custom,dc=test"
    user = User.objects.create_user(username="gf", password="pw")
    sync_user_groups(user, {"gf_custom"})
    assert user.groups.filter(name="cartei_gmbh").exists()


def _tenant(first="Erika", last="Mustermann", uid="erika"):
    from app.models import Tenant
    return Tenant.objects.create(first_name=first, last_name=last, email=f"{uid}@example.com",
                                 intranet_username=uid)


@pytest.mark.django_db
def test_gf_member_needs_a_person():
    client = _client("cartei_gmbh")
    assert client.post("/admin/geschaeftsfuehrung/", {"kind": "gf", "starts_on": "2025-01-01"}).status_code == 200
    assert not GmbhGeschaeftsfuehrungMember.objects.exists()


@pytest.mark.django_db
def test_page_lists_member_by_person_name():
    GmbhGeschaeftsfuehrungMember.objects.create(tenant=_person("Erika", "Mustermann", "erika"), starts_on=date(2025, 1, 1))
    html = _client("admins").get("/admin/geschaeftsfuehrung/").content.decode()
    assert "Eintrag „Erika Mustermann“ wirklich löschen?" in html


@pytest.mark.django_db
def test_zeichnungsberechtigung_add_edit_delete():
    from app.models import GmbhZeichnungsberechtigung
    t = _tenant()
    client = _client("cartei_gmbh")
    client.post("/admin/geschaeftsfuehrung/", {"kind": "zb", "tenant": t.pk, "starts_on": "2026-01-01", "ends_on": ""})
    z = GmbhZeichnungsberechtigung.objects.get()
    assert (z.tenant_id, z.ends_on) == (t.pk, None)
    client.post("/admin/geschaeftsfuehrung/", {"kind": "zb", "pk": z.pk, "tenant": t.pk,
                                               "starts_on": "2026-01-01", "ends_on": "2026-06-30"})
    z.refresh_from_db()
    assert z.ends_on == date(2026, 6, 30)
    html = client.get("/admin/geschaeftsfuehrung/").content.decode()
    assert "Zeichnungsberechtigte" in html and f"/admin/geschaeftsfuehrung/zb/{z.pk}/delete/" in html
    assert client.post(f"/admin/geschaeftsfuehrung/zb/{z.pk}/delete/").status_code == 302
    assert not GmbhZeichnungsberechtigung.objects.exists()


@pytest.mark.django_db
def test_zeichnungsberechtigung_needs_person_and_order():
    from app.models import GmbhZeichnungsberechtigung
    t = _tenant()
    client = _client("admins")
    assert client.post("/admin/geschaeftsfuehrung/", {"kind": "zb", "starts_on": "2026-01-01"}).status_code == 200
    r = client.post("/admin/geschaeftsfuehrung/", {"kind": "zb", "tenant": t.pk,
                                                   "starts_on": "2026-06-01", "ends_on": "2026-05-01"})
    assert "Das Ende darf nicht vor dem Beginn liegen." in r.content.decode()
    assert not GmbhZeichnungsberechtigung.objects.exists()


@pytest.mark.django_db
def test_unknown_kind_rejected():
    client = _client("admins")
    assert client.post("/admin/geschaeftsfuehrung/", {"kind": "x"}).status_code == 400
    assert client.post("/admin/geschaeftsfuehrung/x/1/delete/").status_code == 400


@pytest.mark.django_db
def test_zeichnungsberechtigung_requires_editor_group():
    t = _tenant()
    r = _client("gr.cluster").post("/admin/geschaeftsfuehrung/", {"kind": "zb", "tenant": t.pk, "starts_on": "2026-01-01"})
    assert r.status_code == 403


@pytest.mark.django_db
def test_table_rows_attach_inputs_to_their_row_form():
    m = GmbhGeschaeftsfuehrungMember.objects.create(tenant=_person(), starts_on=date(2024, 1, 1))
    html = _client("admins").get("/admin/geschaeftsfuehrung/").content.decode()
    for row in (f"term-gf-{m.pk}", "term-gf-new", "term-zb-new"):
        assert f'<form id="{row}"' in html
        assert html.count(f'form="{row}"') == 4  # person, Beginn, Ende + "Abbrechen" (reset)
        assert html.count(f'type="reset" form="{row}"') == 1


@pytest.mark.django_db
def test_rows_show_as_text_until_edit_and_add_row_is_hidden():
    m = GmbhGeschaeftsfuehrungMember.objects.create(tenant=_person(), starts_on=date(2024, 1, 1))
    html = _client("admins").get("/admin/geschaeftsfuehrung/").content.decode()
    assert '<tr class="ca-term-row" data-edit-scope>' in html  # view mode, not .is-editing
    assert "01.01.2024" in html and "im Amt" in html
    assert 'id="term-new-gf" class="ca-term-new is-editing" hidden' in html
    assert 'data-toggle-hidden="term-new-gf"' in html


@pytest.mark.django_db
def test_row_error_is_shown_inline():
    r = _client("admins").post("/admin/geschaeftsfuehrung/", {"kind": "zb", "tenant": _person().pk,
                                                              "starts_on": "2026-06-01", "ends_on": "2026-05-01"})
    assert "Ende: Das Ende darf nicht vor dem Beginn liegen." in r.content.decode()
    assert 'id="term-new-zb" class="ca-term-new is-editing">' in r.content.decode()  # stays open
